# Plan: fixes to the agy hook from the reviews of run d99ffd43

A follow-up to run d99ffd43 (`specs/d99ffd43_agy-hook-relay_v2.md`). It fixes seven review findings in the judge, its server and the `agy` policy's socket rules. Nothing here is live: no roster can select `agy` until run 3b.

All module paths below are under `.claude/skills/sssf/`. The guard builder's `writes` covers them.

This is the second version of the plan. Spec review 1 asked for two changes, and both are made:

- The Bar now names the denial of a path that goes through a symlink into `/proc` or `/dev`.
- `policy_text` and `guard_for` get no `home` parameter. `agy_hook_socket()` reads `Path.home()` itself, and the tests set `HOME` with `monkeypatch`.

The review's wording note is taken too: the `git push` pattern is given in full in step 3.

## Files

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py` | The judge checks the whole command line, refuses `/proc/` and `/dev/` paths, the server gets a deadline and a cap, `ASK` gains `edit_file(*)` |
| `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py` | The `agy` branch only: the hook socket's rule names an absolute path, and the deny rule names `sendto` |
| `.claude/skills/sssf/tests/test_agy_guard.py` | New tests for the judge and the server |
| `.claude/skills/sssf/tests/test_agentsh_guard.py` | New and changed tests for the socket rules |
| `.claude/skills/sssf/references/config.md` | The "`agy` agents under agentsh" section |
| `docs/open.md` | The "agy driver (run 3) prerequisites" row |

Not changed, and checked by hand at the end: `.claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py`, `.claude/skills/sssf/templates/adws/adw_modules/rules.py`, `.claude/skills/sssf/templates/adws/adw_modules/secret_files.py`, `.claude/skills/sssf/templates/adws/adw_modules/permissions.py`, `.claude/skills/sssf/templates/adws/adw_modules/sssf_rules.ts`, `.claude/skills/sssf/templates/adws/adw_modules/agy_hook.py` and `.claude/skills/sssf/tests/test_agy_hook.py`.

## What the planner could not read

The planner ran inside the agentsh wrap, and the policy denies `~/github/agentsh` ("Permission denied" on `internal/policy/`). The builder will most likely be denied too. Make one attempt to read `internal/policy/engine.go`, and if it is denied, don't look for another copy.

- **Established by the engineer's session, from the source:** `expandPolicy` fills in `${HOME}` in `file_rules` and `network_rules` only, so a `${HOME}` in `unix_socket_rules` stays literal.
- **Whether a Unix socket rule's path takes globs:** not read from the source. The evidence is the stock policy, `/etc/agentsh/policies/agent-default.yaml`, whose `deny-system-sockets` rule has the path `/var/run/**`. The plan keeps `*` for the session folder on that evidence, and `config.md` says so. If the builder can read the source and it says globs aren't taken, stop and report it: the plan has no second narrow way, and the engineer decides one.

## Threat model

The agent is `agy` and every process it starts, running as the engineer's own user inside the `sssf-<repo>-agy` agentsh wrap. It wants a tool call the roster or the repo's rules forbid to run.

What the agent can do, and this change must hold against:

- **Write any text in `CommandLine`**, including the text Claude Code's own wrapper puts around a command (`&& eval ... < /dev/null && pwd -P`), in a comment, a quoted string, a heredoc or a real `eval`.
- **Name any path** in `read_file`, `write_file` and `edit_file`: absolute, relative, with `..`, with doubled slashes, and through a symlink it made earlier with `run_command`, such as `ln -s /proc/self/cwd x`.
- **Connect to its call's socket from any process in the wrap**, as often and as slowly as it likes.
- **Send a datagram to a Unix socket** with `sendto`, with no `connect`.

What this guard can't stop at its level:

- **A symlink swapped between the verdict and the write.** The judge resolves a path before the tool runs. A background `run_command` can repoint a folder link after the verdict. Every judge that runs before the tool has this limit. Run 3b's snapshot of `.agents/` and its after-call rollback catch what's left.
- **A process-relative path the judge has never heard of.** The judge resolves paths in SSSF's process, whose working folder on a `--worktree` run is the main checkout, not the agent's worktree. It refuses `/proc/` and `/dev/`, the two trees where a path means something different in each process. A third such tree would get past it.
- **The engineer's own user.** SSSF's process, the profile and the calls folder belong to the same user as the agent. Outside the wrap nothing separates them.
- **Any process in the wrap can still ask the judge.** The cap and the deadline bound what that costs SSSF: at most `MAX_CONNECTIONS` threads, each for at most the relay's give-up time. An agent that fills every slot makes its own tool calls get the relay's deny.
- **Whether agentsh applies the socket rules at all in ptrace mode** stays unproven until run 3b's smoke test. If it doesn't, the relay can't connect and every tool call is denied.

## Baseline

`main` at `df9258b` ("Brief for the agy hook guard run, and the engineer's 2026-12-11 changes to the agy design"). Every finding is judged against that commit, so the review judges run d99ffd43 and this run together. At the baseline:

- No `agy_hook.py` and no `agy_guard.py` exist.
- No policy has `unix_socket_rules`.
- `sssf_refuse.refusal()` trusts the `eval` wrapper, which is right for Claude Code, where SSSF's caller is Claude Code's own wrapper.

This run starts from the head of `sssf/d99ffd43`. "Red on `sssf/d99ffd43`" below means red at that head.

## Bar

Against the baseline, the change must:

- Deny, in `judge`, each of the eight commands of finding 1, and answer `reject_once` for each in `permission_option`.
- Render the `agy` policy's `unix_socket_rules` with no `${` in it, and with an allow rule that names the absolute call-folder path for a given home.
- Deny `write_file` on `/proc/self/cwd/adws/adw_modules/rules.py` for an agent with `writes` unset.
- Deny `read_file` on `/proc/self/cwd/creds.pem`, `/proc/thread-self/cwd/creds.pem` and `/dev/fd/../../proc/self/cwd/creds.pem`.
- Deny `read_file`, `write_file` and `edit_file` on a path whose walk passes through a symlink, or a chain of symlinks, into `/proc` or `/dev`. The judge resolves paths with `realpath` in SSSF's process, so a workspace link to `/proc/self/cwd` has the same effect as finding 3.
- Give a client that sends one byte every second a deny, or a closed connection, within the deadline.
- Give one connection past the cap a deny straight away.
- Name `sendto` in the rendered deny rule's operations.
- Hold `edit_file(*)` in `ASK`.

It must never:

- Change a verdict of `sssf_refuse.refusal()`. The file isn't edited.
- Change a byte of the Claude Code or pi policy text.
- Change the verdict of a row in d99ffd43's judge table.
- Change the relay or its tests.
- Change the signature of `policy_text` or `guard_for`.
- Keep an agent's file, run agent code, or delete or overwrite an engineer's file, where the baseline does otherwise. This change adds no file write and no import.

## Design

### 1. The judge checks the whole command line

`sssf_refuse.refusal()` stays as it is. The judge calls it more than once, on lines the judge builds itself.

For Claude Code, the agent's command is always the `eval` argument, because Claude Code put it there. The judge gets the same footing by wrapping `agy`'s raw text the same way before it asks: the agent's whole text becomes the `eval` argument, so nothing the agent typed can be read as the wrapper.

Add to `agy_guard.py`:

```python
def _wrapped(command: str) -> str:
    """`command` as the eval argument of Claude Code's wrapper, so sssf_refuse searches all of it."""
    return f"&& eval {shlex.quote(command)} < /dev/null && pwd -P"


def _command_refusal(line: str, refuse_rules: list) -> Optional[str]:
    """sssf_refuse's reason for the first part of `line` it refuses, or None. Nothing in an agy
    command line is a wrapper SSSF added, so the eval text in it buys nothing."""
```

`_command_refusal` asks in this order and returns the first reason that isn't `None`:

1. `sssf_refuse.refusal(line, refuse_rules)`. This is today's call. It comes first so every command d99ffd43 refused keeps its verdict and its exact reason.
2. `sssf_refuse.refusal(_wrapped(line), refuse_rules)`. The whole line, whatever it holds.
3. For each match of `sssf_refuse.ANY_EVAL` in `line`: unquote the argument with `" ".join(shlex.split(...))`, skip it on `ValueError` or when empty, and ask `sssf_refuse.refusal(_wrapped(argument), refuse_rules)`. This covers a pattern anchored to a command's start that sits in a real `eval '...'` beside the trigger text.

`judge` calls `_command_refusal(args["CommandLine"], rules_.refuse_rules)` where it called `sssf_refuse.refusal`. `permission_option` goes through `judge`, so it follows.

Why this is exact (the planner checked each point by running it):

- `sssf_refuse.EVAL` is greedy and searched from the left, and `_wrapped` puts its `&& eval ` first and its ` < /dev/null && pwd -P` last. So the group is always the whole quoted command, whatever trigger text the command holds. `sssf_refuse.commands(_wrapped(c)) == [c]` held for an empty string, a plain word, a string with a NUL, an unbalanced quote, quotes of both kinds, a backslash-newline, and a command holding the trigger once and twice.
- `shlex.quote` adds no backslash, so `refusal()`'s continuation forms see the command's own backslash-newlines and no others.
- The reason for a wrapped line equals the reason Claude Code's check gives for the same command in Claude Code's real wrapper.

The module gains `import shlex`. It gains no regex of its own and no reason text of its own.

### 2 and 5. The socket rules

In `agentsh_guard.py`, the `agy` branch only:

- Replace the constant `AGY_HOOK_SOCKET` with a function that takes no argument:

  ```python
  def agy_hook_socket() -> list[str]:
      """The glob for every call's hook.sock under the home folder. agentsh fills in ${HOME} in
      file and network rules only, so a socket rule needs the real path."""
  ```

  It reads `str(Path.home())`, which is what `agy_guard.calls_root()` and `pi_home()` default to. A home that isn't absolute raises `AgentshRefused`. The result is `[f"{glob_escape(os.path.join(home, AGY_CALLS))}/*/hook.sock"]`. `glob_escape` is how `file_rules` already settles the checkout's own paths, and it escapes `{` and `}`, so no `${` can come out even for a home that holds one. `check_paths` refuses such a home before a run anyway.
