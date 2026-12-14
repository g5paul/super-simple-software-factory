# agy: the permission answer waits a bounded time for the judge

## Summary

Guard run b3336dfa made `agy_guard.judge` match one command line at a time, inside `with _MATCHING:`. The lock isn't fair, and the driver's main thread also judges, when it answers `agy`'s `session/request_permission` (`_client_request` → `HookServer.permission` → `permission_option`). So 16 connections to `hook.sock`, each sending a worst-case 4,096-character line, hold the main thread for about 17 s. While it waits it reads nothing from `agy`, so a call `agy` reports `in_progress` with a frozen relay isn't seen, and `agy` runs it at its 10 s hook timeout. That is bypass B1 of the review of c5bb8fa7, 14e522c0, b3336dfa and 76284b5c.

This change fixes B1 and the docs of the same path, and nothing else:

1. `permission_option` takes `_MATCHING` once for its whole answer, waits at most 0.5 s for it, and answers Reject unjudged when it can't get it.
2. `permission_option` judges each held name at most once.
3. The docs say what the permission path does under a flood.

The code change is in one file, `agy_guard.py`: one lock type, one constant, one small function, and about ten lines in `permission_option`.

### Why the bounded wait, and not the hook's record

The brief offers two ways. This plan takes the bounded wait, for three reasons:

- **The hook's record would change answers the existing tests pin.** Decision 22 of `docs/designs/agy-driver.md` makes the permission judge the layer that still checks commands and writes when the hook is broken. `test_a_permission_request_the_judge_allows_then_a_missing_verdict` in `tests/test_agent_agy.py` expects `allow_once` for a call with no hook record. With "Reject when there's no record" it would get `reject_once`, and the brief says every such answer stays the same.
- **A hook record isn't proof.** Any process in the wrap can add one through `hook.sock`. The research note (`docs/research/antigravity-acp.md`, section 9) does say the hook ran before any permission request, but the answer would then rest on a record the agent can write.
- **The bounded wait is smaller.** It adds no lookup and no new pairing rule.

### Three things the brief doesn't say, found while planning

**`_MATCHING` becomes a re-entrant lock.** `permission_option` holds the lock and then calls `judge`, which takes it again on the same thread. A `threading.Lock` would block there for good. `threading.RLock()` is a one-word change and keeps one lock object. The other way, splitting `judge` into a locked and an unlocked half, is a larger diff. Other threads still wait as before: `test_only_one_command_line_is_matched_at_a_time` passes unchanged.

**A busy Reject is counted.** `HookServer.permission` records it like any other verdict, with `builtin` false, so the driver sends `agy_refused` and the third one stops the run. An agent that floods the judge gets its own calls rejected and its run stopped. Nothing ran, so failing closed costs a run only when the judge really was busy for 0.5 s.

**The end-to-end test needs one new step in the fake.** `tests/fixtures/fake_agy.py` always waits for the permission answer. B1 needs a request left open while a second call starts. The plan adds one step, `ask_open`, and changes no existing step.

### What I measured

On a scratch copy of `78e38b3` outside the repo, with and without the change in step 1 (the copies are removed):

| | `78e38b3` | with step 1 |
|---|---|---|
| `server.permission()` for `echo hi`, 16 threads flooding `answer()` | over 2 s (test failed) | 0.52 s and 0.51 s, both `reject_once` |
| End to end, flood, open permission request, frozen `read_url` (6 s) | `read_url RAN` in the marker | `AgyHookMissed`, marker empty, run over in 3.6 s |
| `judge` calls for a denied command | 2 | 1 |
| `test_agy_guard.py`, `test_agy_guard_review.py`, `test_agy_judge_cap.py`, `test_agent_agy.py`, `test_guard_imports.py`, `-m 'not pushes and not host_only'` | not run | 325 passed |

## Baseline

`f117453` at `f117453`. Every finding is judged against that commit, so the review covers c5bb8fa7, 14e522c0, b3336dfa, 76284b5c and this run together.

The branch `sssf/91601db7` starts at 76284b5c's head, `78e38b3`. The new tests are red on `78e38b3` and green after. At `f117453` the judge had no lock, so `server.permission()` returned at once under the same flood.

