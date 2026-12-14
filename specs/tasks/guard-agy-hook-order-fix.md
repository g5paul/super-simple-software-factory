# agy hook order, follow-up: stop before agy gives up on a frozen relay

Guard run c5bb8fa7 passed the chain. The hub's bypass-reviewer then found two bypasses in its new verdict wait. This run fixes those two and nothing else. The branch starts at c5bb8fa7's head (5e39fb7). Review against `f117453`, so the review covers c5bb8fa7 and this follow-up together.

Read first:
- `specs/c5bb8fa7_agy-verdict-wait.md`, the last spec
- `_tool`, `_bind`, `records_check` and the sign-in timer (`AUTH_SECONDS`, `expire`) in `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`
- `GIVE_UP_SECONDS` and `HOOK_TIMEOUT` in `agy_hook.py`
- `docs/research/antigravity-acp.md`, "A broken hook fails open"

The engineer's goal is the Google roster running soon. These are filed in `docs/open.md` on main and are out of scope here:
- an agent that kills its relay outright, so agy runs the call at once (needs an agentsh signal rule)
- the silence watchdog getting no input during the wait
- a flood of `hook.sock` connections past `MAX_CONNECTIONS`
- a record planted through `hook.sock`, and a leftover record binding a later call with the same name and args

## Why c5bb8fa7 lets calls through

Real agy reports a call `in_progress` about 20 ms before it runs the PreToolUse hook. agy ignores a hook that runs past its timeout and runs the call. SSSF sets that timeout to `agy_hook.HOOK_TIMEOUT`, 10 s. An agent can freeze its own relay with a background `pkill -STOP` loop, which agentsh allows inside the session.

Before c5bb8fa7, the driver stopped the run at the first `in_progress` with no record, before the hook started, so a frozen relay never let a call run. c5bb8fa7 waits `VERDICT_WAIT` = `HOOK_TIMEOUT + 2` = 12 s for the record. The bypass-reviewer reproduced two ways through that wait, with a copy of `tests/fixtures/fake_agy.py`:

- **B1. A relay frozen before it reaches the judge.** No record arrives. agy gives up on the hook at 10 s and runs the call; the driver stops the run at 12 s. A `read_url` the hook always denies ran. With the wait patched to 6 s, the run stopped at 6.05 s and nothing ran.
- **B2. A relay frozen after the judge recorded a deny.** The deny record binds within milliseconds, so the wait ends at once. agy gives up on the frozen relay at 10 s and runs the call. If agy then reports the call `failed`, as a fetch that got an HTTP 500 would be, the driver counts an ordinary hook deny and the run goes on. If agy reports it `completed`, `AgyDeniedCallRan` stops the run, but only after the call ran. Shortening the wait doesn't help here.

## The change

**1. The verdict wait ends before agy gives up on the hook.**
- `VERDICT_WAIT` becomes `agy_hook.GIVE_UP_SECONDS + 1`, 6 s. The relay itself answers or prints a deny within `GIVE_UP_SECONDS`, so a working relay's record lands inside the wait.
- `agent_agy.py` refuses to load if `VERDICT_WAIT` is not less than `agy_hook.HOOK_TIMEOUT`, so a later change to either constant can't reopen B1 quietly.

**2. A call bound to a deny must end `failed` within `VERDICT_WAIT` of binding, or the run stops.**
- When a call binds to a deny record, the driver starts a deadline of `VERDICT_WAIT`. If agy hasn't reported that call `failed` by then, the driver stops agy's process tree and raises an `AgyRefused` subclass. Its message says agy didn't end a call SSSF's hook denied, names the tool and its arguments (cut to 200 characters), and says the run is stopped because the call may run.
- agy's output can go quiet while it waits on a frozen relay, so the deadline can't wait for the next line from agy. Use a timer, as the sign-in step does with `AUTH_SECONDS`. Cancel it when the call reports `failed`, and cancel every pending one when the run ends any other way.
- This deadline is a new mechanism, and the engineer decided on 2026-12-13 to add it. It is in scope.
- A deny-bound call reported `completed` still raises `AgyDeniedCallRan`, as now. The deadline is in addition to that check.
- The spike didn't time how fast real agy reports a hook-denied call `failed`. The model quoted the deny's reason in the same turn, so it should be well under 6 s. The engineer's `agy-smoke` run after the merge confirms it: its denied-call row fails if the deadline fires on an ordinary deny.

**3. `fake_agy` can play a frozen relay.** Add a step option that matches what real agy does with a frozen relay:
- `frozen_relay: <seconds>`: report `in_progress`, don't run the relay, wait that long (agy's hook timeout), append `<name> RAN` to a marker file the step names (the call runs), then report a status.
- `relay_records_first: true`: run the relay once before the wait, so a record exists, and then wait as above.
- `status_after_run`: the status reported after the call runs, `completed` by default, or `failed`.

**4. Docs.** Fix what c5bb8fa7 wrote to say what the code now does:
- the `agent_agy.py` docstring, and the `AgyHookMissed` docstring
- `docs/designs/agy-driver.md` decision 22
- `.claude/skills/sssf/references/config.md`
- the "agy verdict wait, from guard run c5bb8fa7" row in `docs/open.md`. Edit only that row: main has newer rows, and the merge adds them.

Keep `agy_guard.py`, `agy_hook.py`, every policy, the server config and every other guard module byte for byte as on 5e39fb7.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py`.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.
- **Keep the frozen-relay tests fast.** Patch `HOOK_TIMEOUT`, `GIVE_UP_SECONDS` and `VERDICT_WAIT` down together, keeping their order, rather than waiting 10 s per test. Keep one test at the real constants for B1, so the shipped numbers are proved once.

## The bar

**Red on 5e39fb7 and green after.** For each, the marker file is empty when the run ends, and the run ends with an `AgyRefused` before the step's `frozen_relay` time:
- B1: a `read_url` step with `frozen_relay` at `HOOK_TIMEOUT`, at the real constants.
- B2, completed: a `read_url` step with `frozen_relay` and `relay_records_first`.
- B2, failed: the same with `status_after_run: failed`. `run()` must not return normally.

**Unchanged:**
- An allowed `run_command` reported `in_progress` before the relay completes, with no relay delay and with a 0.5 s relay delay.
- Two calls bind to their own records.
- A call the hook denies, which fake agy reports `failed` at once, counts as one refusal and the run goes on.
- `skip_hook` raises `AgyHookMissed`. `report_completed_anyway` raises `AgyDeniedCallRan`. A finished call reported again raises `AgyHookMissed`.
- Every policy and the server config render byte for byte as on 5e39fb7.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.

## For the engineer

After the merge, restamp the hub, then run `just agy-smoke ~/github/sssf-install` (no sudo). Every row should pass, including the denied-call row, which shows the deny deadline doesn't fire on an ordinary deny.
