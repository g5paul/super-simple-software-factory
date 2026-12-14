# agy driver: wait for the hook's verdict when agy reports a call in progress

## Summary

Real `agy` announces a tool call with status `in_progress` about 20 ms before it runs the PreToolUse hook. `agent_agy._bind` looks for the hook's record at that first `in_progress`, finds none, and raises `AgyHookMissed`. So every tool call in the second real `just agy-smoke` (2026-12-13) stopped the run, though the relay had started and would have answered.

This change makes `_bind` wait for the record, up to the hook's timeout plus a small margin, before it raises. It also makes the fake `agy` report calls in real `agy`'s order, so the tests catch this class of fault.

No new mechanism: a short poll of the records the driver already reads. `agy_guard.py`, `agy_hook.py`, every other guard module and every script stay byte for byte as on the baseline.

## Baseline

`main` at `f117453` ("Add the brief for the agy hook order fix and file the smoke run's harmless denials"). The branch `sssf/c5bb8fa7` starts there. Every finding is judged against that commit.

At the baseline:

- `_Call._tool` in `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py` calls `_bind` on the first `in_progress`, `completed` or `failed` it sees for an unbound call.
- `_bind` calls `records_check()` once, looks for an unbound hook record with the same name and args, and raises `AgyHookMissed` at once when there is none.
- `fake_agy.run_tool` in `.claude/skills/sssf/tests/fixtures/fake_agy.py` runs the relay first and only then reports `pending`, `in_progress`, `completed`. Real `agy` never does it in that order.

## Threat model

The agent is `agy` and every process it starts. They run as the engineer's own user, inside agentsh's wrap.

What the agent can do that matters here:

- Make `agy` report any tool call, with any id, name, args and status, in any order.
- Make the relay fail, hang or never start. `agy` then goes on without the hook.
- Connect to the call's `hook.sock` from any process in the wrap and ask the judge about any call. That adds a record, so a record is not proof that `agy` made the call. `agy_guard.py`'s docstring already says so.

What this guard can't stop at its level:

- A call `agy` reports `in_progress` with a broken hook has already started. The driver can only stop the run after the fact, at the baseline and after this change. Reads and web searches send no permission request, so a broken hook leaves them to agentsh (design decision 22).
- A record planted through the socket binds to a call with the same name and args. The wait gives no new way to do this: at the baseline a planted record can already sit unbound before the call is reported.

What the wait changes:

- A call with no verdict stops the run up to `VERDICT_WAIT` seconds (12) later than at the baseline. During the wait the driver reads nothing from `agy`, so it answers no permission request: no command, write or edit can get an allow in that time. A read or a web search that a broken hook let through can keep running for those seconds, and `agy` can start more of them. At the baseline the same calls ran until the stop a few milliseconds later.
- A stop rule's record still stops the run as soon as it is read. The wait calls `records_check()` on every look, so a stop record that lands during the wait raises `RuleBreach` at once, whichever call made it.

## Bar

Against the baseline, the change must:

1. Bind an allowed call that `agy` reports `in_progress` before its hook has answered, and let the run end with no error.
2. Do the same when the relay's record arrives 0.5 seconds after the `in_progress`.
3. Bind two calls in one turn, each reported `in_progress` before its record exists, each to its own record.
4. Raise `AgyHookMissed`, with today's messages, when no matching record arrives within `VERDICT_WAIT` seconds of a call first seen `in_progress`, `completed` or `failed`. Not before that time.
5. Raise `AgyDeniedCallRan` for a call the hook denied and `agy` reports `completed`, as today.
6. Raise `rules.RuleBreach` as soon as a stop record is read, during a wait included.
7. Keep the binding rules: one record binds one run, a changed name or args is a new run, a finished call reported again needs a new record.

The change must never:

- Bind a call to a record of another source, name or args, or to a record already bound.
- Let a call with no verdict pass without stopping the run.
- Send an allow for a permission request the judge rejects.
- Keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline doesn't.
- Change `agy_guard.py`, `agy_hook.py`, any other guard module, or any script under `.claude/skills/sssf/scripts/`.
- Call Google, run the real binary, or run a program named `gh` in a test.

