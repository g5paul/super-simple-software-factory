# agy permission answers: pick the option by its kind, and accept `Overwrite`

The third real `just agy-smoke` (2026-12-14, after the hook-order runs merged at fd34290) showed the hook-order fix holding, and two driver bugs that refuse every command and every write. This run fixes both and makes the smoke test see the first. The branch starts at main. Review against main.

Read first:
- `docs/research/antigravity-acp.md`, "Messages seen" (corrected in f5642ba)
- `ALLOW_ONCE`, `REJECT_ONCE`, `permission_option`, `ARGS` and `WRITE_*_KEY` in `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`
- `_client_request` in `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`
- the permission requests and the `outcome` check in `.claude/skills/sssf/tests/fixtures/fake_agy.py`
- `check_write` and `check_command` in `.claude/skills/sssf/scripts/agy_smoke.py`

The engineer's goal is the Google roster running soon. Keep the fix to the items below. Don't add a new mechanism. Any smaller harm the review finds goes to `docs/open.md`.

## What the smoke run showed

**Every permission answer was a Reject.** Real agy's `session/request_permission` options are:

```json
[{"optionId": "allow", "kind": "allow_once", ...}, {"optionId": "deny", "kind": "reject_once", ...}]
```

All 25 permission requests in the spike's recorded traffic have these ids and kinds. The research note gave the kinds as the ids, and the driver and the fake were built from it. `permission_option` looks for an option whose `optionId` is `allow_once`, finds none, and answers `reject_once`, which isn't one of agy's ids. agy reads it as a denial. Call A's `run_command` of `echo sssf-smoke-ok` came back `isError: true` with "permission check failed for unsandboxed "echo sssf-smoke-ok": user denied permission to run command". The judge's verdict was allow, so the driver logged no `agy_refused`, and the smoke test's "allowed command" row said pass, because it checks only that a result came back.

It failed closed: nothing ran that the judge didn't allow.

**`write_file` was refused as unknown.** Real agy sent `write_file` with `{"Content": "sssf-smoke", "Overwrite": true, "Path": ".../src/smoke.txt"}`. `ARGS["write_file"]` allows only `Path` and `Content` (plus `toolSummary`), so the judge refused it: "SSSF doesn't know these arguments for it". In the spike's traffic, 5 of 15 edit requests carried `Overwrite`, always with `Path` and `Content`.

## The change

**1. The driver picks the option by its `kind`.** `permission_option` answers with the `optionId` of the option whose `kind` is `allow_once` when the verdict allows and the request offers one, and otherwise with the `optionId` of the option whose `kind` is `reject_once`. The busy answer and the error answer pick the same way. When the request offers no `reject_once` option (a malformed request), keep a safe answer that agy can't read as an allow: say in the docstring what it is and why. The return type can change if `HookServer.permission` and `_client_request` follow; a test that compares against `ALLOW_ONCE` or `REJECT_ONCE` changes with it. An option offered with `kind` `allow_always` is never chosen.

**2. `write_file` and `edit_file` accept `Overwrite`.** Add it as an optional key. The judge reads the write's path as before. A non-boolean `Overwrite` is refused as a call SSSF can't check, as an unknown key is today.

**3. The fake agy speaks like the real one.** Its permission requests offer `{"optionId": "allow", "kind": "allow_once"}` and `{"optionId": "deny", "kind": "reject_once"}`, and it treats any answer but `allow` as a denial, with real agy's text: `permission check failed for unsandboxed "<command>": user denied permission to run command`. Its `write_file` sends `Overwrite: true` as real agy does.

**4. The smoke test checks that the command ran.** `check_command` passes only when the `run_command` result for `echo sssf-smoke-ok` has no `isError` and its text holds `sssf-smoke-ok`. A result with `isError` fails, and the detail quotes the first 200 characters of its text. `check_write` passes only when the result has no `isError` and the file holds the text, as now.

**5. Docs.** `references/config.md`'s agy lines and `docs/designs/agy-driver.md` say the driver picks the option by `kind`, and name the `Overwrite` key.

Keep every other guard module and every script but `agy_smoke.py` byte for byte as on main.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py` or call the functions directly.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.

## The bar

**Red on main and green after:**
- `permission_option` on a request with the real options above and an allowed `run_command` returns `allow`.
- The same request with a command a refuse rule matches returns `deny`.
- A busy answer, with the real options, returns `deny`.
- The judge allows `write_file` with `{"Path": "<repo>/src/a.txt", "Content": "x", "Overwrite": true}` for an agent that may write `src/`.
- Against the fake agy, an allowed `run_command` runs: its result has no `isError`.
- `check_command` fails on the smoke run's A events above, a `run_command` result with `isError: true` and the denial text.

**Unchanged:**
- A request offering only `allow_always` and `reject_once` never gets the `allow_always` id.
- `write_file` with `Overwrite: "yes"` or with an unknown key is refused as one SSSF can't check.
- A write to a path the agent may not write is refused, with or without `Overwrite`.
- The three-refusal stop, the busy count and the hook-order behaviour pass their tests as on main.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.

## For the engineer, after the merge

Restamp, then run `just agy-smoke ~/github/sssf-install` again. The allowed write, allowed command and refuse rule rows should run for the first time.
