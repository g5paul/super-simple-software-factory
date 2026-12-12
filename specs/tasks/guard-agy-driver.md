# The agy driver: SSSF starts agy over ACP

Step 3b1 of `docs/designs/agy-driver.md`'s build. Read that design first, then `docs/research/antigravity-acp.md`'s spike rounds and `specs/tasks/guard-agy-hook.md`, the brief for the hook this run uses. Run it with `--worktree`, base `main`.

## What it's for

Run 3a built the hook relay, the judge, the socket server, the profile writer and the hook installer (`agy_guard.py`, `agy_hook.py`). Nothing calls them yet. This run builds the driver that starts `agy` for an agent call and the wiring that lets a roster choose `coding_agent: agy`.

**Step 3b is two runs.**
- **3b1, this run:** the driver and the wiring, all of it tested against a fake `agy`.
- **3b2, next:** `just agy-install`, `just agy-login`, `just agy-smoke` and the dashboard. Those are the parts that need the real binary and the engineer's quota.

After this run a roster can name `agy`, but every call stops at the binary check until `just agy-install` exists. That's the intended state between the two runs.

## What `agy` 1.5.28 does over ACP, from the spike

Recordings are in sssf-sandbox under `spikes/agy_acp/results/`. The builder can't read them; what matters is copied here.

**Starting it.** The spike ran `antigravity acp --disable-telemetry --log-file <file>` with this environment and nothing else:
- `HOME` = the profile
- `PATH=/usr/local/bin:/usr/bin:/bin`, plus `LANG` and `TERM`
- `SSH_CONNECTION=127.0.0.1 1 127.0.0.1 22` and `AGY_ACP_FORCE_FILE_STORAGE=1`, which keep the sign-in in a file instead of the OS keyring
- `AGY_CLI_DISABLE_AUTO_UPDATE=true`

**The session, in order.** JSON-RPC 2.0, one object per line, on stdin and stdout.
1. `initialize` with `protocolVersion: 1`, `clientCapabilities` and `clientInfo`. The result has `agentInfo` (`{"name": "Antigravity ACP Server", "version": "1.5.28"}`) and `authMethods`, whose ids include `oauth-personal`.
2. `authenticate` with `{"methodId": "oauth-personal"}`. With a sign-in on file it returns at once.
3. `session/new` with `{"cwd": <repo>, "mcpServers": []}`. The result has `sessionId`, `models`, `modes` and `configOptions`. The config options the spike's account got:
   - `model`: `gemini-4-neon` (current), `gemini-4-carbon`, `gemini-4-hydrogen`, `gemini-pro-orchestrator-neon`, `gemini-pro-orchestrator`, `gemini-pro-orchestrator-argon`, `claude-opus-5-5`, `claude-sonnet-5-5`
   - `thought_level`: `low`, `medium`, `high` (current), `xhigh`. No `max` on this account.
   - `mode`: `default`, `accept-edits`, `auto`, `plan`

   `models.availableModels` separately lists ids that join model and level, such as `gemini-4-neon-high`. The research note says the binary handles `session/set_model` and `session/set_config_option`.
4. `session/prompt` with `{"sessionId": ..., "prompt": [{"type": "text", "text": ...}]}`. Its result comes when the turn ends: `{"stopReason": "end_turn", "usage": {"inputTokens", "outputTokens", "cachedReadTokens", "cachedWriteTokens", "thoughtTokens", "totalTokens"}}`.
5. `session/cancel` (a notification) stops a turn.

**What `agy` sends during a turn.** `session/update` notifications, by `update.sessionUpdate`:
- `agent_message_chunk` and `agent_thought_chunk`: `content.text`
- `tool_call` and `tool_call_update`: `toolCallId`, `name`, `args`, `status` (`pending`, `in_progress`, `completed`, `failed`), `kind`, `title`, `rawInput`
- `usage_update`: `used` and `size`, the context window
- `available_commands_update` and `session_info_update`, which the driver can ignore