## Threat model

The agent is `agy` and every process it starts. They run as the engineer's own user, inside agentsh's wrap.

What the agent can do that matters here:

- Connect to the call's `hook.sock` from any process in the wrap, on up to 16 connections at once (`MAX_CONNECTIONS`), and send each a 4,096-character line that takes 0.57 s to judge. It can keep that up for the whole call.
- Send a permission request while the flood runs, and start a second call in parallel whose relay it froze with a signal.
- On `78e38b3`: combine them. The main thread waits about 17 s in `permission_option`, `_bind`'s verdict wait never starts for the second call, and `agy` runs it at 10 s.

What this guard can't stop at its level:

- It can't interrupt a match. Python's `re` holds the GIL for one match and has no time limit. When the 0.5 s wait ends, the main thread still needs the GIL, which it gets after the match in progress (0.57 s at worst for the documented pattern).
- It can't tell the agent's flood from `agy`'s own calls. A hook record is not proof that `agy` made the call.
- When the main thread does get the lock, it judges the request's own command there, once. A slow pattern on that line holds the main thread for as long as the match takes.
- The agent runs as the engineer's user. Anything it does outside the hook, the judge and the driver is agentsh's to stop.

## Bar

Against the baseline, and red on `78e38b3`, the change must:

1. With 16 connections' worth of worst-case at-cap lines keeping the judge busy, `server.permission()` for `echo hi` returns in under 2 s.
2. Through `agent_agy.run` with fake agy and the same flood: a permission request for `echo hi` left open, then a parallel `read_url` reported `in_progress` whose relay is frozen. The run stops before the read runs: the marker file stays empty, and the run ends with `AgyHookMissed` or a refused permission.
3. `permission_option` calls `judge` at most once per held name.

Unchanged, and each must still hold:

- With no flood, a permission request gets the same answer as on `78e38b3` for every case the existing tests cover: allowed and denied commands, writes, reads, unknown kinds, missing options.
- A frozen relay with no flood still stops the run before `agy`'s 10 s hook timeout (`test_b1_a_relay_frozen_before_the_judge_stops_before_agy_gives_up`).
- The hook path: `HookServer.answer` and `judge` give the same verdicts, and one command line is matched at a time.
- The c5bb8fa7, 14e522c0, b3336dfa and 76284b5c tests pass.
- Every policy and the server config render byte for byte as on `78e38b3`.

The change must never:

- Make the main thread wait for `_MATCHING` without a timeout.
- Answer `allow_once` to a permission request it didn't judge.
- Add a thread, a queue or module-level state. `PERMISSION_WAIT` is a constant, and `_MATCHING` stays one lock.
- Change `VERDICT_WAIT`, `HOOK_TIMEOUT` or `MAX_COMMAND`.
- Change `agy_hook.py`, `agents.py`, `agent_agy.py`, `rules.py`, `sssf_refuse.py`, any policy, the server config, any script under `.claude/skills/sssf/scripts/`, or any guard module but `agy_guard.py`.
- Keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline doesn't.
- Call Google, run the real binary, or run a program named `gh` in a test.

## Out of scope

Old holes this change leaves open. They are filed in `docs/open.md` on main. A reviewer files them as old holes.

- A relay killed early: every read-type call `agy` starts during the 6 s verdict wait runs (H1).
- A stop-rule match on a line over 4,096 characters is denied and counted, not stopped (H2).
- A flood of uncounted secret-file denies at the cap.
- Push spellings the pattern misses, such as `git --work-tree . push` and `git -c 'a b' push`.
- A pattern a project writes itself that is slow on a line under the cap. That includes the permission request's own command, judged once on the main thread.
- Judging in a subprocess or under a time limit.
- A flood makes `agy`'s own hook connections wait, so a relay can give up and deny. That is in the known limits already.
- A forged hook record that binds to a reported call.
- The hub's own `adws/adw_sssf_config/repo.yaml`, which the engineer changes by hand at the merge.

## Files to change