- `unix_socket_rules(agent)` keeps its signature. The allow rule uses `agy_hook_socket()`. The last rule becomes `rule("sssf-unix-connect-deny", ["/", "/**"], ["connect", "sendto"], "deny")`. The name stays, so nothing that reads rule names moves. The first rule is untouched. For any agent but `agy` it still returns `""` before it calls `agy_hook_socket()`, so a relative home never stops a Claude Code or pi render.
- `policy_text` and `guard_for` are not touched. `read()` and `scripts/agentsh_install.py` both run as the engineer, never under sudo, so both render the same home, and the install check's byte comparison holds.
- Bring the comments up to date: the block above the old constant, and `unix_socket_rules`' docstring. Say that `${HOME}` is not filled in for socket rules, that the path is settled at render time from `Path.home()`, that `*` rests on the stock policy's `/var/run/**`, and that `sendto` is denied because an unconnected datagram needs no `connect`.

The relay uses a stream `connect` only, so the `sendto` deny doesn't touch it.

### 3. The judge refuses `/proc/` and `/dev/` paths

Add to `agy_guard.py` a constant `_PER_PROCESS = ("/proc", "/dev")` and a function:

```python
def _per_process(given: str, root: str) -> bool:
    """True when the path, or a symlink on the way to it, is /proc, /dev or under one. Such a path
    can name a different file in SSSF's process than in the agent's, so the judge can't check it."""
```