## Out of scope

Old holes this change leaves open. A reviewer files them as old holes, not as findings on this run.

- Any process in the wrap can add a record through the call's socket, so a planted record can bind a call the real hook never judged (`agy_guard.py` docstring; `docs/open.md`, the agy hook transport row).
- Binding is by name and args only. Two runs with the same name and args, a subagent's included, can bind to each other's records.
- A read or web search with a broken hook runs before the driver can stop it, and is left to agentsh (decision 22).
- A relay stopped or killed by the agent loses its verdict; the run stops at that call, not before it (`docs/open.md` row 63 point 2).
- `write_file` and `edit_file` argument shapes are assumed, and `read_url` and `execute_url` are denied (`agy_guard.py` docstring).
- A hard link to the relay, and the other known limits listed under "Known limits" in `.claude/skills/sssf/references/config.md`.

New, smaller limits this change adds go to `docs/open.md` (step 6).

## Files to change

All are builder steps. `guard_builder`'s `writes` names the protected paths under `.claude/skills/sssf/`.

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py` | The wait in `_bind`, two constants, two docstrings |
| `.claude/skills/sssf/tests/fixtures/fake_agy.py` | Real `agy`'s order, the `hook_delay` step option, docstring |
| `.claude/skills/sssf/tests/test_agent_agy.py` | New tests, a short wait for the tests that expect a miss, docstring |
| `.claude/skills/sssf/tests/test_agy_smoke.py` | A short wait for the tests that expect a miss. No other change unless a test fails because of the fake's new order |
| `.claude/skills/sssf/references/config.md` | The agy lines say the order and the wait |
| `docs/designs/agy-driver.md` | Decision 22 says the order and the wait |
| `docs/open.md` | One row for the limits the wait adds |

Files that must stay byte for byte as at `f117453`:

- `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`
- `.claude/skills/sssf/templates/adws/adw_modules/agy_hook.py`
- every other file in `.claude/skills/sssf/templates/adws/adw_modules/`
- every file in `.claude/skills/sssf/scripts/`

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`: the wait

Add `agy_hook` to the existing `from . import ...` line. It is a guard module, so `tests/test_guard_imports.py` allows it.

Add two module constants beside `AUTH_SECONDS`:

```python
# Real agy reports a call in_progress about 20 ms before it runs the PreToolUse hook, so the hook's
# record can arrive after the report. _bind waits this long for it, looking every VERDICT_POLL seconds.
VERDICT_WAIT = agy_hook.HOOK_TIMEOUT + 2
VERDICT_POLL = 0.02
```

Change `_Call._bind` so the look for a record repeats until the deadline. Read `VERDICT_WAIT` and `VERDICT_POLL` as module globals inside the method, at call time, so a test's `monkeypatch.setattr(agent_agy, "VERDICT_WAIT", ...)` takes effect. Shape:

```python
def _bind(self, call_id: str, call: dict) -> None:
    name, args = call["name"], call["args"] or {}
    deadline = time.monotonic() + VERDICT_WAIT
    while True:
        self.records_check()
        for index, record in enumerate(self.records):
            if index not in self.bound and record.source == "hook" and record.name == name and record.args == args:
                ...  # as today: bind, emit agy_tool_call when allowed, return
        left = deadline - time.monotonic()
        if left <= 0:
            break
        time.sleep(min(VERDICT_POLL, left))
    ...  # the two AgyHookMissed raises, messages unchanged
```

Rules for this method:

- `records_check()` runs on every look. A stop record raises `RuleBreach` out of the wait at once, and each refusal is still announced once.
- The match test, the bind, the `agy_tool_call` event and both `AgyHookMissed` messages are today's, character for character.
- There is always one look at or after the deadline before the raise.
- Add no attribute to `_Call.__init__`. The tests build a `_Call` with `__new__` and set only `server`, `on_event`, `result`, `request`, `records`, `bound`, `unmatched` and `tools`.
- Don't touch the watchdog (`self.dog`) during the wait: a silent `agy` is still silent.
- Don't change `_tool`, `records_check`, `handle`, `request_`, `_converse` or `run`. `_tool` already sends `in_progress`, `completed` and `failed` through `_bind`, so item 2 of the request (a finished call with no verdict gets the same wait) needs nothing more.

