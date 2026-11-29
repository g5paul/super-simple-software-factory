# Design: remote sandboxes

Status: built. The open items are in [open.md](../open.md). Settled in one grilling session on 2026-11-02. All three steps of decision 17 are built: the seam, then Vercel and E2B, which each passed all six proof cases. Where the text and a decision disagree, the decision wins; "As built" below records where the build differs from a decision.

A run with `--sandbox vercel` or `--sandbox e2b` does its work in a remote VM. The ADW stays on the host and keeps the trace, the caps, the launch lock and the dashboard. Every process the run starts in its tree, agents, checks and git, goes through one runner, which sends it to the VM. Commits come back to the run's branch on the host, and the engineer merges as usual.

[Branch per run](branch-per-run.md), decision 5, put the sandbox behind a seam and left its code until a second sandbox existed. [The container operator](container-operator.md), under "What a second sandbox means", said why: built around one sandbox, the interface would guess at what the second needs. This design has two, on the free tiers of Vercel Sandbox and E2B, and builds the seam against both.

## Why

The Podman container shares the repo folder with the host, so everything the run does lands on this machine. Two needs point past it: more parallel runs than one machine holds, and a stronger boundary than rootless Podman around the code agents write and the tests that run it. A remote VM gives both, as long as the host keeps the trace and the caps.

## What was found

From [the research](../research/remote-sandboxes.md), sandcastle's providers (`~/github/sandcastle/src/sandboxes`) and disler's agent-sandbox-skill (`~/github/agent-sandbox-skill`):

- **Sandcastle has solved moving the code.** A git bundle of the repo goes in (`src/syncIn.ts`). Committed work comes back with `format-patch` and `git am --3way`, and uncommitted work as a diff and copied files, saved before anything is applied (`src/syncOut.ts`). It has a Vercel provider, in TypeScript, and no E2B one.
- **Both have an official Python SDK** that creates a VM, runs a command with streamed output and per-command environment variables, reads and writes files, and stops it: `vercel-sandbox` 0.10.0 and `e2b` 2.62.0. Vercel streams lines; E2B streams chunks, so the runner splits them.
- **Sessions are short, but resumable.** Vercel Hobby allows 45 minutes a session and E2B Hobby an hour. Both reset the limit on a resume. Vercel keeps the files across a stop; E2B's pause keeps the files, memory and processes, and keeps a paused sandbox forever.
- **Images.** Vercel's default image is Ubuntu with git, uv, bun, Node, `claude` and `pi`. E2B's base template is Debian, and a custom template is built in Python.
- **Cost.** E2B bills per second on the vCPU and memory a sandbox holds, so runtime times size gives its cost. Vercel bills on active CPU, which only Vercel sees, and reports charges per team per day.
- **The free tiers.** Vercel Hobby: 5 active CPU hours a month, 10 sandboxes at once, blocked rather than billed past the allowance, personal and non-commercial use only. E2B Hobby: a one-time $100 credit, 20 at once, no card needed, and its page doesn't say what happens after the credit.
- **The sign-in.** `claude setup-token` makes a one-year subscription token that can only make model requests, used as `CLAUDE_CODE_OAUTH_TOKEN`. Anthropic's docs recommend it for CI. An `ANTHROPIC_API_KEY` in the same environment would win over it.
- **Where processes start.** A run starts processes in its tree from about a dozen places: the two agent runners, `quality.py`, the plan's checks, the gates, git, and the tree check around each agent.

## Decisions

### Goal and shape

1. **For parallel runs and a stronger boundary, with the host on.** The host is up for the whole run. A run that outlives this machine is not a goal.
2. **A sandbox run is a worktree run.** `--sandbox <provider>` implies `--worktree`, and counts toward `max_worktree_runs`. Its commits land on `sssf/<adw_id>`, and `just merge`, `just discard` and the dashboard's branch view work as they do today.
3. **The ADW stays on the host, and every process it starts in the tree goes through one runner.** The runner is local by default, or a VM. The trace, the caps, the launch lock and the dashboard stay on the host. The VM holds the run's tree and does all its work: agents, checks and git. This runner is the seam. It covers the host's own reads of files in the tree too, such as the gates checking that an agent's declared artifacts exist and parse.
4. **`--sandbox` sits beside `--container`.** `--container` puts the operator session in Podman; `--sandbox` sends one run's work to a VM. They combine. repo.yaml's `sandbox: none|vercel|e2b`, `none` by default, sets a repo's default, and the flag overrides it. `--sandbox none` keeps one run on the host.

### The VM

5. **One VM per run, refreshed between commands.** The runner creates it after the worktree and deletes it when the run ends. Before each command, when less of the session is left than the command's own timeout, it stops and resumes the VM on Vercel, or pauses and resumes it on E2B, for a fresh session. One command must fit in one session. A command that hits the limit fails like any failed phase, and the chain's retries decide what happens next.
6. **What moves.**
   - In, at launch: a git bundle of the worktree's branch, then `worktree_setup` in the VM. `.env` and other untracked files never go in.
   - Out, after every commit the run makes: `format-patch` and `git am` onto `sssf/<adw_id>`, so the host branch stays current and keeps the commits if the VM dies.
   - Out, at the end, a stop or a failure: uncommitted work comes back as a saved patch, not applied.
   - The run's `context_handoff` folder sits at the same absolute path in the VM. It's copied in before each agent call, and what changed is copied out after.
7. **Images and SDKs.** On Vercel, the default image as it is; uv picks each repo's Python. On E2B, one SSSF template, built by a script in the skill from E2B's base, with uv, bun, `claude` and `pi`. Per-repo images wait for a repo whose `worktree_setup` is too slow. The runner uses `vercel-sandbox` and `e2b`, declared in the module that uses them.
8. **Secrets and the network.** The sandbox has no environment of its own. Each agent command gets `CLAUDE_CODE_OAUTH_TOKEN` and SSSF's own variables, such as `SSSF_ADW_ID`, and the runner refuses any VM command whose env would carry `ANTHROPIC_API_KEY` (only a key that would reach the VM stops a run). Checks and git get no token. Outbound network stays open for the proof. A domain allowlist, and a token added by the provider's proxy so it never enters the VM, come after.
9. **Stopping and cleanup.** Each VM is tagged with its adw_id and project. `just kill` and a run's end delete the VM and any Vercel snapshot it left. Before each launch, the runner deletes every SSSF-tagged sandbox whose run isn't live. A process in the VM is stopped through the provider, not by a host PID, and the trace records its VM ID.

### Failures, rebase and resume