It answers true when either of these is true:

- **The normalised form.** `os.path.normpath(_absolute(given, root))` with its leading slashes collapsed to one (`normpath` keeps a leading `//`), equal to `/proc` or `/dev` or starting with `/proc/` or `/dev/`. This is the rule the request states, and it catches `/dev/fd/../../proc/self/cwd/creds.pem` and a relative path that normalises there.
- **The walk.** Go through the absolute path one component at a time from `/`, as the kernel does, without `os.path.realpath`:
  - `.` and empty components are skipped; `..` goes to the parent of where the walk stands.
  - After each step, a position at or under `/proc` or `/dev` answers true, before anything there is read.
  - When the position is a symlink (`os.path.islink`), read it with `os.readlink`, restart from `/` for an absolute target or from the link's folder for a relative one, and put the target's components ahead of the rest.
  - More than 40 links answers true. An `OSError` from `readlink` answers true. A component that doesn't exist is not a link, and the walk goes on, since a write may name a new file.

  The walk is what stops `ln -s /proc/self/cwd x` followed by `read_file x/creds.pem`. `_is_secret` and `_may_write` resolve with `os.path.realpath` in SSSF's process, so without the walk that link gives the agent finding 3 again.

In `judge`, for `read_file`, `write_file` and `edit_file`, call `_per_process` first and return `_no_shape(name)` when it is true. The secret check and the write check then run as before.