The `HookServer` judges on its own threads and `records()` takes its own lock, so the driver's reader can sleep in `_bind` while verdicts arrive. A poll is used, not a condition, because a condition would change `agy_guard.py`, and the tests' stand-in server has only `records()`.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`: docstrings

- Module docstring, first paragraph: say that `agy` reports a call `in_progress` before it runs its hook, so the driver waits up to the hook's timeout (`agy_hook.HOOK_TIMEOUT`, plus a small margin) for the verdict, and only then stops the run with `AgyHookMissed`. Keep the rest of the paragraph true: a record binds one run, a finished call reported again needs its own record.
- `AgyHookMissed` docstring: add that the driver waited `VERDICT_WAIT` seconds for the verdict first.

### 3. `.claude/skills/sssf/tests/fixtures/fake_agy.py`: real agy's order

Change `run_tool` only, and the module docstring.

The fake's own sequence applies when the step has no `report` key and is not a `subagent` step. In that case:

1. Send the first `tool_call` (with `toolCallId`, `title`, `kind`, `rawInput`, as `shown` today) with status `in_progress`, before the relay runs.
2. Run the relay, unless `skip_hook`. Log `hook_reply` as today.
3. On a hook deny: send the permission request if `ask_after_deny` and the call asks, then send `completed` (with `report_completed_anyway`) or `failed` with the reason.
4. On an allow, or with `skip_hook`:
   - a call that asks permission (`run_command`, `write_file`, `edit_file`): send `pending`, send the permission request, then on `allow_once` send `in_progress` and `completed`; on anything else send `failed` with "rejected".
   - a call that doesn't ask: send `completed`.

Every status after the first goes out as a `tool_call_update` with the `toolCallId` and the same `rawOutput` rules as today (`completed`: "ok", or "ran anyway" with `report_completed_anyway`; `failed`: the reason or "rejected").

A step with a `report` key keeps today's behaviour exactly: the relay runs first, then the permission request, then the listed statuses, the first as a `tool_call`. A `subagent` step with no `report` still reports nothing.

One way to write it: keep the inner `report(default, failed_text)` helper, give it a counter of updates sent so the first one sent is the `tool_call` and the rest are `tool_call_update`, and call it more than once only when the fake's own sequence applies (`own = "report" not in step and not sub`). With a `report` key it must still be called exactly once per path, or the listed statuses go out twice.

Add the step option `hook_delay`: a number of seconds the fake sleeps just before it starts the relay. It has no effect with `skip_hook`. It applies with or without `report`.

Docstring: list `hook_delay` among the tool keys, replace the sentence on the order ("then reports pending, in_progress, completed") with the order above, and say it follows the spike's recordings (2026-12-10): `in_progress` first, then the hook.

### 4. `.claude/skills/sssf/tests/test_agent_agy.py`: tests

**A short wait for tests that expect a miss.** Add an autouse fixture near the top:

```python
MISS_WAIT = 0.2

@pytest.fixture(autouse=True)
def short_verdict_wait(request, monkeypatch):
    """Tests that expect no verdict wait MISS_WAIT, not twelve seconds. A host_only test's fake runs the
    real relay, so it keeps the real wait unless it patches its own."""
    if request.node.get_closest_marker("host_only") is None:
        monkeypatch.setattr(agent_agy, "VERDICT_WAIT", MISS_WAIT)
