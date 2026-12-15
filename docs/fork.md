# What this fork adds

This fork branched from [disler/super-simple-software-factory](https://github.com/disler/super-simple-software-factory) at de31374, from 2026-08-02. Upstream's `main` hasn't moved since, as of a fetch on 2026-12-14. Its `example` branch adds one commit, b2dcb8e from 2026-08-04, an example app that the fork doesn't take. By 2026-12-14 the fork was 1,552 commits ahead, across 992 files, with about 202,400 lines added and 1,600 removed. About 52,300 of those lines are tests: 5,843 for the skill, 2,675 for the hub and 179 in the dashboard.

This page is the changelog. It says what changed from upstream, and where each change was designed. Many changes weren't asked for as features. They fixed something a run or a review turned up, and each of those says what happened, in a sentence starting "Added after". The [docs index](README.md) leads to pages on SSSF as it is now.

To bring this page up to date, read the commits since the last one the log at the bottom lists:

```bash
git log --reverse --format='%cs %h %s' de31374..main
```

## Upstream, in one paragraph

Upstream is a Claude Code skill that stamps a factory into a repo. The factory is a set of AI developer workflows (ADWs), short Python scripts that chain agents and code checks. Python owns the order, the retries and the acceptance checks, and every event goes into a SQLite trace that a read-only dashboard shows. The agents ran on pi, paid by the token with API keys through OpenRouter, one run at a time in the repo's own checkout.

## The fork, in one paragraph

The fork runs several repos at once on two subscriptions, and a third, Google's, is being added. A run can't spend past its caps, gets its own branch, and keeps to rules the repo owns. The engineer's projects run their agents in a microVM on the engineer's machine. The hub's guard runs go on the host, under agentsh. Every change to the guard code goes through its own chain and a second bypass review before it merges. One hub session sets SSSF up in each repo and hands the work to that repo's own Claude session.

## What changed

### Subscriptions instead of API keys

- Support for `coding_agent: claude_code`, and a starter roster that runs every agent on Claude Code with the Claude subscription.
- A ChatGPT roster, stamped with `install.py --chatgpt`, that runs pi agents on the ChatGPT subscription's OAuth sign-in.
- A lapsed pi sign-in stops the run instead of falling back to an API key.
- A Claude agent doesn't start when `claude` has no sign-in. Added after a planner in an operator container run failed with a bare "Not logged in" that said nothing of the cause.
- A Google roster, through Antigravity's `agy` CLI, is being built. [A Google roster, in progress](#a-google-roster-in-progress) says how far it has got.
- `config.md` lists each starter roster's seats: the model, thinking level, template and sign-in of each of the eight agents. See [config.md](../.claude/skills/sssf/references/config.md#starter-rosters).

### Spend and usage limits

- **Claude's usage windows.** A run stops before a Claude agent starts if a window is past `rate_limit_stop`, or if the account has moved on to usage credits. SSSF stops a call already running as soon as Claude reports credits in use.
- **Caps in dollars.** `max_run_cost` and `max_call_cost` in the roster cap one run and one agent call. `max_live_cost` and `max_daily_cost` in `repo.yaml` cap what the repo's live runs spend together and what the repo spends in a day. `max_daily_cost` in `~/.config/sssf/limits.yaml` caps the whole machine's day. Design: [parallel-worktree-runs.md](designs/parallel-worktree-runs.md).
- **The ChatGPT subscription's limit.** That route sends no usage windows, so a pi run stops by name on the subscription's 429. With `SSSF_CODEX_LIMITS=1`, the dashboard reads the subscription's 5-hour and weekly windows through Codex CLI's app server. No stop reads them. Design: [pi-usage-stop.md](designs/pi-usage-stop.md). Research: [pi-usage-limits.md](research/pi-usage-limits.md).
- **Plans checked before the build.** `gates.plan_well_formed` sends a plan back to its planner if its two copies differ, if it overwrites a committed spec, if it has no verification heading, or if it names no real file. A fix costs one turn instead of a build. The plan's own checks may not compare the tree with git, through `git diff --exit-code`, `git status --porcelain` and the like. Verify runs those checks before the build is committed, so no fix can pass them. Added after a project's run spent two fix rounds on a check ending in `git diff --exit-code`.
- **One more try at plan and build.** Every chain's plan and build phases get one gate retry, so a bad report costs a correction in the same session instead of the run. Added after a project's OpenShell run ended at plan for $1.05, because the planner wrote its plan copy at the wrong path.
- **Agents that go quiet.** An agent that writes nothing for `max_silence_minutes` in `repo.yaml`, 15 by default, is stopped with the run. A hang spends nothing, so the caps above never catch it. Design: [silent-agents.md](designs/silent-agents.md).
- **Private repos.** At install, the [operator session](concepts.md#the-operator-session) recommends `sandbox: openshell` when the machine can run it, private repo or not, and `sandbox: none` otherwise. It asks whether a repo is private, and a private repo's runs stay off remote VMs unless the engineer asks. The pre-push hook refuses a push that names a project listed in `.git/sssf-private-names`, so a public fork can install into repos it doesn't name, private or not. This hub leaves a repo unlisted unless the engineer says otherwise, as [projects.md](projects.md#unlisted-projects) describes.
- **Pricing.** SSSF prices a killed Claude call from the output counts it streamed. Added after two proof runs recorded their stopped calls at $0. `prices.json` holds Claude's list prices. A run and the dashboard warn about a model it doesn't list, and `scripts/check_prices.py` compares it with claude.com/pricing. Prices for models that page doesn't list, such as Sonnet 5, sit under its `elsewhere` map, which the check skips. Added after the account panel left out calls to two models `prices.json` didn't list. Claude Fable 5.2 has a price since 2026-11-12, for a trial against Opus 5.5. The hub's planner and reviewers ran on Fable for a week from 2026-11-13.

### A branch per run, and runs in parallel

- `--worktree` runs a request on its own branch in its own worktree. The engineer then runs `just merge`, `just rebase` or `just discard`, and `just kill` stops a run by its adw_id. The cookbooks told the operator session to use `just kill` from the start, but the starter justfile had no such recipe, and the old kill matched any Python process. `just kill` now stops only the run's recorded processes. Design: [branch-per-run.md](designs/branch-per-run.md).
- Worktree runs go in parallel, up to `max_worktree_runs`. Each new worktree runs the `worktree_setup` commands from `repo.yaml` before its first agent. Design: [parallel-worktree-runs.md](designs/parallel-worktree-runs.md).
- `--container` runs the operator session in a Podman container, the operator container. A pi roster runs there too. A broker on the host hands each pi call a one-hour ChatGPT token over a socket, so the sign-in stays on the host. A sign-in or an openai key stored in the container stops the run. The key check was added after a review found that an agent could plant an openai key in pi's `models.json` and bill it instead of the subscription. Obs works as on the host. Design: [container-operator.md](designs/container-operator.md).

### Runs in a VM

- `--sandbox vercel` or `--sandbox e2b` runs a worktree run's agents, checks and git in a remote VM made for the run and deleted at its end. The run stays within Vercel's free Hobby tier or E2B's one-time credit. Commits come back to the host branch after each commit, and uncommitted work is saved as a patch. `just tickets` and `just trial` take the flag too, and `sandbox:` in `repo.yaml` sets a repo's default. Design: [remote-sandboxes.md](designs/remote-sandboxes.md).
- `--sandbox openshell` runs a roster's worktree run in a local OpenShell microVM. It's free and needs no API key. Its network is closed except for each roster's model host (`api.anthropic.com`, `api.openai.com`), read-only package registries, and a repo's `sandbox_allow`. `just openshell-setup` starts the gateway and builds the image. Env values go in over stdin, a sentinel tells a CLI failure from a command's exit, and denials are `sandbox_denied` log rows in the trace. Proved on 2026-11-08 by run 700a50bb. pi agents run there too since that day, with model-host rules per harness. Design: [openshell-sandbox.md](designs/openshell-sandbox.md). Research: [openshell.md](research/openshell.md), [pi-under-openshell.md](research/pi-under-openshell.md).
- **OpenShell by default.** The engineer's repos run in OpenShell, private ones included, since OpenShell uploads nothing. That's decision 15 of [the design](designs/openshell-sandbox.md#decided-by-the-engineer), from 2026-11-18. The shipped `repo.yaml` keeps `sandbox: none`, because a fresh clone usually lacks `/dev/kvm` access, OpenShell and Podman. The install checks for them, recommends `sandbox: openshell` when all are there, and runs `just openshell-setup`. The [run cookbook](../.claude/skills/sssf/cookbooks/run_adw.md) says how to switch a repo that's already installed. The hub is the one exception: it keeps `sandbox: none` with [agentsh](#agentsh-a-sandbox-for-runs-on-the-host). Its feature runs pass `--sandbox openshell`, and its guard runs go on the host.
- **No agents on the host.** `host_agents: false` in `repo.yaml`, valid only with a VM sandbox, refuses every launch that would put an agent on the engineer's machine. That covers `--sandbox none`, the ADWs that take no `--sandbox`, a resume of a host run, every trial, `just rebase`, and `just quality` on a run's code. `just quality --adw-id` rechecks a VM run's code in a new VM instead. Most of the engineer's projects set it. See [config.md](../.claude/skills/sssf/references/config.md#keeping-every-agent-in-the-vm-host_agents).
- **The image.** It carries the repo's Python, or the one `sandbox_python` in `repo.yaml` names. Added after a project that pinned Python 3.10 got an image tag that `openshell-setup` then failed to build. bun is pinned, and rsync is installed. The install and the switch check that every tool the repo's `quality.py` and `worktree_setup` call is in the image, since a repo can't add one, and they look the commands up inside the VM. `openshell_image.py --tag` prints the image's tag, and an update's steps check it, since the tag hashes the Containerfile and an update can change it.
- **VM size.** `just openshell-setup` gives each VM 4 vCPUs, 4 GiB of memory and a 16 GiB disk, and every command gets `TMPDIR=/var/tmp`. Added after the hub's first run in a VM, 00d8e1a8, failed verify on 2 CPUs, 2 GiB and a 1 GiB `/tmp` that filled.
- **Big inputs.** An input over 1 MiB goes into the VM by upload, since OpenShell refuses piped stdin over 4 MiB. The check that refuses an `ANTHROPIC_API_KEY` now judges only what reaches the VM. Both turned up in the first OpenShell runs in the engineer's projects.
- **Verify in a fresh VM.** Each verify round runs in a new VM, built from the branch plus the build VM's patch, which the host judges first. Nothing a builder leaves outside its diff, such as a `conftest.py` in `/tmp` or a `.pth` file in the user site, reaches the checks. Every commit that comes back after verify must hold the tree that passed. A follow-up run checks out that tree instead of patching files under the old `.gitattributes`. Added after the bypass-reviewer found an `ident` or `eol` change that let the checks read bytes the commit didn't have.
- **Leftover processes.** After every agent call in a VM, SSSF ends the processes the call left running, and stops the run if one survives.
- **The refusal check out of reach.** In a VM, `sssf_refuse.py` and `sssf_rules.ts` are root-owned in `/usr/local/share/sssf`, baked into the OpenShell image, and checked by SHA-256 before each agent. A missing or changed copy stops the run.
- A failed `worktree_setup` command in a VM gets one more try. SSSF's own shells in the VM start as `/bin/sh`. The OpenShell policy lets a tool read `/dev/zero` and `/dev/random` and list `/var`.
- Claude Code agents sign in with a `claude setup-token` token. Pi agents on `openai/` models get a short-lived access token from the host's ChatGPT sign-in before each call, so the sign-in never leaves the host. Research: [pi-chatgpt-in-vm.md](research/pi-chatgpt-in-vm.md).
- Before any agent starts, SSSF reads the VM's git, uv, `claude`, Node and `pi` versions. A missing or too-old tool fails the run with each one named, and nothing runs in that VM.
- The dashboard shows each run's VM, and what runs have used of each provider's allowance. `just sandbox-usage` shows the allowance too.
- A pi roster's extensions load in the VM from the VM's own clone, so an extension must be committed in the repo. The obs extension posts to a relay on the VM's loopback. The host forwards the events to the engineer's obs with its own token, which never enters the VM.
- Every SDK call has a deadline, and so does each agent's output stream. After 2 minutes of quiet, the host asks the VM whether the agent still runs, and a dead stream fails the call as `agent_stream_lost`. A dropped connection once held a run for 15.7 minutes.

### agentsh, a sandbox for runs on the host

With `sandbox: none` and `local_guard: agentsh` in `repo.yaml`, SSSF runs each agent under [agentsh](https://github.com/canyonroad/agentsh), which judges each file open, program start and network connection the agent's processes make. The base guards still run on top. The text checks guess what a shell command will do, and the shell always has another spelling. agentsh sees what the command does. Design: [agentsh-local-sandbox.md](designs/agentsh-local-sandbox.md). Research: [agentsh-local-sandbox.md](research/agentsh-local-sandbox.md). Settings: [config.md](../.claude/skills/sssf/references/config.md#running-local-agents-under-agentsh-local_guard).

- **Policies.** Each repo gets a policy per harness, `sssf-<repo>-claude`, `sssf-<repo>-pi` and `sssf-<repo>-agy`, built from its `repo.yaml`. Files are denied unless the policy allows them, the network is an allowlist, and `deny_exec` and `network_allow` in `repo.yaml` add to both. No agent can push.
- **The server.** agentsh runs in ptrace mode as a systemd service, under its own `agentsh` user. `scripts/agentsh_install.py --repo` renders the server config and the policies and prints the sudo lines that install them root-owned under `/etc/agentsh`. The engineer runs those lines. `just agentsh-install` wraps the script.
- **The build.** SSSF pins a build of the fork's patched agentsh by SHA-256 and refuses a run when the binary doesn't match, the service is stopped, or a session can't attach. The fork's agentsh patches are not published: as of 2026-12-14 the build exists only on the engineer's machine, so agentsh works only where it's installed. The pinned build is `f04de696`, pinned by guard run 50b3b9fa on 2026-12-11. It adds Unix socket rules in ptrace mode, which the agy hook needs. Earlier pins closed a namespace hole, judged DNS and signals, and judged link targets and folder listings. agentsh's own release, v0.20.6, has none of the patches.
- **The event store.** A root timer, `sssf-agentsh-prune.timer`, looks every 10 minutes and keeps 2 hours of agentsh's events and audit log. The factory board shows the store's size and turns red at 15 GiB. Added after a planner was stopped 31 seconds in, because agentsh's store had reached 32 GB in three days and its event polls timed out.
- **What guard runs added since.** Each of these is its own guard run:
  - Claude Code agents get their own config folder and a `claude setup-token` sign-in, so they never read `~/.claude`;
  - tools read config above the workspace, and agents get their own caches;
  - a wrapped pi agent gets its own agent dir and can't write `~/.pi`, where an extension it planted would run outside the wrap;
  - an agent can't signal a process outside its session, or forge agentsh's notes;
  - a workspace with a file hard-linked outside it is refused;
  - agentsh's warnings show when they happen, and a failed pi read loop stops pi.
- **Rollout.** The hub moved to agentsh on 2026-11-09, then sssf-sandbox, then a TypeScript repo with Bun and a pi roster on ChatGPT, both on 2026-11-14. Those projects have since moved to OpenShell, and the hub is the one repo on agentsh today. `repo_settings` refuses `local_guard: agentsh` with any sandbox but `none`.
- **Not the default.** On 2026-11-15 the engineer kept the text guard as the default, because the patched build is unpublished and tested on one WSL2 machine. The same day `local_guard: text` was renamed `none`, with `text` kept as an alias. [concepts.md](concepts.md#how-the-four-modes-compare) compares the four modes.
- **The text guard is frozen.** Its patches stopped on 2026-11-08. A new spelling that gets past the text checks becomes a case in [corpus.sh](designs/agentsh/corpus.sh), which runs every case under agentsh, not another regex.

### A Google roster, in progress

The engineer's Google account is AI Pro, and pi's Google route needs Ultra ([google-ai-ultra-pi.md](research/google-ai-ultra-pi.md)). So SSSF drives Antigravity's own CLI, `agy`, over the Agent Client Protocol (ACP), as `coding_agent: agy`. Design: [agy-driver.md](designs/agy-driver.md). Research: [antigravity-acp.md](research/antigravity-acp.md).

- **Where it can run.** Only in public repos: SSSF asks `gh` for the repo's visibility before it starts an agy agent, since Google's terms let it learn from prompts and code. At first only on the host under agentsh: OpenShell, the remote VMs and the text guard all refuse it. That makes the hub the only repo that can run it today.
- **Built, 2026-12-11 to 2026-12-13:**
  - `.agents/` is protected in every repo, for every coding agent, because agy loads hooks from it;
  - the `sssf-<repo>-agy` agentsh policy;
  - a hook, `agy_hook.py`, that sends each tool call over a Unix socket to a judge in SSSF's own process, which applies the repo's stop and refuse rules, the secret-file rule and the agent's write permissions;
  - the ACP driver, `agent_agy.py`, with its own profile at `~/.sssf/agy`;
  - `just agy-install`, `just agy-login` and `just agy-smoke`, for the pinned binary, the sign-in and a test against the real `agy`;
  - the dashboard shows an agy call's tokens with "subscription" where a price would go, since Google publishes no prices for these models.
- **Still to come.** The first real smoke run found that the policy's `${HOME}` paths matched nothing, and a guard run fixed it. The second stopped with `AgyHookMissed`, because the real `agy` reports a call about 20 ms before it runs the hook. Five guard runs answer that, and they merged together on 2026-12-14 (fd34290). The third smoke run found two bugs in the permission answer, which guard run a0429e3c fixed (0b4c77d). The engineer paused the roster on 2026-12-14 until SSSF runs on the Mac ([hub-on-mac.md](designs/hub-on-mac.md)); after that, the next step is `just agy-smoke` again. No roster uses agy for real work yet. agy in OpenShell is the step that brings the roster to the engineer's projects. It comes after a fix to how the sign-in is exposed and a first real run on the hub. Research: [agy-openshell.md](research/agy-openshell.md).

### Two new ADWs

- `adw_tickets` builds a specced feature one ticket at a time, each with a fresh builder working test first, and reviews each ticket against the repo's standards and the spec. With `--worktree`, the whole ticket run gets its own branch. Design: [ticket-sdlc.md](designs/ticket-sdlc.md).
- `adw_trial` races several rosters on one request, scores each attempt, and merges the one the engineer picks. Design: [trials.md](designs/trials.md).

### Rules the repo owns, and the guards

[concepts.md](concepts.md#guards) says what guard code is for and where each piece came from. In short, projects asked for enforced rules, and the pre-push hook came with making the fork public. The rest was added after something went wrong.

- `adws/adw_sssf_config/repo.yaml`, committed in each repo, holds its merge style, worktree setup, spend caps and `agent_rules`.
- Every agent gets the rules in its prompt. SSSF enforces a rule with a `forbid` pattern. A matching command stops the run. With `on_match: refuse`, SSSF refuses the command before it runs, and the run goes on. Both work on Claude Code and pi agents alike.
- No agent may read the repo's secret files: `.env` and its kin, plus the `secret_files` in `repo.yaml`. Claude Code gets a deny rule per file, pi's file tools refuse the path, and a built-in refuse rule refuses any command naming one. An agent gets none of `.env`'s keys beyond SSSF's own and those `agent_env` lists. See [config.md](../.claude/skills/sssf/references/config.md#secret-files-secret_files-and-agent_env).
- When Claude Code denies a call itself, before SSSF's refuse rule sees it, SSSF counts the call as refused, as if its own rule had refused it. Added after the first two runs with the secret-file guard crashed on Claude Code's denial event, and a review then found those denials weren't counted.
- No agent except the planner may change a committed spec. Added after a builder's `ruff format .` rewrote one, and the change rode into the code commit.
- SSSF undoes an agent's own commits before it checks what the agent wrote. Added after an agent that committed hid its changes from the check, and the run failed with nothing to commit.
- The git-directory guard puts back any agent change to `.git`, its config or the global git config, and stops the run. Added after a review showed that a hook planted in `.git/hooks` runs on the ADW's own commit. The guard took 17 review rounds to build, as [the post-mortem](postmortems/git-dir-guard.md) tells.
- How rules match has been fixed many times, each after a project session or a review found a miss:
  - the starter push rule stopped `git stash push`;
  - three ways of skipping heredoc bodies each let `cat <<EOF | bash` through;
  - a pattern could read differently in pi's JavaScript;
  - a command's output could pass for a refusal;
  - a command split by backslash-newline, or inside a `<<-` heredoc, got past the rules until 2026-11-08.

  [config.md](../.claude/skills/sssf/references/config.md#rules-for-every-agent-agent_rules) lists what's still open. Since 2026-11-08 the text checks take no more patches, as [agentsh](#agentsh-a-sandbox-for-runs-on-the-host) says.
- [concepts.md](concepts.md#guards) now names two layers: the base guards, on in every run, and the local guard that `local_guard` adds on the host. It lists [what the base guards alone leave open](concepts.md#what-the-base-guards-alone-leave-open).
- In the hub, every change to guard code goes through `adw_guard_change`, which reviews the change for a bypass before it merges. Added after the `cat <<EOF | bash` bypass reached projects through an update, and after the git-directory guard's 17 rounds by hand. See [sssf.md](sssf.md#guard-changes).
  - Only the chain's `guard_builder` may write the shipped guard code. The hub's `protected_files` lists it, along with the Python files that would load in place of a guard module, the installer, the pre-push template and pytest's config.
  - Tests that can't pass under agentsh carry `pushes` or `host_only` markers, and the chain's agents run the rest.
  - The chain has no `--sandbox` flag yet, so guard runs go on the host under agentsh.
- A second review, the `bypass-reviewer` subagent, runs on the branch before every guard merge. It hasn't read the spec's reasoning, so it finds what the chain's review, held to the spec's baseline, can miss. Added after it found five bypasses on 2026-11-14 in run d139b45a, which the chain had passed. The engineer kept it before every merge on 2026-11-15, whatever the record of clean runs. Since 2026-12-13 only a bypass, a High harm, or a harm that undoes the change's goal holds a merge back for a follow-up run. Other findings become rows in [open.md](open.md), and the merge commit names them.
- **Factory files.** No agent may write SSSF's own files in a repo, such as `adws/`, `.githooks/` and `.agents/`, unless its own `writes` names the path. A roster can't drop an entry.
- **What the after-call check sees.** SSSF catches an agent that moves a ref other than its `HEAD`, stages a change only in the index, commits a secret file on any ref, or commits uv's host files. It rolls back a failed call's writes. It reads a VM run's commits with the host's own git and refuses one that touches a path no agent may write.
- **Claude Code settings.** SSSF snapshots every file Claude Code reads settings or env from at run start, and stops the run before the next Claude Code call if one changed, appeared or went away. Before this, an agent's `.claude/settings.local.json` could replace SSSF's shell prefix and refuse rules for every agent after it.
- **SSSF's own Python.** A file an agent plants can't change how SSSF's own scripts start. Every ADW starts through `adws/sssf_run.sh`, which keeps only absolute folders on `PATH` and finds a Python 3.11 or later outside the repo. `adws/` stays off `sys.path`, `adw_modules` loads from its `.py` source only, with no bytecode cache, and the refuse script starts with `python3 -I`. The verdict code imports only guard modules. Most of these steps closed a hole a bypass review found, such as a planted module or `.pyc` that Python loaded in place of SSSF's own.
- **pi's start-up files.** No pi that SSSF starts reads jiti's file cache or Node's compile cache, and the host's pi starts in `/`. The starter harness's pi subagents get SSSF's checks.
- SSSF loads only the main checkout's `.env`. A process under agentsh that can't read it still imports SSSF's utilities, with no keys.
- Every agent's environment carries `SSSF_ADW_ID`, so a repo's own scripts and hooks can tell an SSSF agent from the engineer.
- `install.py` stamps a `pre-push` hook, `.githooks/pre-push`. The hook scans what a push would send with gitleaks, refuses on a find, and refuses any push from an SSSF agent. Each clone turns it on with `git config core.hooksPath .githooks`. See [secret-scan.md](secret-scan.md).

### Running SSSF across several repos

- `install.py --update` and `just sssf-update` refresh a repo from the skill and keep the repo's own edits. The update flags a file both sides changed, and `--keep` or `--take` settles it. The install records the skill commit it came from.
- An onboarding cookbook sets a new repo up. Each of its steps cost a fix in the first project install. `choose_a_flow.md` says when to use one run and when to use tickets.
- `just obs-all` shows every registered repo in one dashboard.
  - Its account panel has a card per account, Claude and pi, each with spans from 5 hours to 90 days.
  - Each usage window shows its pace in $ per hour and in percent per hour, and a table sets the closed 7-day weeks side by side from `window_archive.jsonl`.
  - Both cards split spend into SSSF agents and interactive sessions, pi's from the sessions pi saves.
  - Gauges show live and daily spend against their caps.
  - The dashboard has views for tickets, trials, worktree branches, merges and rebases.
- `scripts/statusline.py`, set as Claude Code's statusline, records the account's 5-hour and 7-day windows after every interactive reply. The meters and `rate_limit_stop` stay current between runs. Added after the panel's reading sat six hours old, because only agent calls recorded it.
- The hub has three read-only reports on its projects. `adws/check_projects.py` checks each repo's update against the skill, `adws/levers.py` counts runs, minutes, agents and touches per week, and `adws/features.py` prices each feature that landed. See [sssf.md](sssf.md).
- `just factory` adds a health board to the dashboard's landing page, for every registered repo and the machine: dirty trees, stale skills, failed quality runs, memory, live VMs, agentsh's store, and the last day's failed, stopped or slow runs. It only reads. A "listed only" box hides every repo in `.git/sssf-private-names` before a screenshot, and the server listens on `127.0.0.1` only. See [sssf.md](sssf.md#the-factory-board) and [the design](designs/factory-page.md). The trace's events gained an index by run. Added after the factory page took 26 seconds to load.
- `just phase-times` prints each chain's usual phase times and cost from its last 50 runs, and lists what ran over twice its usual top in the last 14 days. See [sssf.md](sssf.md#phase-times). A run that ends now closes any phase it left open. Added after a WSL restart left a build marked running for 12 hours.
- `just export` builds a local branch on `upstream/main` with only a feature's product changes, without SSSF's files or records, for a repo that is itself a fork. Design: [upstream-patches.md](designs/upstream-patches.md). Why SSSF stays in the repo: [ADR 0001](adr/0001-keep-sssf-in-the-repo.md).
- `just sssf-update` ships only the skill's last commit, through `git archive`, so ignored, untracked and uncommitted files in the hub never reach a project. The stamp names the commit it shipped.
- Every hand-run command has a just recipe, and a repo's own recipes go in `local.just`, which an update leaves alone. On Linux, each run gets its own systemd scope with a limit of 4,000 processes, so a runaway run can't use up its terminal's limit.
- `install.md` lists the version of each tool SSSF was tested with, and what SSSF pins itself.
- The reader docs were rewritten on 2026-11-10, one reader need per page and one term per concept, with a tutorial, [first-run.md](guide/first-run.md).
- [open.md](open.md) is the hub's one list of open SSSF work. Each row has a type, a priority, a severity and a status. Since 2026-12-14 each row also starts with the layer it applies to, such as **agentsh**, **OpenShell** or **agy driver**, so the issues a new roster or sandbox brought can be told from the older ones every run shares.
- Specs and tickets for the hub's own features go in `.scratch/<feature>/`, terms in [GLOSSARY.md](../GLOSSARY.md), and decisions in [docs/adr/](adr/).
- [projects.md](projects.md) lists the repos running SSSF, the skill commit each one is on, and their open items.

### Smaller fixes

Each of these fixed something a run turned up.

- SSSF commits a code change under the first build's message, not the last repair's. A feature once landed as "Complete slugify test coverage per review findings".
- `adw_simple_sdlc` runs every quality check, not only the tests. Before, lint and typecheck never ran, and CI could still fail after the commit.
- `adw_simple_sdlc` ends before review if its checks stay red. That build is never committed, so review used to spend its calls on code the run then threw away.
- Each review round keeps its own file. In the first real run, round 2 overwrote round 1's.
- Docs updates are part of every change. In the first real run, the builder updated the docs only because it chose to.
- SSSF's own files stay out of the feature reviews and the documenter's diff. A spec reviewer called an SSSF update commit scope creep, and a write-up spent a section on SSSF internals.
- The installer tells each repo to keep SSSF's folders out of its own linters and packages. Added after a project's CI failed with 434 lint errors in them.
- A plan's own checks run at verify, and the planner tries each one first. A check in pi-agent-observability's run 0e822c23 never ran, and a hub run failed with a passing build because its plan's check couldn't start.
- A pi call whose last turn ended in an error fails with pi's message. It used to surface as "never produced valid JSON" after corrections sent into the same error.
- A stopped run ends with its message, not a traceback, which read as a crash.
- A run survives a closed stdout. Run 84f61760 died when its output was piped to `head`.
- `just merge` refuses while the run's worktree holds uncommitted work, which it used to delete with the worktree. `just discard` names what it dropped.
- The plan commit takes only the planner's files. A project's resumed run put the code from a failed first attempt into its spec commit, before verify and review.
- An agent's `PATH` drops every `uv run` environment, not only the innermost. In sssf-sandbox's six Fable trials, every agent's shell call failed, because the trial's Python sat first on `PATH` and agentsh wouldn't let the agent read it.
- A timed-out quality check reports exit 124 instead of crashing verify. A timed-out command keeps the output it printed, and SSSF stops every process it started. Before, a guard run's verify crashed when the hub's suite passed its 600-second cap. The hub's cap on the skill suite is now 2,400 seconds, since the suite takes about 1,450 in a VM.
- The build gate passes a file the builder renamed or deleted. It compares against the commit the call started from, never a ref the agent can move.
- `install.py --update` refuses a stamp file it can't read or that's malformed, before it writes anything. `repo.yaml` must be a mapping at its top level.
- The skill's tests fail a run that leaves processes behind, keep the repo's `.env` keys out of their environment, and pass with no pi sign-in. pytest keeps its temp folders only for failed tests. The kept runs had held about 8 GB, and interrupted removals another 34 GB.
- An obs post whose socket times out after obs has it counts as landed, not as a rejected repeat.

## Log

| Date | Last commit | What |
|---|---|---|
| 2026-11-02 | 901e7f4 | First write, covering the fork from de31374 |
| 2026-11-03 | 247ebda | Remote VMs, the ChatGPT roster in them, the VM tool check, and the pre-push secret scan |
| 2026-11-03 | 448e88c | The installer stamps the pre-push hook. Agents that go quiet are stopped |
| 2026-11-05 | b72d057 | pi extensions in a VM, the SDK and stream deadlines, and pi in the operator container |
| 2026-11-05 | 5184023 | The obs relay for VM runs |
| 2026-11-05 | 7decd41 | `just merge` keeps a worktree's uncommitted work |
| 2026-11-05 | 09406c8 | The guide under `docs/guide/`, a short README, an empty trace database no longer breaks a run, and no fix runs after the last check |
| 2026-11-06 | 33a1ed2 | Secret files and `.env` keys kept from agents, Claude Code's own denials counted as refusals, simple SDLC ending on red checks, plan checks that compare the tree with git rejected, and `docs/open.md` |
| 2026-11-06 | c2df332 | `check_projects.py`, `levers.py` and `features.py`. The account cards with spans from 5 hours to 90 days, the statusline, each window's pace, interactive pi spend, ChatGPT's windows through Codex, the weekly archive and week table, and new model prices |
| 2026-11-07 | 3250706 | Each change that fixed something says what happened. The guards' origins, the git-directory guard, rule matching and the guard-change chain |
| 2026-11-07 | 805664d | `--sandbox openshell`, its sandbox names within the CLI's 19 characters, and the repo's Python in its image |
| 2026-11-08 | b208789 | pi under OpenShell, the host Python check, the backslash-newline and `<<-` rule fixes, test runs that leave processes, and the agentsh design, service and default-deny policy |
| 2026-11-09 | 932079f | The agentsh wrap, its real-run fixes and the hub-side install. The hub moves to agentsh. The malformed-stamp refusal, a just recipe for every hand-run command, and the versions SSSF was tested with |
| 2026-11-10 | 85f71f3 | agentsh builds that judge signals, links and folder listings, Claude Code agents kept out of `~/.claude`, the pin check's holes, and the reader docs rewrite |
| 2026-11-11 | 253d333 | agentsh's event store and prune timer, the hard-link refusal, its warnings, forged notes and pi's read loop. The factory board and phase times |
| 2026-11-12 | 2d4ff5d | Factory files, the plan commit, nested `uv run` environments, Fable 5.2 prices, `just export`, and the engineering skills' conventions |
| 2026-11-13 | b4b9b81 | Protected guard code and `guard_builder`, the ref-move check, the hub on Fable for a week, and each roster's seats |
| 2026-11-14 | 7277483 | agentsh in a TypeScript repo with Bun and under a pi roster, and the verify-slot prompts |
| 2026-11-15 | 6c632af | Base guards and the local guard, `local_guard: text` kept as default and renamed `none`, the bypass-reviewer kept before every guard merge, the test markers, and `repo.yaml` as a mapping |
| 2026-11-17 | 8f4321e | Timed-out quality checks, a failed call's writes rolled back, index-only changes, and a run's commits judged on the host |
| 2026-11-18 | 23e6c8e | OpenShell as the default for the engineer's repos (decision 15), the switch procedure, the image's tool check, big inputs by upload, and bun pinned |
| 2026-11-19 | 9ada736 | `host_agents`, one gate retry for plan and build, the build gate on renamed and deleted files, and the trace index |
| 2026-11-21 | 926d63d | VM sizing, rsync in the image, the hub suite's cap, obs posts that time out, a timed-out command's output, and `/dev/zero` in the VM |
| 2026-11-25 | 2a8592e | Utilities past an unreadable `.env`, pi's own agent dir and caches, only the main `.env` loaded, secret-file commits on any ref, and pytest's temp folders |
| 2026-11-28 | a8f8fd9 | `/var` listing in the VM, verify in a fresh VM, `sandbox_python`, and the refusal check out of the agents' reach |
| 2026-11-30 | 509b91e | The Claude Code settings stop, VM settings read before set-up, SSSF's VM shells as `/bin/sh`, and the installer and pytest config protected |
| 2026-12-02 | 9bbdf8b | uv's host files refused in commits, `host_agents: false` refusing `just rebase` and `just quality`, the recheck in a new VM, and the `sssf_run.sh` launcher |
| 2026-12-04 | 55f116f | `openshell_image.py --tag`, the settings check's relaunch cases, the VM leftover sweep, the per-run process limit, a second try at `worktree_setup`, and guard-module stand-ins protected |
| 2026-12-09 | 7386d07 | `sssf-update` ships only committed files, the refuse script under `python3 -I`, `adws/` off `sys.path`, source-only loading, and the guides audit |
| 2026-12-10 | d14a01f | The verdict code imports only guard modules. agy research and design |
| 2026-12-11 | 43b80b0 | `.agents/` protected, the agy policy, the hook relay and its judge, and agentsh build `f04de696` pinned |
| 2026-12-13 | 7239c63 | The agy ACP driver, agy tokens on the dashboard, `agy-install`, `agy-login` and `agy-smoke`, the policy's home folder, the merge rule for guard findings, and where runs go |
| 2026-12-14 | 80307bc | Layer labels on `open.md`'s rows, the agy driver's progress, the bypass reviewer's findings on run b3336dfa, the README's fork list, the unpublished agentsh build on record, and a CLAUDE.md step to update this page at each merge |
| 2026-12-14 | fd34290 | agy's hook order: the driver waits for the hook's verdict, stops a frozen relay's call by a deny deadline, caps the judge's command lines at 4,096 characters and matches them one at a time, and bounds the permission answer's wait; a push pattern that can't backtrack, in the template and the hub |
| 2026-12-14 | 0b4c77d | agy's permission answer picks the option by its kind and answers its id, and writes accept `Overwrite`; the Google roster paused until SSSF runs on the Mac, and the plan for that ([hub-on-mac.md](designs/hub-on-mac.md)) |
| 2026-12-14 | b4c2095 | `tools/hub_bundle.py` moves the hub between the PC and the Mac in git bundles, step 1 of [hub-on-mac.md](designs/hub-on-mac.md); the how-to is [moving-machines.md](moving-machines.md) |
| 2026-12-14 | e48bcf1 | `tools/hub_bundle.py` follows the engineer's cmux bundle routine: one folder per repo under a root, the how-to copied beside the bundles as Markdown and HTML, and more checks in `receive` |
| 2026-12-14 | 504c1e9 | `./sssf-bundle.sh` moves the hub, the agentsh fork and `sssf-private` in one `make` and one `receive`, and [moving-machines.md](moving-machines.md) follows the engineer's other bundle routine step by step |
| 2026-12-15 | 9d12629 | The first bundle back from the Mac: step 3 of [hub-on-mac.md](designs/hub-on-mac.md) is done (the VM, the moves, an arm64 agentsh build), and OpenShell's microVM runs in the VM, though no SSSF run starts there until the image installs an arm64 node (step 4) |
| 2026-12-15 | 777bad9 | `just openshell-setup` registers the gateway with the `openshell` CLI, so a new machine, like the Mac's VM, needs no hand step before `--sandbox openshell` |
| 2026-12-15 | b046957 | Step 4 of [hub-on-mac.md](designs/hub-on-mac.md): agy's pin and the OpenShell image's node are chosen by the machine, so OpenShell runs can start in the Mac's arm64 VM. The arm64 agentsh build is held back, because its ptrace engine can't read arm64 registers, so guard runs stay on the PC until a fixed build is pinned |