**Requests `agy` sends the client.** `session/request_permission` (3a's judge answers it). The spike also served `fs/read_text_file`. Any other method gets a JSON-RPC error.

**Quota.** The research note (section "When the quota runs out") says a weekly or spend-cap error ends the turn with stop reason `refusal` and a message like `RESOURCE_EXHAUSTED (code 429): Individual quota reached...`. No real quota error was recorded.

**The sign-in file** is `<profile>/.gemini/antigravity-cli/antigravity-oauth-token`. Check that it exists. Never open it.

## The change

Code goes under `templates/adws/adw_modules/` unless a path says otherwise.

1. **`agent_agy.py`, the driver.** It has the same contract as `agent_pi.run(request, on_event, on_spawn, on_exit) -> AgentResult` and `HARNESS = "agy"`.
   - **Before it starts `agy`:**
     - The binary at `<AGY_BIN>/1.5.28/antigravity` exists and its sha256 is `ac7c7ffdd49aad6a38cf7c71177782c29d2e8d6d7c7508951ba8674cca3dfb16`. Otherwise the call stops with "run `just agy-install`". Put the version and checksum in `agy_guard.py`, beside the paths.
     - The sign-in file exists (decision 14). Otherwise the call stops with "run `just agy-login`".
     - `install_hook` and `check_hook` put the relay in place, and `write_profile` writes `hooks.json` and merges `settings.json`.
   - **The process.** One `agy acp` process and one new session per call (decision 13). It starts through `agentsh_guard.start(tree, HARNESS, cmd, ...)`, so it runs under the `sssf-<repo>-agy` policy, with the environment above.
     - Add the agent environment SSSF already gives pi agents (`request.agent_env`), with no API keys.
     - `HOME` is the profile, so git reads no `~/.gitconfig`. Give `agy`'s commands the same git identity a pi agent's commands get, set explicitly in the environment.
     - Use `on_spawn` and `on_exit` as `agent_pi` does, and the same silence watchdog (`request.max_silence_seconds`).
     - Ending a call, on success or not, cancels the turn, ends the process group, and closes the hook server.
   - **The session.**
     - `initialize` declares no `fs` and no `terminal` capability, so `agy` reads and runs everything itself, under the hook and agentsh.
     - Then `authenticate` with `oauth-personal`. An error or a slow answer stops the call with "run `just agy-login`".
     - Start `agy_guard.HookServer` for the session id before the first prompt.
   - **Model and thinking** (decision 7).
     - Set the model with the session's `model` config option, and the thinking level with `thought_level`: `low`, `medium`, `high` and `xhigh` as written, `max` as `max`.
     - A model or a level the session doesn't offer fails the call, and the error lists what the session offered.
     - Find the exact set method and its params in the research note. The fake agent checks them, and 3b2's smoke test confirms them against the real `agy`.
   - **The prompt** (decision 25). The first `session/prompt` sends the system prompt as the first text block and the prompt as the second.
   - **Permission requests** are answered with `HookServer.permission(params)`.
   - **Tool calls without a verdict.** Each tool call `agy` reports with status `in_progress` or `completed` must match an earlier hook record for the same tool name and args.
     - If one doesn't match, the run stops with a named error. That happens on the first missing verdict, not the second as decision 22 said: `docs/open.md` row 63 point 2 records that a relay stopped with `pkill -STOP` loses verdicts. Decision 22 in the design says so now.
     - A tool call reported `completed` whose hook verdict was deny also stops the run.
   - **Refusals** (decision 19).
     - Each hook deny writes the trace's `rule_refused` event with the deny's reason and adds to `request.refusal_tally`, so three refusals stop the run as they do for Claude Code and pi.
     - A permission-request reject with no earlier hook deny for that call counts too. One call is never counted twice.
     - A deny by the built-in secret-file rule doesn't count, as in `agents._event_forwarder`. If the judge's `Verdict` can't tell you which rule denied, add that to it.
   - **The trace.**
     - Each tool call goes to `on_event` as a tool call event with its args and result, read by the forwarder's rule reads the same way as pi's and Claude Code's. A forbid rule therefore stops an `agy` run too.
     - Add `agy`'s event types to the forwarder's per-harness reads.
   - **The result.**
     - The text is the agent's message chunks.
     - Usage maps onto `UsageBreakdown`: input, output, cache read and cache write, with thought tokens as reasoning.
     - `cost` is 0 and `models` is the model.
     - `context_tokens` and `context_window` come from the last `usage_update`.
     - `session_id` is the ACP session id.
     - Mark the call as subscription use, the way Claude Code's subscription calls are marked, so `max_run_cost` doesn't count it (decision 8).
   - **Stops.**
     - A turn ending in `refusal`, or an error, whose text has `429`, `RESOURCE_EXHAUSTED` or "quota" (any case) raises `account.RateLimitStop`, or a subclass, with no retry (decision 9).
     - An authentication error stops with "run `just agy-login`".
     - Other errors fail the call as they do for pi.
2. **The wiring.**
   - **`guard_types.py`:** both `coding_agent` Literals gain `"agy"`.
   - **`agents.py`:**
     - `_interface` picks `agent_agy` for `agy`.
     - `validate()` refuses these on an `agy` agent: `max_call_cost`, `extensions`, `harness_engineering`, a `thinking` value outside low to max, and a `tools` entry `agy_guard` can't map.
   - **The run start.** Before the first `agy` call of a run:
     - The run is `sandbox: none` with `local_guard: agentsh` (decision 2). Any other setting stops it, before any agent starts, with a message naming the setting.
     - `gh repo view --json visibility` on the repo's origin reports `PUBLIC` (decision 1). A private or internal repo stops the run, and so does a failure to read the visibility. Ask once per run.
     - Hold the program's name in a module constant (`GH = "gh"`), so tests can point it at a stand-in with another name. See "Running the tests" for why.
   - **The sandboxes.** `sandbox.py` and `sandbox_remote.py` refuse a roster with an `agy` agent under OpenShell, Vercel or E2B, with the decision 2 message.
   - **`trial.py`.** Handle `agy` wherever it branches on `coding_agent`. Its provider is `google-antigravity`.
   - **The guard-change chain** (`adws/adw_guard_change.py`, decision 12) refuses to start if any agent it uses has `coding_agent: agy`.
   - **`scripts/install.py` and `scripts/make_config.py`** keep working when a roster names `agy`. No `agy` roster template in this run.

Add `agent_agy.py` to the guard-import test's lists. After the merge, the engineer adds it to the hub's `protected_files`, the guard builder's `writes`, `adws/tests/test_guard_paths.py` and CLAUDE.md's guard list.

## The fake agent

A stdlib Python script under `tests/fixtures/` (decision 21), started in place of the binary. It speaks the spike's messages above, and a scenario argument or file tells it what to do in a turn. For a tool call it runs the real relay (`/usr/bin/python3 -I <hook> <calls root>`) with the hook input shape from 3a's brief. It follows the relay's verdict, sends `session/request_permission` for a command or a write, and then reports the tool call. The binary check and the agentsh wrap are seams the tests can replace. The driver's code paths around them stay the ones a real call takes.

## The bar

**The driver, against the fake agent:**

| Scenario | Result |
|---|---|
| A turn with text and usage | `AgentResult` text, tokens, cost 0, context numbers and session id as sent |
| The system prompt and prompt | the first `session/prompt` has the system prompt first, then the prompt |
| A model and level the session offers | the set call names them |
| A model the session doesn't offer | the call fails; the error lists the offered models |
| `thinking: max` on a session without `max` | the call fails; the error lists the offered levels |
| No binary, or a binary with the wrong sha256 | stops with "run `just agy-install`"; no process starts |
| No sign-in file | stops with "run `just agy-login`"; no process starts |
| `authenticate` errors | stops with "run `just agy-login`" |
| A hook deny | a `rule_refused` event with the reason; the tally goes up by one |
| Three hook denies | the run stops on the third, as for pi |
| A secret-file deny | refused, and not counted |
| A permission request the judge allows, and one it rejects | `allow_once` and `reject_once` |
| A tool call reported with no hook call | the run stops on that call |
| A tool call the hook denied, reported `completed` | the run stops |
| A turn ending `refusal` with `RESOURCE_EXHAUSTED (code 429)` | `RateLimitStop`, no retry |
| `agy` sends a client method SSSF doesn't serve | a JSON-RPC error goes back; the turn goes on |
| The fake agent goes silent | the watchdog ends it, as for pi |
| Any ending | no process from the call is left, and the call folder and socket are gone |

**Also for the driver:**
- **The environment `agy` sees** has `HOME` = the profile, `AGY_CLI_DISABLE_AUTO_UPDATE=true`, the git identity, and no `ANTHROPIC_*`, `OPENAI_*`, `GEMINI_*` or `GOOGLE_*` key the parent had.
- **The command** goes through `agentsh_guard.start` with harness `agy` when the guard is agentsh.

**The wiring:**
- **A roster with an `agy` agent validates.**
- **Validation refuses,** on an `agy` agent: `max_call_cost`, `extensions`, `harness_engineering`, an unknown `thinking`, and a `tools` name with no `agy` mapping.
- **Run start refuses** `local_guard: none` and each `--sandbox` value. A stand-in for `gh` reporting `PRIVATE`, `INTERNAL`, or an error stops the run. `PUBLIC` lets it through.
- **The guard-change chain refuses** a config whose agents include `agy`.
- **A mixed roster,** one agent each of `pi`, `claude_code` and `agy`, picks the right driver for each.
- **A Claude Code or pi call** is unchanged: same command, same environment, same events.

**Stays green:**
- `tests/test_agy_guard.py`, `tests/test_agy_guard_review.py`, `tests/test_agy_hook.py`
- `tests/test_agent_cc.py`, `tests/test_agent_pi.py`, `tests/test_agentsh_guard.py`
- `tests/test_factory_files.py`, `tests/test_factory_holes.py`, `tests/test_factory_overlap.py`
- `tests/test_guard_imports.py`, `tests/test_guard_import_plants.py`
- the chain's own tests (`pytest adws/tests`)
- The Claude Code and pi agentsh policies render byte for byte as on `main`.

## Running the tests

From `.claude/skills/sssf`, run only the test files this change touches and the ones the bar names, with `-m 'not pushes and not host_only'`. Don't run the whole suite: the chain's verify step does that. Under agentsh, every command a test starts becomes an event, and the chain reads every event back after the build. No test calls Google or the real `agy`.

**Never run a program named `gh` in a test, stand-in or not.** Inside a run, agentsh refuses every exec of a command named `gh` (rule `sssf-no-gh`), and each refusal counts toward the build's stop. Run 67608ff9 ended this way: its tests put a stand-in called `gh` on `PATH`, and the build stopped after 150 refusals. Point the `GH` constant at a stand-in with another name, such as `fake-gh`, and keep the real `gh` out of every test.

## Out of scope

- **Run 3b2:**
  - `just agy-install`, which downloads the pinned tarball and checks it
  - `just agy-login`, which runs wrapped or clears `agy`'s runtime folders first (`open.md` row 62 point 3)
  - `just agy-smoke` and everything it has to find out against the real `agy`: the set-option method, the write and edit argument shapes, `edit_file(*)` in `permissions.ask`, `read_url`'s shape, the run without `www.googleapis.com`, two calls in parallel (decision 26), renames onto `.agents` and the profile's `settings.json`, `${HOME}` under the profile, whether `.agent/` or a workspace `.gemini/` is read, and duplicate JSON keys
  - the dashboard's token counts for `agy` calls
- **`session/load`.** Each call starts fresh, fix rounds included (decision 13).
- **The other `open.md` points** on rows 62 and 63 that this brief doesn't name.
