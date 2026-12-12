# Plan: the agy driver, SSSF starts `agy` over ACP (step 3b1)

Step 3b1 of `docs/designs/agy-driver.md`. Run 3a built the relay, the judge, the socket server, the profile writer and the hook installer (`agy_guard.py`, `agy_hook.py`). This run adds the driver that starts `agy acp` for an agent call, and the wiring that lets a roster say `coding_agent: agy`. Everything is tested against a fake `agy`. After this run every real call stops at the binary check until 3b2 adds `just agy-install`. That is the intended state.

Paths below are from the repo root. `M/` is short for `.claude/skills/sssf/templates/adws/adw_modules/` and `T/` for `.claude/skills/sssf/tests/` in prose only; every file list gives the full path.

## Read first

- `docs/designs/agy-driver.md` (decisions 1, 2, 7 to 9, 12 to 14, 17, 19, 21, 22, 25)
- `docs/research/antigravity-acp.md`, section 9 and "When the quota runs out"
- `specs/tasks/guard-agy-hook.md` (the hook's input shape, the permission request's shape)
- Whole: `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`, `agy_hook.py`, `agent_pi.py` (`run`, `child_env`, `ToolCallTracker`), `agents.py`, `guard_run.py`, and in `agentsh_guard.py` `start`, `AgentshProcess`, `close`, `breach`, `check_stopped`
- `.claude/skills/sssf/references/config.md`
- `.claude/skills/sssf/tests/test_agent_pi.py`, `test_agy_guard.py`, `test_guard_imports.py`, `test_guard_import_plants.py` (how a fake harness and a stand-in for `agentsh_guard.start` are built)

## Threat model

The agent is the model inside `agy`, plus every command it runs. It runs as the engineer's own user. It can:

- write anything to `agy`'s stdout that a command of its can reach, and make `agy` report or not report a tool call
- connect to its call's hook socket and ask the judge anything (so a hook record is not proof `agy` made the call)
- stop or kill the relay (`pkill -STOP`), so `agy` goes on with no hook verdict (a broken hook fails open)
- pick tool arguments, command text and file names freely

What this change can't stop at its level:

- A read or a web search made while the relay is broken runs unchecked until the driver sees the tool call reported and stops the run. agentsh is the only layer under it.
- The driver's stop comes after the fact: a tool call with no verdict has already started when `agy` reports it.
- A symlink swapped after the judge's verdict (already noted in `agy_guard.py`).
- Another process of the engineer's user replacing the pinned binary between the checksum read and the exec. The `agy` policy denies agents the write; nothing stops a non-agent process.
- What Google does with prompts and code. The public-repo check is the only limit.

What the driver trusts and why: the `HookServer` records, which live in SSSF's memory. It never trusts a line from `agy`'s stdout for a verdict, a refusal count or a trace of a refusal. Events handed to `on_event` are built by the driver from parsed fields, never passed through raw, so a command can't forge an `agy_refused` or an `agentsh_` event.

## Baseline

`main` at `43b80b0`. At that commit `agy_guard.py` and `agy_hook.py` exist and nothing calls them; `coding_agent` accepts `pi` and `claude_code` only; `agentsh_guard.SHORT` and the policy generator already know `agy`. Every finding is judged against that commit.

One premise in the brief doesn't hold at the baseline: it says to mark the call as subscription use "the way Claude Code's subscription calls are marked". No such mark exists. A Claude Code subscription call reports a list price and `max_run_cost` counts it (`references/config.md`, "Billed API spend"). This plan adds no mark: an `agy` call's `cost` is 0, run spend is the sum of each result's cost (`run.add_usage(result.tokens, result.cost)`), so `max_run_cost` already doesn't count it. See "For the engineer".

## Bar

Must do: every row of the brief's bar tables (copied into "Tests" below).

Must never, against the baseline:

- start `agy` when the binary is missing or its sha256 differs, when the sign-in file is missing, when the tree isn't `guard_run.LOCAL`, or when the guard isn't `agentsh`
- open or read the sign-in file (`os.lstat` only)
- pass an `ANTHROPIC_*`, `OPENAI_*`, `GEMINI_*` or `GOOGLE_*` variable, `CLAUDE_CODE_OAUTH_TOKEN`, or a pi provider key to `agy`, even one `agent_env` allows
- let a tool call `agy` reports as `in_progress` or `completed` go on without a hook record for the same name and args
- count one refused call twice, or count a secret-file deny
- leave a process, a call folder or a socket behind, on any ending
- change a Claude Code or pi call: same command, environment and events; their agentsh policies render byte for byte as on `main`
- keep an agent file, run agent code in SSSF's process, or delete or overwrite an engineer file, where the baseline doesn't. The driver writes only: the relay under `AGY_BIN` (`install_hook`), `hooks.json` and `settings.json` in the profile (`write_profile`), the call folder (`HookServer`), and the call's `raw_output.jsonl`.

## Design choices the builder must not reopen

