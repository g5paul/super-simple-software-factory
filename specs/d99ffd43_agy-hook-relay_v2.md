# Plan: the agy hook relay, its judge, and the policy's socket rule (step 3a)

Step 3a of `docs/designs/agy-driver.md`. Brief: `specs/tasks/guard-agy-hook.md`. Nothing here is live: no roster can choose `agy` until run 3b.

All module paths below are under `.claude/skills/sssf/`. The guard builder's `writes` covers them.

This is the second version of the plan. Spec review 1 asked for two changes, and both are made:

- `read_url` and `execute_url` have no known argument shape, so the hook denies every call to them.
- `write_file` and `edit_file` have a closed key set, like every other tool. The list of name fragments is gone.

The review's optional point is taken too: the server has no cap on connections.

## What the planner could not read

The brief asks how this agentsh build judges an AF_UNIX `connect`, from the source at `~/github/agentsh`. The planner ran inside the agentsh wrap, and the policy denies that folder (`ls` and `grep` both returned "Permission denied"). The builder runs in the same wrap and will most likely be denied too. What the planner did establish, without the source:

- **The rule shape.** `/etc/agentsh/policies/agent-default.yaml` (the stock policy, readable) has a top-level `unix_socket_rules` list. Each rule has `name`, `paths`, `operations` (from `connect`, `bind`, `listen`, `sendto`) and `decision`. The installed binary has the YAML tag `unix_socket_rules` and the method `policy.(*Engine).CheckUnixSocket`.
- **Today's behaviour.** Under the hub's Claude Code policy, which has no `unix_socket_rules`, a `bind` and `listen` on a socket in `/tmp` worked and a `connect` to it failed with `EACCES` (probed by the planner on 2026-12-11). `/tmp` is allowed for every file operation (`sssf-temp`), so a `file_rules` allow alone does not let a connect through. `docs/designs/agentsh-local-sandbox.md` records the same on 2026-11-10.
- **Not established.** Three questions stay open, and they go to the engineer (see `## For the engineer`):
  1. Whether ptrace mode consults `unix_socket_rules` at all. The server config has `sandbox.unix_sockets.enabled: false`, and the rules may belong to the wrapper that setting turns off.
  2. What a connect gets when rules exist and none matches.
  3. Whether `file_rules` are also asked about the socket's path, and whether `${HOME}` expands in a socket rule's path.

The plan writes the rule in the stock shape, in a way that fails closed under every answer: if the allow doesn't take effect, the relay can't connect and denies every tool call. Run 3b's smoke test is where it is proved live, as the brief says.

## Threat model

The agent is `agy` and every process it starts, running as the engineer's own user inside the `sssf-<repo>-agy` agentsh wrap. It wants a tool call the roster or the repo's rules forbid to run, or to leave something behind that weakens a later call.

What the agent can do, and this change must hold against:

- **Send any tool call**, with any name and any arguments, from the parent session or a subagent.
- **Craft the hook's input indirectly.** `agy` writes the input, but the model chooses the tool arguments, and `lastUserInput` is text the agent influences.
- **Plant files in the workspace and the working folder**: a `json.py` or `socket.py`, a symlink inside the workspace that points at a protected path, a hard link made earlier to an SSSF file.
- **Read** the calls folder, the profile and `AGY_BIN`.

What this guard can't stop at its level:

- **Any process in the wrap can connect to any call's `hook.sock`.** The policy rule that lets the relay connect lets the agent's own commands connect too, to its own call's socket and to a parallel call's. It can ask the judge about any call (an oracle for the rules, which the refusal texts already reveal), and it can put calls into the in-memory record that `agy` never made. So a call "seen by the hook" in the record is not proof `agy` made it, and an agent can raise its own refusal count. It can also hold connections open, which costs SSSF a thread each for five seconds and no more. It cannot make the judge answer differently: the rules live in SSSF's process.
- **A broken hook fails open in `agy`.** If the relay crashes before it prints, or `agy` skips it, the tool goes ahead. Commands and writes then still meet the permission-request judge. Reads and web searches meet only agentsh.
- **A hard link to the relay, made during a call.** agentsh judges a file operation by its path, so an agent may be able to link `<AGY_BIN>/hook/agy_hook.py` to a workspace path and write through it. Later tool calls in that session would then run the agent's bytes as the hook, inside the same wrap. The installer replaces the file (a new inode) before the next call, and `check_hook` lets run 3b see it after the call. This run can't prevent it mid-call.
- **The permission request carries no tool name**, only `kind`, so the permission judge can't tell `write_file` from `edit_file`. The hook's judge is the name-exact one.
- **The engineer's own user.** SSSF's process, the profile and the calls folder belong to the same user as the agent. Outside the wrap nothing separates them. Run 3b refuses `agy` without agentsh (decision 2).
- **The shapes the spike never saw.** A write's arguments and a URL tool's arguments are unknown. The judge denies what it doesn't know, so a wrong guess costs a working tool, never an unchecked call.

## Baseline

`main` at `df9258b` ("Brief for the agy hook guard run, and the engineer's 2026-12-11 changes to the agy design"). Every finding is judged against that commit. At the baseline:

- No `agy_hook.py` and no `agy_guard.py` exist.
- The `agy` policy has the file rule `sssf-agy-verdicts`, which lets an agent open, read, write and create `<AGY_CALLS>/*/verdicts.jsonl`, and has no `unix_socket_rules`.
- The Claude Code and pi policies have no `unix_socket_rules`.
- No roster can select `agy`, so no `agy` process runs.

## Bar

Against the baseline, the change must:

