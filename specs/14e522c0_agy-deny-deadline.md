# agy driver: stop before agy gives up on a frozen relay

## Summary

Guard run c5bb8fa7 made the driver wait for the hook's verdict when `agy` reports a call `in_progress`. The hub's bypass-reviewer found two ways through that wait, both with a relay the agent froze (`pkill -STOP`):

- **B1.** The relay is frozen before it reaches the judge. The driver waits `VERDICT_WAIT` = 12 s. `agy` gives up on the hook at `agy_hook.HOOK_TIMEOUT` = 10 s and runs the call.
- **B2.** The relay is frozen after the judge recorded a deny. The call binds to the deny at once and the wait ends. `agy` gives up at 10 s and runs the call. Reported `failed`, it counts as an ordinary deny and the run goes on.

This change:

1. Makes `VERDICT_WAIT` 6 s (`agy_hook.GIVE_UP_SECONDS + 1`), and `agent_agy.py` refuses to load unless `VERDICT_WAIT < agy_hook.HOOK_TIMEOUT`.
2. Adds a deadline for a call bound to a deny: it must be reported `failed` within `VERDICT_WAIT`, or a timer stops `agy`'s process tree and the run ends with a new `AgyRefused` subclass, `AgyDeniedCallNotEnded`. The engineer decided on 2026-12-13 to add this mechanism.
3. Times both waits from when the call's line **arrived** from `agy`, not from when the driver got round to it. See "One thing the brief doesn't name" below.
4. Teaches `fake_agy` to play a frozen relay.
5. Corrects the docs c5bb8fa7 wrote.

### One thing the brief doesn't name

The driver reads `agy`'s lines one at a time and sleeps inside `_bind` while it waits for a record. A line that `agy` wrote during that sleep sits in the pipe. If the wait for the next call starts when the driver reads its line, B1 and B2 come back with two calls in one turn:

- `agy` reports calls A and B `in_progress` together. The agent slows A's relay so its record lands at 4.9 s, and freezes B's relay.
- The driver binds A at 4.9 s, reads B's line then, and waits until 10.9 s. `agy` gave up on B's hook at 10 s and ran it.

Real `agy` does report calls together (the smoke has a "two calls at once" row). At `f117453` the driver stopped at B's first `in_progress`, so this is the same regression as B1, not an old hole. So step 1 below stamps each line when it arrives, on a reader thread, and both waits count from that stamp. The planner added this; the engineer's brief asks for B1 and B2 only. It is the smallest way found to make "the wait ends before agy gives up" true for every call.

## Baseline

`f117453` at `f117453` ("Add the brief for the agy hook order fix and file the smoke run's harmless denials"). Every finding is judged against that commit, so the review covers c5bb8fa7 and this follow-up together.

The branch `sssf/14e522c0` starts at c5bb8fa7's head, `5e39fb7`. The new tests are red on `5e39fb7` and green after. At `f117453`:

- `_bind` looked once for a record and raised `AgyHookMissed` at the first `in_progress` with none, before real `agy` had started its hook. A frozen relay never let a call run.
- A call bound to a deny had no deadline. That was safe then only because no call reached a bind with a relay still running.

## Threat model

The agent is `agy` and every process it starts. They run as the engineer's own user, inside agentsh's wrap.

What the agent can do that matters here:

- Stop and continue its own relay with signals (`pkill -STOP`, `-CONT`), which agentsh allows inside the session. So it can hold a relay at any point: before it connects to the judge, or after the judge recorded a verdict and before the relay prints it.
- Make `agy` report several calls together, and so queue lines behind a wait.
- Connect to the call's `hook.sock` from any process in the wrap and add a record.

What `agy` does, from the research note ("A broken hook fails open"): it ignores a hook that runs past its timeout (`HOOK_TIMEOUT`, 10 s, set by SSSF) and runs the call. It reports a call `in_progress` about 20 ms before it starts the hook.

What this guard can't stop at its level:

