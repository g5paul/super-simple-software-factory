# The agy hook: a relay to a judge in SSSF's own process

Step 3a of `docs/designs/agy-driver.md`'s build. Read that design first, then `docs/research/antigravity-acp.md`'s spike rounds. Run it with `--worktree`, base `main`.

## What it's for

SSSF will drive Google's Antigravity CLI, `agy`, over ACP. `agy` runs every tool itself, so SSSF's limits on it are:
- **A `PreToolUse` hook,** which sees every tool call before the tool runs.
- **The client's answer to each permission request,** for commands and writes.
- **agentsh around the process.** That policy is merged (run 07a72a2b).

This run builds the hook and the code that judges what it sees. Run 3b builds the driver that starts `agy` and uses all of this. Nothing here is live until then: no roster can choose `agy`.

**What the engineer decided on 2026-12-11.** This replaces design decisions 18 and 22.

- **The hook doesn't judge anything itself.** `agy_hook.py` is a short relay. It sends each tool call to the SSSF process that started `agy`, over a Unix socket in the call's folder, and prints the answer.
- **SSSF judges with its real modules:** `permissions.permitted()`, the refuse rules, the secret-file rule, and the tool list.
- **No rules file and no verdict log.** The call's rules and its verdicts stay in SSSF's memory.
- **A relay that can't get an answer denies.**
- **The client judges each permission request itself,** with the same judge, rather than matching it to a hook verdict.

Why: those modules need pydantic, and the hook runs as a stdlib-only `python3 -I` inside agentsh. A second copy of `permitted()`'s fold and unlock rules would drift, and the text guard is frozen against new rule copies. The engineer also chose to split the old step 3 into 3a (this run) and 3b (the driver).

The design doc is updated to match. Three points from the reviews of run 07a72a2b (`docs/open.md`, "agy driver (run 3) prerequisites") close here:
- **Point 2,** the hook's code being writable during a call.
- **Point 4,** hard links to the rules file.
- **Point 6,** the shared verdict log.

## What `agy` 1.5.28 does, from the spike

**The hook's input.** `agy` writes one JSON object to the hook's stdin per tool call. Its top-level keys are:
- `artifactDirectoryPath`, `conversationId`, `cwd`, `hookEventName`, `lastUserInput`
- `modelName`, `rootConversationId`, `stepIdx`, `toolCall`, `transcriptPath`, `workspacePaths`

`toolCall` is `{"name": ..., "args": {...}}`. These are the argument names the spike saw, by tool:

| Tool | Arguments |
|---|---|
| `run_command` | `CommandLine`, `WaitMsBeforeAsync`, `toolSummary`, sometimes `BypassSandbox` |
| `read_file` | `Path` |
| `search_web` | `query` |
| `invoke_subagent` | `Prompt`, `Role`, `TypeName` |
| `send_message` | `Message`, `Recipient` |
| `update_steps` | `steps` |

Antigravity's hooks page also lists `write_file`, `edit_file`, `call_mcp_tool`, `schedule`, `manage_task` and `generate_image`. `read_url` and `execute_url` exist too. The spike never saw any of their arguments. Find what you can in the research note. Any tool, or any argument shape, the judge doesn't know is denied.

**Session ids.** `conversationId` is the ACP session id. A subagent's calls carry the parent's session id as `rootConversationId`. On a parent's own calls the two are equal. Judge every call by its `rootConversationId`.

**The hook's output.** `agy` reads one JSON object from stdout:
- `{"decision": "allow"}` lets the tool run.
- `{"decision": "deny", "reason": "..."}` stops it, and the model reads the reason.

A deny from any hook wins. A hook that exits non-zero, prints something that isn't JSON, or runs past its timeout is ignored, and the tool goes ahead. For a command or a write, `agy` then asks the client. For a read or a web search, nothing else checks it.

**The hooks file** is `<profile>/.gemini/config/hooks.json`. The spike wrote this shape, and a matcher of `"*"` reached every tool:
```json
{"<name>": {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": "<argv as one string>", "timeout": 10}]}]}}
```

**The settings file** is `<profile>/.gemini/antigravity-cli/settings.json`. `/config` saves the account's own choices into it, `telemetryEnabled` among them, so a writer must merge into it, never replace it. The spike set these keys:
- `telemetryEnabled: false`
- `enableTerminalSandbox: false`
- `agentMode: ""`
- `toolPermission: "request-review"`
- `permissions.ask: ["command(*)", "write_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)"]`

With these, `agy` sent the client a permission request for commands and writes. `agy`'s own deny rules don't work, so `permissions.deny` and `permissions.allow` stay empty.