- Add a relay that prints the judge's verdict, and a deny on every path where it has none. It never prints `allow` on its own judgment and always exits 0.
- Add a judge that uses `sssf_refuse.refusal()`, `permissions.permitted()` and `secret_files` as they are, with no copy of their logic.
- Deny every tool name and every argument shape it doesn't know. Every tool the judge allows has a closed set of argument keys.
- Leave nothing in a call folder that an agent can write inside the wrap.
- Meet every row of the brief's bar. `## Step by step` and `## Verification` list them as tests.

It must never:

- Change a byte of the Claude Code or pi policy text.
- Keep an agent's file: the server refuses a call folder that exists already, and `close()` reports anything in the folder it didn't make.
- Run agent code: the relay starts with `-I` and imports only the standard library, and nothing in SSSF's process imports from a path an agent can write.
- Delete or overwrite an engineer's file: `settings.json` is merged, every write is a new file renamed into place, and a `settings.json` that can't be parsed stops with an error and is left as it is.
- Write through an existing file: a hard link to the old relay or the old `hooks.json` keeps its old bytes.
- Add a rule copy to the text guard, or change `rules.py`, `sssf_refuse.py`, `secret_files.py` or `permissions.py`.

## Design

### The wire format, relay to server

One connection per tool call, on an `AF_UNIX` stream socket.

1. The relay sends the hook's stdin bytes unchanged, then shuts down its write side.
2. The server reads to end of file, up to `MAX_BYTES`, judges, writes one JSON object, and closes.
3. The reply is `{"decision": "allow"}` or `{"decision": "deny", "reason": "<text>"}`.

Constants live in `agy_hook.py` only, and `agy_guard.py` imports them, so there is one definition:

| Name | Value | Why |
|---|---|---|
| `SESSION_ID` | `re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")`, used with `.match` | A UUID fits. No `/`, `.`, NUL or newline can pass |
| `SOCKET_NAME` | `"hook.sock"` | |
| `MAX_BYTES` | `4 * 1024 * 1024` | The input carries `lastUserInput`, which holds the whole first prompt |
| `MAX_REPLY` | `64 * 1024` | |
| `GIVE_UP_SECONDS` | `5` | The relay's whole budget |
| `HOOK_TIMEOUT` | `10` | The `timeout` in `hooks.json`. A test asserts `GIVE_UP_SECONDS < HOOK_TIMEOUT` |
| `NO_VERDICT` | `"SSSF refused this tool call: SSSF's hook got no verdict for it. Nothing ran. Don't try it another way: say in your report that SSSF's agy hook failed."` | The fixed reason for every deny the relay makes itself |

If `agy`'s real session ids don't match `SESSION_ID`, every call is denied. Run 3b's smoke test would show that at once.

### Tool arguments the judge knows

One table in `agy_guard.py`, `ARGS`, maps a tool to `(required keys, optional keys)`. Both sets are closed. A call is an unknown shape, and is denied, when:

- its tool has no entry in `ARGS`,
- its `args` isn't a dict,
- a required key is missing, or
- it has a key in neither set.

`toolSummary` is optional on every tool with an entry: the spike saw it on `run_command`, it is a description the judge ignores, and tolerating it elsewhere changes no verdict.

| Tool | Required | Optional | Source |
|---|---|---|---|
| `run_command` | `CommandLine` (str) | `WaitMsBeforeAsync`, `BypassSandbox`, `toolSummary` | spike |
| `read_file` | `Path` (str, not empty) | `toolSummary` | spike |
| `search_web` | `query` | `toolSummary` | spike |
| `invoke_subagent` | `Prompt` | `Role`, `TypeName`, `toolSummary` | spike |
| `send_message` | `Message`, `Recipient` | `toolSummary` | spike |
| `update_steps` | `steps` | `toolSummary` | spike |
| `write_file`, `edit_file` | `WRITE_PATH_KEY` (str, not empty) | `WRITE_CONTENT_KEY`, `toolSummary` | **assumed**, see below |
| `read_url`, `execute_url` | no entry | | not recorded, so always denied |

**The write shape is an assumption.** The research note records that a `write_file` request had `kind: edit` and "the content in `rawInput`", and no key names. The plan pins two constants:

```python
WRITE_PATH_KEY = "Path"         # by analogy with read_file's Path
WRITE_CONTENT_KEY = "Content"   # the note says only that the content was in rawInput
```

A write or edit with any other key, `TargetFile` for one, is an unknown shape and is denied. If `agy` really uses other names, every write is denied until run 3b's smoke test records the shape and a guard run changes the constants. An `edit_file` call most likely carries more than one content key (old and new text), so expect edits to be denied until then. The module's docstring and `config.md` say so.

**The URL tools have no shape.** `read_url` and `execute_url` keep their place in the tool table, mapped from `WebFetch`, so the roster decides them once a shape exists. With no `ARGS` entry, every call to them is denied as an unknown shape, whatever the roster says. An agent whose `tools` leaves out `WebFetch` gets the tool-not-allowed deny first; one that has it gets the unknown-shape deny. The hook and the permission request then agree: neither lets a URL tool through.

### The tool table

```python
TOOL_NAMES = {"read": ("read_file",), "bash": ("run_command",), "edit": ("edit_file",),
              "write": ("write_file",), "grep": (), "find": (), "ls": (),
              "WebSearch": ("search_web",), "WebFetch": ("read_url", "execute_url")}
ALWAYS = frozenset({"invoke_subagent", "send_message", "update_steps"})
NEVER = frozenset({"call_mcp_tool"})
```

