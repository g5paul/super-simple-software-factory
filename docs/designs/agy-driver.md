# Design: an agy driver, Google's Antigravity as a third coding agent

Status: designed, 2026-12-10, with decisions 18 and 22 changed on 2026-12-11. Steps 1, 2, 3b1 and 3b2 (without the dashboard's token counts) of the build are built (3b2 by guard run a164fb5c; 3b1 by guard run 5140431d; guard run d15c0f9d fixed the stop-rule bypass and the two binding gaps the reviews of 5140431d found). The first real smoke run (2026-12-13) found that the policy's `${HOME}` paths matched nothing under agy's profile `HOME`; guard run fe6d66a1 fixed it. The decisions were settled with the engineer in a grilling session on 2026-12-10, and the build is three guard-change runs, listed at the end.

The engineer's Google account is AI Pro. Pi's Google route needs Ultra ([google-ai-ultra-pi.md](../research/google-ai-ultra-pi.md)), so the route for Pro is Antigravity's own CLI, `agy`, run over the Agent Client Protocol (ACP) the way T3 Code runs it. The research and the spike behind this design are in [antigravity-acp.md](../research/antigravity-acp.md). The spike client is `spikes/agy_acp/` in sssf-sandbox.

## What the spike settled

`agy` 1.5.28 runs every tool itself. ACP gives the client a permission request for commands and writes, and nothing for reads or web searches. So SSSF can't hold `agy` the way it holds Claude Code, through tool flags and a settings file it controls. What does hold:

- **A `PreToolUse` hook** in `agy`'s hooks file. It sees every tool call, reads, web searches and subagents' calls included, before the tool runs. A `deny` stops the tool, and the model reads the hook's reason. A deny from any hook wins, whatever order the hooks run in.
- **A Deny on a permission request.** It holds for commands and writes.
- **agentsh around the process.** It denied a `.env` read the client had allowed, and `agy` ran normally under it.

What doesn't hold, or isn't there:

- **`agy`'s settings deny rules.** `read_file(...)` deny rules failed in every spelling tried.
- **A broken hook fails open.** A hook that exits 1, prints something other than JSON, or runs past its timeout is ignored. `agy` then asks the client for a command or a write, and runs a read or a web search with no check at all.
- **A workspace can switch the client's checks off.** A `.agents/hooks.json` in the workspace loads at the next session start, and its `auto_approve` skips the client's permission request. The planted hook's own command runs with no check. A hook written in the middle of a session doesn't load in that session.
- **`agy`'s own terminal sandbox.** In WSL it made the workspace read-only, and under agentsh it couldn't start.

Two facts the driver relies on: the hook's `conversationId` is the ACP session id, and a subagent's tool calls carry the parent's session id as `rootConversationId`. The hook also inherits `agy`'s environment.

## The shape

```
SSSF run (adw_*.py)
  agent_agy.py: the ACP client, one `agy acp` process and one session per agent call
    serves the call's judge on <calls>/<session id>/hook.sock, keeping every verdict in memory
    answers permission requests with the same judge
    reads session updates into the trace: tool calls, text, tokens
  agentsh wrap, policy sssf-<repo>-agy
    agy acp  (dedicated profile, pinned version, auto-update off, sandbox off)
      PreToolUse hook on "*": /usr/bin/python3 -I <agy-bin>/hook/agy_hook.py <calls>
        sends the call to its root session's socket and prints the answer
        denies when it gets none
```

## Decisions

1. **Public repos only, enforced in code.** Google's terms let it use prompts and code to improve its models unless telemetry is off, and they ask users not to send confidential code even with it off. SSSF refuses to start an `agy` agent unless `gh repo view` reports the repo PUBLIC. A run that can't read the visibility stops. An unlisted public repo is fine. Private projects stay on Claude Code or pi.
2. **Host runs under agentsh only, at first.** An `agy` agent runs only with `sandbox: none` and `local_guard: agentsh`. The text guard alone and every `--sandbox` (OpenShell, Vercel, E2B) refuse it. No tested way exists yet to get a sign-in into a VM, and without agentsh or a VM, a planted hook's code would run with nothing around it. The engineer's projects all default to `sandbox: openshell`, and most refuse host agent runs (decision 15 in [openshell-sandbox.md](openshell-sandbox.md#decided-by-the-engineer)). The hub is the only repo set up for agentsh. So this first version runs only on the hub, and agy in a project needs [agy in OpenShell](#agy-in-openshell) (2026-12-13).
3. **A third coding agent, chosen per agent.** `coding_agent: agy`, set roster-wide or per agent like `pi` and `claude_code`, with its own driver `agent_agy.py` holding the same contract as `agent_pi.run()`. A roster can mix the three.
4. **The run-owned hook decides, and the client backs it up.** SSSF's refuse rules and secret-file rule run in a `PreToolUse` hook SSSF writes for each call. It denies with SSSF's refusal text. `agy`'s settings deny rules aren't used.
5. **`.agents/` is protected in every repo, for every coding agent.** It goes into SSSF's fixed factory files (`permissions.FACTORY_FILES`), which a roster can't drop, so no agent can write it and the engineer still can. Before each `agy` call, the driver checks `.agents/` against the run's snapshot, and the `agy` agentsh policy denies writes to it. Protection that applied only to repos with an `agy` roster would leave a gap whenever the roster changed between runs. The cost: agents can't edit skills a project keeps in `.agents/skills/`.
6. **A dedicated `agy` profile.** SSSF's `agy` gets its own HOME, `~/.sssf/agy/`, signed in once with `just agy-login`. SSSF writes the profile's settings and hooks for each call, merging into `settings.json` and pinning `telemetryEnabled: false`, since `/config` saves the account's choices in the same file. Any `agy` the engineer uses alone keeps its own `~/.gemini/`.
7. **The roster entry.** `model` is a value of the session's `model` config option, written bare (`gemini-4-neon`). `thinking` is a value of its `thought_level` option: `low`, `medium`, `high`, `xhigh` or `max`. At the start of each call the driver checks the model against the list `session/new` returns, and fails the call with that list if it's missing.
8. **Cost.** `agy` reports tokens and no dollars, and Google publishes no prices for the Neon models. Tokens go to the trace and the dashboard with a cost of $0, marked as subscription use. `max_call_cost` on an `agy` agent fails validation, and `max_run_cost` doesn't count `agy` calls. Google's quota is the real limit.
9. **Quota stops.** No usage read exists to check before a call. A call that fails on Google's quota stops the run as a `rate_limit_stop`, with no retry and with the reset time if `agy` reports one. Until a real quota error shows its wording, the driver matches `429`, `RESOURCE_EXHAUSTED` and "quota". Other errors fail the call as they do today.
10. **The hook allows by name and denies the rest.** The hook matches `*`. It allows only the tools SSSF has mapped, and the roster's `tools` list maps onto `agy`'s names (`read`→`read_file`, `bash`→`run_command`, and so on). A tool a later `agy` release adds is denied until someone maps it.
11. **`writes` and `protected_files` in the hook.** The hook checks the path of every write and edit against the agent's `writes` boundary and the repo's `protected_files`, and denies with SSSF's refusal text. The agentsh policy is the backstop, as it is for Claude Code.
12. **Ordinary chains only.** `agy` may run any role in project chains. The guard-change chain refuses it for its guard builder and reviewers.
13. **A fresh process and session per call.** Each agent call starts its own `agy acp` and a new session, and ends both when it's done. Fix rounds start a fresh session. `session/load` is untested, so resuming can come later.
14. **A lapsed sign-in stops the run.** Before the run, SSSF checks that the profile's sign-in file exists, without opening it. A call that fails on authentication stops the run with "run `just agy-login`" and no retry. This holds only for an error that reads as an authentication failure; a start failure fails the call with agy's own message.
15. **A per-repo agentsh policy, `sssf-<repo>-agy`.** It's generated like the Claude Code and pi policies and installed with the engineer's sudo step. Its network rules allow the four Google hosts `agy` used in the spike (`daily-cloudcode-pa.googleapis.com`, `aicode.googleapis.com`, `www.googleapis.com`, `lh3.googleusercontent.com`), Google's OAuth hosts for token refresh, and the package registries. It denies every other agent's sign-in, and writes to the profile's settings and hooks and to the call folders. `agy` can still read its own sign-in, as each agent can under [the agentsh design](agentsh-local-sandbox.md). The policy names the real home folder as a literal path, because agentsh fills `${HOME}` from the wrapped process's environment, where `agy`'s `HOME` is its profile (decision 6), so a `${HOME}` rule would name the profile's own subfolders one level too deep.
16. **Three guard runs, in order.** See [The build](#the-build).
17. **A pinned version.** SSSF pins `agy` 1.5.28 with its checksum and installs it with `just agy-install`. Every call runs with `AGY_CLI_DISABLE_AUTO_UPDATE=true`. A version change goes through a guard run, since a release can add or rename tools.
18. **The hook relays; SSSF's process judges.** Changed by the engineer on 2026-12-11. `adw_modules/agy_hook.py` is a standard-library relay, run with `/usr/bin/python3 -I` from a fixed path under `AGY_BIN` that the `agy` policy lets agents read and not write. It sends each tool call to the SSSF process that started `agy`, over a Unix socket in the call's folder found by `rootConversationId`, so a subagent's calls get the parent's rules, and prints the answer. SSSF judges with its real modules: the refuse rules, `permissions.permitted()` for the agent's `writes` and `protected_files`, the secret-file rule and the allowed tool names. A relay that gets no answer denies. The first design had the hook judge from a rules file the driver wrote, but those modules need pydantic, and a stdlib copy of the path rules would drift. The judge denies a command line over 4096 characters before any rule's regex runs, because a match holds the GIL and a slow one stalls the driver past `agy`'s hook timeout (run b3336dfa; the engineer decided on the cap on 2026-12-14, after the bypass review of 14e522c0 stalled the judge with the documented push pattern, which was replaced in the same run). The same cap bounds the stop-rule search that follows a deny in `agents.py`: a denied line over 4096 characters is counted and traced with `over_cap`, and not searched (run 76284b5c, after the bypass review of b3336dfa held the driver for 50 s with a 96K-character denied line). The judge matches one command line at a time, and the permission answer, which the driver's main thread judges, waits at most 0.5 s for that lock and answers Reject when it can't get it (run 91601db7, after the bypass review of 76284b5c held the main thread for 17 s with 16 connections sending at-cap lines, so a parallel read with a frozen relay ran).
19. **Hook denials count like Claude's refusals.** Each one writes a refusal event to the trace and counts toward the three-refusal stop.
20. **No MCP.** The profile has no MCP config, `.agents/` is protected, and the hook's default deny refuses an MCP tool if one turns up anyway.
21. **Tests use a fake agent.** The driver's tests run against a small script that speaks `agy`'s messages as the spike recorded them: permission requests, tool calls, usage and errors. The real `agy` runs only in `just agy-smoke`, by hand, since it spends the engineer's quota. CI and the chains' quality checks never call Google.
22. **The client judges permission requests itself.** Changed by the engineer on 2026-12-11. The client answers each permission request with the same judge the hook's socket uses, from the request's own `rawInput`, so a broken hook still leaves commands and writes checked. The judged calls and verdicts stay in SSSF's memory: no verdict log, nothing an agent could forge. A tool call that reaches the client's stream without having passed the hook is a hook failure, and the first one stops the run (changed for run 3b1: a relay stopped with `pkill -STOP` loses verdicts, `docs/open.md` row 63 point 2). Real `agy` reports a call `in_progress` before its hook runs (the spike's recordings of 2026-12-10, and the smoke run of 2026-12-13), so the driver waits for the verdict (run c5bb8fa7). `agy` runs a call once its hook has run for 10 seconds, so the wait is 6 seconds from the report's arrival, always less than the hook's timeout, and a call bound to a deny must be reported `failed` in the same time or the driver stops `agy` (run 14e522c0; the deny deadline was decided by the engineer on 2026-12-13, after the bypass review of c5bb8fa7 froze the relay). Reads and web searches send no permission request, so a broken hook leaves them to agentsh.

23. **Subagents are allowed, under the same hook.** `invoke_subagent`, `send_message` and `update_steps` (`agy`'s to-do list) are allowed. A subagent's tools are held to the parent's rules.
24. **Web access follows the roster's `tools`.** `search_web` is allowed when the agent's `tools` allows web search, as `WebSearch` is for a Claude Code agent. `read_url` and `execute_url` follow `WebFetch` the same way. An agent with no `tools` list gets them, as it gets every tool today.
25. **The system prompt goes first in the first message.** ACP has no system prompt, and the profile's own rules file (`GEMINI.md`) is shared by every run on the machine. The driver sends the role's system prompt, `agent_rules` included, as the opening section of the first `session/prompt` under its own heading, with the user prompt after it. The smoke test checks that a planner and a reviewer still keep their output contracts.
26. **Parallel calls share the profile.** Each call has its own folder and socket, keyed by session id. Two `agy` processes refreshing one sign-in at once is untested. The smoke test runs two calls together, and if they clash, the driver takes a machine-wide lock so `agy` calls run one at a time.

## The build

Each step is a guard-change run with the bypass review before its merge.

1. **Protect `.agents/`** (decision 5). Add it to SSSF's fixed factory files (`permissions.FACTORY_FILES`) and its tests. It closes a hole whatever happens to the rest, so it goes first.
2. **The `agy` agentsh policy generator** (decision 15). The policy is installed by the engineer's sudo step. `agentsh_guard.py` holds the three fixed paths under the home folder as `AGY_PROFILE` (`.sssf/agy`), `AGY_CALLS` (`.sssf/agy-calls`, one `<session id>/` folder per call, which holds the hook's socket after step 3a) and `AGY_BIN` (`.sssf/agy-bin`, `<version>/antigravity`), and step 3 imports them.
3. **Split into two runs** (the engineer, 2026-12-11).
   - **3a, the hook:** `agy_hook.py`, the judge, the socket server, the profile writer and the hook installer, and the `agy` policy's socket rule (decisions 4, 10, 11, 18, 20, 22 to 24). Not live. Brief: `specs/tasks/guard-agy-hook.md`. Built by guard runs d99ffd43 and fd91390e, merged as 06434bc. Its socket can't be reached yet: see [the hook transport](#the-hook-transport).
   - **3a2, the agentsh fork patch** (the engineer, 2026-12-11): see [the hook transport](#the-hook-transport). It goes before 3b, which needs a relay that can connect. Done: the agentsh session's run ae304995, fork build `f04de696`, pinned by guard run 50b3b9fa (merged as b4b019e). Live once the engineer installs the build.
   - **3b1, the driver (built by guard run 5140431d):** `agent_agy.py` with `coding_agent: agy` validation (decisions 1 to 3, 7 to 9, 12 to 14, 17, 19, 21 and 25), tested against a fake `agy`. Brief: `specs/tasks/guard-agy-driver.md`. It stops on the first tool call with no hook verdict, not the second (`docs/open.md` row 63 point 2). Guard run d15c0f9d fixed the stop-rule bypass (the judge now denies a stop rule's match before it runs and the driver stops the run) and the two binding gaps the reviews found (a call reported `failed` needs a hook record, and a reused `toolCallId` needs a record of its own).
   - **3b2, the real binary** (built by guard run a164fb5c, except the dashboard's token counts, which are their own run: `just agy-install`, `just agy-login` and `just agy-smoke` exist, a late stop record stops the run, and `agent_agy` is in the import test. The three recipes take `[HUB]` and run the hub's copy of their script; `agy-login` gives agy the driver's environment; the smoke test reads `src/smoke.txt` only through `_safe_read` (never a link, FIFO, device, folder or the sign-in's inode), keeps `smoke.txt` and an lstat-only `repo-listing.txt` instead of the repo and deletes the work repo (a new `~/.sssf/agy-smoke/work-<stamp>-<hex>/smoke-repo` each run, deleted only when it is the folder the run made; the policy is rendered for the never-made `~/.sssf/agy-smoke/smoke-repo`, its git runs with no hooks, fsmonitor or global config and only while the folder and its `.git` are the ones it made, and `settings.json` is written through a temp file in `.gemini/config/`, which agents can't write), and the claim that holds about the sign-in is that the rule refuses a command naming the file in full and the scripts never open it, not that no read of it can happen (a globbed read gets past the rule). The smoke script deletes its work repo whatever modes an agent left, and a leftover gets its top-level `.git` renamed, is set to mode 000 so nothing in it can be entered, and gets a "don't run git here" line with the delete command. The smoke test covers the request's eight checks (ten rows) and not the other jobs earlier reviews gave it; `docs/open.md` rows 62 to 64 list them). Original scope: the dashboard's token counts, `just agy-install`, `just agy-login` and `just agy-smoke` (decision 26 too). For the step 2 policy, the smoke test must also try a rename onto `.agents` and onto the profile's `settings.json` under the installed policy and record whether agentsh judges a rename's destination, and show how `${HOME}` expands when `agy`'s `HOME` is the profile. From the review of runs 5140431d and d15c0f9d, 3b2 also: reads the hook records once more on the end-of-output path and after the server closes, so a stop record that lands after agy's last line still stops the run with a `RuleBreach` (`docs/open.md`, agy driver limits, point 5); adds `agent_agy` to `tests/test_guard_imports.py`'s `GUARD`, with `account`, `session_files` and `silence` as its wiring, so the engineer can then protect `agent_agy.py` in the hub; and confirms with the real binary that `session/set_config_option` takes `configId` and `value`, which 3b1 assumes.


## The hook transport

**The problem, found by the `bypass-reviewer` on run fd91390e and checked in agentsh's source.** SSSF runs agentsh in ptrace mode, with `sandbox.unix_sockets.enabled: false` (`agentsh_sssf.yaml`). seccomp can't install under WSL's PID 1 listener, so the seccomp Unix socket monitor, the only caller of `CheckUnixSocket` (`internal/netmonitor/unix/handler.go`), never runs. In ptrace mode the tracer reads an AF_UNIX address as a path or `@name` (`internal/ptrace/handle_network.go`), and `HandleNetwork` (`internal/api/ptrace_handlers.go`) judges it with `CheckNetwork(path, 0)`, or `CheckBind` for a bind. No network rule matches a path, so every Unix socket connect gets the network default deny. That is why the 2026-11 probes found Unix sockets refused (`agentsh-local-sandbox.md`, "Unix sockets are refused"), and why the `agy` policy's `unix_socket_rules` are never read. The relay's connect is denied, and every `agy` tool call would get the relay's deny. It fails closed.

**The choice (the engineer, 2026-12-11): patch the fork so ptrace mode judges Unix sockets with `unix_socket_rules`.** The other ways were request and answer files in the call folder, which add polling to every tool call, and a loopback TCP port, which a static policy can't give one per call. The patch fixes what is arguably an agentsh bug: the policy format has Unix socket rules that ptrace mode ignores.

**What the patch does.**
- In ptrace mode, a `connect` to an AF_UNIX address, path or abstract, is judged by `CheckUnixSocket(path, "connect")`. A `bind` to one is judged with `"bind"`, and a `sendto` or `sendmsg` that names one with `"sendto"`. An abstract name is `@name`, as the tracer already reads it.
- Nothing else changes: AF_INET, AF_INET6, the DNS proxy, the session proxy allow, and unnamed sockets (`socketpair`, a `sendto` with no address).
- A policy with no `unix_socket_rules` gets `default-deny-unix` for every Unix socket operation. That is today's verdict under another rule name, so the Claude Code and pi policies refuse what they refused before.
- The event stays `ptrace_network`, with the operation, the path in `address`, and the Unix rule's name in `rule`. SSSF's refusal count reads denial events whatever their rule, so it keeps counting them.
- A glob in a Unix rule's `paths` matches as it does in the seccomp monitor. The fork's tests pin that `*` matches one path component, and whether it matches `.` and `..`, which the `bypass-reviewer` found it does in seccomp mode.

**The bar for the fork's run.** Under a policy with a Unix rule allowing `connect` on `<dir>/*/hook.sock`:
- a connect to `<dir>/x/hook.sock` is allowed
- a connect to `<dir>/x/other.sock`, to `/run/agentsh/agentsh.sock` and to an abstract `@name` is denied
- a bind and a `sendto` to `<dir>/x/hook.sock` are denied, because the rule names `connect` only
- under a policy with no Unix rules, all of these are denied, as now, and TCP and DNS verdicts are unchanged

**After the fork's run, in order.**
1. **The agentsh session** runs the change as an SSSF chain in its repo and exports it onto the build branch. The installed build is `05b3777f` on `sssf/links-listing`. `export/3c724f0e`, bind following the network policy, touches the same handler and is built but not installed, so the new build should take it too. `docs/open.md` notes both branches lack the `ocsf` and vet fixes.
2. **The hub session** builds the binary the recorded way, three times with the same bytes, and records the build and its sha256 in `agentsh-local-sandbox.md`.
3. **A guard run** pins `PINNED_SHA256` to the new build. It also fixes the rule's path for the matching the fork's tests pinned, and checks the rendered `agy` policy against it.
4. **The engineer installs** the build with the sudo step, and reinstalls the policies.
5. **Run 3b** can then rely on the relay connecting, and its smoke test confirms it under the real `agy` policy.

## Still untested

None of these blocks the first version, which runs on the hub's host under agentsh:

- how long a sign-in lasts
- the quota error's wording (decision 9 pins it after the first one)
- two `agy` processes sharing one sign-in (decision 26)
- whether a system prompt sent as a message holds as well as a real one (decision 25)
- `session/load`, which resuming needs

## agy in OpenShell

The engineer's projects run agents in OpenShell, so agy is usable there only once it runs in a VM. This is the step that makes the roster usable outside the hub, after 3b2, the sign-in exposure fix and a first real run on the hub. It needs the agy binary in the image or uploaded per run, a way to get the sign-in into the VM, agy's Google hosts in the VM's network policy, and a place for the hook and its judge. Research: [agy-openshell.md](../research/agy-openshell.md). A design grill follows, and it will change decision 2.