### 4. The server limits connections

In `agy_guard.py`:

- `MAX_CONNECTIONS = 16`, beside `SUN_PATH_MAX`, with a comment: each connection can buffer `MAX_BYTES`, so the server holds at most 16 of them.
- `HookServer` gets `self._active = 0`, guarded by the existing `self._lock`.
- New method `_take(self, conn)`, which the accept loop calls for each accepted connection and which does all the deciding, so it can be tested with a `socket.socketpair()` and no `connect`:
  - Under the lock: if `self._active >= MAX_CONNECTIONS`, the connection is over the cap; otherwise add one to `self._active`.
  - Over the cap: on the accept thread, `conn.settimeout(0.2)`, `conn.sendall(agy_hook.deny().encode())`, close, all inside `try/except OSError`. No thread is started and nothing is recorded. The reply is the relay's own `NO_VERDICT` deny, which fits a small socket buffer, so the send doesn't wait on the client.
  - Under the cap: start the daemon thread on `_serve`, as today. If the thread can't start, give the slot back and close the connection.
  - `_take` must work on a server that was never started, since it needs no listener.
- `_accept_loop` calls `self._take(conn)` in place of starting the thread itself.
- `_serve(conn)`:
  - `deadline = time.monotonic() + agy_hook.GIVE_UP_SECONDS`, set once, before the first read.
  - In the read loop, before each `recv`: `left = deadline - time.monotonic()`; when `left <= 0`, stop and close without an answer; otherwise `conn.settimeout(left)`. A `recv` that times out is the same stop.
  - A connection that runs out of time is closed with no reply and no record. The relay prints its own deny for a closed connection.
  - Before `sendall`, `conn.settimeout(max(deadline - time.monotonic(), 0.1))`.
  - A `finally` takes one off `self._active` under the lock, on every path.
- The module gains `import time`.

`agy_hook.py` isn't changed. The listen backlog stays 16.

### 6. `ASK`

`ASK = ["command(*)", "write_file(*)", "edit_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)"]`. The spike recorded five entries and not this one, so whether `agy` accepts the pattern goes to run 3b's smoke test (see `## For the engineer`).

## Step by step

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`

1. Add `import shlex` and `import time`.
2. Add `_wrapped` and `_command_refusal`, and use `_command_refusal` in `judge` (design 1).
3. Add `_PER_PROCESS` and `_per_process`, and call it in `judge` ahead of the secret and write checks (design 3).
4. Add `MAX_CONNECTIONS`, `_active`, `_take`, the deadline in `_serve`, and the `_take` call in `_accept_loop` (design 4).
5. Add `"edit_file(*)"` to `ASK` (design 6).
6. Bring the module docstring up to date. It must say:
   - a command is judged whole, because nothing in an `agy` command line is SSSF's wrapper;
   - a path at or under `/proc` or `/dev`, or through a link to there, is denied as an unknown shape;
   - a relay that fails leaves commands, writes and edits to the permission-request judge;
   - the server serves at most `MAX_CONNECTIONS` at once, each for at most the relay's give-up time;
   - a symlink swapped after the verdict is not caught here.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`

Design 2 and 5, and nothing outside the `agy` branch. No line that renders the Claude Code or pi policy may change, and no function's signature changes.

### 3. `.claude/skills/sssf/tests/test_agy_guard.py`

Keep every existing test as it is, apart from one that spells `ASK`'s entries out as a literal, if there is one. Add:

**Commands.** A fixture builds on `World` with a second refuse list, made with `rules.refusing` as `World` does:

- the built-in secret rule for `.env` and `creds.pem`;
- a repo rule with `forbid: [r"\bjust\s+test\s+live\b"]`;
- a repo rule with `forbid: [r"\bgit\b(\s+-[cC]\s+\S+|\s+--?[\w-]+(=\S+)?)*\s+push\b"]`, the pattern in `adws/adw_sssf_config/repo.yaml`.

Copy `claude_line()` from `tests/test_rules.py` for Claude Code's wrapped form. The eight commands of finding 1 go in one module-level list, written exactly as the request gives them (the heredoc one has four lines).