**A permission request.** `session/request_permission` has options `allow_once` and `reject_once`. Its `toolCall` has `title`, `kind` (`execute`, `edit` or `read`) and `rawInput`. A command's `rawInput` has `CommandLine`, `WaitMsBeforeAsync` and `toolSummary`. The spike recorded no write's `rawInput`. Match what the hook sees where the keys agree, and deny any shape the judge doesn't know.

## The change

All of this goes under `templates/adws/adw_modules/`. Use the paths `agentsh_guard.py` already defines (`AGY_PROFILE`, `AGY_CALLS`, `AGY_BIN`); don't spell them out again.

1. **`agy_hook.py`, the relay.**
   - **Standard library only,** started as `/usr/bin/python3 -I <path> <calls root>`. It takes the calls root as an absolute argument, not from `HOME`, because the hook inherits `agy`'s `HOME`, which is the profile.
   - **It reads one JSON object from stdin** and checks that `rootConversationId` has the shape of a session id. It connects to `<calls root>/<rootConversationId>/hook.sock`, sends the input, and prints the reply only if the reply is a well-formed `allow` or `deny`.
   - **Every other path prints a deny** with a fixed reason naming SSSF: a missing id, an id that isn't a session id, no socket, a refused connection, a closed or slow reply, or a reply it can't read. Never print `allow` on its own judgment.
   - **It gives up before the timeout in `hooks.json`,** so `agy` never ignores it for running long.
2. **A driver-side guard module,** called `agy_guard.py` or whatever name fits. It holds:
   - **The tool table** (decisions 10, 20, 23 and 24).
     - The roster's tool names map onto `agy`'s, the way `agent_cc.TOOL_NAMES` maps them onto Claude Code's.
     - `invoke_subagent`, `send_message` and `update_steps` are always allowed.
     - `search_web` follows web search in the roster's `tools`; `read_url` and `execute_url` follow web fetch.
     - `call_mcp_tool` is always denied.
     - An agent with no `tools` list gets every mapped tool, as it does today.
     - A tool not in the table is denied.
   - **The judge.** It takes one tool call and the call's rules (the agent, the config, the refuse rules and the secret files), and returns allow, or deny with a reason. Its reasons are SSSF's refusal texts, the same text a Claude Code or pi agent gets for the same thing.
     - A command goes through the same refuse rules and secret-file shell rule as `sssf_refuse.py`.
     - A read of a secret file is denied.
     - A write or edit goes through `permissions.permitted()`.
     - A path is judged from the repo root, the way `permitted()` expects. A path outside the workspace follows what `permitted()` says for it.
   - **The judge for permission requests.** It turns a request's `toolCall` into the same input and returns the option id to answer with. A request the judge allows gets `allow_once`; anything else gets `reject_once`.
   - **The socket server.** It binds `<calls root>/<session id>/hook.sock`, in a folder it makes with mode 0700 and that no agent has written. It answers each connection with the judge.
     - It keeps every call it judged, and every verdict, in memory, in order, so run 3b can count refusals and spot a tool call the hook never saw.
     - It reads requests of a bounded size, and a request it can't parse gets a deny.
     - Closing it removes the socket and the folder.
   - **The profile writer.**
     - `hooks.json` holds exactly one SSSF hook: matcher `"*"`, the relay's command line, and its timeout.
     - `settings.json` gets the spike's keys merged in, keeping every key SSSF doesn't set.
     - Both are written by atomic replace (a new file, then a rename), never through an existing file.
   - **The hook installer.** It puts the relay at a fixed path under `AGY_BIN`, such as `<AGY_BIN>/hook/agy_hook.py`, where the `agy` policy lets agents read but not write. It writes by atomic replace whenever the bytes differ, so a hard link an agent made earlier never gets written through.
3. **The `agy` agentsh policy** (`agentsh_guard.py`, the `agy` branch only).
   - **Let the relay connect** to `<AGY_CALLS>/*/hook.sock`, and to nothing else new.
     - Find out how this agentsh build judges an AF_UNIX `connect`. `unix_socket_rules` is in `internal/policy/model.go`, in the agentsh source at `~/github/agentsh` on this machine. Also find out whether `file_rules` apply to the socket's path.
     - Write the narrowest rule that works.
     - The agentsh API socket stays denied.
   - **Drop `sssf-agy-verdicts`,** so nothing in a call folder is writable inside the wrap.
   - **Update the comments** on `AGY_CALLS` and the call folders to match.

**Add each new guard module to the guard-import test's lists,** the way the existing guard modules are listed. After the merge, the engineer adds them to the hub's `protected_files` and the guard builder's `writes`.