1. **stdin.** `agentsh_guard.start` and `guard_run.Local.start` give the child `stdin=DEVNULL`. ACP needs a pipe. Both gain a keyword-only `stdin: bool = False`. When true the child gets `subprocess.PIPE` and the returned process has a `stdin` attribute (line-buffered text). The default keeps every pi and Claude Code call as it is. A tree that isn't `guard_run.LOCAL` is never reached by the driver (it refuses first), so the VM runners don't change.
2. **The set method.** `session/set_config_option` with params `{"sessionId": <id>, "configId": "model" | "thought_level", "value": <value>}`. The research note names the method (section 7, "Per session"); the params are ACP's session-config-option shape. The fake checks them; 3b2's smoke test confirms them. Say so in a comment at the constant.
3. **The roster's `model`** is a value of the session's `model` config option, written bare (`gemini-4-neon`, `claude-sonnet-5-5`), not the joined id of `models.availableModels`.
4. **Who counts refusals.** The forwarder (`agents._event_forwarder`), as for pi and Claude Code. The driver sends it an `agy_refused` event built from a `HookServer` record. `request.refusal_tally` is the same object as the forwarder's tally, so agentsh's exec denials and hook denies add to one count.
5. **Stops.** New errors in `agent_agy.py`:
   - `AgyRefused(agentsh_guard.AgentshRefused)`, base. `agents.execute` and `session` already end a run plainly on `AgentshRefused`, with no retry.
   - `AgyNotInstalled(AgyRefused)`: message ends "run `just agy-install`".
   - `AgyNotSignedIn(AgyRefused)`: message ends "run `just agy-login`".
   - `AgyHookMissed(AgyRefused)`: a tool call reported with no hook verdict.
   - `AgyDeniedCallRan(AgyRefused)`: a call the hook denied, reported `completed`.
   - `AgyQuotaStop(account.RateLimitStop)`.
   - A model or level the session doesn't offer, and every other failure, is a `RuntimeError`, as pi's are.
6. **The run-start check is per roster, not per required agent.** `session.ensure` doesn't know which agents a chain will call, so a roster with any `agy` agent is checked. A private repo can't keep an unused `agy` agent in a roster it runs. Fail closed; say so in `config.md`.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`

- Beside the paths: `AGY_VERSION = "1.5.28"`, `AGY_SHA256 = "ac7c7ffdd49aad6a38cf7c71177782c29d2e8d6d7c7508951ba8674cca3dfb16"`, `BINARY_NAME = "antigravity"`, `SIGN_IN = ".gemini/antigravity-cli/antigravity-oauth-token"`.
- `binary_path(home=None)` returns `<home>/<AGY_BIN>/<AGY_VERSION>/antigravity`; `sign_in_path(profile_)` returns `<profile>/<SIGN_IN>`.
- `Verdict` gains `builtin: bool = False`, and `Record` gains `builtin: bool = False`, filled by `_record` from the verdict. `builtin` is true when SSSF's secret-file rule made the deny:
  - the `read_file` secret deny (`_is_secret`)
  - a `run_command` deny where `_command_refusal(line, <the rules without "builtin": True>)` is `None`, so only the built-in rule matched. Don't read the reason text.
- `tool_problems(tools) -> list[str]`: for a roster `tools` list, one message per name that isn't a key of `TOOL_NAMES`. Names that map to no tool (`grep`, `find`, `ls`) are fine. `None` gives none.
- `HOST_ONLY`: the decision 2 message, with a `{setting}` slot: "`coding_agent: agy` runs only on the host under agentsh (`sandbox: none` with `local_guard: agentsh`), and this run has {setting}. There is no tested way to get agy's sign-in into a VM, and without agentsh a planted hook's code would run with nothing around it. Move the agy agents to pi or claude_code, or change that setting."
- `agy_agents(cfg) -> list[str]`: the names of a roster's agents with `coding_agent == "agy"`.
- `refuse_roster(cfg, setting: str) -> None`: `SystemExit(HOST_ONLY...)` naming the agents when `agy_agents(cfg)` is non-empty.
- Update the module docstring: the driver is the caller now.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/guard_run.py` and `agentsh_guard.py`

- `Local.start(command, *, cwd=None, env=None, stdin: bool = False)`; `LocalProcess` exposes `stdin` (`popen.stdin`, `None` when not asked).
- `agentsh_guard.start(..., stdin: bool = False)`: passes it to `tree.start` on the `mode == "none"` local path and to the wrap's `Popen`; `AgentshProcess.stdin` is `popen.stdin`. Pass `stdin` to `tree.start` only when true, so a VM runner or a test's stand-in tree with the old signature still works.
- No other line of either file changes. `policy_text`, `file_rules` and the rule tables are untouched.

### 3. `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py` (new)

Imports guard modules plus the wiring `account`, `session_files`, `silence` only. Public surface: `HARNESS = "agy"`, `GH = "gh"`, `ToolCallTracker`, `run`, `check_run`, `problems`, the errors above.

