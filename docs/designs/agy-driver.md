# Design: an agy driver, Google's Antigravity as a third coding agent

Status: designed, 2026-12-10. Steps 1 and 2 of the build are built. The decisions were settled with the engineer in a grilling session on 2026-12-10, and the build is three guard-change runs, listed at the end.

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
    writes the call's rules file (outside the worktree), keyed by session id
    answers permission requests: Allow only what the hook allowed
    reads session updates into the trace: tool calls, text, tokens
  agentsh wrap, policy sssf-<repo>-agy
    agy acp  (dedicated profile, pinned version, auto-update off, sandbox off)
      PreToolUse hook on "*": python3 -I adw_modules/agy_hook.py
        reads the rules file for its root session id
        allows or denies, and records each verdict
```

## Decisions

1. **Public repos only, enforced in code.** Google's terms let it use prompts and code to improve its models unless telemetry is off, and they ask users not to send confidential code even with it off. SSSF refuses to start an `agy` agent unless `gh repo view` reports the repo PUBLIC. A run that can't read the visibility stops. An unlisted public repo is fine. Private projects stay on Claude Code or pi.
2. **Host runs under agentsh only, at first.** An `agy` agent runs only with `sandbox: none` and `local_guard: agentsh`. The text guard alone and every `--sandbox` (OpenShell, Vercel, E2B) refuse it. No tested way exists yet to get a sign-in into a VM, and without agentsh or a VM, a planted hook's code would run with nothing around it.
3. **A third coding agent, chosen per agent.** `coding_agent: agy`, set roster-wide or per agent like `pi` and `claude_code`, with its own driver `agent_agy.py` holding the same contract as `agent_pi.run()`. A roster can mix the three.
4. **The run-owned hook decides, and the client backs it up.** SSSF's refuse rules and secret-file rule run in a `PreToolUse` hook SSSF writes for each call. It denies with SSSF's refusal text. `agy`'s settings deny rules aren't used.
5. **`.agents/` is protected in every repo, for every coding agent.** It goes into SSSF's fixed factory files (`permissions.FACTORY_FILES`), which a roster can't drop, so no agent can write it and the engineer still can. Before each `agy` call, the driver checks `.agents/` against the run's snapshot, and the `agy` agentsh policy denies writes to it. Protection that applied only to repos with an `agy` roster would leave a gap whenever the roster changed between runs. The cost: agents can't edit skills a project keeps in `.agents/skills/`.
6. **A dedicated `agy` profile.** SSSF's `agy` gets its own HOME, `~/.sssf/agy/`, signed in once with `just agy-login`. SSSF writes the profile's settings and hooks for each call, merging into `settings.json` and pinning `telemetryEnabled: false`, since `/config` saves the account's choices in the same file. Any `agy` the engineer uses alone keeps its own `~/.gemini/`.
7. **The roster entry.** `model` is `agy`'s own model id, such as `gemini-4-neon-high`. `thinking` maps onto `agy`'s thinking level: `low`, `medium` and `high` as written, `xhigh` to `Extra`, `max` to `Max`. At the start of each call the driver checks the model against the list `session/new` returns, and fails the call with that list if it's missing.
8. **Cost.** `agy` reports tokens and no dollars, and Google publishes no prices for the Neon models. Tokens go to the trace and the dashboard with a cost of $0, marked as subscription use. `max_call_cost` on an `agy` agent fails validation, and `max_run_cost` doesn't count `agy` calls. Google's quota is the real limit.
9. **Quota stops.** No usage read exists to check before a call. A call that fails on Google's quota stops the run as a `rate_limit_stop`, with no retry and with the reset time if `agy` reports one. Until a real quota error shows its wording, the driver matches `429`, `RESOURCE_EXHAUSTED` and "quota". Other errors fail the call as they do today.
10. **The hook allows by name and denies the rest.** The hook matches `*`. It allows only the tools SSSF has mapped, and the roster's `tools` list maps onto `agy`'s names (`read`→`read_file`, `bash`→`run_command`, and so on). A tool a later `agy` release adds is denied until someone maps it.
11. **`writes` and `protected_files` in the hook.** The hook checks the path of every write and edit against the agent's `writes` boundary and the repo's `protected_files`, and denies with SSSF's refusal text. The agentsh policy is the backstop, as it is for Claude Code.
12. **Ordinary chains only.** `agy` may run any role in project chains. The guard-change chain refuses it for its guard builder and reviewers.
13. **A fresh process and session per call.** Each agent call starts its own `agy acp` and a new session, and ends both when it's done. Fix rounds start a fresh session. `session/load` is untested, so resuming can come later.
14. **A lapsed sign-in stops the run.** Before the run, SSSF checks that the profile's sign-in file exists, without opening it. A call that fails on authentication stops the run with "run `just agy-login`" and no retry.
15. **A per-repo agentsh policy, `sssf-<repo>-agy`.** It's generated like the Claude Code and pi policies and installed with the engineer's sudo step. Its network rules allow the four Google hosts `agy` used in the spike (`daily-cloudcode-pa.googleapis.com`, `aicode.googleapis.com`, `www.googleapis.com`, `lh3.googleusercontent.com`), Google's OAuth hosts for token refresh, and the package registries. It denies every other agent's sign-in, and writes to the profile's settings and hooks and to the call's rules file. `agy` can still read its own sign-in, as each agent can under [the agentsh design](agentsh-local-sandbox.md).
16. **Three guard runs, in order.** See [The build](#the-build).
17. **A pinned version.** SSSF pins `agy` 1.5.28 with its checksum and installs it with `just agy-install`. Every call runs with `AGY_CLI_DISABLE_AUTO_UPDATE=true`. A version change goes through a guard run, since a release can add or rename tools.
18. **The hook is a guard module.** `adw_modules/agy_hook.py`, run with `python3 -I` from the run's install. It reads the call's rules from a file the driver writes outside the worktree: the refuse rules, the agent's `writes`, `protected_files`, the secret-file rule and the allowed tool names. It finds the file by `rootConversationId`, so a subagent's calls get the parent's rules. `adw_modules/` is protected, the rules file is outside the repo, and the policy denies writes to both the file and the profile.
19. **Hook denials count like Claude's refusals.** Each one writes a refusal event to the trace and counts toward the three-refusal stop.
20. **No MCP.** The profile has no MCP config, `.agents/` is protected, and the hook's default deny refuses an MCP tool if one turns up anyway.
21. **Tests use a fake agent.** The driver's tests run against a small script that speaks `agy`'s messages as the spike recorded them: permission requests, tool calls, usage and errors. The real `agy` runs only in `just agy-smoke`, by hand, since it spends the engineer's quota. CI and the chains' quality checks never call Google.
22. **The client allows only what the hook allowed.** The hook records each verdict in a verdict log beside the call's rules file. The client allows a permission request only when the hook allowed that exact tool call. Any other request is denied as a hook failure, and two hook failures in one call stop the run. A broken hook then fails closed for commands and writes. Reads and web searches send no permission request, so a broken hook leaves them unchecked inside `agy`. agentsh still denies the secret files.

    The hook runs inside the same agentsh wrap as the agent's commands, so the policy can't keep the agent out of a file the hook writes. The verdict log stays writable, and the hook keeps agent tools away from it, since it lies outside every `writes` boundary. A command that reaches it by a spelling the refuse rules miss could forge an allow. That only matters when the hook has also failed, because a working hook's deny comes first.
23. **Subagents are allowed, under the same hook.** `invoke_subagent`, `send_message` and `update_steps` (`agy`'s to-do list) are allowed. A subagent's tools are held to the parent's rules.
24. **Web access follows the roster's `tools`.** `search_web` is allowed when the agent's `tools` allows web search, as `WebSearch` is for a Claude Code agent. `read_url` and `execute_url` follow `WebFetch` the same way. An agent with no `tools` list gets them, as it gets every tool today.
25. **The system prompt goes first in the first message.** ACP has no system prompt, and the profile's rules file is shared by every run on the machine. The driver sends the role's system prompt, `agent_rules` included, as the opening section of the first `session/prompt` under its own heading, with the user prompt after it. The smoke test checks that a planner and a reviewer still keep their output contracts.
26. **Parallel calls share the profile.** Each call has its own rules file keyed by session id. Two `agy` processes refreshing one sign-in at once is untested. The smoke test runs two calls together, and if they clash, the driver takes a machine-wide lock so `agy` calls run one at a time.

## The build

Each step is a guard-change run with the bypass review before its merge.

1. **Protect `.agents/`** (decision 5). Add it to SSSF's fixed factory files (`permissions.FACTORY_FILES`) and its tests. It closes a hole whatever happens to the rest, so it goes first.
2. **The `agy` agentsh policy generator** (decision 15). The policy is installed by the engineer's sudo step. `agentsh_guard.py` holds the three fixed paths under the home folder as `AGY_PROFILE` (`.sssf/agy`), `AGY_CALLS` (`.sssf/agy-calls`, one `<session id>/` folder per call with `rules.json` and `verdicts.jsonl`) and `AGY_BIN` (`.sssf/agy-bin`, `<version>/antigravity`), and step 3 imports them.
3. **`agent_agy.py` and `agy_hook.py`**, with `coding_agent: agy` validation (decisions 1 to 3, 7 to 14 and 17 to 26), the dashboard's token counts, `just agy-install`, `just agy-login` and `just agy-smoke`. For the step 2 policy, the smoke test must also try a rename onto `.agents` and onto the profile's `settings.json` under the installed policy and record whether agentsh judges a rename's destination, and show how `${HOME}` expands when `agy`'s `HOME` is the profile.

## Still untested

None of these blocks the first version, which runs on the host under agentsh:

- how long a sign-in lasts
- the quota error's wording (decision 9 pins it after the first one)
- two `agy` processes sharing one sign-in (decision 26)
- whether a system prompt sent as a message holds as well as a real one (decision 25)
- getting a sign-in into a VM, which VM runs need
- `session/load`, which resuming needs