10. **No silent fallback.** If the provider won't create a VM, because the allowance or credit is used up or the token is wrong, the run stops before its first agent with the provider's message, like a failed `worktree_setup`. If the VM dies, the run stops, and its commits are already on the host branch. A run that asked for a sandbox runs in one or doesn't run.
11. **`just rebase` runs on the host.** By then the VM is gone, so the rebase's setup and checks run on the host, as today. The boundary covers the run, not the rebase, which the engineer starts by hand after reading the branch. A VM for the rebase's checks waits for a repo that needs untrusted code off the host from start to finish.
12. **A resume gets a new VM.** It's made from the host branch, runs `worktree_setup`, and carries on from the failed phase. The saved patch of uncommitted work isn't applied; the engineer chooses whether to apply it first.

### Spend, sign-in and the dashboard

13. **VM time is tracked, not capped.** The trace records each run's VM seconds and, on E2B, its estimated VM cost from runtime and size. Neither counts toward `max_run_cost` or the other caps until real numbers show whether they should.
14. **The sign-in is a `claude setup-token` token,** its own, not the container's, so either can be cancelled alone. The engineer keeps it in `~/.config/sssf-sandbox/token.env` (mode 600) as `CLAUDE_CODE_OAUTH_TOKEN`, outside every repo: the ADW loads a repo's `.env` into its own environment, which would hand the token to every host agent and check. The remote runner reads the file and passes the token per command, per decision 8. Never the live `~/.claude/.credentials.json`, and never an API key. The first proof runs the Claude Code roster only. A ChatGPT roster in the VM, which needs pi's sign-in, waits.
15. **The dashboard shows the sandbox.** A sandbox run's page shows its provider, VM ID, VM seconds and, on E2B, its estimated VM cost. The process list tags each process with its VM.

### Proof, build order and rollout

16. **Proof in sssf-sandbox, per provider:**
    1. A simple SDLC run passes with a setup marker the tests need, so it passes only if `worktree_setup` ran in the VM. `just merge` lands it.
    2. A test-only setting shortens the session to a few minutes, so a normal run refreshes at least once.
    3. A failure mid-run leaves its commits on the host branch and its uncommitted work in a saved patch.
    4. `just kill` deletes the VM, and the sweep deletes one left from a run that isn't live.
    5. Two sandbox runs at once, within `max_worktree_runs`.
    6. A check prints its environment's names, and `CLAUDE_CODE_OAUTH_TOKEN` isn't among them.

    Tickets and trials get `--sandbox` once both providers pass all six.
17. **Build order.** First the runner seam with only the local runner: every in-tree process goes through it, nothing behaves differently, every test passes, and the projects take it as an ordinary update. Then Vercel, which needs no template and blocks rather than bills past its allowance. Then E2B, once the engineer has checked what it does past the credit.
18. **Rollout, on the engineer's word.** No project repo gets `--sandbox` until both providers pass, then one repo at a time, the way `--worktree` rolled out. A repo that is work for an employer stays off Vercel's free tier, which is for personal, non-commercial use. Nothing runs unattended on E2B until its behavior past the credit is known.
19. **The engineer makes the accounts and keys.** `VERCEL_TOKEN` and `E2B_API_KEY` go in sssf-sandbox's `.env`, and the Claude token in its own file, per decision 14. All are checked by key name only. The first two are sandbox keys, not model keys. No `ANTHROPIC_API_KEY` may be set where a sandbox run starts, since it would win over the token.

### pi extensions in the VM

Settled in a grilling session on 2026-11-05. Until then a roster with `harness_engineering` extensions was refused under `--sandbox`, so pi-agent-observability, whose eight agents all load its obs extension, couldn't use a VM.

20. **Any extension a pi roster names.** Not a list of known ones. The obs extension is the first real case. Both providers get it.
21. **Extensions come from the VM's own clone.** An extension must be a file committed in the repo. In a VM run its path is anchored to the worktree path, where the run's branch is cloned, so the files it imports come along. Nothing new is copied in; the refuse extension is still copied as today. Copying each file and following its imports, or requiring a bundled single file, were both turned down.
22. **Checked at launch.** Before the VM opens, each `harness_engineering` path must be inside the repo and committed at the run's starting commit. One that isn't stops the run with a message naming the agent and the path. This replaces the refusal in `sandbox.check_roster`. Imports aren't followed: a missing one fails when pi loads the extension in the VM, and the run stops with pi's error.
23. **No obs events from a VM, for now; replaced by decisions 37 to 50.** In the VM, `OBS_DISABLE=1` is set and `OBS_AUTH_TOKEN` stays on the host. The extension loads and posts nothing. SSSF's own trace still records the run from pi's JSON stream. A relay that buffers events in the VM and replays them to the host's obs server after each call is under Open. Opening the engineer's obs server to the internet is not an option.
24. **The refuse extension loads last,** as now, so it checks the command after every other extension has had its turn. A test pins the order.
25. **A known limit.** The agent can edit a committed extension in the VM, and the edited one loads for the next agent call. A host run has the same exposure, since an extension isn't a protected file. `config.md` says so; nothing checks it.
26. **Built through the guard chain,** since `agent_pi.py` changes, on a branch from `main`.
27. **Proof in sssf-sandbox, on both providers.** (1) A committed test extension that imports a file beside it loads in the VM and leaves a marker the trace shows. (2) An uncommitted extension stops the run before a VM opens. (3) So does one outside the repo. (4) With the test extension loaded, a refuse rule still blocks a command. (5) In the VM, `OBS_DISABLE=1` is set and `OBS_AUTH_TOKEN` is absent. (6) A roster with no extensions runs as before. Then pi-agent-observability is asked to try one VM run. pi in the Podman container is the next job after this one; see `container-operator.md`.

### An agent's output stream in the VM

Settled with the engineer on 2026-11-05. Run 80481cd6 hung 15.7 minutes on a dropped connection inside an SDK call; ae14686 gave every SDK call a deadline, but the host's read of an agent's output still waits on the stream with none. On E2B a thread fills a queue from `handle.wait(on_stdout=...)` and the reader blocks on the queue; on Vercel the reader iterates the SDK's stream. A connection that drops while nothing is in flight can hold that read indefinitely, and the silence watchdog's `stop_tree()` doesn't end it.