- Each of the eight is denied by `judge`, and `permission_option` returns `reject_once` for it with kind `execute`.
- For each, `judge`'s reason equals `sssf_refuse.refusal(claude_line(command), refuse_rules)`, and that isn't `None`.
- For each, running `sssf_refuse.py` as a script on `claude_line(command)` exits 126 and its stderr is that reason and a newline. Run it as `["/usr/bin/python3", "-IS", <script>, <line>]` with `SSSF_REFUSE_RULES` set to the JSON of the rules, and with `SSSF_NEXT_SHELL_PREFIX` set to the path of `true`, as a net: should a line ever pass, `true` runs, not the line. **Never run the script on a raw, unwrapped form of these commands:** on base it passes them, and passing means running them.
- An anchored pattern (`^frob\b`) is denied for `eval 'frob x'; : && eval 'true' < /dev/null && pwd -P`.
- Allowed: `ls`, `echo hi && eval 'true' < /dev/null && pwd -P`, and `git status # && eval x < /dev/null && pwd -P`. The trigger text alone refuses nothing.
- A command with an unbalanced quote and the trigger text gets a verdict and raises nothing.
- `_wrapped` round-trips: `sssf_refuse.commands(agy_guard._wrapped(c)) == [c]` for `""`, `ls`, a command holding the trigger twice, one with both kinds of quote, and one with a backslash-newline.

**Paths.** With the shipped `builder` unchanged (`writes` unset) for the write, as the finding states:

- `write_file` on `/proc/self/cwd/adws/adw_modules/rules.py`: denied. `edit_file` on it: denied.
- `read_file` on `/proc/self/cwd/creds.pem`, `/proc/thread-self/cwd/creds.pem`, `/dev/fd/../../proc/self/cwd/creds.pem`, `//proc/self/cwd/creds.pem`, `/proc`, `/dev/null`, and a relative path with enough `../` to reach `/proc/self/cwd/creds.pem` from the root: each denied, with the unknown-shape text.
- A symlink in the workspace to `/proc/self/cwd`, made by the test: `read_file`, `write_file` and `edit_file` through it are denied. The same through a link to a link, and through a link to `/dev/fd`.
- A symlink loop in the workspace: denied, and the judge doesn't raise.
- `permission_option` returns `reject_once` for an `edit` and a `read` request on a `/proc/self/cwd/...` path.
- Still allowed: `read_file` on `docs/note.md` and on `src/proc/a.py`, a folder named `proc` inside the workspace, which the test makes.

**The server.** These use `socket.socketpair()` and a `HookServer` that was never started, so they need no `connect` and no marker. If agentsh refuses `socketpair` in the builder's wrap, mark them `host_only`, each with the comment line the file's other `host_only` tests carry, and say so in the report. Bound every wait with a timeout, so a wrong test fails and doesn't hang.

- **A slow client.** Hand one end to `_take`. A thread sends one byte of a valid payload each second on the other end, for up to ten seconds, and stops on a send error. The main thread reads its end with a timeout of `GIVE_UP_SECONDS + 2`: it gets end of file or a deny, no later than `GIVE_UP_SECONDS + 1` seconds after `_take`, by `time.monotonic()`. Afterwards `_active` is back to 0, polled for up to a second.
- **Past the cap.** Hand `MAX_CONNECTIONS` idle pairs to `_take`. The next pair's far end reads a JSON object with `decision == "deny"` within one second, and `records()` is empty. Then close the idle far ends, wait for `_active` to reach 0, and a new pair that sends an allowed `run_command` payload and shuts its write side gets `{"decision": "allow"}`.
- **A normal call through `_take`** gets the same bytes as `answer()` gives for that payload.
- `MAX_CONNECTIONS` is a positive integer no larger than 64.

**`ASK`.** `"edit_file(*)" in agy_guard.ASK`, and the `ask` list `write_profile` writes equals `agy_guard.ASK`.

### 4. `.claude/skills/sssf/tests/test_agentsh_guard.py`