**Constants.** `AUTH_METHOD = "oauth-personal"`, `SET_OPTION = "session/set_config_option"`, `MODEL_OPTION = "model"`, `LEVEL_OPTION = "thought_level"`, `LEVELS = ("low", "medium", "high", "xhigh", "max")`, `AUTH_SECONDS = 60`, `EXIT_SECONDS = 5`, `GH_SECONDS = 30`, `KEY_PREFIXES = ("ANTHROPIC_", "OPENAI_", "GEMINI_", "GOOGLE_")`, `QUOTA = re.compile(r"429|RESOURCE_EXHAUSTED|quota", re.I)`.

**`check_install()`.** `os.lstat` the binary: a regular file whose sha256 (read in chunks) equals `agy_guard.AGY_SHA256`, else `AgyNotInstalled`. Then `os.lstat` the sign-in file: exists and is a regular file, else `AgyNotSignedIn`. Never open the sign-in file. `problems() -> list[str]` returns the same two messages without raising, for `trial.py`.

**`child_env(request, profile) -> dict`.**
1. `guard_env.mark_agent(guard_env.agent_env(guard_env.operator_env(), request.agent_env), request.agent_name, request.adw_id)`. This is pi's base without pi's provider keys.
2. Drop every key starting with a `KEY_PREFIXES` entry, `CLAUDE_CODE_OAUTH_TOKEN`, every name in `agent_pi.PI_PROVIDER_KEYS` (copy the names; don't import `agent_pi`), and `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, so `agy` keeps its files in the profile.
3. Set `HOME` to the profile, `SSH_CONNECTION="127.0.0.1 1 127.0.0.1 22"`, `AGY_ACP_FORCE_FILE_STORAGE="1"`, `AGY_CLI_DISABLE_AUTO_UPDATE="true"`. Keep the operator's `PATH`, `LANG` and `TERM` (the agent's commands need the engineer's toolchains; the spike's short `PATH` was the spike's own).
4. The git identity: run `git config user.name` and `git config user.email` in `request.cwd` with the operator's environment (their `HOME`), in SSSF's process. For each that prints a value set `GIT_AUTHOR_NAME`/`GIT_COMMITTER_NAME` or `GIT_AUTHOR_EMAIL`/`GIT_COMMITTER_EMAIL`. An unset value stays unset, as it would be for pi.

**`run(request, on_event=None, on_spawn=None, on_exit=None) -> AgentResult`**, in this order:

1. `tree = guard_run.current()`. If `tree is not guard_run.LOCAL`, or `request.local_guard` is `None` or its mode isn't `"agentsh"`: raise `AgyRefused` with `agy_guard.HOST_ONLY`. No process starts.
2. Validate `request.thinking in LEVELS`, else `RuntimeError`.
3. `check_install()`.
4. `hook = agy_guard.install_hook()`, `agy_guard.check_hook(hook)`, `agy_guard.write_profile(agy_guard.profile(), hook, agy_guard.calls_root())`. An `AgyGuardError` becomes `AgyRefused`.
5. `cmd = [agy_guard.binary_path(), "acp", "--disable-telemetry", "--log-file", <session_dir>/agy.log]`. Make `request.session_dir` first, the way the raw output's folder is made.
6. `process = agentsh_guard.start(tree, HARNESS, cmd, cwd=request.cwd, env=child_env(...), guard=request.local_guard, tally=request.refusal_tally, on_event=on_event, stdin=True)`, then `on_spawn(process.pid)`.
7. Under `silence.watch(process, request.max_silence_seconds)`, read `process.stdout` line by line, as `agent_pi.run` does: `dog.touch()` per line, each line appended to `request.raw_output_path` through `session_files.open_append`, JSON parsed with pi's same exceptions, non-objects skipped. `dog.finished()` when the `session/prompt` result arrives.
8. The session, one request at a time, each with its own integer id; a line that is neither the awaited response, a notification, nor a request is ignored:
   - `initialize`: `{"protocolVersion": 1, "clientCapabilities": {}, "clientInfo": {"name": "sssf", "version": "1"}}`. No `fs`, no `terminal`.
   - `authenticate`: `{"methodId": "oauth-personal"}`. A JSON-RPC error, or no answer in `AUTH_SECONDS`, is `AgyNotSignedIn`.
   - `session/new`: `{"cwd": request.cwd, "mcpServers": []}`. Keep `sessionId` and `configOptions`.
   - `server = agy_guard.HookServer(agy_guard.calls_root(), session_id, agy_guard.CallRules(...)).start()`, before the prompt. `CallRules`: `agent` and `cfg` are needed for `permissions.permitted`. `AgentRequest` carries neither, so add to `AgentRequest` in `guard_types.py` two fields, `agent: Any = Field(default=None, exclude=True)` and `cfg: Any = Field(default=None, exclude=True)`, filled by `agents.execute` with the resolved `AgentConfig` and `run.cfg`. The driver raises `AgyRefused` when either is `None`. `root` is `os.path.abspath(request.cwd)`, `tools`, `refuse_rules` and `secret_files` come from the request.
   - Model, then level: read the offered values from `configOptions` (an option's `options` list of `{"value": ...}`, flat or one level of groups). If `request.model` isn't offered: `RuntimeError` listing the offered models. If `request.thinking` isn't offered: `RuntimeError` listing the offered levels. Else send `SET_OPTION` for each, always, even when it is the current value. An error answer is a `RuntimeError`.
   - `session/prompt`: `{"sessionId": ..., "prompt": [{"type": "text", "text": "# System prompt\n\n" + request.system_prompt}, {"type": "text", "text": request.prompt}]}`.
   - Only `authenticate` has its own timer, `AUTH_SECONDS`: when it fires it sets a flag and calls `process.stop_tree()`, the read loop ends at end of file, and the driver raises `AgyNotSignedIn`. Cancel the timer when the answer arrives. `initialize`, `session/new`, the set calls and the prompt turn are bounded by the silence watchdog, as a pi call is.
9. While waiting, for each line from `agy`:
   - **A request** (`id` and `method`): `session/request_permission` is answered `{"outcome": {"outcome": "selected", "optionId": server.permission(params)}}`. Any other method, `fs/read_text_file` included, gets `{"error": {"code": -32601, "message": "SSSF doesn't serve <method>"}}`, and the turn goes on. The method name in the message is clipped to 80 characters.
   - **`session/update`**, by `update.sessionUpdate`: `agent_message_chunk` adds `content.text` to the result text; `usage_update` sets `context_tokens` from `used` and `context_window` from `size`; `tool_call` and `tool_call_update` go to the tool-call check below; the rest are ignored.
   - After every line, and once more after the loop, read the server's new records (a cursor into `server.records()`) and handle refusals (below).
10. **Tool calls.** Keep per `toolCallId` the merged `name`, `args`, `status` and result text (an update may carry only what changed). When a call's status is `in_progress` or `completed` and it isn't bound yet, bind it to the oldest unbound `source == "hook"` record with the same `name` and equal `args`. Each record binds to one call.
    - No such record: `AgyHookMissed`, naming the tool and the first 200 characters of its args. The first one stops the run.
    - Status `completed` and the bound record is a deny: `AgyDeniedCallRan`.
    - On binding to an allow record, send `on_event({"type": "agy_tool_call", "toolCallId", "toolName", "args"})`.
    - When a call reaches `completed` or `failed`, send `on_event({"type": "agy_tool_result", "toolCallId", "toolName", "args", "isError": status == "failed", "text": <result text>, "refused": <bound to a deny or never bound>})`, once per call. A `failed` call that was never `in_progress` needs no record.
    - A `rules.RuleBreach` out of `on_event` gets `partial = result` and is re-raised, as in `agent_pi`.
11. **Refusals.** For each new record with `allow` false:
    - `source == "hook"`: send `on_event({"type": "agy_refused", "tool": name, "args": args, "reason": reason, "counted": not builtin})`. Remember it by `(name, args)`.
    - `source == "permission"`: its `name` is the request's kind and `args` the `rawInput`. If an unmatched remembered hook deny has a name in `agy_guard.KINDS[kind]` and equal args, pair them and send nothing. Else send the same event, `counted: not builtin`.
    - The driver adds to no tally itself.
12. **The end of the turn.** The `session/prompt` result's `usage` maps to `UsageBreakdown`: `inputTokens`→`input_tokens`, `outputTokens`→`output_tokens`, `cachedReadTokens`→`cache_read_tokens`, `cachedWriteTokens`→`cache_write_tokens`, `thoughtTokens`→`reasoning_tokens`, `totalTokens`→`total_tokens` (the sum of the first four when absent). `result.tokens` is the total, `cost` 0, `cost_reported` true, `models = [request.model]`, `session_id` the ACP id.
    - `stopReason == "refusal"`, or a JSON-RPC error on `session/prompt`: gather the error's message and data, the result's own text fields and the agent's text. If `QUOTA` matches: `AgyQuotaStop`, with the text's last 800 characters, which carry the reset time when `agy` gives one. Else if the text reads as an authentication failure (`re.search(r"unauthenticated|not authenticated|authentication|401", text, re.I)`): `AgyNotSignedIn`. Else `RuntimeError(f"agy ended with an error: ...")`.
    - `agy`'s stdout ending before the result: `RuntimeError` with the tail of stderr, checked for quota and authentication the same way.
13. **Leaving, in a `finally`, on every path:**
    - if a prompt was sent and has no result, write the `session/cancel` notification, ignoring a write error
    - close `process.stdin`; on a clean end wait up to `EXIT_SECONDS` for `agy` to exit (poll, don't reap); then `process.stop_tree()` always, before `process.wait()`, so the pid is still the call's
    - `agentsh_guard.close(process, on_event)`, `on_exit(process.pid)`
    - `server.close()`. Its `AgyGuardError` is raised as `AgyRefused` only when nothing else is being raised.
    - then, as in `agent_pi.run`: `agentsh_guard.breach` replaces an ordinary error with the three-denial stop; `agentsh_guard.check_stopped`; `dog.hung` raises `silence.SilentStop`; each stop gets `partial = result`.
    - `stop_tree()` after `agy` has exited by itself is not a failure, and the driver always calls it. At `43b80b0` `AgentshProcess.stop_tree` only kills what is left of the tree and sets `_stopped`, which nothing but its own once-only guard reads; `check_stopped` reads the tally and `process.failure`, which only the event poll and the final read set. `LocalProcess.stop_tree` only kills. Once the prompt's result has arrived the driver doesn't judge the call by `returncode`, which the kill can make -9.

**`ToolCallTracker`.** Same interface as `agent_pi.ToolCallTracker` (`observe`, `running`, `primary_args`). `agy_tool_call` announces; `agy_tool_result` finishes into the same record shape (`tool`, `tool_call_id`, `args`, `ok`, `label`, `result_snippet`, `started_at`, `ended_at`, `duration_ms`). `primary_args = ("CommandLine", "Path", "query", "Prompt")`. Share the clip limits by value, not by importing `agent_pi`.

**`check_run(root, guard, sandbox_name) -> None`**, for `session.ensure`:
- `sandbox_name` set: `SystemExit(HOST_ONLY)` naming `--sandbox <name>`.
- `guard.mode != "agentsh"`: `SystemExit(HOST_ONLY)` naming `local_guard: none` in `repo.yaml`.
- Then visibility: `git -C <root> remote get-url origin`, then `[GH, "repo", "view", <url>, "--json", "visibility"]` with the operator's environment, `cwd=root`, `timeout=GH_SECONDS`. Exit 0 and JSON whose `visibility` is exactly `"PUBLIC"` passes. Anything else is a `SystemExit`: a private or internal repo says Google's terms keep `agy` to public repos (decision 1); no origin, a non-zero exit, a timeout, a missing program or unreadable JSON says the visibility couldn't be read and shows the first 300 characters of stderr.
- One call per `session.ensure`, so once per launch.

### 4. `.claude/skills/sssf/templates/adws/adw_modules/rules.py`

`calls()` gains one branch: an `agy_tool_call` event with `toolName == "run_command"` and a string `args["CommandLine"]` yields `(toolCallId, CommandLine)`. Nothing else changes; `results`, `blocked`, `denied` and `refused` don't read `agy` events.

### 5. `.claude/skills/sssf/templates/adws/adw_modules/guard_types.py`

- Both `coding_agent` Literals: `Literal["pi", "claude_code", "agy"]`.
- `AgentRequest`: `agent` and `cfg` as above.
- `AgentResult` doesn't change.

### 6. `.claude/skills/sssf/templates/adws/adw_modules/agents.py`

- Import `agent_agy` and `agy_guard`.
- `RULE_EVENT_TYPES["agy"] = frozenset({"agy_tool_call", "agy_tool_result", "agy_refused"})`.
- `_interface`: `agent_agy` for `agy`.
- `validate()`: an `agy` agent gets `_agy_problems(agent)` and skips `agent_pi.resolve_model`. Problems: `max_call_cost` set (agy reports no dollars); `harness_engineering` non-empty (the `extensions` the request would carry); `thinking` not in `agent_agy.LEVELS`; each of `agy_guard.tool_problems(agent.tools)`; an empty `model`.
- `refuse_agy(cfg, names, chain: str) -> None`: `SystemExit` naming each agent in `names` whose `coding_agent` is `agy`, with "`<chain>` doesn't run agy agents (decision 12)". For the guard-change chain; see "For the engineer".
- `execute()`: fill `AgentRequest.agent` and `.cfg`. Skip `warn_unlisted` for an `agy` agent. In the `account.RateLimitStop` handler, `"usage_credits": agent.coding_agent != "agy"`. The `agent_end` payload doesn't change.
- `_event_forwarder`:
  - in `check`, a refuse-rule match on harness `agy` raises `RuleBreach` at once (no `pending`): the driver announces only calls the judge allowed, so a matching one is running
  - in `forward`, when `harness == "agy"` and the type is `agy_refused`: `refusals = tally.add()` if `counted`; write `rule_refused` with `{"agent", "rule": reason, "pattern": "", "command": <the call's label>, "refusals", "tool"}`; `console.advise`; at `rules.MAX_REFUSALS` raise `rules.RuleBreach(agent_name, rules.AgentRule(rule=reason), "", command, refusals=refusals, builtin=not counted)`. Then return.
  - on any other harness an `agy_` event counts for nothing, as today
  - update the docstring

### 7. The rest of the wiring

- `.claude/skills/sssf/templates/adws/adw_modules/session.py`: in `ensure`, right after `guard = agentsh_guard.read(cfg)`, when `agy_guard.agy_agents(cfg)` is non-empty call `agent_agy.check_run(root, guard, sandbox_name or <the recorded sandbox of a VM resume>)`, before `check_machine` and before any worktree or run row.
- `.claude/skills/sssf/templates/adws/adw_modules/sandbox.py`: `check_roster` calls `agy_guard.refuse_roster(cfg, f"--sandbox {provider}")` after the provider check.
- `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`: the same call where a VM run first reads the roster's harnesses (`tools_needed`, through `harnesses(cfg)`), so a caller that skips `check_roster` is refused too.
- `.claude/skills/sssf/templates/adws/adw_modules/trial.py`: `provider()` returns `"google-antigravity"` for `agy`, before the `"/"` branch; `CODING_AGENTS["agy"] = "Antigravity"`; the readiness check adds `agent_agy.problems()` once when a used agent is `agy`; read every other `coding_agent` branch and make `agy` take neither the Claude Code nor the pi path.
- `.claude/skills/sssf/templates/adws/adw_modules/kill.py`: `BINARIES["agy"] = agy_guard.BINARY_NAME`.
- `.claude/skills/sssf/scripts/install.py` and `.claude/skills/sssf/scripts/make_config.py`: read each `coding_agent` branch. A config naming `agy` must go down the existing default path with no error. `--coding-agent` keeps its two choices. Change code only where the new test fails.

### 8. Tests

`.claude/skills/sssf/tests/fixtures/fake_agy.py` (new, stdlib only, `#!/usr/bin/python3`). Tests copy it to `<home>/.sssf/agy-bin/1.5.28/antigravity`, mode 0755, and point `agy_guard.AGY_SHA256` at its hash, so the real binary check runs.
- It reads its scenario from the JSON file named by `FAKE_AGY_SCENARIO` and appends every message it receives to the file named by `FAKE_AGY_LOG`. Tests set both in the operator environment (neither starts with a dropped prefix).
- It answers `initialize` (with `agentInfo` and `authMethods`), `authenticate` (or an error), `session/new` (a `sessionId`, `models`, `modes`, and the spike's three `configOptions`), and `session/set_config_option`. It fails any set call whose method or param names differ from design choice 2.
- A scenario's turn is a list of steps: `text`, `thought`, `usage_update`, `tool` (name, args, and flags `skip_hook`, `report_completed_anyway`), `client_request` (an arbitrary method), `silent` (sleep), `end` (stop reason, usage, error text).
- For a `tool` step it runs `/usr/bin/python3 -I <HOME>/../agy-bin/hook/agy_hook.py <calls root>` (both paths passed in the scenario) with the hook input of `specs/tasks/guard-agy-hook.md`, `conversationId` and `rootConversationId` set to the session id. On deny it reports the call `failed` with the reason. On allow, for `run_command`, `write_file` and `edit_file` it sends `session/request_permission` with `allow_once` and `reject_once` and follows the answer, then reports `pending`, `in_progress`, `completed`.
- It handles `session/cancel` and exits on end of input.

`.claude/skills/sssf/tests/test_agent_agy.py` (new). Config from the shipped `.claude/skills/sssf/templates/sssf.config.yaml` with one agent switched to `agy`, never a test-only config. `HOME` is a temp folder with a profile and an empty sign-in file. `agentsh_guard.start` is replaced by a stand-in that records its arguments and starts the command with `guard_run.LOCAL.start(..., stdin=True)`; the guard passed is a `LocalGuard(mode="agentsh", ...)`. Refusal rows run the driver under the real `agents._event_forwarder` with a recording run stub. One test per row:

| Scenario | Result |
|---|---|
| A turn with text and usage | text, tokens, cost 0, context numbers and session id as sent |
| The system prompt and prompt | the first `session/prompt` has the system prompt block first, then the prompt |
| A model and level the session offers | the set calls name them |
| A model the session doesn't offer | `RuntimeError` listing the offered models |
| `thinking: max` on a session without `max` | `RuntimeError` listing the offered levels |
| No binary; a binary with the wrong sha256 | `AgyNotInstalled`, "run `just agy-install`"; the stand-in start was never called |
| No sign-in file | `AgyNotSignedIn`, "run `just agy-login`"; no start; the file is never opened (a sign-in file with mode 000 still passes) |
| `authenticate` errors | `AgyNotSignedIn` |
| A hook deny | one `rule_refused` event with the reason; the tally is 1 |
| Three hook denies | `RuleBreach` with `refusals == 3` on the third |
| A secret-file deny (a `read_file` of `.env`, and a command the built-in rule refuses) | `rule_refused` written, tally 0 |
| A permission request the judge allows, and one it rejects | `allow_once`, `reject_once`; the reject with no hook deny counts once |
| A hook deny followed by a reject for the same call | counted once |
| A tool call reported with no hook call | `AgyHookMissed` on that call |
| A tool call the hook denied, reported `completed` | `AgyDeniedCallRan` |
| An allowed command that a forbid rule matches | `RuleBreach` from the forwarder |
| `refusal` with `RESOURCE_EXHAUSTED (code 429)` | `AgyQuotaStop`, an `account.RateLimitStop`; `agy` started once |
| A client method SSSF doesn't serve | the fake's log shows a JSON-RPC error; the turn ends normally |
| The fake goes silent | `silence.SilentStop`, with a short `max_silence_seconds` |
| Every ending above | no process of the call is alive, `<calls root>/<session id>` is gone |
| The environment | `HOME` is the profile, `AGY_CLI_DISABLE_AUTO_UPDATE=true`, the four git variables; no `ANTHROPIC_*`, `OPENAI_*`, `GEMINI_*`, `GOOGLE_*` the parent had, even one `agent_env` names |
| The command | the stand-in got harness `agy`, `stdin=True`, and `[<binary>, "acp", "--disable-telemetry", "--log-file", ...]` |
| A guard with mode `none`, or a tree that isn't `LOCAL` | `AgyRefused`, no start |

`.claude/skills/sssf/tests/test_agy_wiring.py` (new):
- a roster with an `agy` agent validates
- validation refuses `max_call_cost`, `harness_engineering`, an unknown `thinking` (`off`, `minimal`), and an unknown `tools` name, each naming the agent
- `check_run` refuses `local_guard: none` and each of `openshell`, `vercel`, `e2b`, naming the setting; `sandbox.check_roster` refuses the same three
- visibility, with `agent_agy.GH` pointed at a script named `fake-gh`: `PRIVATE`, `INTERNAL`, a non-zero exit and non-JSON output stop the run; `PUBLIC` passes; the stand-in ran once. **No test runs a program named `gh`, stand-in or not**: agentsh refuses each one and the refusals stop the build (run 67608ff9).
- `agents.refuse_agy` refuses a config whose named agents include `agy` and passes one without
- a mixed roster of `pi`, `claude_code` and `agy`: `_interface` returns `agent_pi`, `agent_cc`, `agent_agy`
- `trial.provider` gives `google-antigravity`; `trial.coding_agent` labels a mixed roster
- `install.py`'s roster detection and `make_config.py` run on a config naming `agy`
- `agentsh_guard.policy_text` for `claude_code` and `pi`: the same bytes with and without an `agy` agent in the roster
- `guard_run.LOCAL.start` without `stdin` still gives the child `DEVNULL`

Existing tests to edit:
- `.claude/skills/sssf/tests/test_guard_imports.py`: `agent_agy` in `GUARD`; `WIRING["agent_agy"] = {"account", "session_files", "silence"}`; update the docstring's list.
- `.claude/skills/sssf/tests/test_guard_import_plants.py`: add `agent_agy` wherever it lists the harness modules.
- `.claude/skills/sssf/tests/test_agy_guard.py`: cases for `Verdict.builtin` (secret read, built-in command rule, repo rule, both rules matching) and `tool_problems`.
- Any existing test that pins the `coding_agent` Literal, `RULE_EVENT_TYPES`, `kill.BINARIES` or `trial.CODING_AGENTS` (look in `test_rosters.py`, `test_kill.py`, `test_trial.py`, `test_local_guard_names.py`).

### 9. Docs

- `.claude/skills/sssf/references/config.md`:
  - `agents[]` table: `coding_agent` takes `agy`
  - "Thinking levels" and "Model resolution": the `agy` rows
  - `max_run_cost` and `max_call_cost` rows: `agy` calls cost $0 and `max_call_cost` fails validation
  - "Tools": the `agy` mapping and that an unmapped name fails validation
  - the "`agy` agents under agentsh" paragraph: drop "no roster can select it"; say calls stop at the binary check until `just agy-install` ships
  - a new section `## Antigravity (coding_agent: agy)` after the Claude Code one: public repos only, host under agentsh only, per-roster check, the pinned version, the profile and sign-in, one process and session per call, the system prompt as the first block, refusals and the first-missed-verdict stop, quota stops, what validation refuses, no guard-change chain
- `docs/designs/agy-driver.md`: status line and step 3b1 say it is built by guard run 5140431d; decision 7 says the roster's `model` is the session's `model` option value and `thinking` its `thought_level` value.
- `docs/research/antigravity-acp.md`, section 7: the set method's params as this run assumes them, marked unconfirmed until the smoke test.
- Docstrings: `agents._event_forwarder`, `agents._interface`, `agentsh_guard.start`, `guard_run.Local.start`, `agy_guard`'s module docstring, `install.py`'s and `make_config.py`'s usage text only if behaviour changed.
- No CHANGELOG exists. `README.md` doesn't mention coding agents by list; leave it.
- For the documenter: the `app_docs/` write-ups of the agy policy and the agy hook say nothing calls them and no roster can select `agy`. Both are out of date after this run. Don't edit them in the build.

## Verification

Run from `.claude/skills/sssf`, with the packages the repo's own quality check adds (bare `uv run pytest` can't start here: pytest isn't a project dependency). Run only these files, never the whole suite:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_agy.py tests/test_agy_wiring.py tests/test_agy_guard.py tests/test_agy_guard_review.py tests/test_agy_hook.py tests/test_agent_cc.py tests/test_agent_pi.py tests/test_agentsh_guard.py tests/test_factory_files.py tests/test_factory_holes.py tests/test_factory_overlap.py tests/test_guard_imports.py tests/test_guard_import_plants.py tests/test_rules.py tests/test_rosters.py tests/test_trial.py tests/test_kill.py tests/test_sandbox.py tests/test_stops.py tests/test_local_guard_names.py -m 'not pushes and not host_only' -q -p no:cacheprovider
```

Then, from the repo root, `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider` (the chain's own tests; they must pass unchanged).

Check by hand before reporting:
- `git diff main -- .claude/skills/sssf/templates/adws/adw_modules/agent_cc.py .claude/skills/sssf/templates/adws/adw_modules/agent_pi.py` is empty.
- In `agentsh_guard.py` the diff touches only `start` and `AgentshProcess.__init__`.
- `grep -rn '"gh"' .claude/skills/sssf/tests/test_agent_agy.py .claude/skills/sssf/tests/test_agy_wiring.py` finds nothing, and no test puts a file named `gh` on `PATH`.
- No test reaches Google or runs a real `antigravity`.

## Out of scope

Old or deliberate holes; a reviewer files them as such.

- Run 3b2: `just agy-install`, `just agy-login`, `just agy-smoke`, the dashboard's token counts, and everything the smoke test must find out: the set-option method and params, the write and edit argument shapes, `edit_file(*)` in `permissions.ask`, `read_url`'s shape, the run without `www.googleapis.com`, two calls in parallel (decision 26), renames onto `.agents` and the profile's `settings.json`, `${HOME}` under the profile, whether `.agent/` or a workspace `.gemini/` is read, duplicate JSON keys.
- Whether the real `agy`'s `tool_call` args equal its hook args key for key (for example `toolSummary`). The driver matches them exactly and stops on a mismatch. The smoke test settles it.
- `session/load`: each call starts fresh.
- A check of `.agents/` against the run's snapshot before each `agy` call (decision 5). The brief doesn't ask for it; `permissions.FACTORY_FILES` and the `agy` policy's write deny are what hold today.
- A read or web search during a broken relay runs before the driver stops the run.
- The reset time isn't parsed out of a quota error; the message carries the text.
- The other points of `docs/open.md` rows 62 and 63.
- A Claude Code subscription call still counts toward `max_run_cost`, as at the baseline.
- **A planted hook record gets round the missing-verdict check.** A hook record isn't proof `agy` made the call. Any process in the wrap can connect to the call's `hook.sock` and ask the judge about a call it means to make later, which leaves an allow record with that name and args. If it then stops the relay (`pkill -STOP`), `agy` runs the real call with no hook, the driver binds it to the planted record, and the first-missed-verdict stop doesn't fire. The planted call still had to pass the judge, so what gets through is a call the judge would have allowed; what is lost is the proof that the hook ran. Commands, writes and edits still meet the permission-request judge. agentsh is the layer under it.
- **`agy`'s runtime state stays writable by the agent's own commands** (`AGY_WRITE`: the profile's `.gemini/antigravity-cli/**` and `.config/antigravity/**`), as `references/config.md` records under the `agy` policy's known limits. `write_profile` rewrites `hooks.json` and `settings.json` before each call, not during one.
- **A hard link to the relay made during a call.** `check_hook` runs before the call only. agentsh judges a path, not an inode, so a hard link at an allowed path gets round a write-deny, and a relay changed through one runs as the hook until the next call's `check_hook`.
- **A symlink swapped after the judge's verdict** names a different file when `agy` opens it. Nothing in this run catches it, and with no `.agents/` snapshot check (above) a write that lands in `.agents/` this way is found only by `permissions.FACTORY_FILES` after the call.

## For the engineer

These paths are protected and outside the builder's `writes`. None of the builder's tests depends on them.

1. **`adws/adw_guard_change.py`** (decision 12): after `agents.validate(cfg, REQUIRED_AGENTS)` in `main`, add `agents.refuse_agy(cfg, REQUIRED_AGENTS, "the guard-change chain")`. It needs the restamped `adws/adw_modules/agents.py`. Add a test to **`adws/tests/test_guard_change.py`**: a config whose `guard_builder` is `coding_agent: agy` makes `main` exit before any branch check, naming the agent. Until then the hub's guard-change chain doesn't refuse `agy`; the helper and its test ship in this run.
2. After the merge and the restamp: add `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py` (with its `agent_agy`, `agent_agy/` and `agent_agy.*` forms), `.claude/skills/sssf/tests/test_agent_agy.py`, `.claude/skills/sssf/tests/test_agy_wiring.py` and `.claude/skills/sssf/tests/fixtures/fake_agy.py` to the hub's `protected_files`, the guard builder's `writes`, `adws/tests/test_guard_paths.py` and `CLAUDE.md`'s guard list.
3. **The subscription mark.** The brief assumed Claude Code's subscription calls carry one. They don't at `43b80b0`, and a Claude Code subscription call counts toward `max_run_cost` at its list price. This run adds no mark: an `agy` call costs 0, so `max_run_cost` doesn't count it. Decide whether the trace should mark subscription use for either harness; 3b2's dashboard work is where it would show.
4. **The per-roster run-start check** (design choice 6): a roster with an unused `agy` agent is refused on a private repo or without agentsh. Say if you want it per required agent instead; that needs the chains to pass their agent names to `session.ensure`.
5. `docs/open.md`: record that 3b1 assumes `session/set_config_option` with `configId` and `value`, for the smoke test to confirm.