```

A `host_only` test that expects a miss patches the wait itself: `test_a_call_reported_completed_twice_with_one_record_stops_the_run` gets `monkeypatch.setattr(agent_agy, "VERDICT_WAIT", MISS_WAIT)` (its step sets `report`, so the relay has answered before the first status goes out).

A test that expects a record to arrive during the wait sets `VERDICT_WAIT` to 10 itself, so load can't make it flake.

**Existing tests the new order touches.**

- `test_a_permission_request_the_judge_allows_then_a_missing_verdict`: with the new order the miss comes before the permission request. Pin the old order with `report=["pending", "in_progress", "completed"]` on its step, so it still checks that the permission request is answered `allow_once` and the reported call then stops the run.
- Run the file and read each other failure. When a test fails only because the fake's default order changed, pin the order it needs with `report=`, or correct an assertion about the list of statuses. Never loosen an assertion that a run stops, and never change which exception a test expects.

**New tests, on `_Call` with the stand-in server (run anywhere, red at the baseline).** Use `talk()`, `rec()` and `upd()`. Add records from a `threading.Timer` so they arrive while `_tool` waits; join the timer at the end.

1. `test_a_call_in_progress_waits_for_its_record`: `VERDICT_WAIT` 10. `in_progress` for `run_command` `{"CommandLine": "x"}` with no record; a timer adds the allow record after 0.1 s. `_tool` returns, the call is bound, one `agy_tool_call` is sent. Then `completed` sends one `agy_tool_result` with `refused` false.
2. `test_two_calls_in_progress_each_bind_their_own_record`: `VERDICT_WAIT` 10. A timer adds the record for command `b` after 0.1 s and a second timer the record for `a` after 0.2 s. Report `in_progress` for call `a` (command `a`), then for call `b` (command `b`). Both bind; `call.tools[...]["record"].args` is each call's own args; `call.bound == {0, 1}`.
3. `test_a_finished_call_waits_for_its_record`: `VERDICT_WAIT` 10. First status seen is `completed`, the allow record arrives 0.1 s later. Events: `agy_tool_call`, `agy_tool_result`.
4. `test_a_denied_record_that_arrives_late_still_stops_a_completed_call`: `VERDICT_WAIT` 10. First status seen is `completed`, a deny record arrives 0.1 s later. Raises `AgyDeniedCallRan`.
5. `test_a_miss_is_raised_after_the_wait_not_before`: `VERDICT_WAIT` 0.3. `in_progress` with no record raises `AgyHookMissed`; `time.monotonic()` around the call shows at least 0.3 s and under 3 s. Parametrize over `in_progress`, `completed` and `failed`.
6. `test_a_stop_record_ends_the_wait_at_once`: `VERDICT_WAIT` 10. `in_progress` for `echo hi` with no record; a timer adds a hook record for another command with `allow=False` and `stop=(rules.AgentRule(rule="no deploys", forbid=[r"\bdeploy\b"]), r"\bdeploy\b")` after 0.1 s. Raises `rules.RuleBreach` in under 3 s, and no `agy_refused` is sent.
7. `test_a_record_with_other_args_does_not_end_the_wait`: `VERDICT_WAIT` 0.3. A timer adds an allow record with other args after 0.1 s. Raises `AgyHookMissed` after at least 0.3 s, and the record stays unbound (`call.bound == set()`).

**New tests through the fake with no relay socket (run anywhere, red at the baseline).** Add a helper beside `keep_servers`:

```python
def answer_later(world, monkeypatch, payload: bytes, after: float):
    """Patch HookServer with a subclass whose start() also arms a timer that calls answer(payload):
    the record a relay would make, added `after` seconds into the call, with no socket."""