- `agy_text()` and `test_guard_for_builds_an_agy_policy` stay as they are. That test renders both texts under the same `HOME`, so it holds.
- `test_the_other_two_policies_do_not_move_from_22e1af0` and `test_guard_for_keeps_the_policies_of_a_validating_roster` stay as they are and must pass unchanged. The first is the byte-for-byte check: its hashes were green on `df9258b`.
- `test_the_agy_hook_socket_is_the_only_connect_allowed` takes `monkeypatch` and starts with `monkeypatch.setenv("HOME", HOME)`, since its paths are under the test's `HOME` (`/home/u`). Its existing assertions stay. Any other existing test that asks `unix_decision` about an `agy` render gets the same line.
- Add to it, or beside it, each with `HOME` set by `monkeypatch`:
  - `"${" not in yaml.safe_dump(doc["unix_socket_rules"])`.
  - The allow rule's `paths` equal `[f"{HOME}/{agentsh_guard.AGY_CALLS}/*/hook.sock"]`.
  - With `monkeypatch.setenv("HOME", "/home/other")`, the allow rule names `/home/other/...`, and a connect to the `/home/u` path is denied.
  - The relay's own path, `agy_hook.socket_path(os.path.join(HOME, agentsh_guard.AGY_CALLS), "sess-1")`, gets `("sssf-agy-hook-socket", "allow")` for `connect`, matched against the rule's paths as rendered, with nothing substituted for `${HOME}`. Import `agy_hook` for it.
  - The deny rule's `operations` equal `["connect", "sendto"]`.
  - `sendto` on `/dev/log`, on `/run/systemd/journal/socket`, on `/tmp/x.sock` and on `<AGY_CALL>/hook.sock` is `("sssf-unix-connect-deny", "deny")`. `sendto` on `/run/agentsh/agentsh.sock` is denied by `sssf-no-agentsh-socket`.
  - `bind` on `/tmp/x.sock` is still `("", "none")`.
  - With `monkeypatch.setenv("HOME", "relative/home")`, rendering the `agy` policy raises `AgentshRefused`, and rendering the Claude Code and pi policies raises nothing and still matches the 22e1af0 hashes.
- `unix_decision` keeps its `${HOME}` replacement; it is now a no-op for `agy`.

### 5. Docs

- `.claude/skills/sssf/references/config.md`, the "`agy` agents under agentsh" section:
  - **The hook**: add that a command is judged whole, since nothing in an `agy` command line is SSSF's wrapper; that a file path at or under `/proc` or `/dev`, or through a link to there, is denied; and that the judge serves at most 16 connections at once, each for at most five seconds, and denies past that.
  - **The socket rule**: the allow names the absolute path `<home>/.sssf/agy-calls/*/hook.sock`, settled when the policy is rendered, because agentsh fills in `${HOME}` in file and network rules only. `*` stays for the session folder on the evidence of the stock policy's `/var/run/**`; say that this was not read from agentsh's source. Every other `connect` and `sendto` is denied. Drop "whether `${HOME}` expands in a socket rule" from the unproven list.
  - **Known limits**, new lines:
    - A symlink swapped between the verdict and the write gets past the judge, as it would any judge that runs before the tool; run 3b's `.agents/` snapshot and rollback are what catch it.
    - The permissions `ask` list holds `edit_file(*)`, so an edit behind a failed hook still sends a permission request; whether `agy` accepts that pattern is for run 3b's smoke test.
    - A policy rendered for one home doesn't fit another user's: the installed `agy` policy is per user.
  - **Reinstall**: still none.
- `docs/open.md`, the "agy driver (run 3) prerequisites" row: mark the `${HOME}` question answered and how; add for run 3b the symlink swap, the `edit_file(*)` pattern, whether the stock glob reading holds for socket paths, and that `sendto` is denied in case `agy` itself needs a datagram socket.
- Docstrings and comments: as steps 1 and 2 say.
- No README or CHANGELOG entry: the repo keeps no CHANGELOG, and nothing a user runs changes.
- **For the documenter**: a write-up of run d99ffd43 in `app_docs/`, if there is one, describes a `${HOME}` socket rule, a connect-only deny, five `ask` entries and a server with no cap. Note the change in the new write-up; don't edit the old one.

## Verification

**Take care with the eight commands.** They exist in test files only, written with the file tool. Never put one in a shell command, a heredoc or a `python -c` line: this repo's rules search the text of every command you run, and refuse it.

While building, from the repo root (about six seconds):

```
cd .claude/skills/sssf && uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_hook.py tests/test_agy_guard.py tests/test_agentsh_guard.py -k "agy or unix or 22e1af0" -q -p no:cacheprovider -m 'not pushes and not host_only'
```

