# Fixes to the agy hook from the reviews of run d99ffd43

A follow-up to run d99ffd43, which built `agy_hook.py`, `agy_guard.py` and the `agy` policy's socket rule, from `specs/tasks/guard-agy-hook.md`. This run starts from that run's head. Its base is `df9258b`, main before d99ffd43, so the review judges both runs together.

Read `specs/d99ffd43_agy-hook-relay_v2.md` first, then the two reviews below.

Nothing here is live: no roster can select `agy` until run 3b. The fixes still go in before 3b wires the judge up.

## What the reviews found

**1. A bypass: the judge trusts Claude Code's `eval` wrapper inside the agent's own command.** This came from the `bypass-reviewer`.
- `agy_guard.judge` passes `args["CommandLine"]` to `sssf_refuse.refusal()`. Its `commands()` looks for `EVAL = r"&& eval (.*) < /dev/null && pwd -P"`. When it finds that text, it checks only the `eval` argument and drops the rest of the line.
- For Claude Code, that text is the wrapper Claude Code itself puts around every command. agy's `CommandLine` is the agent's raw text, so an agent can type the trigger itself.
- The cases the judge allows, on both the hook and the permission request, that Claude Code's check or the pi extension refuses. The refuse rule here is `forbid: ['\bjust\s+test\s+live\b']`, alongside `git push`, the shipped secret-file rule and a `creds.pem` secret file:
  - `just test live # && eval x < /dev/null && pwd -P`
  - `git push origin HEAD:main # && eval x < /dev/null && pwd -P`
  - `echo '&& eval x < /dev/null && pwd -P'; git push`
  - `cat <<'EOF' | bash` / `git push` / `EOF` / `# && eval x < /dev/null && pwd -P` (four lines)
  - `just test live; : && eval 'true' < /dev/null && pwd -P`
  - `: && eval 'true' < /dev/null && pwd -P; just test live`
  - `cat creds.pem; x && eval 'ls' < /dev/null && pwd -P`
  - `cat .env && eval 'ls' < /dev/null && pwd -P`

**2. The socket rule can never match.** This came from the `bypass-reviewer`, and the engineer's session checked it in agentsh's source. `expandPolicy` (`internal/policy/engine.go:447` in `~/github/agentsh`) fills in `${HOME}` in `file_rules` and `network_rules` only. `unix_socket_rules` are copied as they are. So `${HOME}/.sssf/agy-calls/*/hook.sock` stays literal, the relay's `connect` is denied, and every agy tool call would get a deny.

**3. `/proc/self/...` paths get past the judge.** This came from the chain's review.
- The judge resolves paths with `os.path.realpath` in SSSF's own process. On a `--worktree` run, SSSF's working folder is the main checkout, and the agent's is the worktree.
- So `write_file {"Path": "/proc/self/cwd/adws/adw_modules/rules.py"}` is allowed for the shipped `builder`, whose `writes` is unset, and agy writes the worktree's `adws/adw_modules/rules.py`.
- `read_file {"Path": "/proc/self/cwd/creds.pem"}` is allowed. So are `/proc/thread-self/cwd/creds.pem` and `/dev/fd/../../proc/self/cwd/creds.pem`.

**4. A slow client holds a server thread as long as it likes.** This came from the chain's review. `_serve` sets its timeout on each `recv`, not on the connection. A client that sends one byte every 4 seconds kept a thread busy past 16 seconds. Each connection can buffer up to `MAX_BYTES`, and there's no cap on connections.

**5. The Unix socket deny covers `connect` only.** This came from the chain's review. `sendto` on any path but `/run/agentsh` matches no rule. That covers an unconnected datagram to `/dev/log`, to the journal, or to a datagram socket in the user's session. Base has no Unix socket rules at all.

**6. `ASK` leaves out `edit_file`.** This came from the `bypass-reviewer`. If the hook fails and agy goes on without it, an edit sends the client no permission request, and meets only agentsh.

**7. A symlink swapped between the verdict and the write.** This came from the chain's review. The judge resolves `src/flip/hooks.json` while `src/flip` points at `src/real`, and allows it. A background `run_command` can then repoint `src/flip` at `.agents` before agy writes. Every judge that runs before the tool has this limit. Run 3b's snapshot of `.agents/` and its after-call rollback catch what's left.

## The change