```

8. `test_an_allowed_command_reported_in_progress_first_completes`: `VERDICT_WAIT` 10. `answer_later(world, monkeypatch, parent_payload(world, "echo hi"), 0.3)`; scenario `[cmd("echo hi"), {"text": "done"}]` (`cmd` sets `skip_hook`, so the fake sends `in_progress`, `pending`, the permission request, `in_progress`, `completed`). `world.run(forward=True)` returns text "done", the trace has "run_command: echo hi", nothing is refused. Read the raw output file and assert the first update for `tool-1` is a `tool_call` with status `in_progress`, and the statuses in order are `in_progress`, `pending`, `in_progress`, `completed`.
9. `test_a_skip_hook_step_misses_after_the_wait`: `VERDICT_WAIT` 0.5. Scenario `[cmd("echo hi")]`. `world.run()` raises `AgyHookMissed` matching "run_command" and "in_progress". The fake's log holds no answer to a permission request: the miss came at the first `in_progress`. To show "not before", make the fake's last line before the miss observable: assert `world.run()` took at least 0.5 s, timed around the call.
10. `test_a_relay_delayed_past_the_wait_misses`: `VERDICT_WAIT` 0.3. Scenario `[hooked("run_command", {"CommandLine": "echo hi"}, hook_delay=5)]`. Raises `AgyHookMissed`. The driver stops the fake before the relay starts, so no socket is touched and the test runs anywhere; assert the fake's log holds no `hook_reply`.

**New tests through the real relay (`@pytest.mark.host_only`, red at the baseline, verify runs them).**

11. `test_an_allowed_command_completes_with_the_hook_after_in_progress`: scenario `[hooked("run_command", {"CommandLine": "echo hi"}), {"text": "done"}]`. Text "done", one `agy_tool_call` and one `agy_tool_result` in `world.events`, the fake's log has one `hook_reply` with decision allow, and the raw output's statuses for `tool-1` are `in_progress`, `pending`, `in_progress`, `completed`.
12. `test_the_same_with_a_relay_half_a_second_late`: as 11 with `hook_delay=0.5`.
13. `test_two_calls_in_one_turn_bind_their_own_records`: two `hooked` steps, `echo one` and `echo two`, then text. No error; two `agy_tool_call` events whose args are the two commands in order; two `agy_tool_result` events, neither refused.
14. `test_a_denied_call_reported_in_progress_first_is_refused_once`: `hooked("run_command", {"CommandLine": "rm -rf x"})`, `forward=True`. `world.tally.total == 1`, one refusal traced, and the raw output's statuses are `in_progress`, `failed`.

The existing tests that cover the "unchanged" rows stay and must pass unedited apart from the wait patch: `test_a_denied_call_reported_completed` and `test_a_denied_call_reported_completed_stops` (`AgyDeniedCallRan`), `test_a_finished_call_reported_completed_again_needs_a_second_record`, `test_a_finished_call_reported_again_needs_a_record_at_the_first_status_that_needs_one`, `test_a_call_reported_completed_twice_with_one_record_stops_the_run`, `test_a_record_binds_to_one_call`, `test_a_call_with_different_args_is_not_bound`.

Module docstring: say the fake reports a call `in_progress` before it runs the relay, as real `agy` does, and that the tests expecting a miss patch the wait down.

Test rules:

- The config is the shipped `templates/sssf.config.yaml`, as `World` already loads it. No test-only config.
- No test calls Google, runs the real binary, or runs a program named `gh`.
- If you start a background command while you work, stop it by the pid it printed (`kill <pid>`). Never use `pkill -f` or `pgrep -f`.
- Keep waits short: patch `VERDICT_WAIT`, never sleep ten seconds.

### 5. `.claude/skills/sssf/tests/test_agy_smoke.py`: a short wait

Its `skip_hook` scenarios with no `report` now miss at the first `in_progress`, four calls a test, twelve seconds each. Add the same autouse fixture as in step 4 (patch `agent_agy.VERDICT_WAIT` to 0.2 unless the test is `host_only`). The script loads the same `adw_modules.agent_agy` module object the test imports; confirm it by timing one of those tests.

Change nothing else unless a test fails because of the fake's new order. Then apply the rule from step 4: pin the order with `report=` in the scenario, never loosen a stop. `.claude/skills/sssf/scripts/agy_smoke.py` is not edited.

### 6. Docs

- `.claude/skills/sssf/references/config.md`, the "Refusals" bullet under Antigravity (the sentence that begins "A tool call `agy` reports as running or finished"): add that `agy` reports a call `in_progress` before it runs its hook, so the driver waits up to the hook's timeout (10 seconds, plus a 2-second margin) for the verdict before it stops the run. Also in the paragraph that begins "`adw_modules/agent_agy.py` starts `agy acp`", add one sentence saying the fake `agy` reports calls in that order.
- `docs/designs/agy-driver.md`, decision 22: after "the first one stops the run (...)", add that real `agy` reports a call `in_progress` before its hook runs (the spike's recordings of 2026-12-10, and the smoke run of 2026-12-13), so the driver waits up to the hook's timeout for the verdict and stops the run only when none arrives. Name this run, `c5bb8fa7`.
- `docs/open.md`: add one row, placed by the file's sort rules, with the same columns as the row "agy driver limits, from the bypass reviews of guard runs 5140431d and d15c0f9d" (type Task, P3, Low, Open, 2026-12-13, linking `specs/c5bb8fa7_agy-verdict-wait.md` and `docs/designs/agy-driver.md`). Text: "**agy verdict wait, from guard run c5bb8fa7.** (1) A tool call with no hook verdict now stops the run up to 12 seconds after `agy` reports it, not at once. A read or web search a broken hook let through can run for that time; commands, writes and edits can't, since the driver answers no permission request while it waits. (2) The driver reads nothing from `agy` while it waits and doesn't touch the silence watchdog, so a roster with `max_silence_seconds` under 12 could see a silence stop in place of `AgyHookMissed`. (3) The wait is a 20 ms poll. A condition the `HookServer` signals would be tidier and needs a change to `agy_guard.py`."
- Any smaller harm the review finds later goes into that row or a new one, not into this change.

Not changed: `README.md` and `.claude/skills/sssf/SKILL.md` don't describe the stop. The repo keeps no CHANGELOG. `agy_guard.py`'s docstring ("binds every tool call agy reports to a hook record, and stops the run on one with no verdict") stays true and stays byte for byte.

For the documenter: no write-up under `app_docs/` names `AgyHookMissed` today. If the write-up for this run mentions earlier driver write-ups, note that before this run the driver stopped at once on a call with no verdict.

## Verification

Run from `.claude/skills/sssf`. Under agentsh use the `-m` filter; verify runs every test outside agentsh, and its result is the one that counts.

1. The two files that use the fake:

   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_agy.py tests/test_agy_smoke.py -m 'not pushes and not host_only' -q`

   Exit status 0. At the baseline this takes about 60 seconds for 140 tests; it should not grow by more than about 20 seconds. A big jump means a test waits the real twelve seconds: patch its wait.