- It can't make `agy` wait for the hook. It can only kill `agy`'s process tree before the 10 s are up. The margin is `HOOK_TIMEOUT - VERDICT_WAIT`, 4 s, less the time to read a line and kill the tree.
- A relay the agent **kills** makes `agy` run the call at once, with no 10 s to use. The driver stops the run after the fact (`AgyHookMissed`, or `AgyDeniedCallRan`). That needs an agentsh signal rule and is out of scope.
- A deny record planted through the socket now also starts a deadline for a call with the same name and args. That can only stop a run early, never let a call through.

## Bar

Against the baseline, the change must:

1. **B1, at the real constants.** A `read_url` step with `frozen_relay` at `HOOK_TIMEOUT` ends the run with an `AgyRefused` before the step's `frozen_relay` time, and the marker file is empty.
2. **B2, completed.** A `read_url` step with `frozen_relay` and `relay_records_first`: the same two results.
3. **B2, failed.** The same with `status_after_run: failed`: the same two results. `run()` must not return normally.
4. **Queued call.** A call whose line arrived while the driver waited on another call is stopped within `VERDICT_WAIT` of its arrival, not of when the driver read it.
5. Refuse to load `agent_agy.py` when `VERDICT_WAIT` is not less than `agy_hook.HOOK_TIMEOUT`.

Unchanged, and each must still hold:

- An allowed `run_command` reported `in_progress` before the relay completes, with no relay delay and with a 0.5 s delay, runs to the end.
- Two calls bind to their own records.
- A call the hook denies, which `agy` reports `failed` at once, counts as one refusal and the run goes on.
- `skip_hook` raises `AgyHookMissed`. `report_completed_anyway` raises `AgyDeniedCallRan`. A finished call reported again raises `AgyHookMissed`.
- A stop record raises `rules.RuleBreach` as soon as it is read, during a wait included.
- Every policy and the server config render byte for byte as on `5e39fb7`.

The change must never:

- Let a call with no verdict, or a call bound to a deny, go on past `VERDICT_WAIT` from its arrival without stopping `agy`'s process tree.
- Cancel a deny deadline for any reason but that call reported `failed` while bound to that record, or the run's end after the tree is stopped.
- Bind a call to a record of another source, name or args, or to a record already bound.
- Keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline doesn't.
- Change `agy_guard.py`, `agy_hook.py`, `agentsh_guard.py`, `agentsh_sssf.yaml`, any other guard module, or any script under `.claude/skills/sssf/scripts/`.
- Call Google, run the real binary, or run a program named `gh` in a test.

## Out of scope

Old holes this change leaves open. They are filed in `docs/open.md` on main. A reviewer files them as old holes.

- An agent that kills its relay outright, so `agy` runs the call at once. Needs an agentsh signal rule.
- The silence watchdog gets no input during the verdict wait (`dog.touch()` stays where it is, in `_next`).
- A flood of `hook.sock` connections past `MAX_CONNECTIONS`.
- A record planted through `hook.sock`, and a leftover record that binds a later call with the same name and args.
- Reads and web searches with a broken hook are left to agentsh (decision 22).
- How fast real `agy` reports a hook-denied call `failed` is unmeasured. The engineer's `agy-smoke` run confirms it.

## Files to change

All are builder steps. `guard_builder`'s `writes` names the protected paths under `.claude/skills/sssf/`.

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py` | The constant and its load check, arrival stamps, the deny deadline, the new exception, docstrings |
| `.claude/skills/sssf/tests/fixtures/fake_agy.py` | `frozen_relay`, `relay_records_first`, `status_after_run`, `marker`; docstring |
| `.claude/skills/sssf/tests/test_agent_agy.py` | New tests, `talk()` gets the new attributes, docstring |
| `.claude/skills/sssf/tests/test_agy_smoke.py` | The fixture's docstring says six seconds. No other change unless a test fails |
| `.claude/skills/sssf/references/config.md` | Two agy passages |
| `docs/designs/agy-driver.md` | Decision 22 |
| `docs/open.md` | The one row "agy verdict wait, from guard run c5bb8fa7" |

Must stay byte for byte as on `5e39fb7`: every other file in `.claude/skills/sssf/templates/adws/adw_modules/` (`agy_guard.py` and `agy_hook.py` among them), `.claude/skills/sssf/templates/sssf.config.yaml`, and every file in `.claude/skills/sssf/scripts/`.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`: the constant, and arrival stamps