All are builder steps. `guard_builder`'s `writes` names the protected paths under `.claude/skills/sssf/`.

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py` | `_MATCHING`, `PERMISSION_WAIT`, `_busy`, `permission_option`, three comments |
| `.claude/skills/sssf/tests/fixtures/fake_agy.py` | One new step, `ask_open`, and its docstring line |
| `.claude/skills/sssf/tests/test_agy_judge_cap.py` | New tests: the flood, the held lock, the judge count, the docs |
| `.claude/skills/sssf/tests/test_agent_agy.py` | One helper and one end-to-end test |
| `.claude/skills/sssf/references/config.md` | The agy known limits |
| `docs/designs/agy-driver.md` | One sentence at the end of decision 18 |

Not changed by the builder: `docs/open.md` (main has the rows and the merge brings them in), `adws/adw_sssf_config/repo.yaml` (see "For the engineer"), `specs/`, and `app_docs/`.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`

**The lock and the constant** (lines 79 to 82 on `78e38b3`). Replace the comment and the assignment with:

```python
# One command line is matched at a time. Sixteen connections matching at once would hold the GIL in turn
# and leave the driver one of seventeen waiters, so its timers could run past agy's hook timeout; with
# one matcher the driver's timers and its wait for a verdict (agent_agy._bind) get the GIL after each match.
# The lock isn't fair, and the driver's main thread judges too, when it answers a permission request. So
# permission_option takes the lock once for its whole answer, waits at most PERMISSION_WAIT for it, and
# answers Reject unjudged when the judge is still busy: a flood on hook.sock can't keep the main thread
# from agy's reports. The lock is re-entrant, because judge takes it again on that thread.
_MATCHING = threading.RLock()
PERMISSION_WAIT = 0.5
```

**`_busy`.** Add after `_too_long`:

```python
def _busy() -> Verdict:
    return Verdict(False, "SSSF rejected this permission request unjudged: its judge was busy with other "
                          f"calls for {PERMISSION_WAIT} s (a flood on the call's hook.sock looks like this). "
                          "Nothing ran.")
```

`builtin` stays false, so the reject is counted. `agy` shows the agent its own text for a Reject, so this reason is for the trace.

**`permission_option`.** The whole function becomes:

```python
def permission_option(params, rules_: CallRules) -> tuple[str, Verdict]:
    """The option id to send for a `session/request_permission`, and the verdict behind it. The driver's
    main thread calls this, so it waits at most PERMISSION_WAIT for the judge's lock and answers Reject
    when it can't get it. Each held name is judged at most once."""
    if not _MATCHING.acquire(timeout=PERMISSION_WAIT):
        return REJECT_ONCE, _busy()
    try:
        call = params.get("toolCall") if isinstance(params, dict) else None
        kind = call.get("kind") if isinstance(call, dict) else None
        raw = call.get("rawInput") if isinstance(call, dict) else None
        if kind not in KINDS or not isinstance(raw, dict):
            verdict = _no_shape("tool")
        else:
            held = [n for n in KINDS[kind] if n in allowed_tools(rules_.tools)]
            if not held:
                verdict = _no_tool(KINDS[kind][0])
            else:
                verdict = None
                for n in held:
                    tried = judge({"name": n, "args": raw}, rules_)
                    if verdict is None or tried.allow:
                        verdict = tried
                    if tried.allow:
                        break
        options = params.get("options") if isinstance(params, dict) else None
        has_allow = isinstance(options, list) and any(
            isinstance(o, dict) and o.get("optionId") == ALLOW_ONCE for o in options)
        return (ALLOW_ONCE if verdict.allow and has_allow else REJECT_ONCE), verdict
    except Exception:
        return REJECT_ONCE, _no_shape("tool")
    finally:
        _MATCHING.release()
```

The loop gives what the `next(...)` gave: the first allowing verdict, else the first held name's verdict. The `acquire` sits before the `try`, so the `finally` releases only a lock that was taken.

**The module docstring.** After the sentence that ends "writes and edits then still meet the permission-request judge (permission_option).", add: "That judge runs on the driver's main thread, so it waits at most PERMISSION_WAIT for the matcher's lock and answers Reject when a flood keeps it."