2. Red at the baseline. Copy the new `tests/fixtures/fake_agy.py` and `tests/test_agent_agy.py` beside the baseline's `agent_agy.py` in a copy of the tree outside the repo (see the brief's copy command), and run tests 1 to 4 and 8 from step 4 there. They must fail with `AgyHookMissed` (or an `AttributeError` on `VERDICT_WAIT` from the fixture; then set the attribute with `raising=False` for this one check only, and don't keep that). Say in the report which tests were red.

3. The hub suite: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests -m 'not pushes and not host_only' -q`. Exit status 0.

4. The chain's tests, from the repo root, the way the repo's own test command runs them: `pytest adws/tests`. Exit status 0.

5. `tests/test_guard_imports.py` passes with `agy_hook` imported in `agent_agy.py`.

6. Byte for byte: `git diff --stat f117453 -- .claude/skills/sssf/templates/adws/adw_modules .claude/skills/sssf/scripts` lists `agent_agy.py` and nothing else.

7. The `host_only` tests (11 to 14, and every existing one in the two files) are read by the builder, not run. Walk each through the fake's new order by hand and say in the report that verify must run them.

Judge each command by its exit status.

## For the engineer

After the merge:

1. Restamp the hub, so `adws/adw_modules/agent_agy.py` is the new template. The builder can't write under `adws/`.
2. Run `just agy-smoke ~/github/sssf-install` again. The agentsh policy doesn't change, so there is no `sudo` step.
3. If a call still stops with `AgyHookMissed` after a twelve-second wait, compare the call's ACP `name` and `rawInput` with the hook's `toolCall.name` and `toolCall.args` in the run's raw output. The bind is by name and args, and the driver takes the name from `name`, then `toolName`, then `title`.

Local `main` is at `08f3bb2`, one commit past the baseline. That commit changes only `docs/open.md` (two lines added), so the merge may need a hand on that file if both add a row in the same place.