- `allowed_tools(tools)` returns `ALWAYS` plus every mapped name when `tools` is `None`, and `ALWAYS` plus the names mapped from the listed entries otherwise. A roster name that isn't a key grants nothing and raises nothing: validating a roster for `agy` is run 3b's.
- `grep`, `find` and `ls` map to nothing, because no `agy` tool name for them is recorded. An `agy` agent searches through `run_command` until someone maps one (decision 10).
- `WebSearch` and `WebFetch` are the roster's spellings for web tools: `agent_cc` passes a capitalized name through as a Claude tool name, and decision 24 names them.
- `schedule`, `manage_task`, `generate_image` and any name not in a value of `TOOL_NAMES` or in `ALWAYS` are denied. `call_mcp_tool` is denied whatever the roster says.

### Refusal texts

- **A command**: exactly what `sssf_refuse.refusal(command, refuse_rules)` returns. The judge calls that function; it formats nothing itself.
- **A secret-file read**: the text `sssf_rules.ts` gives a pi agent, with `agy`'s tool name: `f"SSSF refused this {name} call: {given} is one of this repo's secret files, which SSSF keeps from agents. Nothing was read. Don't try it another way: do the task without it, or say in your report that the task needs it."`
- **A write or edit**: the baseline has no text for this, because Claude Code and pi writes are rolled back after the call, not refused before it. New: `f"SSSF refused this {name} call: this agent may not write {path} (its `writes` list and this repo's protected files decide). Nothing was written. Don't try it another way: do the task without it, or say in your report that the task needs it."`
- **A tool the table or the roster doesn't allow**: `f"SSSF refused this {name} call: this agent may not use that tool. Nothing ran. Don't try it another way: do the task without it, or say in your report that the task needs it."` The name is cut to 80 characters and shown with `json.dumps`, since it is the agent's text.
- **An unknown shape**: `f"SSSF refused this {name} call: SSSF doesn't know these arguments for it, so it can't check them. Nothing ran. ..."` with the same tail.

Every reason starts with `SSSF refused this`, so run 3b can count refusals the way `rules.refused()` does for commands (`rules.REFUSED` is `SSSF refused this command`).

## Step by step

### 1. `templates/adws/adw_modules/agy_hook.py` (new)

A standard-library relay. Docstring: what it is, that it is started as `/usr/bin/python3 -I <this file> <calls root>`, that it must stay standard-library only, and that it never allows on its own judgment. Keep the docstring free of backslashes, as `sssf_refuse.py` does.

- Imports: `json`, `os`, `re`, `signal`, `socket`, `sys`. Nothing else.
- The constants from the table above.
- `deny(reason=NO_VERDICT) -> str`: the JSON text of a deny.
- `socket_path(calls_root, session_id) -> Optional[str]`: `None` unless `calls_root` is a `str` and absolute and `session_id` is a `str` matching `SESSION_ID`; otherwise `os.path.join(calls_root, session_id, SOCKET_NAME)`.
- `ask(path, payload: bytes) -> Optional[str]`: connect, `sendall`, `shutdown(SHUT_WR)`, read to end of file up to `MAX_REPLY + 1` bytes; parse; return the text to print or `None`.
  - A well-formed allow is a dict with `decision == "allow"`. Print exactly `{"decision": "allow"}`.
  - A well-formed deny is a dict with `decision == "deny"` and a `str` `reason`. Print a fresh object with those two keys only.
  - Anything else, a reply over `MAX_REPLY`, or any exception: `None`.
- `main(argv) -> int`:
  1. Arm the watchdog first: a `SIGALRM` handler that writes the deny with `os.write(1, ...)` and calls `os._exit(0)`, then `signal.setitimer(signal.ITIMER_REAL, GIVE_UP_SECONDS)`. One timer covers a slow stdin, a slow connect and a slow reply.
  2. Read stdin as bytes, at most `MAX_BYTES + 1`. Over the bound, not JSON, or not a dict: deny.
  3. Take `rootConversationId` from the dict. Build the path with `socket_path(argv[1], id)`. `None`: deny, without touching the filesystem.
  4. `ask()`. `None`: deny.
  5. Disarm the timer (`setitimer(ITIMER_REAL, 0)`) before printing, so exactly one object is ever printed. Print, flush, return 0.
- The whole of `main` runs inside `try/except BaseException` that prints the deny. `if __name__ == "__main__": sys.exit(main(sys.argv))`. The exit status is 0 on every path.

### 2. `templates/adws/adw_modules/agy_guard.py` (new)

Imports from the package: `agentsh_guard`, `agy_hook`, `permissions`, `rules`, `secret_files`, `sssf_refuse`, and `AgentConfig`, `SSSFConfig` from `guard_types`. All are guard modules, which the guard-import test requires. No `data_types`, no `utils`.

**Names and errors**

- `class AgyGuardError(RuntimeError)`.
- `HOOK_NAME = "sssf"`, `HOOK_FILE = "hook/agy_hook.py"`, `PYTHON = "/usr/bin/python3"`.
- `calls_root(home=None)`, `profile(home=None)`, `hook_path(home=None)`: `os.path.join(home or str(Path.home()), agentsh_guard.AGY_CALLS)` and so on, built from `AGY_CALLS`, `AGY_PROFILE` and `AGY_BIN`. The literal folder names appear nowhere in this module.

**The rules of one call**

```python
@dataclass(frozen=True)
class CallRules:
    agent: AgentConfig
    cfg: SSSFConfig
    root: str                    # the repo root the agent works in, absolute
    tools: Optional[list[str]]   # the agent's resolved tools, as AgentRequest.tools
    refuse_rules: list[dict]     # as AgentRequest.refuse_rules: rules.refusing(...)'s output
    secret_files: list[str]      # as AgentRequest.secret_files: absolute paths

@dataclass(frozen=True)
class Verdict:
    allow: bool
    reason: str = ""
```

**The judge**: `judge(call, rules: CallRules) -> Verdict`, where `call` is the hook's `toolCall`.