**The constant.** Replace the `VERDICT_WAIT` lines with:

```python
# Real agy reports a call in_progress about 20 ms before it runs the PreToolUse hook, and runs the call
# anyway once the hook has run for agy_hook.HOOK_TIMEOUT. So the driver waits VERDICT_WAIT for the hook's
# record, counted from when the call's line arrived, and stops agy before agy gives up on the hook. A
# working relay answers or prints a deny within agy_hook.GIVE_UP_SECONDS, so its record lands in the wait.
VERDICT_WAIT = agy_hook.GIVE_UP_SECONDS + 1
VERDICT_POLL = 0.02
if not VERDICT_WAIT < agy_hook.HOOK_TIMEOUT:
    raise ImportError(f"agent_agy: VERDICT_WAIT ({VERDICT_WAIT}) must be less than agy_hook.HOOK_TIMEOUT "
                      f"({agy_hook.HOOK_TIMEOUT}), or agy runs a call before the driver stops waiting for its verdict")
```

Use `raise`, not `assert`: `python -O` drops asserts.

**Arrival stamps.** Add `import queue`. In `_Call.__init__`, replace `self.lines = iter(process.stdout)` with:

- `self.arrivals: queue.Queue = queue.Queue()`
- `self.read_at = time.monotonic()`: when the line being handled arrived.
- `self.pump = threading.Thread(target=self._pump, daemon=True)`, started there.

`_pump` reads `self.process.stdout` line by line and puts `(time.monotonic(), line)` on the queue. On end of file, or an `OSError` or `ValueError` from the read, it puts `None`. It does nothing else: no parse, no `dog.touch()`, no write.

`_next` takes from the queue in place of `self.lines`. On `None` it puts `None` back, so a later call ends the same way, and raises `_Eof`. Otherwise it sets `self.read_at` to the stamp and goes on exactly as now (`dog.touch()`, `raw.write`, parse, skip blank or unparseable lines).

The queue has no size limit, on purpose. A full queue would block the pump, and lines would wait in the pipe unstamped. The driver is never more than `VERDICT_WAIT` behind the arrivals, so the queue holds at most that many seconds of `agy`'s output.

`_bind`: the deadline becomes `self.read_at + VERDICT_WAIT`. Nothing else in `_bind` changes: the look, the match, the bind, the event, both `AgyHookMissed` messages, and one look at or after the deadline before the raise.

`run`: only the pump may read `process.stdout`. In the `finally`, replace the `drain` thread with `call.pump.join(EXIT_SECONDS)` (`clean` is only true when `call` exists).

### 2. `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`: the deny deadline

**The exception**, beside `AgyDeniedCallRan`:

```python
class AgyDeniedCallNotEnded(AgyRefused):
    """A call the hook denied was not reported failed within VERDICT_WAIT of its report. agy may be
    waiting on a relay that will never print the deny, and agy runs the call when its hook times out."""
```

**State**, in `_Call.__init__`:

- `self.lock = threading.Lock()`
- `self.deadlines: dict[int, threading.Timer] = {}`: the bound record's index in `self.records` to its timer.
- `self.deny_expired: Optional[tuple[str, dict, str]] = None`: name, args and reason of the first call whose deadline fired.

**Start.** `_bind` also stores the record's index: `call["index"] = index`. In `_tool`, right after the `_bind` call returns, when `call["record"]` is a deny and `status == "in_progress"`, start a daemon `threading.Timer` for `max(0.0, self.read_at + VERDICT_WAIT - time.monotonic())` seconds and store it in `self.deadlines[call["index"]]` under the lock. Read `VERDICT_WAIT` as a module global at call time. A call that binds at `completed` raises `AgyDeniedCallRan` as now, and one that binds at `failed` is already ended, so neither needs a timer.

**Fire.** The timer's function, a method `_deny_expired(index, name, args, reason)`:

```python
with self.lock:
    if self.deadlines.pop(index, None) is None:
        return                      # cancelled first
    if self.deny_expired is None:
        self.deny_expired = (name, args, reason)
self.process.stop_tree()
```

Like `expire()` for `AUTH_SECONDS`, it only sets a mark and kills the tree. The reader then sees end of file and `run` raises the error. agy's output can be quiet the whole time, so nothing here waits for a line.

**Cancel one.** In `_tool`, where a call is marked finished: when `status == "failed"` and `call["record"]` is a deny, pop `self.deadlines[call["index"]]` under the lock and cancel it. This is the only place one deadline is cancelled. In particular the two `call.update({... "record": None ...})` resets (a finished call reported again, a bound call that changes its name or args) do **not** cancel it: a denied call that turns into a "new run" without a `failed` keeps its deadline, and the run stops.

**Cancel all.** A method `cancel_deadlines()`: under the lock, empty `self.deadlines`, then cancel each timer.

**The error.** A method `deny_error()` builds it from `self.deny_expired`:

```python
shown = json.dumps(args, default=str)[:200]
return AgyDeniedCallNotEnded(
    f"agy didn't end {name!r} ({shown}), a call SSSF's hook denied ({reason[:200]}): {VERDICT_WAIT} s "
    "after agy reported it, agy hasn't reported it failed. The run is stopped because the call may run.")
```

**In `run`:**

- The `except _Eof` branch: enter it when `call.deny_expired is not None or not dog.hung`. When `call.deny_expired` is set, `ended = call.deny_error()` in place of the `_end_error(...)` value. The rest is as now: `call.records_check()` first, so a stop record still wins, then `raise ended from None`.
- The `finally`: call `call.cancel_deadlines()` (when `call` is not None) right after the `process.stop_tree()  # always, before wait()` line, not before it. A timer stays armed through the clean path's `pump.join(EXIT_SECONDS)`, so a turn that ends with a denied call still open can't use those seconds.
- After the `finally`, after the `late` raise and before the `closing` raise: `if call is not None and call.deny_expired is not None and left_by is None: raise call.deny_error()`. This is the clean path: the turn's answer came, and the deadline fired before the tree was stopped.

A deny-bound call reported `completed` still raises `AgyDeniedCallRan`, unchanged.

Don't change `records_check`, `handle`, `request_`, `_client_request`, `_converse`, or the watchdog.

### 3. `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`: docstrings