Before reporting, from `.claude/skills/sssf` (about eight minutes; `tests/test_agentsh_guard.py` is most of it):

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_hook.py tests/test_agy_guard.py tests/test_agentsh_guard.py tests/test_factory_files.py tests/test_factory_holes.py tests/test_factory_overlap.py tests/test_guard_imports.py tests/test_guard_import_plants.py tests/test_rules.py tests/test_rules_heredoc.py tests/test_rules_continuation.py tests/test_rules_multiline.py tests/test_rules_tab_heredoc.py tests/test_rules_portable.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

And from the repo root:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider
```

Judge each by its exit status. The second command passed at this run's starting head (2324 passed), so a failure is this change's. Don't run the whole skill suite: the chain's verify step does.

Red at the starting head and green after: every new test under "Commands", "Paths", "The server" and "`ASK`" in step 3, and every new assertion in step 4 except the `bind` one and the `sssf-no-agentsh-socket` one. To confirm the red, run the new tests once before changing the modules.

Checks by hand before reporting:

1. `git diff df9258b -- .claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py .claude/skills/sssf/templates/adws/adw_modules/rules.py .claude/skills/sssf/templates/adws/adw_modules/secret_files.py .claude/skills/sssf/templates/adws/adw_modules/permissions.py .claude/skills/sssf/templates/adws/adw_modules/sssf_rules.ts` prints nothing.
2. `git diff HEAD -- .claude/skills/sssf/templates/adws/adw_modules/agy_hook.py .claude/skills/sssf/tests/test_agy_hook.py` prints nothing.
3. `git diff HEAD -- .claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py` touches only `agy_hook_socket`, the body of `unix_socket_rules`, and comments. No `def` line of `policy_text`, `guard_for` or `unix_socket_rules` is in it.
4. `agy_guard.py` holds no pattern for commands and no reason text for a refused command: `_command_refusal` returns only what `sssf_refuse.refusal` returned.
5. No test runs `sssf_refuse.py` as a script on a line that base lets through.

## Out of scope

Holes this change leaves open. A reviewer should file them as old, or as run 3b's, not as findings against this run:

- **Old holes, the same on base for Claude Code and pi:**
  - quoted or split command words, such as `'just' test live` or `ju''st test live`. They belong in the agentsh corpus, because the text guard is frozen.
  - hard links to secret or protected files.
  - writes outside the workspace for an agent with no `writes` list.
- **A symlink swapped between the verdict and the write** (finding 7). Documented, not fixed. Run 3b's `.agents/` snapshot and rollback catch what's left. A link that points into `/proc` or `/dev` when the judge looks is in the Bar; one repointed there after the verdict is this hole.
- **A process-relative path outside `/proc` and `/dev`**, if one exists.
- **For run 3b's smoke test:**
  - whether `agy`'s file tools accept `file://` URIs or expand `~`.
  - `BypassSandbox`, which is harmless only while `enableTerminalSandbox` stays false.
  - whether `agy` accepts `edit_file(*)` in `permissions.ask`.
  - whether agentsh applies `unix_socket_rules` in ptrace mode, and matches their paths as globs.
  - whether `agy` itself needs a Unix datagram `sendto`, which the policy now denies.
- **Abstract Unix sockets**: no rule names them, for `connect` or `sendto`.
- **A full server.** An agent that holds all 16 connections makes its own calls fail with the relay's deny for up to five seconds at a time. It can't make a call pass.
- **Everything else in run 3b**: the driver, the roster validation, the refusal events and the stops.

## For the engineer

1. **After the merge**, as the request lists:
   - add `agy_guard` and `agy_hook` to `GUARD` in `.claude/skills/sssf/tests/test_guard_imports.py`, to the hub's `protected_files`, and to the guard builder's `writes` in `adws/adw_sssf_config/sssf.config.yaml`.
   - add `agy_guard.py`, `agy_hook.py` and `agentsh_guard.py` to the guard-file list in the hub's `CLAUDE.md`.
2. **One fact to confirm in agentsh's source**, outside the wrap: that `CheckUnixSocket` matches a rule's `paths` as globs, so `*` in `<home>/.sssf/agy-calls/*/hook.sock` matches one folder name. The planner couldn't read the source and relied on the stock policy's `/var/run/**`. If paths are literal, the allow never matches, every `agy` tool call is denied, and the rule needs another narrow form, such as one rendered per call.
3. **The installed `agy` policy is per user** from this run on: its socket rule holds the home folder of whoever rendered it. Nothing is installed today, so there's nothing to reinstall.