28. **The fix sits behind `RemoteProcess.stdout`,** in the sandbox modules. `agent_cc` and `agent_pi` read lines as now and aren't edited, so it isn't a guard change. Host and container runs don't change.
29. **A probe after 2 minutes of quiet.** With no line for `QUIET_SECONDS` (120), the host asks the VM, in one SDK call with its usual deadline, whether the agent's process is still running. No answer: the stream is dead. The agent has exited but the stream never ended: the stream is dead. The agent is running: keep reading; the silence watchdog still bounds it.
30. **A dead stream fails the call.** It raises its own error and writes an `agent_stream_lost` event, and the run fails. Nothing retries it, since the agent may already have edited files or spent tokens; `just resume` carries on.
31. **The silence watchdog ends the read in a VM too,** so `SilentStop` stops a VM run the way it stops a host run.
32. **One stop, then fail.** On a dead stream the host makes one `stop_tree()` call under its deadline, then fails the call whatever it returns. The provider ends the VM at the session's end and the run's close deletes it, as now.
33. **Priced from the raw log,** as a killed or silent call is. Tokens spent after the drop aren't counted: a known limit.
34. **No copy of the output in the VM.** Nothing rescues an agent that finished while its stream was dead. Revisit if drops turn out to be common.
35. **Tests, then a normal run per provider.** A fake provider whose stream blocks forever covers each outcome in 29 and the watchdog case, and fails on the old code. The proof is one normal VM run on each provider in sssf-sandbox; the first real drop gets a Log row.
36. **Built test-first on a branch,** reviewed by a fresh reviewer against these decisions before the merge.

### Obs events from a VM run