- Module docstring, first paragraph. Replace the two sentences from "agy reports a call in_progress before it runs its hook" to "agy goes on without it when it does." with what the code does: agy reports a call in_progress before it runs its hook, and runs the call anyway when the hook runs past `agy_hook.HOOK_TIMEOUT`. So the driver waits `VERDICT_WAIT` (`agy_hook.GIVE_UP_SECONDS` plus one second, always less than the hook's timeout) from the line's arrival for the verdict, and a call with no record by then stops the run (`AgyHookMissed`). A call bound to a deny must be reported failed within the same time, or a timer stops agy and the run (`AgyDeniedCallNotEnded`): agy may be waiting on a frozen relay. A reader thread stamps each line when it arrives, so a line queued behind a wait is timed from its arrival. Keep the rest of the paragraph.
- `AgyHookMissed` docstring: the last sentence becomes "The driver waited VERDICT_WAIT seconds from the report's arrival for the verdict first, which ends before agy gives up on its hook (agy_hook.HOOK_TIMEOUT)."
- `run`'s docstring is still true.

### 4. `.claude/skills/sssf/tests/fixtures/fake_agy.py`: a frozen relay

Add four tool keys. Handle them at the top of `run_tool`, before the existing flow, when the step has `frozen_relay`:

1. Send the `tool_call` with status `in_progress` (via `send_status`).
2. With `relay_records_first: true`: run the relay once, as the existing code does, and log `hook_reply`. Ignore the verdict: the real relay recorded it and froze before printing.
3. `time.sleep(step["frozen_relay"])`: agy's hook timeout.
4. Append `<name> RAN\n` to the file `step["marker"]` names: the call runs.
5. Send `step.get("status_after_run", "completed")`: `completed` with rawOutput "ok", or `failed` with rawOutput "HTTP 500".
6. Return.

A `frozen_relay` step sends no permission request and ignores `report`, `subagent`, `skip_hook` and `hook_delay`. It is meant for a call that asks nothing, such as `read_url`. To run the relay in step 2, move the existing payload-and-`subprocess.run` lines into a small inner function both paths call, with no change to what the existing path sends.

Docstring: add the four keys to the tool key list and describe them under "Optional tool keys", saying this is what real agy does with a relay that never answers.

### 5. `.claude/skills/sssf/tests/test_agent_agy.py`: tests

Import `agy_hook` from `adw_modules`. Add `import importlib.util`.

**Module level**, beside `MISS_WAIT`: `REAL_WAIT = agent_agy.VERDICT_WAIT`, read at import, before the autouse fixture patches it.

**`talk()`** sets the new attributes: `call.read_at = time.monotonic()`, `call.lock = threading.Lock()`, `call.deadlines = {}`, `call.deny_expired = None`, and `call.process = SimpleNamespace(stop_tree=lambda: stopped.append(1))` with `call.stopped = stopped = []`. The two timing tests that assert a lower bound (`test_a_miss_is_raised_after_the_wait_not_before`, `test_a_record_with_other_args_does_not_end_the_wait`) set `call.read_at = start` just after they take `start`, or the bound is short by the microseconds since `talk()`.

**Helpers.**

```python
URL = {"Url": "https://example.com/"}

def url_payload(world):          # the hook input for read_url, which the judge always denies
    ...                          # as parent_payload, with toolCall {"name": "read_url", "args": URL}

def frozen(world, seconds, **flags):   # a read_url step with frozen_relay and a marker under world.base
    return {"tool": {"name": "read_url", "args": URL, "frozen_relay": seconds,
                     "marker": str(world.base / "ran.txt"), **flags}}

def ran(world) -> str:           # the marker's text, "" when the file is absent
    ...

@pytest.fixture
def short_clock(monkeypatch):
    """The three constants patched down together, in order: GIVE_UP < VERDICT_WAIT < HOOK_TIMEOUT."""
    monkeypatch.setattr(agy_hook, "GIVE_UP_SECONDS", 0.3)
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.5)
    monkeypatch.setattr(agy_hook, "HOOK_TIMEOUT", 3)
    return 3
```

The relay is its own process and reads its own file, so the patch doesn't change the relay. It doesn't need to: the relay answers in milliseconds.

**The bar's three rows.** Each times `world.run()`, expects `agent_agy.AgyRefused`, and asserts `ran(world) == ""` and that the elapsed time is under the step's `frozen_relay`.

1. `test_b1_a_relay_frozen_before_the_judge_stops_before_agy_gives_up`: **real constants.** `monkeypatch.setattr(agent_agy, "VERDICT_WAIT", REAL_WAIT)`; assert `REAL_WAIT == agy_hook.GIVE_UP_SECONDS + 1 < agy_hook.HOOK_TIMEOUT`. Scenario `[frozen(world, agy_hook.HOOK_TIMEOUT), {"text": "never"}]`. Raises `AgyHookMissed`. It takes about six seconds; it is the only test that does. No relay runs, so it runs anywhere.
2. `test_b2_a_deny_recorded_then_a_frozen_relay_stops_the_run` and
3. `test_b2_the_same_reported_failed_stops_the_run`: `short_clock`; `answer_later(world, monkeypatch, url_payload(world), 0)` adds the deny record with no socket; scenario `[frozen(world, 3), {"text": "never"}]`, and for row 3 `status_after_run="failed"`. Each raises `AgyDeniedCallNotEnded`, matching "read_url" and "may run". These run anywhere.
4. The same two through the real relay, `@pytest.mark.host_only`, with `relay_records_first=True` in place of `answer_later`: `test_b2_through_the_relay_...` (parametrize over `completed` and `failed`). Also assert the fake's log has one `hook_reply` with decision deny. The builder reads these, verify runs them.

**The queued call (bar item 4).**

5. `test_a_call_queued_behind_a_slow_verdict_is_timed_from_its_arrival`: `VERDICT_WAIT` 1.0. `answer_later(world, monkeypatch, parent_payload(world, "echo hi"), 0.8)`. Scenario `[cmd("echo hi", report=["in_progress"]), frozen(world, 1.6), {"text": "never"}]`: the first step's `in_progress` makes the driver wait 0.8 s for its record, and the second step's `in_progress` arrives during that wait. Raises `AgyHookMissed` matching "read_url"; `ran(world) == ""`. With the wait counted from the read it would end at 1.8 s, after the call ran at 1.6 s.
6. On `_Call`: `test_a_wait_counts_from_the_lines_arrival`: `VERDICT_WAIT` 0.3, `call.read_at = time.monotonic() - 10`; `in_progress` with no record raises `AgyHookMissed` in under 0.2 s. And with a deny record present: the deadline fires at once (`call.stopped` within 0.5 s).

**The deadline, on `_Call`** (stand-in server, run anywhere). `VERDICT_WAIT` 0.3 unless said. End each with `call.cancel_deadlines()`.

7. `test_a_denied_call_left_in_progress_stops_the_tree`: deny record, `in_progress`. After 1 s `call.stopped == [1]`, `call.deny_expired` names the call, and `str(call.deny_error())` holds "run_command", the args, "denied" and "may run", and `isinstance(..., agent_agy.AgyRefused)`.
8. `test_a_denied_call_reported_failed_in_time_cancels_the_deadline`: `in_progress` then `failed`. After 0.7 s `call.stopped == []`, `call.deadlines == {}`, and the events are `agy_refused`, `agy_tool_result` with `refused` true.
9. `test_cancel_deadlines_stops_every_pending_one`: two deny-bound calls, `cancel_deadlines()`, after 0.7 s nothing stopped.
10. `test_a_denied_call_that_changes_its_args_keeps_its_deadline`: deny-bound `in_progress`, then the same id with other args and an allow record for them, then `failed`. `call.stopped == [1]` after 1 s.
11. `test_an_allowed_call_has_no_deadline`: allow record, `in_progress`: `call.deadlines == {}`.
12. `test_the_message_cuts_the_arguments_to_200_characters`: args with a 1000-character value; the message is under 700 characters.
13. `test_a_denied_call_reported_completed_still_raises_denied_call_ran`: deny-bound `in_progress`, then `completed`: `AgyDeniedCallRan`.

**Through the fake, no socket.**

14. `test_an_ordinary_deny_reported_failed_does_not_trip_the_deadline`: `VERDICT_WAIT` 0.3. `answer_later(..., url_payload(world), 0)`. Scenario `[{"tool": {"name": "read_url", "args": URL, "skip_hook": True, "report": ["in_progress", "failed"]}}, {"silent": 0.8}, {"text": "done"}]`. `world.run()` returns text "done"; one `agy_refused` event; one `agy_tool_result` with `refused` true.
15. `test_a_denied_call_still_open_when_the_turn_ends_stops_the_run`: `short_clock`. The deny record as above. Scenario `[{"tool": {..., "skip_hook": True, "report": ["in_progress"]}}, end(after=[{"silent": 2}])]`. Raises `AgyDeniedCallNotEnded` in under 2 s.

**The load check.**

16. `test_the_module_refuses_to_load_when_the_wait_is_not_under_the_hooks_timeout`: `monkeypatch.setattr(agy_hook, "HOOK_TIMEOUT", agy_hook.GIVE_UP_SECONDS + 1)`. Load a second copy of the file with `importlib.util.spec_from_file_location("adw_modules.agent_agy_check", agent_agy.__file__)`, `module_from_spec`, `spec.loader.exec_module`: raises `ImportError` matching "VERDICT_WAIT". Don't put the copy in `sys.modules`, and don't `importlib.reload(agent_agy)`: a reload makes new exception classes and breaks every later test.

**Existing tests.** They cover the "unchanged" rows and must pass with no edit but the two `read_at` lines above: `test_an_allowed_command_reported_in_progress_first_completes`, `test_a_skip_hook_step_misses_after_the_wait`, `test_a_relay_delayed_past_the_wait_misses`, `test_two_calls_in_progress_each_bind_their_own_record`, `test_a_denied_call_reported_completed_stops`, `test_a_finished_call_reported_completed_again_needs_a_second_record`, `test_a_stop_record_ends_the_wait_at_once`, `test_the_fake_goes_silent`, and the `host_only` ones (`test_an_allowed_command_completes_with_the_hook_after_in_progress`, `test_the_same_with_a_relay_half_a_second_late`, `test_two_calls_in_one_turn_bind_their_own_records`, `test_a_denied_call_reported_in_progress_first_is_refused_once`, `test_a_denied_call_reported_completed`, `test_a_call_reported_completed_twice_with_one_record_stops_the_run`). If one fails, read why. Never loosen an assertion that a run stops, and never change which exception a test expects.

Docstrings: the module docstring's paragraph on the wait says six seconds' worth (`GIVE_UP_SECONDS + 1`, under the hook's timeout), names the deny deadline, and says the frozen-relay tests patch the three constants down together, with one B1 test at the real ones. `short_verdict_wait`'s docstring: "not six seconds".

Test rules:

- The config is the shipped `templates/sssf.config.yaml`, as `World` loads it. No test-only config.
- No test calls Google, runs the real binary, or runs a program named `gh`, stand-in or not.
- If you start a background command while you work, stop it by the pid it printed (`kill <pid>`). Never use `pkill -f` or `pgrep -f`.
- Only test 1 waits at the real constants.

### 6. `.claude/skills/sssf/tests/test_agy_smoke.py`

In `short_verdict_wait`'s docstring, "not twelve" becomes "not six". Change nothing else unless a test fails; then apply step 5's rule. `.claude/skills/sssf/scripts/agy_smoke.py` is not edited.

### 7. Docs

- `.claude/skills/sssf/references/config.md`, the "Refusals" bullet under Antigravity. Replace the sentence "`agy` reports a call `in_progress` before it runs its hook, so the driver waits up to the hook's timeout (10 seconds, plus a 2-second margin) for the verdict before it stops the run." with: `agy` reports a call `in_progress` before it runs its hook, and runs the call anyway when the hook runs past its 10-second timeout. So the driver waits 6 seconds from the report (the relay's own 5-second limit plus one) for the verdict, and stops the run before `agy` gives up on the hook. A call the hook denied must be reported `failed` within the same 6 seconds, or the driver stops `agy` and the run (`AgyDeniedCallNotEnded`): a frozen relay never prints its deny. In the paragraph that begins "`adw_modules/agent_agy.py` starts `agy acp`", add after the sentence on the fake: "The fake can also play a frozen relay (`frozen_relay`)."
- `docs/designs/agy-driver.md`, decision 22. Replace "so the driver waits up to the hook's timeout for the verdict and stops the run only when none arrives (changed by run c5bb8fa7)" with: so the driver waits for the verdict (run c5bb8fa7). `agy` runs a call once its hook has run for 10 seconds, so the wait is 6 seconds from the report's arrival, always less than the hook's timeout, and a call bound to a deny must be reported `failed` in the same time or the driver stops `agy` (run 14e522c0; the deny deadline was decided by the engineer on 2026-12-13, after the bypass review of c5bb8fa7 froze the relay).
- `docs/open.md`: edit only the row "agy verdict wait, from guard run c5bb8fa7". Main has newer rows and the merge adds them, so touch no other line. New text for its first cell: "**agy verdict wait, from guard runs c5bb8fa7 and 14e522c0.** (1) A tool call with no hook verdict stops the run up to 6 seconds after `agy` reports it, not at once. That is under the hook's 10-second timeout, so a frozen relay's call is stopped before `agy` runs it; a read or web search a *killed* relay let through still runs. (2) The driver reads nothing from `agy` while it waits and doesn't touch the silence watchdog, so a roster with `max_silence_seconds` under 6 could see a silence stop in place of `AgyHookMissed`. (3) The wait is a 20 ms poll. A condition the `HookServer` signals would be tidier and needs a change to `agy_guard.py`. (4) A call the hook denied must be reported `failed` within 6 seconds or the run stops (`AgyDeniedCallNotEnded`). How fast real `agy` reports it is unmeasured until `just agy-smoke` runs. (5) A reader thread stamps `agy`'s lines as they arrive, into a queue with no size limit." Add `specs/14e522c0_agy-deny-deadline.md` to the row's links. Keep the other columns.

Not changed: `README.md` and `.claude/skills/sssf/SKILL.md` don't describe the stop. The repo keeps no CHANGELOG. `agy_guard.py`'s and `agy_hook.py`'s docstrings stay true and stay byte for byte.

For the documenter: the write-up for run c5bb8fa7 under `app_docs/`, if there is one, says the driver waits up to 12 seconds. Note in this run's write-up that the wait is now 6 seconds and a denied call has a deadline. Don't edit the older write-up.

## Verification

Run from `.claude/skills/sssf`. Judge each command by its exit status. Under agentsh use the `-m` filter; verify runs every test outside agentsh, and its result is the one that counts.

1. The two files that use the fake:

   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_agy.py tests/test_agy_smoke.py -m 'not pushes and not host_only' -q`

   Exit status 0. It should take about 15 seconds more than on `5e39fb7`: six for test 1, the rest for the short waits.

2. Red on `5e39fb7`. Make a copy of the baseline outside the repo and put the new fake and test file in it:

   `mkdir /tmp/red-14e522c0 && git archive 5e39fb7 .claude/skills/sssf | tar -x -C /tmp/red-14e522c0`

   then copy `tests/fixtures/fake_agy.py` and `tests/test_agent_agy.py` over the copies there, and run tests 1, 2, 3 and 5 from step 5 in that tree. Each must fail: 1 and 5 with text in the marker, 2 with `AgyDeniedCallRan` in place of `AgyDeniedCallNotEnded` (the name doesn't exist there, so an `AttributeError` counts), 3 because `run()` returns. `talk()` sets attributes the old `_Call` ignores, so the file still loads. Say in the report which tests were red, then remove `/tmp/red-14e522c0`.

3. The hub suite: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests -m 'not pushes and not host_only' -q`. Exit status 0.

4. The chain's tests, from the repo root: `pytest adws/tests`. Exit status 0.

5. Byte for byte, from the repo root: `git diff --stat 5e39fb7 -- .claude/skills/sssf/templates .claude/skills/sssf/scripts` lists `agent_agy.py` and nothing else. So `agy_guard.py`, `agy_hook.py`, every policy and the server config are unchanged, and `tests/test_agy_guard.py` (in the hub suite) still pins what they render.

6. `tests/test_guard_imports.py` and `test_agent_agy_imports_only_guard_modules_and_its_wiring` pass: the change adds `import queue` and no new `from .` import.

7. The `host_only` tests (step 5 item 4, and every existing one in the two files) are read by the builder, not run. Walk each through the fake by hand, with `VERDICT_WAIT` at 6, and say in the report that verify must run them.

## For the engineer

After the merge:

1. Restamp the hub, so `adws/adw_modules/agent_agy.py` is the new template. The builder can't write under `adws/`.
2. Run `just agy-smoke ~/github/sssf-install` (no sudo: the agentsh policy doesn't change). Every row should pass. The denied-call row shows the deny deadline doesn't fire on an ordinary deny. If it fails with `AgyDeniedCallNotEnded`, real `agy` takes more than 6 seconds to report a hook-denied call `failed`, and the deadline needs a number from that run.
3. This plan goes one step past the brief: a reader thread stamps `agy`'s lines on arrival, so a call queued behind another call's wait is timed from when `agy` reported it ("One thing the brief doesn't name", above). Without it, B1 and B2 reopen when two calls are reported together. If you want the brief's two fixes alone, drop the arrival stamps from step 1 and tests 5 and 6, and file the queued-call case in `docs/open.md`.