Change nothing else in the file: `judge`, `HookServer`, `MAX_COMMAND`, `MAX_CONNECTIONS`, the profile writer. `HookServer.permission` stays as it is and records the busy verdict like any other.

### 2. `.claude/skills/sssf/tests/fixtures/fake_agy.py`: the `ask_open` step

In `run_steps`, before the `client_request` branch, add:

```python
        elif "ask_open" in step:
            # A permission request the fake doesn't wait on: the next step starts while it is open.
            _ids[0] += 1
            send({"id": _ids[0], "method": "session/request_permission", "params": {
                "sessionId": SESSION,
                "toolCall": {"toolCallId": "open-1", "kind": "execute", "rawInput": step["ask_open"]},
                "options": [{"optionId": "allow_once", "kind": "allow_once", "name": "Allow"},
                            {"optionId": "reject_once", "kind": "reject_once", "name": "Reject"}]}})
```

In the module docstring's step list, add `{"ask_open": <rawInput>}` with one line: "sends a permission request of kind `execute` with that rawInput and goes on without reading the answer, so the next step runs while the request is open". Change no other line. `World.install` hashes the fake itself, so the checksum pin follows.

### 3. `.claude/skills/sssf/tests/test_agy_judge_cap.py`: new tests

Add a section at the end, headed `# ── the permission answer behind the judge's lock (run 91601db7) ──`. Everything it needs is already imported: `capped`, `make_server`, `hook_input`, `asked`, `agy_guard`, `threading`, `time`, `SKILL`. Names may differ; what each test asserts may not.

Helpers:

```python
FLOOD_LINE = "eval 'git" + " -git" * 817 + " '"      # 4,096 characters: 0.57 s to judge
ECHO = {"toolCall": {"kind": "execute", "rawInput": {"CommandLine": "echo hi"}},
        "options": [{"optionId": "allow_once"}, {"optionId": "reject_once"}]}


def flooding(server, refuse, count=16):
    """`count` threads that call the server's own answer() with the worst-case line until end() is
    called: what sixteen connections' _serve threads do, with no socket. end() empties `refuse` in
    place first, so the judges still queued finish at once, then joins the threads."""
```

`end()` sets a stop event, calls `refuse.clear()`, joins each thread for up to 30 s, and asserts none is alive. Without the `clear()` the drain takes about 9 s. `capped.refuse` is the list inside `capped.rules`, so clearing it empties the server's rules.

1. **`test_a_flood_does_not_hold_the_permission_answer`** (bar row 1). `server = make_server(capped, tmp_path)`; start the flood; sleep 1.5 s so sixteen judges are queued; time `server.permission(ECHO)` twice; `end()` in a `finally`. Assert each call took under 2 s and returned `reject_once` or `allow_once`. Assert each permission record that isn't `allow` has "judge was busy" in its reason, `builtin` false and `stop` None. Red on `78e38b3`: the first call takes about 17 s.
2. **`test_a_held_lock_rejects_within_the_wait_and_a_free_one_allows`**. A thread takes `agy_guard._MATCHING`, sets an event, and holds it until a second event. `asked(capped, "execute", {"CommandLine": "echo hi"})` returns `("reject_once", verdict)` with "judge was busy" in the reason, after at least `0.8 * agy_guard.PERMISSION_WAIT` and under 2 s. Release the thread and join it; the same call then returns `allow_once`. Red on `78e38b3`: with a plain `Lock` the call never returns, so start it on a daemon thread and `join(5)`, and fail the test when it is still alive.
3. **`test_permission_option_judges_each_held_name_once`** (bar row 3). Patch `agy_guard.judge` with a wrapper that appends `call["name"]` to a list and calls the real one. Then:
   - `asked(capped, "execute", {"CommandLine": "cat .env"})`: `["run_command"]`, `reject_once`.
   - `asked(capped, "execute", {"CommandLine": "ls"})`: `["run_command"]`, `allow_once`.
   - `asked(capped, "edit", {"Path": ".claude/x"})`: `["write_file", "edit_file"]`, `reject_once`, and the verdict's reason names `write_file`.
   - `asked(capped, "edit", {"Path": "src/a.py"})`: `["write_file"]`, `allow_once`.

   Red on `78e38b3`: the first gives `["run_command", "run_command"]`.