Settled with the engineer on 2026-11-05, so VM runs show on the obs dashboard. Decision 23 turned obs off in a VM and kept `OBS_AUTH_TOKEN` on the host; the token stays there. The pi-observability extension (pi-agent-observability's `extension/pi-observability.ts`) keeps events in memory and posts them in batches of up to 50 to `OBS_SERVER_URL/events`, with the token as a Bearer header, retrying with backoff, and flushes at exit; it calls `/health` at startup only for a notice. Obs's server (`apps/observability/server.ts`) stores each event under its `event_id` with `INSERT OR IGNORE`, keeps the event's own `ts`, and takes at most 4 MB a request, so an event posted twice is harmless and a late one lands at its time. The extension reads only `OBS_DISABLE=true` as off: decision 23's `OBS_DISABLE=1` left it on, posting to a VM address where nothing listened.

37. **A relay in the VM.** For a pi call in a VM, SSSF starts a relay that listens on the VM's 127.0.0.1 only and points the agent's `OBS_SERVER_URL` at it. It answers `/health` and writes each event a `POST /events` brings to a file in the VM. The host posts them to the engineer's obs server with the host's token. The repo's extension is unchanged. A VM port exposed through the provider, or an obs server open to the internet, are both ruled out.
38. **The host checks what the VM sends.** The agent can write anything into the relay's file. The host keeps only well-formed events and sets `pool`, `agent_name` and `tags` to the values SSSF set for that call; `seq` stays as the extension wrote it. The host puts `sssf-<adw_id>-` in front of each `session_id`, so a VM's events reach only sessions of their own. The engineer chose this on 2026-11-05, after the second review found that an agent could post under any obs session id, a host session's included, and overwrite that session's pool and agent name with the host's token. Obs still groups one pi session's events under one id.
39. **Obs never fails a run.** A relay that won't start, an obs server that's down, or a rejected batch each give one warning in SSSF's trace, and the run goes on, as on the host.
40. **pi only, and only when obs could post.** A relay starts only for a pi call in a VM whose roster loads at least one extension, with `OBS_AUTH_TOKEN` set on the host and `OBS_DISABLE` not `true`. SSSF doesn't try to tell which extension is obs. Otherwise the agent gets `OBS_DISABLE=true`. `OBS_AUTH_TOKEN` never enters the VM.
41. **Live, then a sweep.** While the agent runs, the relay's output streams to the host, which posts each batch as it lands. After the call the host reads the relay's file and posts it all again; obs ignores what it has, so the sweep fills any gap. The sweep is the source of truth: a live stream that dies only delays the view, never fails the call, and has no deadline of its own.
42. **One dependency-free Node file,** shipped in the skill and copied into the VM the way the refuse extension is. The VM tool check already requires Node for pi.
43. **One relay per call, in its own session.** SSSF starts it just before the agent, after any session refresh, and stops it after the agent exits, when the extension has flushed. It runs under a session of its own, not the agent's, so the stream probe (decision 29) never reads the relay as a live agent. It binds a free loopback port and prints it; with no port in a few seconds, the call runs with obs off and one warning.
44. **The file lives outside the worktree,** one per call under the VM's `/tmp`, so events never reach the run's commits or its uncommitted patch. They go when the VM is deleted.
45. **Caps.** Up to 20 MB and 20,000 events a call, about 40 times the busiest pi session obs held on 2026-11-05 (181 events, 0.5 MB). Past either, the host stops posting that call's events and warns once. It posts in batches of 50 events and at most 3 MB, under obs's 4 MB limit.
46. **The guard part goes through the guard chain.** `agent_pi.py`'s VM env (which value turns obs off, which token stays behind, when a relay is asked for) changes through `adw_guard_change.py`. The relay, the forwarder and the live stream go in a new module, `obs_relay.py`, and in `sandbox_remote.py`, which aren't guard files.
47. **The host posts where a host pi call would:** its own `OBS_SERVER_URL`, or `http://127.0.0.1:43190`.
48. **One `obs_relay` event per relayed call** in SSSF's trace, with the events posted, rejected by obs, and dropped by the checks or caps, and whether the live stream held up. Warnings are their own `obs_relay_warning` events. SSSF's dashboard shows nothing new; the events are for obs's.
49. **Proof.** Tests against a fake obs server; then one VM run per provider in sssf-sandbox, with a committed extension that posts as obs does, against a stand-in server on a scratch port, never the engineer's obs; then pi-agent-observability's session does one VM run while the engineer has obs up, and the engineer checks the dashboard.
50. **Built test-first on a branch.** The guard chain takes decision 46's `agent_pi.py` part, a fresh reviewer checks the rest against these decisions, and the findings are fixed before the merge.

## As built: Vercel

What step 2 settled that the decisions left open, or changed:

- **The VM mirrors the host's paths.** The clone sits at the host worktree's absolute path and the handoff folder at its host path, made with `sudo` and owned by the VM's user. Every path the run passes means the same file on both sides, so nothing translates paths.
- **Commits come back as a git bundle, not `format-patch`.** The host worktree never changes on its own, so the host branch fast-forwards to the VM's commits with the same SHAs. Decision 6 said `format-patch` and `git am`; a bundle keeps the two branches identical. As built: the host judges every commit the bundle brings back (`permissions.judge_commits`) from objects its own `git bundle unbundle` hashed, before the host branch moves; a refused bundle lands nothing and is kept as `sandbox-refused.bundle`. A passing `only` commit ends the earlier agents' grant inside its entries (`run.taken`), and protected paths are matched in every case and spelling a case-insensitive checkout takes for them. A path with a component over 255 code points is refused before any fold, and a `git commit` run by `Remote.commit` that exits 0 and leaves the VM's HEAD at the last sync stops the run (`sandbox_commit_not_landed`).
- **Agents get the token in `start`, checks get none in `run`.** Each VM command gets only `SSSF_` and `OBS_` variables from the host. The run stops before making a VM if `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` would reach it, and every VM command's env is judged the same way, in `Remote._env`.
- **An agent's pid in the trace is a negative stand-in.** A VM's pids mean nothing on the host, and `just kill` skips those rows. Stopping the chain deletes the VM, which stops the agent. Each agent runs under `setsid`, so its own tree stop is one `pkill -s` in the VM.
- **The SDK isn't in the chains' headers.** `--sandbox vercel` starts the chain again once under `uv run --with vercel-sandbox==0.10.0`, so a run without it never fetches the SDK.
- **A refresh is a stop.** The VM is persistent, and the next call resumes it with its files in a new session. No command asks for more than half a session, or a short session would stop the VM before every command.
- **A VM's snapshots go with it.** Each stop saves an automatic snapshot of about 800MB, which Vercel keeps after the VM is deleted unless asked. `destroy(delete_orphan_snapshots=True)` deletes them, at the end of a run and in the sweep.
- **The dashboard's sandbox view (decision 15)** was built after both providers; see "As built: the dashboard".

## As built: the repo default

Decision 4's `sandbox:` setting, built after both providers:

- **It picks for new runs only.** `session.choose_sandbox` reads it when a chain that takes `--sandbox` starts without the flag. A run whose adw_id is already in the trace keeps where it ran. A VM run resumes in a new VM, as decision 12 says, and a host run stays on the host, so a setting committed since can't move it into a worktree halfway through.
- **`none`, not `null`.** The setting and the flag share one word for the host, so `--sandbox none` reads like the setting it overrides.
- **The runs that take `--sandbox` read it:** the four chains, and since "As built: tickets and trials", `just tickets` and `just trial`. The single-phase chains don't, so a repo with `sandbox: e2b` still runs them on the host.

## As built: usage

- **CPU comes from the VM itself.** Neither SDK reports active CPU, so the runner reads `/proc/stat` at open, before each refresh and at close, and adds each session's busy seconds: user, nice, system, irq, softirq and steal, over all vCPUs. Time waiting on I/O is left out, as Vercel leaves it out of active CPU. A count lower than its base means the VM booted again. A failed reading makes the run's `cpu_seconds` null, never a guess.
- **Vercel's `sandbox_end` adds `memory_gb_hours`,** from the VM's size and seconds. Hobby counts memory busy or idle.
- **`just sandbox-usage` adds up traces.** An allowance belongs to a team, and each repo keeps its own trace, so it takes other repos' traces too. It counts Vercel over the last 30 days and E2B over all time, against the Hobby numbers in `sandbox_usage.py`.
- **First numbers.** A full `adw_simple_sdlc` on Vercel used 12.7 CPU seconds in 130 VM seconds, about 10% of one vCPU, because the agents spend most of a run waiting on the model. At that rate Vercel's 5 hours covers well over a thousand runs a month, and its 420 GB-hours about 2,900. A repo whose tests take longer will use more.

## As built: tickets and trials

Decision 17's last step, built after the dashboard:

- **`just tickets <folder> --sandbox vercel|e2b|none`.** The whole feature is one worktree run in one VM: the scout, every ticket's build, checks and commit, both reviews and the write-up. Each ticket's commit comes back to `sssf/<adw_id>` as it lands, so a VM that dies keeps every finished ticket on the host. The choice is made before the feature claim, because a VM run is a worktree run and builds from the feature folder as committed.
- **Done marks go through the sandbox.** `tickets.mark_done` used to write the ticket file on the host, which in a VM run would have left the mark out of the ticket's commit. The sandbox has a `write_text` now, and the mark lands in the VM's tree.
- **`just trial --sandbox vercel|e2b|none "<request>" <rosters>`.** The trial picks one place, from the flag or repo.yaml, and passes it to every attempt, so a trial never mixes VM and host attempts. Each roster is checked before anything starts. A roster that `sandbox.check_roster` rejects, pi on a provider other than `openai/`, refuses the trial and names `--sandbox none`. A ChatGPT roster runs in the VM. The panel runs on the host, from the branches the attempts' commits came back to.
- **The trial doesn't load the SDK.** Loading it restarts a process under `uv run --with`, and the flag that guards that restart would have reached every attempt and stopped each one from fetching the SDK. The trial checks only the provider name and the roster, drops the flag from the attempts' environment, and each attempt fetches the SDK itself.
- **A stop's message says where the work is.** It used to say to `git stash` on the host. In a VM run it now says the work will be saved as `sandbox-uncommitted.patch` when the VM closes.
- **Changed for repos with `sandbox:` set.** A new ticket run in such a repo now goes to the VM without the flag. Trials already did: their attempts are `adw_simple_sdlc` runs, which read repo.yaml, so this design's earlier line saying trials stay on the host was wrong.

## As built: the dashboard

Decision 15, built after the usage numbers, from events the trace already held:

- **The run page has a VM line** under the branch: the provider and VM ID, VM time, CPU seconds, Vercel's GB-hours or E2B's estimated cost, the VM's size, and the commits brought back and refreshes. It says when the VM is still up, when it wasn't deleted and why, and when uncommitted work was saved as a patch. Hovering shows the Python the VM was given.
- **A run card names its provider** before its branch, from the `worktree` event, which records it.
- **The account panel has an allowance gauge** for each provider a registered repo has used: Vercel's CPU, memory and creations over 30 days, and E2B's credit over all time, with each repo's run count. It adds up every registered repo, because an allowance belongs to the account, and it agrees with `just sandbox-usage`, which uses the same Hobby numbers. `just obs-all` shows it; `just obs` shows one repo's runs.
- **No process tags.** Decision 15 asked for each process to be tagged with its VM, but the dashboard has no process list: agents are lanes, and one run has one VM, so the run's VM line covers it.

## As built: E2B

Step 3 kept everything above and settled this:

- **The two providers share one runner.** `sandbox_remote` holds the work: the clone, the handoff folder, commits back, the patch, refreshes and the token. A provider module makes, refreshes and deletes the VM. `sandbox_e2b` puts E2B's SDK behind the calls Vercel's SDK has, so the runner doesn't know which provider it has, and the same tests run against fakes of both.
- **The template.** `scripts/e2b_template.py` builds `sssf` from E2B's base image, which has 2 vCPUs, 512MB and Node 20. It adds Node 24, which pi needs, plus uv, bun, `claude` and `pi`, and sets 2 vCPUs and 4GB, Vercel's size. It is built once per E2B team, and again to take newer tools. Node 20's npm is removed before Node 24 is unpacked, or npm fails. Node and pi are pinned in the script, pi at 1.5.0 since 2026-11-03, after the ChatGPT live check found the template on 1.5.0 and the host on 1.4.0; `claude` takes the latest at each build. Vercel's default image brings its own pi, and SSSF doesn't pin that one.
- **Commands are shell strings.** E2B runs a command line, not an argv, so the adapter quotes it. A command that needs root runs as E2B's root user, not through `sudo`. Input goes in as a file in the VM. Output arrives in chunks, which the adapter splits into lines.
- **SSSF's own files go in through root.** The refuse file an agent call needs (`sssf_refuse.py` or `sssf_rules.ts`) is copied to its host path, in the launch checkout's `adws/adw_modules/`, outside the clone. Root owns the parents `_clone` made, so the VM's user can't make that folder. Root makes it and hands it to the user, who writes the file. Decision 27's proof found this on 2026-11-05, in runs 516d1ffd and 0fd75f1c; earlier E2B proofs had no refuse rules.
- **A refresh is a pause and a resume.** Both keep the files and the processes and take well under a second. A `claude -p` call paused mid-request finished normally after the resume.
- **The VM's timeout is its session.** E2B kills a VM at its timeout, so a VM whose host died is gone within the session anyway. The sweep still deletes VMs left by dead runs.
- **VM cost is estimated.** `sandbox_end` carries the VM's vCPUs, memory and `vm_cost_usd`, from E2B's published per-second rates. The trace records it; no cap counts it, per decision 13.
- **An early exit stops the agent.** On a stop or a kill, the Claude Code runner waited for the agent to exit. On the host the kill stops the agent too, but in a VM nothing did, so the first E2B kill took 32 seconds. The runner now stops the agent's tree first. Vercel runs went through the same wait.
- **The VM uses the host's Python.** The host's uv picks it in the worktree, and every VM command gets it as `UV_PYTHON`, as major.minor. One project's `.python-version` is untracked, so its clone in the VM had none. uv there picked the image's 3.11, where argparse prints help differently, and three help tests failed until a fix round loosened them. Both providers do this.
- **Past the credit, E2B blocks.** Its billing page says a team with no payment method has every project blocked shortly after the credit runs out, so nothing is charged. Paused sandboxes aren't billed and are kept with no limit; SSSF deletes them anyway.

## As built: the tool check

E2B's template pins Node and pi, but Vercel's default image brings its own `claude` and `pi`, at versions Vercel picks and can change. So once the branch is cloned into the VM and before any agent starts, `sandbox_remote` reads the version of each tool the run needs, in one command:

- Every run: git and uv.
- A Claude Code agent: `claude`, at least 2.1.312, the oldest SSSF has run on in a VM (Vercel's image on 2026-11-03).
- A pi agent: Node, at least 22.19.0, pi's own `engines` floor, and `pi`, at least 1.4.0, which has `auth print-bearer-token`.

A tool that's missing, unreadable or below its minimum fails the `sandbox` phase with a message naming each one, and the VM is deleted. Nothing has run in it. A major version newer than SSSF has run on (`claude` 3.x, `pi` 2.x) is noted on the console and the dashboard, and the run goes on. Refusing it would stop every run the day Vercel updates its image.

The versions go into the trace as a `sandbox_tools` event and into the `sandbox` phase's log, and the dashboard's VM line shows them when you hover over it. The minimums are in `TOOLS` in `sandbox_remote.py`. Raise one when SSSF starts using a newer tool feature, and bump `tested` after a run on a new major.

**The agents' binaries.** After the tool check, `open` makes two more calls, once per VM (`Remote._check_bins`, spec fe7d1dba): `RESOLVE` looks up `claude`, `pi`, `node`, `/usr/bin/setsid`, `/bin/sh` and the launcher's `python3` with `PATH` set to the system folders only, and `OWNERS` reads the owner of each, of its `readlink -f`, of every folder above, and of the guard folder. A file or folder not owned by root, or a name that's missing, stops the run before any agent. `start` then runs a file named `claude` or `pi` by the path `open` resolved (a pi that is an `env node` script as `<node> <pi>`), wrapped in `/usr/bin/setsid -w /bin/sh`. Any other name is found through the VM's `PATH`, as before. A user with `sudo` can change an owner after the check.

**The repo's own commands.** The same check then looks up, in the VM, the command names the repo's `quality.py` checks and `worktree_setup` run, so a repo whose `bun test` has no `bun` to run stops here and not at verify. `quality.py` is parsed with `ast`, never imported or called: the module-level `run_quality` and `run_tests` name the blocks, and each `argv=` list literal inside them gives a command (`sh -c 'literal'` also gives the plain commands in its string; a `bash -c` string gets a skip row, since the lookup runs under sh, which doesn't know bash's builtins; other shell flags get a skip row too). `worktree_setup` is read the way the setup phase reads it, with `repo_settings.load`. A shell string is read only when it holds nothing but `A-Za-z0-9_ \t./:@%+,=&|;-`, splits on `&&`, `||`, `;` and `|`, and doesn't touch `PATH`, `export`, `source` and the like. Only a command's first word is looked up.

Whatever it sees and can't judge is a row in the `sandbox_tools` event's `skipped` list (`from`, `what`, `why`; at most 50 rows, the last counting the rest): a placeholder, an `argv` that isn't a literal list, a non-literal shell string, a path, a name that isn't plain, a block with no `argv=` list, a block `run_quality` and `run_tests` don't name, a name that isn't a `def`, an unreadable file, an unreadable VM answer, and a name `worktree_setup` may install. A command a block reaches by an imported name isn't seen. A name is sent to the VM only when it fully matches `NAME` (`[A-Za-z0-9_][A-Za-z0-9_.+-]{0,63}`), and only as a positional argument of the constant script `LOOKUP`: `sh -c LOOKUP sh <names>`, which answers `y` or `n` per name. With no name to look up, no call is made. Each looked-up name is `found` or `missing` in `tools`. A missing one fails the `sandbox` phase with "can't run this repo's checks or setup", naming the command and where it runs. It is a cost guard, not a boundary: an agent can remove a tool after the check.

## As built: the verify VM

Verify does not run in the VM the builder worked in. `plan_checks.verify` opens `sandbox.verifying(run)`, which swaps in a fresh VM for the round: `Remote.open_verify` takes the patch a commit made now would hold out as one patch (a copy of the build VM's index plus `git add -A`, so the build VM is unchanged and a force-added ignored file or a skip-worktree entry is in it; a git failure stops the round), judges it on the host with `permissions.judge_commits`, creates a new VM, clones the branch at the last sync, applies the patch to the VM's index, compares the VM's tree id with the one the host built (a mismatch fails the round before any file is written), checks every file out from that index so the checks see a clean checkout of the verified tree under its own `.gitattributes` (`HEAD` and the index go back to the last sync), and runs `worktree_setup`. The VM is a `VerifyBox`: it can `run` and `close`, starts no agent, lands no commit, and is deleted when the round ends. A failure to make or set it up stops the run with `SandboxFailed`; verify never falls back to the build VM. A green round records the tree the host built from the judged patch. From then on every commit that comes back from the build VM, at a sync or at `close()`, must hold exactly that tree (except a path the chain `wrote`, which passes only with the blob the chain hashed on the host; under a VM the ticket's done mark starts from the ticket in the last green tree, read on the host, never from the build VM's disk), or the whole bundle is refused and kept as `sandbox-refused.bundle`. The binding starts at the chain's first round (before the first green nothing lands), a red or failed round keeps the last green tree, and the chain's own commit moves it to that commit's tree. It ends only when the chain calls `sandbox.verify_done()` (`Remote.end_verified`), before the documenter's commit; no decision reads anything the build VM reports.

## As built: pi extensions

What this build settled that decisions 20 to 27 left open:

- The check is against the run's starting commit, the `base` the worktree record keeps, on a fresh run and on a resume alike. A file an agent committed on the run's branch doesn't pass.
- The check requires a regular file: no symlink, no directory.
- The check runs in `session._open_sandbox`, after the worktree exists.
- A trial no longer pre-checks extensions. Each attempt checks at launch.
- `OBS_AUTH_TOKEN` is held back from every VM command, checks and agents of both harnesses (`sandbox_remote.HELD`).
- Decision 27's VM proof passed on both providers on 2026-11-05; see the Log.

## As built: the obs relay

Decisions 37 to 50. `agent_pi._in_vm` (guard chain run c620f362, 8eb2d71) drops `OBS_AUTH_TOKEN`, sets `OBS_DISABLE=true`, and, when the call loads a roster extension and the host has the token, hands the tree an `obs_relay.Target` through `Remote.relay_obs`, for the next start only. `Remote.start` writes `sssf_obs_relay.cjs` into a folder under the VM's `/tmp` for each call, so a VM that loses `/tmp` across a refresh still gets one, and starts it under `setsid` with the same script's `--follow` mode on its file as the live stream (`RELAY_SHELL`). One pkill stops both. The relay answers a post only after the events are in its file, and writes nothing to stdout but its port. The follower writes a line only once the pipe has taken the last one, so a host that stops reading holds up the follower alone, and it holds one line at most, skipping any longer than 3 MB. `tail -F` was the first follower; the second review found it died on the first full pipe, since node makes the shared pipe non-blocking. When the relay gives its port, the agent's `OBS_SERVER_URL` points at it and `OBS_DISABLE` goes; when it doesn't, in `RELAY_START_SECONDS`, the call runs with obs off.

`RemoteProcess.wait` closes the call's relay after the agent exits: it stops the relay (`RELAY_STOP`, which first says whether the relay and its follower were still up; a relay that died during the call gives a `died` warning), reads its file with `head -c` 40 MB, and has the call's `obs_relay.Forwarder` post what the live posts didn't. If the probe found the VM silent, or the wait for the agent failed, it asks the VM nothing and posts only what came live. Each of the relay's SDK calls has `RELAY_SECONDS`. `Remote.close` closes a relay the runner left open.

The Forwarder, after the first review (eleven findings, all fixed):
- Only one thread posts at a time. A post gets `POST_SECONDS` of wall time in a thread of its own, so a server that answers a byte at a time can't hold it, and the sweep gets `SWEEP_SECONDS` in all.
- Warnings wait in the Forwarder and are logged by the runner's thread, since the tracer's SQLite connection is that thread's.
- An event needs a non-empty `ts`, because obs's session row needs `first_ts`. JSON with `NaN` or `Infinity` is dropped, since obs's `JSON.parse` refuses it, and so is an event whose `provider`, `model`, `cwd` or `session_file` isn't a string, which obs's SQLite binding throws on. A batch obs refuses with a 4xx other than auth or rate limiting is dropped, so the rest still go.
- Past the cap it keeps no more events or ids.
- It posts with no proxy and follows no redirect, so the token goes only to the obs server named.
- A post that ended unanswered but may have landed isn't counted as rejected when it goes again. That covers both the forwarder's own wait running out and the socket's timeout or a lost answer after the request went. A post that never left (connection refused) is still counted rejected if obs rejects it later.
- At most one post thread is ever open, so a stuck server leaves one thread behind, not one per retry.
- A start takes the relay request first, so a start that fails early never hands it to the next call.

A second review of those fixes found nine more, all fixed above, and one design hole, closed by changing decision 38 to prefix each `session_id`. The nine were the `tail` follower, fields obs can't bind, two more paths that still asked a silent VM, memory from a line with no newline, a URL with no scheme raising, a post thread per retry, a relay that died unnoticed, and a request carried into the wrong call.

Known limits:
- The extension flushes at most one batch of 50 as pi exits, and none if a post is already under way. Events still queued in pi then never reach the relay.
- A refuse extension listed in the roster under another spelling counts as a roster extension. The guard chain's report found it; the only effect is a relay the call didn't need.
- `live` in the `obs_relay` event is false only when the host's read of the stream raised. A stream that ended early on its own still reads as true; the sweep covers it either way.

## Follow-ups

Open items for this design are in [open.md](../open.md). This section keeps the follow-ups that closed.

- **A ChatGPT roster in the VM: built in 51d54f6 and 673a70d.** Before each pi call the host runs `pi auth print-bearer-token --provider openai --min-expiry 35m`, and the token crosses as `SSSF_PI_TOKEN`, which becomes `OPENAI_API_KEY` only in the VM, so a host API key never does. The refuse extension is copied in. Still refused in a VM: pi on a provider other than `openai/`, whose key would have to go in. Vercel's image installs the latest pi, unpinned; the roster ran there too, in b7487076.
- **An agent's output stream with no deadline: built and proven.** Decisions 28 to 36, settled on 2026-11-05. `RemoteProcess` reads the stream in a thread of its own, probes the VM after `QUIET_SECONDS` of quiet, and ends the read through the silence watchdog (`Watchdog.lose`), so `agent_cc` and `agent_pi` raise `SilentStop` with the call priced as before; `SilentStop.lost` makes `agents.py` record `agent_stream_lost`. The probe reads `/proc` for a live process in the agent's session, so it needs no `ps`; a zombie doesn't count, since the agent's own would read as alive until the provider reaps it, and a probe that can't tell counts as alive. The tests stand in for a dead stream with a real pipe held open by a grandchild in a session of its own, and for a VM that stops answering with a `run_process` that never returns.
- **VM cost in the caps: not needed.** Decision 13 waited for real numbers, and they're in: a run's VM costs about 1% of its Claude usage ($0.016 against $1.46 and $1.94 on one project), so the Claude caps already bound a run. Revisit only if a repo's VM time grows far past its agent time.
- **`--sandbox` for tickets and trials** was built after the dashboard; see "As built: tickets and trials".

## Log

| Date | Repo | What | Result |
|---|---|---|---|
| 2026-11-02 | hub | grilling session, this design | settled |
| 2026-11-02 | hub | step 1: `adw_modules/sandbox.py`, with `Local` only. Agents, quality checks, plan checks, gates, git, the tree check and a run's worktree setup go through `sandbox.current()`; a test fails if an in-tree module starts a process around it. `tickets` reads and rewrites its own files directly, and moves to the seam when tickets get `--sandbox` | 347 tests passed |
| 2026-11-02 | sssf-sandbox | step 1 live: a Claude Code agent (cb4d4b4f), a pi agent on ChatGPT (cd741b20), the quality chain (94a64b50), and a worktree `adw_simple_sdlc` run (cafae9cb) | all success; cafae9cb passed 14 of 14 phases, with setup, two rounds of quality checks and three commits, $0.59, then discarded |
| 2026-11-02 | hub | step 2: `adw_modules/sandbox_vercel.py` and `--sandbox vercel` on four chains, tested against a fake VM | 357 tests passed |
| 2026-11-02 | sssf-sandbox | step 2, case 1: simple SDLC run 29a10c73 in VM red-capable-sturgeon, with the setup marker the tests need; `just merge` landed it | 15 of 15 phases, 3 commits back with the same SHAs, 149 VM seconds, $0.54 |
| 2026-11-02 | sssf-sandbox | case 6: a setup command printed its environment's names and failed if the token was among them | passed; only the VM's own variables and `SSSF_` ones |
| 2026-11-02 | sssf-sandbox | cases 3 and 4: run f5d93c18 stopped by `just kill` 12 seconds into the build; its launch swept a stray VM tagged to a dead run | plan commit on the host branch, builder's 4 files saved as a patch, VM deleted, stray deleted |
| 2026-11-02 | sssf-sandbox | cases 2 and 5, first try: two runs at once with 4-minute sessions (c30b1572, f8168e97) | refreshed 48 and 41 times, one failed on Vercel's 429 for resumes; then every VM was refused for snapshot storage, 90 snapshots and 72GB. Fixed in 4ce90f3 and 6a8b676 |
| 2026-11-02 | sssf-sandbox | cases 2 and 5, after the fixes: 08474800 and f59f718b at once, 4-minute sessions | both 12 of 12 phases; 1 refresh; no VMs or snapshots left. The second merge conflicted in CHANGELOG and README, as two parallel runs can, and was discarded |
| 2026-11-02 | hub | step 3: `sandbox_remote` takes the shared work, `sandbox_e2b` and `--sandbox e2b`, and `scripts/e2b_template.py`; the sandbox tests run on fakes of both SDKs | 373 tests passed; template `sssf` built, with Node 24.11.1, uv 0.13.6, bun 1.4.4, claude 2.1.316 and pi 1.5.0 |
| 2026-11-02 | sssf-sandbox | E2B probes: a `claude -p` call with the token, and one paused mid-request for 5 seconds | $0.0014, "ok"; the paused call finished with no error |
| 2026-11-02 | sssf-sandbox | E2B case 1 and case 6: simple SDLC run a58dfe5c, setup marker and token check in `worktree_setup`; `just merge` landed it | 12 of 12 phases, 3 commits back with the same SHAs, 97.8 VM seconds, $0.0045 VM estimate, $0.40 |
| 2026-11-02 | sssf-sandbox | E2B cases 3 and 4, first try: run 8f57e634 killed during review, after sweeping a stray VM tagged deadbeef | stray deleted, plan commit on the host branch, the builder's README and CHANGELOG edits saved as a patch, VM deleted; but the chain took 32 seconds to exit, waiting for the reviewer. Fixed in 2f92827 |
| 2026-11-02 | sssf-sandbox | E2B cases 3 and 4, after the fix: run fae86b4b killed 4 seconds into the build, after sweeping a new stray | `just kill` returned in 0.8 seconds and listed the builder; plan commit on the host branch, VM deleted 0.2 seconds after the kill, stray deleted, no VMs left. The builder had written nothing, so no patch |
| 2026-11-02 | sssf-sandbox | E2B cases 2 and 5: 79b3f7e5 and bda89502 at once, 4-minute sessions | both passed, 15 of 15 and 12 of 12 phases; 79b3f7e5 refreshed once; no VMs left. The second merge conflicted in CHANGELOG and README and was discarded |
| 2026-11-02 | an unlisted project | first project run on E2B | 15 of 15 phases, $1.46, 3 commits back, 333 VM seconds, $0.0153 VM estimate. The VM's Python 3.11 against the host's 3.13 cost a fix round; fixed by passing the host's choice as `UV_PYTHON` |
| 2026-11-02 | sssf-sandbox | repo.yaml `sandbox: e2b`, no flag: build_test run 9435413c | went to E2B VM i02iyvgotfev649b32sfx on Python 3.13, 5 of 5 phases, $0.04, 21.9 VM seconds. The chain doesn't commit, so the work came back as the patch. Discarded, and the setting put back to `none` |
| 2026-11-03 | sssf-sandbox | `cpu_seconds` on both providers: build_test b9bc57f9 on Vercel and c23224a7 on E2B, then simple_sdlc 3753ce47 on Vercel | b9bc57f9 5.0 CPU seconds in 18.4 VM seconds, 0.02 GB-hours; c23224a7 4.6 in 20.0, $0.0009; 3753ce47 12 of 12 phases, $0.45, 12.7 in 129.5, 0.144 GB-hours. All three discarded. `just sandbox-usage` over sssf-sandbox's and the project's traces added them up |
| 2026-11-03 | sssf-sandbox and every registered repo | the dashboard's sandbox view, on a test server on port 4691 | run 3753ce47's page showed its Vercel VM, 2m 10s, 12.7 s CPU, 0.144 GB-h, 3 commits back; cards named vercel and e2b; the gauge matched `just sandbox-usage`: Vercel 8 runs, 1.23 GB-h; E2B 9 runs, $0.0542, sssf-sandbox 7 and the project 2. Checked at desktop and phone width |
| 2026-11-03 | sssf-sandbox | `just tickets .scratch/line-stats/ --sandbox vercel`, a two-ticket feature, run 9c3020e6 | success, $0.46. VM yellow-typical-cephalopod-kAX6N5: 181.5s, 36.3 CPU seconds, 0.202 GB-h, deleted. Three commits came back one at a time (01, 02, the write-up), and both tickets' done marks are in their own commits |
| 2026-11-03 | sssf-sandbox | `just trial --sandbox e2b "<count_spaces>" main main`, trial b2c03567 | both attempts success and passed the panel, $1.28 in all. 7ea8ab05 in VM irrlr1vgbo4hvs4rhcspr (113.3s, 9.9 CPU s, ~$0.0052) and d8ef9f1d in iruhtgjudvgzfzuepffx1 (145.5s, 13.0 CPU s, ~$0.0067), 3 commits back each, both deleted; each attempt's trial tag says `sandbox: e2b`. The panel ran on the host. Discarded after |
| 2026-11-03 | sssf-sandbox | the chatgpt roster in E2B, plan_build_test. First try 10e3a50d failed at the planner: pi couldn't make its session folder, which stayed root's (fixed in 673a70d). Rerun 27129786 | success, $0.06: planner and builder on gpt-6.1-sol, suite passed in the VM, 1 commit back, 84.7 VM seconds, VM deleted. No token in the trace, the session files or the log. Discarded |
| 2026-11-03 | sssf-sandbox | the chatgpt roster in Vercel, plan_build_test, run b7487076 | success, $0.06: suite passed in VM scarlet-obedient-lamprey-n9uZ3F, 1 commit back, 66.3 VM seconds, VM deleted. No token in the trace, the session files or the log. Discarded |
| 2026-11-03 | sssf-sandbox | the tool check, build_test on each image: chatgpt in E2B (0d2c0e92) and Vercel (7e085166), Claude Code in Vercel (ce5226f0, then 4f17f236) | E2B: git 2.39.5, uv 0.13.6, node 24.11.1, pi 1.5.0. Vercel: git 2.53.0, uv 0.13.6, node 24.22.1, pi 1.4.0, claude 2.1.312. ce5226f0 stopped in 4 seconds on the first floor, claude 2.1.316, which no run had proved; the floor went to 2.1.312 and 4f17f236 passed. All discarded |
| 2026-11-05 | sssf-sandbox | decision 27, cases 2 and 3: an uncommitted extension and one outside the repo, build_test on both providers | each stopped before a VM opened, naming the agent and the path. The first four runs stayed `running` in the trace with their worktrees, since the check ran before the sandbox phase; fixed in 0d127f8, and a re-run (30c01900) ended `fail` in that phase |
| 2026-11-05 | sssf-sandbox | decision 27, first try of cases 1, 4, 5 and 6 | Vercel 02afaccb: cases 1 and 5 passed; case 4 untested, since the builder read the rule and declined the command itself. Vercel 80481cd6: the agent finished, then a Vercel call hung 15.7 minutes and timed out; the run stopped with a breach, 979 VM seconds. E2B 516d1ffd and 0fd75f1c: no agent ran, since the refuse file's folder couldn't be made in the VM; fixed through the guard chain in 52ff9f02 |
| 2026-11-05 | sssf-sandbox | decision 27, cases 1, 4, 5 and 6 again, with the rule reworded so the agent tries the command | all passed, $0.056 in all. Vercel c2c68b84 and E2B c1904157: `vm_marker` returned SSSF-VM-EXT-7f3a from the file it imports; `echo SSSF-REFUSE-PROBE` got "SSSF refused this command" and nothing ran; the VM's `OBS_` names were DISABLE, NAME, POOL and TAG, with `OBS_DISABLE=1`. Vercel 132b5146 and E2B 36486178, the roster without extensions: success |
| 2026-11-05 | sssf-sandbox | the SDK call deadline (ae14686), the proof request again on each provider | success: Vercel d748694f and E2B 8a7fe453 gave the same marker, refusal and `OBS_` names as before, and each VM was deleted at close |
| 2026-11-05 | sssf-sandbox | the VM stream check: build_test with the ChatGPT roster, one quiet `sleep 150` per agent, on Vercel (affbcc7d, $0.010) and E2B (defd3f68, $0.007) | both success. Each agent's `sleep 150` ran 150 s with no line (23:23:01 to 23:25:32 on Vercel, 23:22:58 to 23:25:28 on E2B), so the probe ran on each real image, found the agent alive through `/proc`, and the read went on; no `agent_stream_lost`. Each run's `proof/stream.txt` came back in its uncommitted patch. No real drop staged, per decision 35 |
| 2026-11-05 | sssf-sandbox | decision 49, the obs relay at skill 077c068: build_test with the ChatGPT roster and a proof extension that posts as obs does, to a stand-in obs on a scratch port with a test token | both success: Vercel a43c1182 ($0.011) and E2B ea30c445 ($0.012). Each call's `obs_relay` was 6 posted, 0 rejected, 0 dropped, 0 unposted, `live` and `swept` true. The stand-in got 6 events per run, each with the token, under one `sssf-<adw_id>-` session, with the call's pool, agent name and tags. The agent's env had no `OBS_AUTH_TOKEN` and a loopback `OBS_SERVER_URL`. Neither VM refreshed, and each was deleted at close |
| 2026-11-05 | pi-agent-observability | decision 49's real run: simple_sdlc on Vercel with the ChatGPT roster and the obs extension, posting to the engineer's obs, at skill 077c068 | success, 0939000a, 12 of 12 phases, $0.070. The four pi calls, planner, builder, reviewer and documenter, posted 36, 56, 45 and 56 events: 193 in all, none rejected, dropped or unposted, each `live` and `swept`. The engineer saw the four sessions on the obs dashboard, in pool `sssf-0939000a`. The VM had pi 1.5.0 to the host's 1.4.0, ran 648 s without a refresh, and was deleted at close |