1. `call` not a dict, `name` not a `str`, or `args` not a dict: deny, unknown shape.
2. `name in NEVER` or `name not in allowed_tools(rules.tools)`: deny, tool not allowed.
3. `name not in ARGS`, or `args` doesn't fit `ARGS[name]`: deny, unknown shape. This is the step that denies `read_url` and `execute_url`.
4. By tool:
   - `run_command`: `reason = sssf_refuse.refusal(args["CommandLine"], rules.refuse_rules)`; deny with it when it isn't `None`. `refusal()` searches the whole line with `re.M` and with continuations removed, so a `cat <<EOF | bash` body is searched too.
   - `read_file`: deny when `_is_secret(args["Path"], rules)`.
   - `write_file`, `edit_file`: deny when `_may_write(args[WRITE_PATH_KEY], rules)` is false.
   - The rest: allow.
5. Any exception inside the judge is a deny, with the unknown-shape text. The judge never raises.

**Paths**

- `_absolute(given, root)`: a path with a NUL is refused (unknown shape). `given` if absolute, else `os.path.join(root, given)`. No `~` expansion: the agent's `HOME` is the profile, and a literal `~` is a file name here.
- `_is_secret(given, rules)`: true when `os.path.normpath` or `os.path.realpath` of the absolute path is in the set built from `rules.secret_files` (each entry's `abspath` and `realpath`), or when `secret_files.is_default(basename)` is true for either form. The second test only refuses more: it covers a `.env` made after the list was taken, and matches the policy's `**/.env` deny.
- `_may_write(given, rules)`: build two repo-relative spellings and require `permissions.permitted(rel, rules.agent, rules.cfg)` for **both**:
  1. lexical: `os.path.relpath(os.path.normpath(absolute), os.path.normpath(rules.root))`
  2. resolved: `os.path.relpath(os.path.realpath(absolute), os.path.realpath(rules.root))`

  Each as a POSIX path. A path outside the workspace comes out starting with `../` and goes to `permitted()` as it is, so `permitted()` decides it, as the brief asks. A path that is the root itself (`.`) is refused. The resolved spelling is what stops a workspace symlink that points into `.claude/` or `adws/`.

**The permission-request judge**: `permission_option(params, rules) -> tuple[str, Verdict]`, where `params` is the `session/request_permission` params.

- `ALLOW_ONCE = "allow_once"`, `REJECT_ONCE = "reject_once"`.
- `KINDS = {"execute": ("run_command",), "edit": ("write_file", "edit_file"), "read": ("read_file",)}`.
- Take `toolCall.kind` and `toolCall.rawInput`. For a known kind, judge `{"name": n, "args": rawInput}` for each candidate name `n` that `allowed_tools` holds, and allow when one allows. With no candidate allowed, the verdict is the tool-not-allowed deny for the first name.
- Any other kind, a missing `toolCall`, or a `rawInput` that isn't a dict: deny, unknown shape. A URL tool's request, whatever kind it carries, isn't one of the three, so it is rejected here as the hook denies it.
- Return `ALLOW_ONCE` only when the verdict allows **and** the request's `options` holds an entry whose `optionId` is `allow_once`. Everything else returns `REJECT_ONCE`.

**The server**

```python
class HookServer:
    def __init__(self, calls_root: str, session_id: str, rules: CallRules): ...
    def start(self) -> "HookServer": ...
    def answer(self, raw: bytes) -> bytes: ...
    def permission(self, params: dict) -> str: ...
    def records(self) -> list[Record]: ...
    def close(self) -> None: ...
    # __enter__ calls start, __exit__ calls close
```

`Record` is a frozen dataclass: `source` (`"hook"` or `"permission"`), `conversation_id`, `name`, `args`, `allow`, `reason`. `records()` returns a copy of the list, in the order the verdicts were given, under a lock.

- `start()`:
  1. Refuse a `session_id` that doesn't match `agy_hook.SESSION_ID`, and a `calls_root` that isn't absolute.
  2. `os.makedirs(calls_root, mode=0o700, exist_ok=True)`, then `os.lstat` it: it must be a real directory owned by `os.getuid()`, not a symlink.
  3. `os.mkdir(folder, 0o700)`. `FileExistsError` (a folder, a file or a symlink already there) raises `AgyGuardError` naming the folder. Nothing is reused.
  4. Refuse a socket path over 107 bytes (`sun_path`) with an `AgyGuardError` that names the path and the limit, before `bind`.
  5. `bind`, `os.chmod(path, 0o600)`, `listen(16)`, and start one daemon accept thread.
  6. If any step after the `mkdir` fails, undo what was made, then raise.
- Each connection gets a daemon thread: `settimeout(agy_hook.GIVE_UP_SECONDS)`, read to end of file up to `MAX_BYTES + 1`, `sendall(self.answer(raw))`, close. There is no cap on connections: the listen backlog and the five-second timeout on each one bound them. A socket error on one connection never reaches the accept loop.
- `answer(raw)` is a pure function of the bytes and the rules, so it is tested without a socket:
  - Over `MAX_BYTES`, not UTF-8 JSON, or not a dict: a deny with the unknown-shape text for the name `tool`, recorded with empty `name` and `args`.
  - `rootConversationId` not equal to this server's `session_id`: the same deny. This is what makes a subagent's call (its own `conversationId`, the parent's `rootConversationId`) land on the parent's rules, and refuses input meant for another session.
  - Otherwise `judge(payload.get("toolCall"), rules)`, recorded with the payload's `conversationId`.
  - Returns the reply bytes in the wire format.
- `permission(params)` calls `permission_option`, records the verdict with `source="permission"`, and returns the option id.
- `close()` is idempotent: stop accepting, close the listener, join the accept thread for a second, then `os.unlink` the socket path only if `lstat` says it is a socket, then `os.rmdir` the folder. If `rmdir` fails because something else is in the folder, raise `AgyGuardError` naming the folder: nothing there is SSSF's, and run 3b must stop over it. The records stay readable after `close()`.

**The profile writer**: `write_profile(profile, hook, calls) -> None`.

- `_replace(path, data: bytes, mode)`: the one way this module writes a file. Open a new file beside `path`, named `.<name>.<secrets.token_hex(8)>.tmp`, with `O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW` and `mode`; write, `fsync`, close, `os.replace(tmp, path)`. On failure, unlink the temp file. It never opens `path` for writing.
- `_folder(path, mode)`: `os.makedirs(..., exist_ok=True)`, then `lstat`: a symlink, or anything but a directory, raises `AgyGuardError`. Used for `<profile>/.gemini`, `.gemini/config` and `.gemini/antigravity-cli`.
- `hook_command(hook, calls) -> str`: `f"{PYTHON} -I {hook} {calls}"`. Both paths must be absolute and match `[A-Za-z0-9_./-]+`, or it raises `AgyGuardError`: how `agy` splits the command string isn't recorded, so a path that would need quoting is refused, not guessed at.
- `hooks.json`, at `<profile>/.gemini/config/hooks.json`, is always the whole file:
  `{HOOK_NAME: {"PreToolUse": [{"matcher": "*", "hooks": [{"type": "command", "command": hook_command(...), "timeout": agy_hook.HOOK_TIMEOUT}]}]}}`. Whatever was there before is gone.
- `settings.json`, at `<profile>/.gemini/antigravity-cli/settings.json`:
  - Read it with `O_RDONLY | O_NOFOLLOW` if it exists. A symlink, text that isn't JSON, or JSON that isn't an object raises `AgyGuardError` naming the file, and the file is left alone. Missing means `{}`.
  - Set `telemetryEnabled: False`, `enableTerminalSandbox: False`, `agentMode: ""`, `toolPermission: "request-review"`.
  - `permissions`: keep the existing object's other keys when it is an object (start from `{}` otherwise), and set `ask` to the spike's five entries, `deny` to `[]` and `allow` to `[]`.
  - Every other top-level key stays as it was. Write with `_replace`, `indent=2`.
- Both files get mode `0o600`.

**The hook installer**

- `install_hook(dest=None) -> str`: `dest` defaults to `hook_path()`. The source bytes are `Path(agy_hook.__file__).read_bytes()`. `_folder(dirname(dest), 0o755)`. Then `lstat(dest)`: when it is a regular file with one link (`st_nlink == 1`) and the same bytes, leave it. In every other case (missing, different bytes, more than one link, a symlink) write with `_replace(dest, source, 0o444)`. A directory at `dest` raises `AgyGuardError`. Returns `dest`.
- `check_hook(dest=None) -> None`: raises `AgyGuardError` unless `dest` is a regular file, not a symlink, with one link and the source's bytes. Run 3b calls it after a call to learn that the relay was changed or linked during it.

### 3. `templates/adws/adw_modules/agentsh_guard.py` (the `agy` branch only)

Before writing, try to read `~/github/agentsh/internal/policy/model.go` (the `UnixSocketRule` type), the engine's `CheckUnixSocket`, and the ptrace connect handler in `internal/api/ptrace_handlers.go`. One attempt each. If they are denied, as they were for the planner, don't look for another copy: write the rule as below and say in your report that the three questions under `## For the engineer` are still open. If they are readable and an answer differs from what this plan assumes, follow the source, keep the rule as narrow, and say what changed in your report.

- Remove `AGY_VERDICTS`, `AGY_VERDICT_OPS`, their comment, and the `if agent == "agy": rules_.append(rule("sssf-agy-verdicts", ...))` lines in `file_rules`. No file rule then allows a write op anywhere under `AGY_CALLS`: the folder is only in `AGY_READ`.
- Add:

  ```python
  # The relay (agy_hook.py) connects to its call's judge here, and to nothing else. SSSF's own
  # process binds it, outside the wrap. Any process in the wrap may connect to it too.
  AGY_HOOK_SOCKET = [f"${{HOME}}/{AGY_CALLS}/*/hook.sock"]
  AGENTSH_SOCKETS = ["/run/agentsh", "/run/agentsh/**"]
  UNIX_OPS = ["connect", "bind", "listen", "sendto"]
  ```

- Add `unix_socket_rules(agent) -> str`. It returns `""` for every agent but `agy`. For `agy` it returns a `unix_socket_rules:` section with three rules, in this order, rendered with the existing `rule()` helper (the stock policy's shape is the same `name`, `paths`, `operations`, `decision`):
  1. `sssf-no-agentsh-socket`: `AGENTSH_SOCKETS`, `UNIX_OPS`, `deny`. First, so no later rule can open the API socket.
  2. `sssf-agy-hook-socket`: `AGY_HOOK_SOCKET`, `["connect"]`, `allow`.
  3. `sssf-unix-connect-deny`: `["/", "/**"]`, `["connect"]`, `deny`. It keeps every other connect denied if this build allows a connect that matches no rule once rules exist. It names `connect` only, so `bind` and `listen`, which work on `main`, aren't touched by it. Spec review 1 asked to keep this rule.
- In `policy_text`, put that section between the network rules and `signal_rules()`. For Claude Code and pi the string is empty, so their text doesn't move.
- Comments to bring up to date:
  - `AGY_CALLS`: `# <session id>/hook.sock, the socket of a call's judge (decisions 18 and 22)`.
  - `AGY_BIN`: add `hook/agy_hook.py`, the relay, put there by `agy_guard.install_hook`.
  - The block above `AGY_CONFIG`: drop "and a call's rules.json"; say SSSF makes each call folder and its socket from outside the wrap and nothing in a call folder is writable inside it.
  - A comment on `unix_socket_rules` stating what is and isn't known, in three lines: the shape is the stock policy's; on `main` a connect with no rule is refused; whether ptrace mode reads these rules is unproven until run 3b's smoke test, and it fails closed.

### 4. Tests

Guard tests build their config with `agents.load_config` on `templates/sssf.config.yaml`, as `tests/test_factory_files.py`'s `load()` does, and change the agent with `model_copy(update=...)`. No test-only config file.

Under agentsh a Unix-socket `connect` is refused, so a test that needs one to succeed is marked `@pytest.mark.host_only`, singly, with a comment line naming the connect, as `tests/test_agentsh_guard.py` does. Tests that bind sockets use a short folder from `tempfile.mkdtemp(dir="/tmp")` and remove it, because pytest's `tmp_path` can pass the 107-byte socket path limit.

**`tests/test_agy_hook.py` (new).** A helper runs `["/usr/bin/python3", "-I", <relay>, <calls root>]` with the input on stdin and a 20-second limit, and returns the parsed stdout and the exit status. A stand-in server is a thread on a socket in the temp folder.

| Test | Marker |
|---|---|
| Prints the server's allow | `host_only` |
| Prints the server's deny with its reason, and drops extra keys | `host_only` |
| Deny and exit 0 for: no `rootConversationId`, `""`, `"../x"`, `"/abs/x"`, `"a/b"`, `"a\u0000b"`, a number, input that isn't JSON, input that is a list | none |
| For `"../x"`, with a listening stand-in at `<tmp>/x/hook.sock` beside the calls root: the stand-in accepts no connection | `host_only` |
| No socket at the path: deny | none |
| A calls root that isn't absolute, and no argument at all: deny | none |
| A server that closes without answering: deny | `host_only` |
| A server that answers `{"decision": "maybe"}`, a deny with no `reason`, a list, or text that isn't JSON: deny | `host_only` |
| A server that accepts and never answers: deny, in under `HOOK_TIMEOUT` seconds by the clock | `host_only` |
| `json.py` and `socket.py` that write a marker file, planted in the working folder and beside a copy of the relay: after a run, no marker exists | none |
| `GIVE_UP_SECONDS < HOOK_TIMEOUT` | none |
| The relay's imports, read with `ast`, are all in the six standard-library names | none |
| `socket_path` returns `None` for each bad id and a path inside the root for a good one | none |

**`tests/test_agy_guard.py` (new).** One agent with a `writes` list (the shipped `builder`, or a copy with `writes` set), `agent_rules` holding one `refuse` rule, and a temp repo with a `.env`, an ordinary file and a symlink into `.claude/`. `refuse_rules` are built as `agents.py` builds them: `rules.refusing([...], builtin=shell)` with `shell = secret_files.shell_rule(files)`. A write or edit call in these tests is `{WRITE_PATH_KEY: path, WRITE_CONTENT_KEY: "x"}`, built from the two constants.

- **The judge**, one test per row of the brief's table, with calls in the spike's shapes:
  - A command matching the refuse rule: denied, and the reason equals `sssf_refuse.refusal(command, refuse_rules)`.
  - `cat .env`: denied, with the built-in rule's text.
  - A `cat <<EOF | bash` heredoc holding the refused command: denied, reason equal to `sssf_refuse.refusal`'s.
  - `read_file` of `.env` by relative path, by absolute path and through a symlink: denied. Of an ordinary file: allowed.
  - `write_file` and `edit_file` inside `writes`: allowed, with the path key alone and with the content key too. Outside: denied.
  - A write to `.agents/hooks.json`, to `adws/adw_modules/rules.py`, and to `.claude/settings.json`: denied. Through the symlink into `.claude/`: denied.
  - For a sample of paths, absolute and `../outside` included, the judge's verdict equals `permissions.permitted()` on the repo-relative spelling.
  - `call_mcp_tool`: denied, for an agent with no `tools` list too.
  - `schedule`, `generate_image` and a made-up name: denied.
  - Unknown shapes, all denied:
    - `run_command` with no `CommandLine`, with an extra key `Cwd`, with a list for `CommandLine`.
    - `read_file` with an extra key.
    - `write_file` with `Path` and `TargetFile`, inside `writes`. `write_file` and `edit_file` with `Path` and any one extra key that isn't the content key or `toolSummary`, such as `OldText`. `write_file` with the content key and no `Path`.
    - `args` a list; `toolCall` a string.
  - `search_web`: denied with `tools: ["read", "bash"]`, allowed with `tools: ["read", "WebSearch"]`, allowed with `tools: None`.
  - `read_url` and `execute_url`: denied whatever the roster says. With `tools: ["read"]` the reason is the tool-not-allowed text. With `tools: ["read", "WebFetch"]` and with `tools: None`, for empty `args` and for `{"Url": "https://example.com"}`, the reason is the unknown-shape text.
  - `ARGS` has no key `read_url` or `execute_url`, and every `ARGS` value is a pair of frozensets.
  - `invoke_subagent`, `send_message`, `update_steps`: allowed with `tools: ["read"]`.
- **Permission requests.** For each table row whose call sends one (commands, writes, edits, and a `read` kind), `permission_option` returns `allow_once` exactly when `judge` allows. Also `reject_once` for: an unknown kind such as `fetch`, no `rawInput`, an `edit` request whose `rawInput` has `Path` and `TargetFile`, and an allowed call whose `options` has no `allow_once`.
- **`answer()`**, with no socket:
  - A subagent's input (`conversationId` differs, `rootConversationId` is the server's) gets the root's verdict.
  - A `rootConversationId` that isn't the server's: deny.
  - Bytes over `MAX_BYTES`, bytes that aren't JSON, and a JSON list: deny.
  - `records()` lists each judged call with its verdict, in order, and `permission()` adds one with `source == "permission"`.
- **The server**, on real sockets:
  - Two clients connected at once both get their own answers (`host_only`).
  - The relay, run as a subprocess against a real `HookServer`, prints the judge's verdict for an allowed and a denied call (`host_only`). This is the end-to-end test.
  - `start()` raises for a call folder that exists, for one that is a symlink to a real folder, and for a calls root that is a symlink. No marker.
  - After `close()`, the socket and the folder are gone, and a second `close()` is quiet. No marker.
  - `close()` raises and leaves a stray file where it is when one is in the folder. No marker.
  - A socket path over 107 bytes raises before any `bind`, and leaves no folder. No marker.
- **The profile writer**:
  - `settings.json` starting as `{"telemetryEnabled": true, "theme": "dark", "permissions": {"deny": ["x"], "extra": 1}}` ends with `telemetryEnabled` false, `theme` kept, `permissions.extra` kept, `ask` the five entries, `deny` and `allow` empty.
  - A missing `settings.json` is created. One that isn't JSON raises and keeps its bytes.
  - `hooks.json` starting with two entries ends with exactly the `sssf` one: matcher `*`, a command equal to `hook_command(...)`, timeout `HOOK_TIMEOUT`.
  - A hard link made to the old `hooks.json` and the old `settings.json` before the write still holds the old bytes.
  - `hook_command` raises for a path with a space.
- **The installer**:
  - Installs when missing, and the bytes equal the module's source.
  - A hard link made to an old relay with other bytes still holds those bytes after the install, and the installed file has one link.
  - A file with the right bytes and two links is replaced: the other link keeps its inode, the installed path gets a new one.
  - A symlink at the path is replaced by a file, and the symlink's target is untouched.
  - `check_hook` passes after an install and raises after the file is rewritten, and after a second link is made.

**`tests/test_agentsh_guard.py` (changed).**

- Add `unix_decision(text, path, op="connect")`: the first rule in `unix_socket_rules` whose globs match (with `glob_regex` and the same `${HOME}` replacement `Rules` uses) and whose operations name `op` decides; no section or no match is `deny` for a connect, which is what `main` does today.
- `test_the_agy_policy_renders`: drop `sssf-agy-verdicts` from the expected list, and assert the three unix rule names in order.
- Replace `test_agy_verdict_log_is_writable_but_not_movable` with a test that every op in `WRITE_OPS` is denied on `<AGY_CALL>/verdicts.jsonl`, `<AGY_CALL>/hook.sock`, `<AGY_CALL>/rules.json` and `<AGY_CALL>` itself, and that `read` and `stat` on `hook.sock` are allowed.
- New, for the `agy` policy: connect to `<AGY_CALL>/hook.sock` is allowed; connect to `/run/agentsh/agentsh.sock` is denied, by `sssf-no-agentsh-socket`; connect to `/tmp/x.sock`, `<AGY_CALLS>/hook.sock`, `<AGY_CALLS>/a/b/hook.sock` and `<AGY_CALL>/other.sock` is denied; `bind` on `<AGY_CALL>/hook.sock` matches no allow.
- New: the Claude Code and pi policy texts have no `unix_socket_rules` key, and `unix_decision` denies `hook.sock` for both.
- `test_the_other_two_policies_do_not_move_from_22e1af0` stays as it is and must pass unchanged. It is the byte-for-byte check.
- Where another test names `<AGY_CALL>/rules.json` as a sample path, keep the assertion and add `hook.sock`.

**`tests/test_guard_imports.py` (changed).** Add `"agy_hook"` and `"agy_guard"` to `GUARD`. Neither goes in `LATER` or `WIRING`: `agy_guard` imports guard modules only, and `agy_hook` imports nothing from the package. If `tests/test_guard_import_plants.py` keeps its own list of guard modules, add both there the same way; if it has none, leave it.

### 5. Docs

- `references/config.md`, the "`agy` agents under agentsh" section:
  - **Three folders**: a call folder holds `hook.sock` only, and `~/.sssf/agy-bin/hook/agy_hook.py` is the relay.
  - **What it can write**: nothing in a call folder. Drop the verdict log.
  - New bullet, **The hook**: the relay, the judge in SSSF's process, and what is denied by default. It also says:
    - A write or edit must have exactly the assumed keys (`Path`, optionally `Content` and `toolSummary`), so a real write in another shape is denied until the shape is recorded.
    - `read_url` and `execute_url` are denied for every agent, `WebFetch` or not, until their arguments are recorded.
    - `grep`, `find` and `ls` map to no `agy` tool.
  - **Known limits**: any process in the wrap can connect to a call's socket; a hard link to the relay made during a call; the three unproven facts about `unix_socket_rules`.
  - **Reinstall**: none, since no `agy` policy is installed and the other two didn't change.
- `docs/open.md`, the row "agy driver (run 3) prerequisites": mark points 2, 4 and 6 closed by this run, each with one clause on how (the relay sits under `AGY_BIN`, read-only in the wrap, and is replaced by rename; no rules file exists; no verdict log exists). Add to the same row, for run 3b:
  - the hard link to the relay during a call
  - the socket any wrapped process can reach
  - the three `unix_socket_rules` questions
  - the assumed write shape, with edits likely denied until it is recorded
  - URL tools denied until run 3b records their arguments and their request `kind`
- `docs/designs/agy-driver.md`: no change planned. It already describes this design. Decision 24 says the URL tools follow `WebFetch`; the tool table does that, and the missing shape is what denies them for now. If the build departs from decision 18 or 22, say so in the report; don't edit the decision.
- Docstrings: both new modules, as described above.
- No README or CHANGELOG entry: the repo keeps no CHANGELOG, and nothing a user runs changes.
- **For the documenter**: `app_docs/` write-ups of guard run 07a72a2b describe a writable verdict log and a call's `rules.json`. After this change both are gone. Note it in the new write-up; don't edit the old one.

## Verification

Run from `.claude/skills/sssf`, and only these files:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_hook.py tests/test_agy_guard.py tests/test_agentsh_guard.py tests/test_factory_files.py tests/test_factory_holes.py tests/test_factory_overlap.py tests/test_guard_imports.py tests/test_guard_import_plants.py tests/test_rules.py tests/test_rules_heredoc.py tests/test_rules_continuation.py tests/test_rules_multiline.py tests/test_rules_tab_heredoc.py tests/test_agent_cc.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

And from the repo root:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider
```

Judge each by its exit status. Don't run the whole skill suite: the chain's verify step does.

What the builder can't see under agentsh: the `host_only` tests, which need a Unix-socket connect. They are the relay's allow path, its three bad-server paths, the two-clients test and the end-to-end test. The chain's verify step runs them outside the wrap. Write them with care, since the first run that executes them is verify: keep each one's server thread bounded by a timeout so a wrong test fails and doesn't hang.

Checks by hand before reporting:

1. `git diff df9258b -- .claude/skills/sssf/templates/adws/adw_modules/rules.py .claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py .claude/skills/sssf/templates/adws/adw_modules/secret_files.py .claude/skills/sssf/templates/adws/adw_modules/permissions.py` prints nothing.
2. `agy_guard.py` holds no regex for commands and no path-matching of its own: it calls `sssf_refuse.refusal`, `permissions.permitted` and `secret_files.is_default`.
3. `agy_guard.py` spells none of `.sssf/agy`, `.sssf/agy-calls`, `.sssf/agy-bin`.
4. `grep -n "verdicts" .claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py` finds no rule and no stale comment.
5. `ARGS` has no open entry: no tool accepts a key outside its two sets, and no code path allows a tool that has no entry.

## Out of scope

Holes this change leaves open. A reviewer should file them as old or as run 3b's, not as findings against this run:

- **Everything in run 3b**: `agent_agy.py`, `coding_agent: agy` validation, the wiring in `agents.py`, `sandbox.py` and `trial.py`, the refusal events and the three-refusal stop, the hook-failure stop, the dashboard, and the `just agy-*` recipes.
- **Whether `agy` runs this relay under the installed policy**, and whether the socket rule lets it connect. No agent in a guard run can start `agy`.
- **Any process in the wrap can connect to any call's `hook.sock`**, query the judge, add records and hold connections open. Run 3b must not treat a record as proof that `agy` made the call.
- **A hard link to the relay made during a call**, and written through. `check_hook` detects it afterwards.
- **A rename onto `settings.json` or `hooks.json`** inside the wrap, if agentsh doesn't judge a rename where it lands. Already listed for run 3b's smoke test.
- **Keys in the account's `settings.json` that SSSF doesn't set.** They are kept, as the brief requires. One that weakens a check would stay.
- **Reads and web searches behind a broken hook** reach only agentsh.
- **The permission judge can't tell `write_file` from `edit_file`.**
- **`open.md` points 1, 3 and 5**: `www.googleapis.com`, the runtime folders and an unwrapped login, `.agent/` and a workspace `.gemini/`.
- **Abstract Unix sockets** in the `agy` policy: how this build names one in a rule is unknown, so no rule names them. On `main` a connect to one is refused.
- **`/usr/bin/python3` being root-owned.** `agent_cc` checks that before a start; the `agy` driver's own check is run 3b's.

## For the engineer

1. **After the merge**, add both new modules to the hub's `protected_files` and to `guard_builder`'s `writes` in `adws/adw_sssf_config/sssf.config.yaml`, in the same forms the other guard modules have (`agy_hook.py`, `agy_hook`, `agy_hook/`, `agy_hook.*`, and the same for `agy_guard`). Add `tests/test_agy_hook.py` and `tests/test_agy_guard.py` to the protected guard tests.
2. **Three questions about agentsh, from its source, outside the wrap.** The planner was denied `~/github/agentsh` by the policy. In `internal/policy/model.go`, the engine's `CheckUnixSocket` and `internal/api/ptrace_handlers.go`:
   1. In ptrace mode, with `sandbox.unix_sockets.enabled: false`, is an AF_UNIX `connect` judged by `unix_socket_rules`? If it goes through the network handler and never reaches these rules, the allow does nothing, every `agy` tool call is denied by the relay, and the fix is a fork patch or a different rule.
   2. With rules present and no match, is a connect allowed or denied? The plan's third rule covers both answers for `connect`. If `bind` or `listen` change under a non-empty rule list, say so, since they work on `main`.
   3. Are `file_rules` also asked about the socket's path on connect, and with which operation? `hook.sock` is under `sssf-agent-read` (open, read, stat and the like), with no write op. And does `${HOME}` expand in a socket rule's path, and how is an abstract socket named?
3. **Shapes the spike never recorded**, for run 3b's smoke test to capture and a later guard run to pin:
   - a write's and an edit's arguments. The plan assumes `Path` and `Content`, and denies every other key, so an edit with old and new text is denied until then.
   - the arguments of `read_url` and `execute_url`, and the `kind` their permission request carries. Until then no agent can use them, `WebFetch` in its `tools` or not.
4. **A choice to confirm**: `grep`, `find` and `ls` in a roster map to no `agy` tool, so an `agy` agent with a `tools` list searches through `run_command`. Mapping them needs `agy`'s tool names for search and listing, which the research note doesn't have.