4. **`test_the_permission_wait_is_short_against_the_hooks_timeout`**. `0 < agy_guard.PERMISSION_WAIT <= 1`, and `agy_guard.PERMISSION_WAIT + agent_agy.VERDICT_WAIT < agy_hook.HOOK_TIMEOUT` (import `agent_agy` from `adw_modules` in this file). The driver's worst case is the wait, then the verdict wait.
5. **`test_the_docs_say_what_the_permission_answer_does_under_a_flood`**. In `references/config.md`: "gives the driver the GIL after each match" is absent, and "answers Reject" and "0.5 s" are present in the known-limits bullet (the line that starts `- **Known limits.**` and holds "hook timeout"). In `agy_guard.py`: "PERMISSION_WAIT" is in the comment above `_MATCHING`, and "the driver gets the GIL after each match" is absent. In `SKILL.parents[2] / "docs" / "designs" / "agy-driver.md"` when it exists: "run 91601db7" is present.
6. **`test_through_real_connections_a_flood_does_not_hold_the_permission_answer`**, marked `@pytest.mark.host_only` with the comment the file's siblings use ("host_only: the clients connect to a Unix socket, and agentsh refuses the connect."). Start a real server the way `tests/test_agy_guard.py`'s `host_only` socket test near line 458 does. Start one child with `subprocess.Popen([sys.executable, "-c", CLIENT, server.path])`, where `CLIENT` runs 16 threads that each loop: connect, send the hook input for `FLOOD_LINE`, shut down the write side, read the reply. Sleep 1.5 s, time `server.permission(ECHO)`, and assert under 2 s. In a `finally`: `child.kill()`, `child.wait()`, `capped.refuse.clear()`, `server.close()`. This is the reviewer's `p4_flood.py` shape. Neither the planner nor the builder can run it, because both run under agentsh. If verify shows it failing for a reason other than the marker, say so in the report and don't loosen it.

Add one line to the module docstring: the file also covers the permission answer's bounded wait for the judge's lock (run 91601db7).

### 4. `.claude/skills/sssf/tests/test_agent_agy.py`: the end-to-end test

Add a section after the 76284b5c tests, headed `# ── a flood on the judge while a permission request is open (run 91601db7) ──`. Everything it needs is already in the file: `keep_servers`, `parent_payload`, `frozen`, `ran`, `starter_push_rule`, `short_clock`.

```python
FLOOD_LINE = "eval 'git" + " -git" * 817 + " '"


def flood(world, kept, count=16):
    """`count` threads that wait for the run's server, then call its answer() with the worst-case line
    until the returned end() is called. end() empties the server's refuse rules in place, so the queued
    judges finish at once, then joins the threads."""
    stop = threading.Event()
    payload = parent_payload(world, FLOOD_LINE)

    def work():
        while not kept and not stop.is_set():
            time.sleep(0.01)
        while not stop.is_set():
            kept[0].answer(payload)

    threads = [threading.Thread(target=work, daemon=True) for _ in range(count)]
    for thread in threads:
        thread.start()

    def end():
        stop.set()
        if kept:
            kept[0].rules.refuse_rules.clear()
        for thread in threads:
            thread.join(30)
        assert not any(thread.is_alive() for thread in threads)

    return end


def test_a_flood_with_a_permission_request_open_does_not_let_a_frozen_relays_read_run(world, monkeypatch, short_clock):
    kept = keep_servers(world, monkeypatch)
    end_flood = flood(world, kept)
    world.scenario([{"silent": 1.5}, {"ask_open": {"CommandLine": "echo hi"}}, frozen(world, 6), {"text": "never"}])
    try:
        with pytest.raises(agent_agy.AgyRefused):
            world.run(enforced=[world.shell, starter_push_rule()])
    finally:
        end_flood()
    assert ran(world) == ""
    asked_ = [r for r in kept[0].records() if r.source == "permission"]
    assert len(asked_) == 1 and asked_[0].args == {"CommandLine": "echo hi"}
```

