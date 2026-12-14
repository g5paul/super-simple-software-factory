# agy driver: wait for the hook's verdict when agy reports a call in progress

The second real `just agy-smoke` (2026-12-13, after the policy home fix merged at aca099f) got past sign-in, and then every tool call stopped with `AgyHookMissed`. The hook worked; the driver checked for its verdict too early. This run fixes the order. The branch starts at main. Review against main.

Read first:
- `docs/designs/agy-driver.md`, decisions 18 (the driver judges) and 22 (a call with no verdict stops the run)
- `_tool`, `_bind` and `records_check` in `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`
- `HookServer` and `records` in `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`, and `HOOK_TIMEOUT` in `agy_hook.py`
- `run_tool` in `.claude/skills/sssf/tests/fixtures/fake_agy.py`

The engineer's goal is the Google roster running soon. Keep the fix to the items below. Don't add a new mechanism. Any smaller harm the review finds goes to `docs/open.md`.

## What the smoke run showed

Every call (a `write_file` to `src/smoke.txt`, `run_command` `echo sssf-smoke-stop`, two parallel `echo` commands) raised `AgyHookMissed: agy reported 'run_command' in_progress (...) with no verdict from SSSF's hook, so the relay didn't run or didn't answer.`

agentsh's event store shows the relay did start each time: `/usr/bin/python3 -I ~/.sssf/agy-bin/hook/agy_hook.py ~/.sssf/agy-calls` was allowed at 00:57:57.232, and the call's agentsh session ended at 00:57:57.252, while the relay was still loading its libraries. The next relay was the same: started at 00:58:01.810, its session ended at 00:58:01.832.

**The cause.** Real agy announces a tool call with status `in_progress` *before* it runs the PreToolUse hook. The spike's recordings (2026-12-10, `hook_wild`) show the order for every tool:

| Tool | ACP `tool_call` with `in_progress` | Hook ran | Then |
|---|---|---|---|
| run_command | .706 | .726 | `pending` + permission request .733, `in_progress` .734, `completed` .739 |
| search_web | .538 | .556 | `completed` 5 s later |
| invoke_subagent | .650 | .670 | `completed` .712 |

`_tool` calls `_bind` on the first `in_progress`, `_bind` finds no record yet, and raises `AgyHookMissed`. The driver then ends the call and agy with it.

The tests didn't catch it because `fake_agy.run_tool` runs the hook first and only then reports `pending`, `in_progress`, `completed`.

The hook's input matches ACP's exactly: in the spike, the hook's `toolCall.name` and `toolCall.args` equal ACP's `name` and `rawInput` (and `args`) for all four calls. So binding by name and args is sound once the order is handled.

## The change

**1. A call in progress waits for its verdict.** When `_bind` finds no unbound record matching an `in_progress` call, it waits for the relay's record to arrive and looks again, until a match turns up or `agy_hook.HOOK_TIMEOUT` plus a small margin has passed. Only then does it raise `AgyHookMissed`, with today's message. The `HookServer` judges on its own threads, so the driver's reader can wait without stopping verdicts from arriving; keep it that way. Prefer waiting on a condition the server signals when it adds a record over a sleep loop, if the server makes that simple; otherwise a short poll is fine.

**2. A finished call with no verdict still stops the run.** A call first seen as `completed` or `failed` gets the same wait, then raises `AgyHookMissed` as today. A call the hook denied and agy reports `completed` still raises `AgyDeniedCallRan`. Binding rules stay as they are: one record binds one run, a changed name or args is a new run, a finished call reported again needs a new record.

**3. The fake agy follows real agy's order.** `fake_agy.run_tool` sends the call's first `tool_call` update with status `in_progress` before it runs the relay, then follows the order in the table: for a call that asks permission, `pending` with the permission request, then `in_progress`, then `completed` or `failed`; for a call that doesn't, `completed` or `failed`. Steps that set `report` keep replacing the sequence as now. Add a step option that delays the relay by a given number of seconds, so a test can hold the record back.

**4. Docs.** The module docstring of `agent_agy.py`, the `AgyHookMissed` docstring, decision 22 in `docs/designs/agy-driver.md` and `references/config.md`'s agy lines say that agy reports a call in progress before its hook runs, and that the driver waits up to the hook's timeout for the verdict before it stops the run.

Keep every other guard module byte for byte as on main, and every script.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py` or call the functions directly.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.
- Keep waits short in tests: patch the timeout down rather than wait 10 seconds.

## The bar

**Red on main and green after:**
- With the fake agy reporting `in_progress` before its relay runs, an allowed `run_command` completes, and the run ends without an error.
- The same with a relay delayed by 0.5 seconds.
- Two calls in one turn, each reported `in_progress` before its relay runs, both bind to their own records.

**Unchanged:**
- A step with `skip_hook` raises `AgyHookMissed`, after the (patched) timeout, not before it.
- A call the hook denied and the fake reports `completed` (`report_completed_anyway`) raises `AgyDeniedCallRan`.
- A relay delayed past the (patched) timeout raises `AgyHookMissed`.
- A finished call reported again with no second record raises `AgyHookMissed`.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.

## For the engineer, after the merge

Restamp, then run `just agy-smoke ~/github/sssf-install` again. The policy doesn't change, so no `sudo` step.