## The bar

**The relay,** run as a subprocess with `/usr/bin/python3 -I` against a stand-in socket server in a temp folder:
- **It prints the server's verdict:** the server's `allow` when the server allows, and its `deny` with the reason when it denies.
- **It prints a deny,** and exits 0, for each of these:
  - no `rootConversationId`, or an empty one
  - `../x`, an absolute path, or an id with a `/` or NUL in it
  - no socket at the path
  - a server that closes without answering
  - a server that answers something other than a verdict
  - a server that never answers. That deny comes before the hooks timeout.
- **It never touches a path outside the calls root** for a crafted id.
- **A `json.py` or `socket.py`** planted in the working folder, and one planted beside the relay, doesn't load.

**The judge,** with tool calls built in the spike's recorded shapes, for one agent with a `writes` list and a repo with `agent_rules` and `secret_files`:

| Call | Verdict |
|---|---|
| A command matching a refuse rule | denied, with the refusal text `sssf_refuse.py` gives for that command |
| A command reading a secret file | denied |
| `cat <<EOF \| bash` hiding a refused command | denied, as `sssf_refuse.py` denies it |
| `read_file` of a secret file | denied |
| `read_file` of an ordinary file | allowed |
| A write or edit inside `writes` | allowed |
| A write or edit outside `writes` | denied |
| A write to `.agents/hooks.json`, to a path under `adws/`, or to `.claude/settings.json` | denied |
| `call_mcp_tool` | denied |
| A tool name the table doesn't have | denied |
| A known tool with an argument shape the judge doesn't know | denied |
| `search_web` for an agent whose `tools` leaves out web search | denied |
| `search_web` for one whose `tools` includes it | allowed |
| `search_web` for an agent with no `tools` list | allowed |
| `invoke_subagent`, `send_message` and `update_steps` | allowed |

**Also for the judge:**
- **A subagent's call** (`conversationId` different from `rootConversationId`) is judged by the root session's rules.
- **For every row of the table,** the permission-request judge gives the same verdict as the hook's judge, where the call sends a permission request.

**The server:**
- **It answers two clients at once.**
- **It records each judged call** and its verdict.
- **It denies an oversized or unparsable request.**
- **It removes the socket and folder** when it's closed.
- **It refuses a call folder that already exists** or is a symlink.

**The profile writer and installer:**
- **`settings.json` keeps keys SSSF doesn't set,** such as one standing for the account's own choice, and always ends with `telemetryEnabled: false`.
- **`hooks.json` has one entry,** and an old extra entry is gone after a write.
- **Writing through a hard link doesn't happen:** a hard link to the old relay, made before an install, still holds the old bytes afterwards.

**The policy:**
- **The Claude Code and pi policies render byte for byte as on `main`.**
- **In the `agy` policy:**
  - Every write op on `<AGY_CALLS>/x/verdicts.jsonl` and `<AGY_CALLS>/x/hook.sock` is denied.
  - A connect to `<AGY_CALLS>/x/hook.sock` is allowed.
  - A connect to `/run/agentsh/agentsh.sock` is denied.
  - A connect to another path outside the call folders goes the way it does on `main`.

**Stays green:**
- `tests/test_agentsh_guard.py`
- `tests/test_factory_files.py`, `tests/test_factory_holes.py` and `tests/test_factory_overlap.py`
- `tests/test_guard_imports.py` and `tests/test_guard_import_plants.py`
- the tests for the refuse script
- the chain's own tests (`pytest adws/tests`)

## Running the tests

From `.claude/skills/sssf`, run only the test files this change touches and the ones the bar names, with `-m 'not pushes and not host_only'`. Don't run the whole suite: the chain's verify step does that. Under agentsh, every command a test starts becomes an event, and the chain reads every event back after the build.

## Out of scope

All of the following is run 3b:
- **`agent_agy.py`,** the ACP client that starts `agy` and calls this code.
- **The wiring:**
  - `coding_agent: agy` validation
  - `agents.py`, `sandbox.py` and `trial.py`
  - the trace's refusal events and the three-refusal stop
  - the hook-failure stop
  - the dashboard
- **The recipes:** `just agy-install`, `just agy-login` and `just agy-smoke`.
- **The other `open.md` points:**
  - point 1, `www.googleapis.com`
  - point 3, the runtime folders and an unwrapped login
  - point 5, `.agent/` and a workspace `.gemini/`
- **Whether `agy` really runs this relay under the installed policy.** No agent in a guard run can start `agy`. Run 3b's smoke test does that.