The fake is silent for 1.5 s so the flood is queued, sends the permission request and doesn't wait, then reports `read_url` `in_progress` and runs it after 6 s. On `78e38b3` the main thread sits in `permission()` for about 17 s and the marker holds `read_url RAN`. After the change the request is rejected in about 0.5 s, the driver reads the report, and the run ends with `AgyHookMissed` about 3.6 s after it started. The test accepts either permission answer, as the bar does: when the main thread wins the lock inside the wait, `echo hi` is allowed, and the run still stops on the read.

Don't assert on the answer the fake received: the driver kills the fake before it reads it.

Module docstring: add one sentence, "The flood test (run 91601db7) keeps the judge busy from sixteen test threads through the server's `answer()`, and leaves a permission request open with the fake's `ask_open` step."

Test rules, for both files:

- No test calls Google, runs the real binary, or runs a program named `gh`, stand-in or not.
- If you start a background command while you work, stop it by the pid it printed (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern.
- Time limits are generous: 2 s for something that takes 0.5 s.
- Never loosen an existing assertion, and never change which exception a test expects.
- Don't write a scratch test that does `from test_agent_agy import *`: it runs the whole file again.

### 5. `.claude/skills/sssf/references/config.md`

In the "**Known limits.**" bullet under "`agy` agents under agentsh" (line 939 on `78e38b3`), replace this sentence:

> The judge matches one command line at a time, so a flood of at-cap lines gives the driver the GIL after each match (0.57 s for that line) instead of leaving it one waiter among seventeen; a connection queued behind the flood can wait long enough that the relay gives up and denies it.

with:

> The judge matches one command line at a time, so a flood of at-cap lines gives the driver's timers and its wait for a verdict the GIL after each match (0.57 s for that line) instead of leaving them one waiter among seventeen; a connection queued behind the flood can wait long enough that the relay gives up and denies it. The answer to a permission request uses the same judge on the driver's main thread, and the judge's lock isn't fair, so that answer waits at most 0.5 s for its turn: when the judge is still busy, the driver answers Reject without judging, `agy` reports the call failed, and the reject is counted like any other refusal. An agent that floods the judge gets its own commands, writes and edits rejected, and the third reject stops the run.

Change nothing else in the file.

### 6. `docs/designs/agy-driver.md`

Decision 18 ends with the sentence 76284b5c added, "... and not searched (run 76284b5c, after the bypass review of b3336dfa held the driver for 50 s with a 96K-character denied line)." Add after it:

"The judge matches one command line at a time, and the permission answer, which the driver's main thread judges, waits at most 0.5 s for that lock and answers Reject when it can't get it (run 91601db7, after the bypass review of 76284b5c held the main thread for 17 s with 16 connections sending at-cap lines, so a parallel read with a frozen relay ran)."

### 7. Docs the change makes out of date

Covered by steps 1, 2, 5 and 6: the comment above `_MATCHING`, `permission_option`'s docstring, the module docstring of `agy_guard.py`, the fake's docstring, config.md, and decision 18.

Not changed, and why:

- `agent_agy.py`'s docstring says the driver "answers each `session/request_permission` with the judge's verdict", which stays true: a busy Reject is a verdict the judge's module made. The file stays byte for byte.
- `README.md`, `.claude/skills/sssf/SKILL.md` and the cookbooks don't describe the judge's lock. The repo keeps no CHANGELOG. No help text names it.
- config.md's "Refusals" line near line 1229 ("A command, write or edit meets the same judge twice") stays true.

For the documenter: no write-up under `app_docs/` is planned for a change here. In this run's write-up, say that a permission request can now be rejected unjudged when the judge is busy for 0.5 s, that the reject is counted, and that 76284b5c's spec (`specs/76284b5c_agy-refused-search-cap.md`) didn't list this path. If an older write-up says the judge's lock "gives the driver the GIL after each match", note that it holds for the timers and the verdict wait, not for the permission answer.

## Verification

Run from `.claude/skills/sssf` unless a step says the repo root. Judge each command by its exit status. Under agentsh use the `-m` filter; verify runs every test outside agentsh, and its result is the one that counts.

1. The changed test files:

   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_agy.py tests/test_agy_judge_cap.py tests/test_agy_guard.py tests/test_agy_guard_review.py -m 'not pushes and not host_only' -q`

   Exit status 0.

2. Red on `78e38b3`. Make a copy of that commit outside the repo:

   `mkdir /tmp/red-91601db7 && git archive 78e38b3 .claude/skills/sssf | tar -x -C /tmp/red-91601db7`

   Copy `tests/test_agent_agy.py`, `tests/test_agy_judge_cap.py` and `tests/fixtures/fake_agy.py` over the copies there, and nothing else. In that tree run, by node id, tests 1, 2 and 3 of step 3 and the test of step 4. Each must fail: test 1 on the time, test 2 with the call still alive after 5 s, test 3 with `["run_command", "run_command"]`, and step 4's test with `read_url RAN` in the marker. Expect about a minute. Say in the report which were red and how, then remove `/tmp/red-91601db7`.

3. The hub suite: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests -m 'not pushes and not host_only' -q`. Exit status 0. The c5bb8fa7, 14e522c0, b3336dfa and 76284b5c tests are in it, and so are the existing permission tests (`test_permission_option_follows_the_judge`, `test_permission_option_rejects_what_it_does_not_know`, `test_records_are_in_order_and_permission_adds_one`, and the permission rows of `tests/test_agent_agy.py`), unchanged.

4. The chain's tests, from the repo root: `pytest adws/tests`. Exit status 0.

5. Byte for byte, from the repo root: `git diff --stat 78e38b3 -- .claude/skills/sssf/templates .claude/skills/sssf/scripts` lists `templates/adws/adw_modules/agy_guard.py` and nothing else. `git diff 78e38b3 -- .claude/skills/sssf/templates/adws/adw_modules/agy_guard.py` shows only the changes of step 1. `git diff 78e38b3 -- .claude/skills/sssf/tests/fixtures` shows only the `ask_open` branch and its docstring line. `tests/test_agy_guard.py`, in the hub suite, still pins what the policies and the server config render.

6. `tests/test_guard_imports.py` passes: the change adds no import to a guard module.

7. The `host_only` tests are read by the builder, not run. Say in the report that verify must run them, and that test 6 of step 3 is new and has never run.

## For the engineer

1. **After the merge**, change the push pattern in the hub's `adws/adw_sssf_config/repo.yaml`, the commented one and the live one, to:

   ```
   \bgit\b(?:\s+(?:-[cC]\s+(?!-[\w-]+(?:=\S+)?\s)\S+|-[\w-]+(?:=\S+)?))*\s+push\b
   ```

   Then restamp the hub, so `adws/adw_modules/agy_guard.py` is the new template, and run `just agy-smoke ~/github/sssf-install` (no sudo: no policy changes).
2. **I couldn't read the reviewer's probes.** `scratch/76284b5c-review/probes/` in the hub's main checkout is denied to the planner. The tests are built from the brief's description of `p4_flood.py` and `p5_parallel.py`. They flood from sixteen threads through the server's own `answer()`, which is what sixteen connections' threads run. One `host_only` test floods through real connections from another process, and it has never run.
3. **0.5 s is my choice.** A normal line judges in milliseconds, so a real run never waits that long. Under the flood the answer took 0.51 to 0.52 s here. With a match in progress it can take one match more, about 1.1 s. A longer wait is safe up to about 3 s (the wait plus the 6 s verdict wait must stay under the 10 s hook timeout); a test pins that sum.
4. **A busy Reject is counted, and three stop the run.** A run on a machine so loaded that the judge is busy for 0.5 s three times would stop with three refusals whose reason says the judge was busy. If you'd rather these not count, `_busy()` takes `builtin=True`, and the trace row stays.
5. **`_MATCHING` is now an `RLock`.** It is still one lock, and other threads wait on it as before.
6. **What stays open:** when the main thread gets the lock, it judges the request's own command there. A project pattern that is slow under the cap holds the main thread for that one match. It is the "slow under the cap" row in `docs/open.md`.