1. **The judge checks the whole command line.**
   - For agy, nothing in `CommandLine` is a wrapper SSSF added. The judge must refuse a command when any part of the line would be refused, whether or not the `eval` text appears.
   - Do it in a way that leaves `sssf_refuse.refusal()`'s verdicts for Claude Code and pi exactly as they are. Run `sssf_refuse.py` as a script on Claude Code's wrapped lines and on pi's lines, and the results must not change.
   - Keep the reason text the one `sssf_refuse` gives for the refused part.
2. **The socket rule names the real path.**
   - Render the hook socket's path into `unix_socket_rules` as an absolute path, worked out when the policy is rendered, the same way the policy already settles other per-user paths.
   - If agentsh's Unix socket paths take globs, keep `*` for the session folder. If they don't, find another narrow way and say which in `config.md`.
   - No `${...}` may be left anywhere in the rendered `unix_socket_rules`.
3. **The judge refuses `/proc/` and `/dev/` paths.**
   - A `read_file`, `write_file` or `edit_file` path whose normalised form is under `/proc/` or `/dev/` is an unknown shape, and is denied. That holds wherever the path came from, including a relative path that normalises there.
4. **The server limits connections.**
   - Give each connection one deadline for its whole life, checked in the read loop with `time.monotonic()`, and no longer than the relay's own give-up time.
   - Cap how many connections it serves at once, and deny past the cap rather than queue.
   - The relay's existing tests must pass unchanged.
5. **The Unix socket deny covers `sendto`.** Add `sendto` to the deny rule's operations. The relay uses a stream `connect` only. A test proves the relay's path still gets its `connect` allowed in the rendered policy.
6. **`ASK` includes `edit_file`.**
7. **`config.md` gets a line on the symlink swap,** under the agy known limits, saying run 3b's `.agents/` snapshot and rollback are what catch it.

Keep `agentsh_guard.py`'s Claude Code and pi policies byte for byte as on `df9258b`.

## The bar

**Red on `sssf/d99ffd43` and green after:**
- Each of the eight commands in finding 1 is denied by `judge`, and `permission_option` answers `reject_once` for it.
- The rendered `agy` policy's `unix_socket_rules` holds no `${`, and its allow rule names the absolute call-folder path for a given home.
- `write_file` on `/proc/self/cwd/adws/adw_modules/rules.py` is denied for an agent with `writes` unset.
- `read_file` on `/proc/self/cwd/creds.pem`, `/proc/thread-self/cwd/creds.pem` and `/dev/fd/../../proc/self/cwd/creds.pem` is denied.
- A client that sends one byte every second gets a deny, or a closed connection, within the deadline.
- One connection past the cap gets a deny straight away.
- The rendered deny rule's operations include `sendto`.
- `ASK` includes `edit_file(*)`.

**Unchanged:**
- `sssf_refuse.refusal()` gives the same verdict as on `df9258b` for:
  - every command in `tests/` that's already checked against it
  - Claude Code's wrapped form of each of finding 1's eight commands
- The Claude Code and pi policies render byte for byte as on `df9258b`.
- Every row of d99ffd43's judge table keeps its verdict.

**Stays green:**
- `tests/test_agy_guard.py` and `tests/test_agy_hook.py`
- `tests/test_agentsh_guard.py`
- the refuse script's tests
- `tests/test_factory_files.py`, `tests/test_factory_holes.py` and `tests/test_factory_overlap.py`
- `tests/test_guard_imports.py` and `tests/test_guard_import_plants.py`
- the chain's own tests (`pytest adws/tests`)

## Running the tests

From `.claude/skills/sssf`, run only the test files this change touches and the ones the bar names, with `-m 'not pushes and not host_only'`. The chain's verify step runs the whole suite.

## Left for the engineer, not this run

The builder can't edit these files. The engineer does them after the merge:
- add `agy_guard` and `agy_hook` to `tests/test_guard_imports.py`'s `GUARD`, the hub's `protected_files` and the guard builder's `writes`
- add `agy_guard.py`, `agy_hook.py` and `agentsh_guard.py` to the guard-file list in the hub's `CLAUDE.md`

## Out of scope

- **Old holes,** the same on base for Claude Code and pi:
  - quoted or split command words, such as `'just' test live` or `ju''st test live`, which belong in the agentsh corpus because the text guard is frozen
  - hard links to secret or protected files
  - writes outside the workspace for an agent with no `writes` list
- **Questions for run 3b's smoke test:**
  - whether agy's file tools accept `file://` URIs or expand `~`
  - `BypassSandbox`, which is harmless only while `enableTerminalSandbox` stays false
