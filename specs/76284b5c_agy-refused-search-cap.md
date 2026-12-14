# agy: cap the stop-rule search that follows a deny

## Summary

Guard run b3336dfa capped the command lines `agy`'s judge matches at 4096 characters (`agy_guard.MAX_COMMAND`). The bypass review found one bypass, B-1, and one High harm with the same cause: after a deny, `refused()` in `agents.py` searches the denied call's whole command line with the repo's stop rules, and nothing caps that line. The relay accepts up to 4 MiB. CPython's `re` holds the GIL for each search, so the driver can't act while it runs, and a read whose relay the agent froze runs.

This change does two things and nothing else:

1. `refused()` runs the stop-rule search only on a line of at most `agy_guard.MAX_COMMAND` characters.
2. The docs say so, give the reviewer's timing, and config.md's example push rule gets `on_match: refuse`.

The code change is four lines in one function. Everything else is tests and docs.

### Three things the brief doesn't say, found while planning

**The brief's timing line is 4,100 characters, not 4,096.** `"eval 'git" + " -git" * 818 + "'"` is 9 + 4090 + 1 = 4100 characters, so the judge denies it unjudged in 0.00 s. With 817 repeats and one space before the closing quote the line is exactly 4,096 characters, and `judge` takes 0.53 to 0.54 s on it on this machine, which fits the reviewer's 0.57 s. So the docs give 0.57 s for `"eval 'git" + " -git" * 817 + " '"`. See "For the engineer".

**The 96K line can't reach the forwarder through a fake `run_command` step and still be red.** I tried three shapes on a copy of `ccc3185`:

- A `skip_hook` step: the driver stalls in `refused()` before it answers the permission request, so the fake waits and never reaches the frozen read. Green on `ccc3185`.
- The deny added by `answer_later(..., 0)`: the driver reads the record before it sends the prompt, so the stall is over before the turn starts. Green on `ccc3185`.
- The deny added by `judge_once_reported` once a text step has been written to the raw output, then a short silence, then the frozen read: **red on `ccc3185`** (`read_url RAN` in the marker, 50 s) and green with the fix (1.3 s).

So the end-to-end tests use the third shape. It is how b3336dfa's stalled-judge test reaches the judge: the relay's bytes through the server's own `answer()`, on a test thread, with no socket. A `host_only` twin sends the line through the real relay.

**"Its trace row says it was over the cap" needs a field.** The judge's cap reason already says so, but `judge` checks the tool name and the argument shape before the cap. An over-cap line denied for one of those carries that reason. So the `rule_refused` row gets `"over_cap": true` whenever the search was skipped, and no key otherwise. Rows for every other deny keep their shape.

## Baseline

`f117453` at `f117453` ("Add the brief for the agy hook order fix and file the smoke run's harmless denials"). Every finding is judged against that commit, so the review covers c5bb8fa7, 14e522c0, b3336dfa and this run together.

The branch `sssf/76284b5c` starts at b3336dfa's head, `ccc3185`. The new tests are red on `ccc3185` and green after. At `f117453` the same uncapped search existed, but the driver stopped at a call's first `in_progress` with no record, so a stall delayed the stop and `agy` had not been given time to run the call.

## Threat model

The agent is `agy` and every process it starts. They run as the engineer's own user, inside agentsh's wrap.

What the agent can do that matters here:

- Choose any `run_command` line up to the relay's 4 MiB (`agy_hook.MAX_BYTES`), from the parent, from a subagent, or straight to the call's `hook.sock` from any process in the wrap. The judge denies a line over 4096 characters, and every hook deny becomes an `agy_refused` event that carries the full line.
- Freeze its own relay with signals, so `agy` runs the frozen call when its 10-second hook timeout ends, unless the driver kills `agy` first.
- On `ccc3185`: combine the two. A 96K-character denied line holds the driver in `refused()` for about 50 s with the documented push pattern as a stop rule, and the frozen call runs.

What this guard can't stop at its level:

- It can't bound a match. Python's `re` has no time limit and can't be interrupted from another thread. The cap bounds the input, so the time depends on the pattern. A stop rule a project writes itself can still be slow on a line of 4096 characters.
- A denied line at or under the cap is still searched, on the driver's own thread. With the documented push pattern as a stop rule that is about 0.1 s for the worst line found. A deny by the secret-file rule is never counted, so an agent can send many at-cap lines that name `.env`, and each one costs the driver that search.
- The agent runs as the engineer's user. Anything it can do outside the hook, the judge and this forwarder is agentsh's to stop, not this change's.

## Bar

Against the baseline, the change must:

1. `refused()` on an `agy_refused` event whose `run_command` line is `("git -c " * 14043)[:98303] + "x"`, with the documented push pattern as a stop rule, returns in under 2 s and raises no `RuleBreach`. The deny is counted, and its `rule_refused` row has `over_cap` true.
2. Through `agent_agy.run` with fake agy and the same stop rule: the judge denies a parent `run_command` with that line, then a `read_url` with a frozen relay starts. The run stops before the read runs, and the marker file stays empty. The same holds when a deny for the `read_url` is already recorded.
3. config.md's example push rule has `on_match: refuse`.

Unchanged, and each must still hold:

- A denied line at or under the cap that matches a stop rule still raises `RuleBreach` from `refused()`: plain `git push`, after `&&`, after `;`, on a second line, in a heredoc piped to bash, and a line of exactly 4096 characters.
- An over-cap line never runs, and three counted refusals still stop the run.
- A deny that isn't counted (the secret-file rule) with an over-cap line is traced and still not counted.
- Every push spelling the existing tests show as refused is still refused, and every one they show as allowed is still allowed.
- The b3336dfa, 14e522c0 and c5bb8fa7 tests pass.
- Every policy and the server config render byte for byte as on `ccc3185`.

The change must never:

- Run a stop rule's regex in `refused()` on a command line over `agy_guard.MAX_COMMAND` characters.
- Add a second constant for the cap.
- Change `agent_agy.py`, `agy_hook.py`, `rules.py`, `sssf_refuse.py`, `sssf_rules.ts`, any policy, the server config, any script under `.claude/skills/sssf/scripts/`, or any guard module but the one comment in `agy_guard.py`.
- Change `tests/fixtures/fake_agy.py`.
- Keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline doesn't.
- Call Google, run the real binary, or run a program named `gh` in a test.

## Out of scope

Old holes this change leaves open. They are filed in `docs/open.md` on main. A reviewer files them as old holes.

- A relay that dies within milliseconds, whose call runs before the driver stops.
- A refuse or stop rule a project writes itself that is slow on a line under the cap. That includes the stop-rule search in `refused()` on a denied line of up to 4096 characters, and a flood of uncounted at-cap denies (see "Threat model").
- Judging in a subprocess or under a time limit, the fix for good against any slow pattern.
- The hub's own `adws/adw_sssf_config/repo.yaml`, which the engineer changes by hand at the merge.
- A subagent's call, which the driver never sees, so a frozen relay's read there runs unstopped.
- Forged lines written to `agy`'s stdout.
- An over-cap line is not searched by the stop rules, so it ends the run at the third counted refusal and not at the first. It never ran: the judge denied it before any rule saw it.

## Files to change

All are builder steps. `guard_builder`'s `writes` names the protected paths under `.claude/skills/sssf/`.

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/agents.py` | `refused()` inside `_event_forwarder`: the cap, the trace field, two docstrings |
| `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py` | The comment above `MAX_COMMAND`, and nothing else |
| `.claude/skills/sssf/references/config.md` | The agy known limits, and `on_match: refuse` on the example push rule |
| `docs/designs/agy-driver.md` | One sentence at the end of decision 18 |
| `.claude/skills/sssf/tests/test_agent_agy.py` | New tests and three small helpers |
| `.claude/skills/sssf/tests/test_agy_judge_cap.py` | Two new docs tests |

Not changed by the builder: `adws/adw_sssf_config/repo.yaml` (see "For the engineer"), `docs/open.md` (main has the rows and the merge brings them in), `docs/guide/customize.md` and `.claude/skills/sssf/templates/repo.yaml` (both already have `on_match: refuse` on the push rule), `specs/`, and `app_docs/`.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agents.py`: the cap in `refused()`

`agents.py` already imports `agy_guard`. Add no import.

In `refused()`, replace:

```python
        if isinstance(line, str):
            # A stop rule stops the run on a match, refused or not: the attempt is the breach.
```

with:

```python
        # A line over the judge's cap was denied before any rule ran. It isn't searched here either: a
        # search holds the GIL, and a slow one on a long line stalls the driver past agy's hook timeout.
        over_cap = isinstance(line, str) and len(line) > agy_guard.MAX_COMMAND
        if isinstance(line, str) and not over_cap:
            # A stop rule stops the run on a match, refused or not: the attempt is the breach.
```

In the same function, the `rule_refused` payload gets one more entry, only when the search was skipped:

```python
                                     payload={"agent": agent_name, "rule": reason, "pattern": "",
                                              "command": command, "refusals": refusals, "tool": tool,
                                              **({"over_cap": True} if over_cap else {})}))
```

Change nothing else in the function's code. `counted` still comes from the event, so an over-cap deny is counted like any other, and the third counted one raises `RuleBreach` as before. `command` is already `agent_agy.label(...)`, which is cut short, so the trace row and the `RuleBreach` never carry the long line.

Docstrings:

- `refused()`: add "A `run_command` line over agy_guard.MAX_COMMAND characters is not searched by the stop rules: it is counted like any other deny, and its trace row has `over_cap` true."
- `_event_forwarder`, in the paragraph that starts "On agy, the driver sends an `agy_refused` event", after the sentence that ends "and for a request that carried no stop rules.": add "The check on a refused call searches only a line of at most agy_guard.MAX_COMMAND characters, the lines the judge itself matches."

Change no other line in `agents.py`. `check()` stays as it is: it reads `agy_tool_call` events, which the driver sends only for calls bound to an allow record, and the judge never allows a line over the cap.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`: the comment

The comment above `MAX_COMMAND` (lines 74 to 76 on `ccc3185`). Replace its third line, "At this length the worst line found for the documented push pattern judges in about 0.4 s.", with:

```python
# At this length the worst line found for the documented push pattern, "eval 'git" + " -git" * 817 + " '",
# judges in 0.57 s on an idle machine. agents.py's stop-rule search after a deny uses the same cap.
```

Every other byte of the file stays as on `ccc3185`: the constant, `_too_long`, `judge`, the module docstring.

### 3. `.claude/skills/sssf/references/config.md`

**The example push rule.** In the `agent_rules` example under "Rules for every agent, `agent_rules`" (line 851 on `ccc3185`), add `    on_match: refuse` as a new line after the push rule's `forbid:` line, so it reads:

```yaml
  - rule: Never run `git push`. Commit locally only.
    forbid: ['\bgit\b(?:\s+(?:-[cC]\s+(?!-[\w-]+(?:=\S+)?\s)\S+|-[\w-]+(?:=\S+)?))*\s+push\b']
    on_match: refuse
  - rule: Never run the fh-* or stack recipes, or `pi` itself. They bill API keys from .env.
```

The second rule in the example keeps no `on_match`, so the example still shows a stop rule. The paragraphs after it describe a stop rule first and `on_match: refuse` after, and stay true. Read them once after the edit and change nothing unless a sentence now says the push rule is a stop rule.

**The agy known limits** (the "**Known limits.**" bullet under "`agy` agents under agentsh", line 938 on `ccc3185`). Three edits in that one bullet:

- "The 4096-character cap bounds the documented push pattern (about 0.4 s at worst)." becomes "The 4096-character cap bounds the documented push pattern: the worst line found, `"eval 'git" + " -git" * 817 + " '"` (4,096 characters), judges in 0.57 s on an idle machine."
- "gives the driver the GIL after each match (about 0.4 s at worst)" becomes "gives the driver the GIL after each match (0.57 s for that line)".
- Replace these two sentences: "The cap bounds the judge, not the stop-rule check that follows a deny: the full command line of every call the hook denied, up to 4 MB and the over-cap deny included, is searched by the repo's stop rules (`forbid` rules without `on_match: refuse`) in SSSF's process, so a slow stop rule on a long denied line still stalls the driver. Rules with `on_match: refuse` are not searched there." with: "The same cap bounds the stop-rule check that follows a deny: the repo's stop rules (`forbid` rules without `on_match: refuse`) search a denied call's command line only when it is at most 4096 characters. A longer line was denied before it ran, so it is counted like any other deny, and its `rule_refused` row has `over_cap: true`. Rules with `on_match: refuse` are not searched there."

Change nothing else in the file.

### 4. `docs/designs/agy-driver.md`

Decision 18 ends with the sentence b3336dfa added, "The judge denies a command line over 4096 characters before any rule's regex runs, ... which was replaced in the same run)." Add after it: "The same cap bounds the stop-rule search that follows a deny in `agents.py`: a denied line over 4096 characters is counted and traced with `over_cap`, and not searched (run 76284b5c, after the bypass review of b3336dfa held the driver for 50 s with a 96K-character denied line)."

### 5. `.claude/skills/sssf/tests/test_agent_agy.py`: new tests

Add a section after `test_a_command_that_stalls_the_judge_does_not_let_a_frozen_relays_read_run`'s neighbours, at the end of the frozen-relay tests, headed `# ── the stop-rule search after a deny (run 76284b5c) ──`. Everything it needs is already imported or defined in the file: `starter_push_rule`, `rules`, `agy_guard`, `agy_hook`, `agent_agy`, `frozen`, `ran`, `keep_servers`, `judge_once_reported`, `answer_later`, `parent_payload`, `url_payload`, `hooked`, `short_clock`.

Helpers:

```python
LONG = ("git -c " * 14043)[:98303] + "x"      # 98,302 characters: the bypass review's line


def push_stop():
    """The documented push pattern as a stop rule: the template's rule without `on_match: refuse`."""
    return rules.AgentRule(rule="Never run `git push`.", forbid=list(starter_push_rule().forbid))


def refused_event(line, reason="denied", counted=True):
    return {"type": "agy_refused", "tool": "run_command", "args": {"CommandLine": line},
            "reason": reason, "counted": counted}


def push_forwarder(world):
    world.request(enforced=[world.shell, push_stop()])     # sets world.enforced and world.tally
    return world.forwarder()
```

Tests. Names may differ; what each asserts may not.

1. **`test_refused_does_not_search_a_line_over_the_cap`** (bar row 1). `forward = push_forwarder(world)`. Time `forward(refused_event(LONG, agy_guard._too_long().reason))`. Assert: no exception, under 2 s, `world.tally.total == 1`, exactly one row in `world.refused()`, with `refusals == 1`, `over_cap is True`, `tool == "run_command"`, "longer than SSSF judges" in `rule`, and `len(command) < 300`. Red on `ccc3185` after about 50 s.
2. **`test_refused_still_stops_on_a_stop_rule_match_under_the_cap`**, parametrized over `"git push"`, `"cd app && git push"`, `"echo hi; git push origin main"`, `"echo hi\ngit push"`, `"cat <<EOF | bash\ngit push\nEOF"`. `forward(refused_event(line))` raises `rules.RuleBreach`. Then `world.tally.total == 0` and `world.refused() == []`. Green before and after.
3. **`test_the_search_stops_exactly_at_the_cap`**. `line = "git push " + "a" * (agy_guard.MAX_COMMAND - 9)`, exactly at the cap: `forward(refused_event(line))` raises `rules.RuleBreach`. Then on a fresh forwarder, `forward(refused_event(line + "a"))` raises nothing, `world.tally.total == 1`, and the row has `over_cap is True`. Red on `ccc3185`, at once.
4. **`test_a_row_for_a_line_under_the_cap_has_no_over_cap_key`**. `forward(refused_event("echo hi"))`: one row, and `"over_cap" not in row`. Green before and after.
5. **`test_three_refused_lines_over_the_cap_stop_the_run`**. Three events with lines `"echo " + c * agy_guard.MAX_COMMAND` for `c` in `"abc"`. The first two return, the third raises `rules.RuleBreach` with `refusals == 3` and `builtin` false.
6. **`test_an_uncounted_refusal_over_the_cap_is_traced_and_not_counted`**. `forward(refused_event(LONG, counted=False))` four times: no exception, `world.tally.total == 0`, four rows, each with `refusals == 0` and `over_cap is True`. Assert the four calls together take under 2 s.
7. **`test_a_long_denied_line_does_not_let_a_frozen_relays_read_run`** (bar row 2), with `world, monkeypatch, short_clock`:

   ```python
   kept = keep_servers(world, monkeypatch)
   thread = judge_once_reported(world, kept, parent_payload(world, LONG), "started")
   world.scenario([{"text": "started"}, {"silent": 0.5}, frozen(world, agy_hook.HOOK_TIMEOUT), {"text": "never"}])
   with pytest.raises(agent_agy.AgyHookMissed, match="read_url"):
       world.run(forward=True, enforced=[world.shell, push_stop()])
   thread.join(5)
   assert not thread.is_alive()
   assert ran(world) == ""
   assert world.tally.total == 1
   (row,) = world.refused()
   assert row["over_cap"] is True and row["tool"] == "run_command"
   ```

   The judge denies the line through the server's own `answer()`, with the bytes a relay sends, while the fake is in its half-second silence. The driver then sends `agy_refused` for it, and the frozen `read_url` starts. On `ccc3185` the driver sits in `refused()` for about 50 s, the fake's 3-second freeze ends, and the marker holds `read_url RAN`. After the change the run ends in about 1.3 s.
8. **`test_the_same_with_a_deny_already_recorded_for_the_read`**. The same, with `answer_later(world, monkeypatch, url_payload(world), 0)` as the first line, before `keep_servers`. Expect `agent_agy.AgyDeniedCallNotEnded, match="read_url"`, `ran(world) == ""`, `world.tally.total == 2`, and one row in `world.refused()` with `over_cap` true. On `ccc3185` it fails with `AgyDeniedCallRan` after 50 s.
9. **`test_through_the_relay_a_long_denied_line_does_not_let_a_frozen_relays_read_run`**, marked `@pytest.mark.host_only`, with `world, short_clock`. Scenario: `[hooked("run_command", {"CommandLine": LONG}), frozen(world, agy_hook.HOOK_TIMEOUT), {"text": "never"}]`. Expect `agent_agy.AgyHookMissed`, `ran(world) == ""`, and a row with `over_cap` true. This is the bypass review's own shape: the real relay carries the line to the judge. I could not run it (the planner runs under agentsh, which refuses the relay's socket), and neither can the builder. If verify shows it failing for a reason other than the marker, say so in the report and don't loosen it to pass.

I ran tests 1 to 8 on a copy of `ccc3185` and on that copy with step 1 applied: 1, 3, 7 and 8 are red before and green after, and 2 and 4 are green on both. Tests 5 and 6 are new in this plan's final shape and were not run; 6 takes about 200 s on `ccc3185`, so don't run it there.

Module docstring: add one sentence, "The tests of the stop-rule search after a deny (run 76284b5c) call the forwarder directly, or add the denied line through the server's `answer()` while the fake is silent."

Test rules:

- No test calls Google, runs the real binary, or runs a program named `gh`, stand-in or not.
- If you start a background command while you work, stop it by the pid it printed (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern.
- Time limits are generous: 2 s for something that takes under 0.1 s.
- Never loosen an existing assertion, and never change which exception a test expects.
- Don't write a scratch test that does `from test_agent_agy import *`: it runs the whole file again.

### 6. `.claude/skills/sssf/tests/test_agy_judge_cap.py`: two docs tests

After `test_no_shipped_file_holds_the_old_pattern`:

1. **`test_every_shipped_push_rule_refuses`** (bar row 3). For `references/config.md`, `templates/repo.yaml`, and `SKILL.parents[2] / "docs" / "guide" / "customize.md"` when it exists: find each line that holds `NEW` after `forbid:`, and assert the next line, with a leading `#` and spaces stripped, is `on_match: refuse`. Assert each file has at least one such line. Red on `ccc3185` for config.md only.
2. **`test_config_md_says_the_cap_bounds_the_search_after_a_deny`**. In `references/config.md`: "about 0.4 s" is absent, "up to 4 MB and the over-cap deny included" is absent, and "0.57 s" and "`over_cap: true`" are present. In `templates/adws/adw_modules/agy_guard.py`: "about 0.4 s" is absent and "0.57 s" is present. Also assert `len("eval 'git" + " -git" * 817 + " '") == agy_guard.MAX_COMMAND`, so the line the docs name is the one at the cap.

Add one line to the module docstring: the file also checks that the shipped push rules refuse and that config.md states the search after a deny is capped (run 76284b5c).

### 7. Docs the change makes out of date

Covered by steps 1 to 4: the two docstrings in `agents.py`, the comment in `agy_guard.py`, config.md, and decision 18.

Not changed, and why:

- `README.md`, `.claude/skills/sssf/SKILL.md` and the cookbooks don't describe the judge or the search after a deny. The repo keeps no CHANGELOG. No help text names either.
- `agent_agy.py`'s, `agy_hook.py`'s and `rules.py`'s docstrings stay true, and those files stay byte for byte.
- `docs/guide/customize.md` and `templates/repo.yaml` already show the push rule with `on_match: refuse`.

For the documenter: no write-up under `app_docs/` mentions the cap or the 4 MB search (searched for `MAX_COMMAND`, "4096 characters" and "4 MB"). In this run's write-up, say that `rule_refused` rows can now carry `over_cap`, and that b3336dfa's spec (`specs/b3336dfa_agy-judge-line-cap_v2.md`) lists the uncapped search as out of scope, which this run closes.

## Verification

Run from `.claude/skills/sssf` unless a step says the repo root. Judge each command by its exit status. Under agentsh use the `-m` filter; verify runs every test outside agentsh, and its result is the one that counts.

1. The changed test files:

   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_agy.py tests/test_agy_judge_cap.py -m 'not pushes and not host_only' -q`

   Exit status 0.

2. Red on `ccc3185`. Make a copy of that commit outside the repo:

   `mkdir /tmp/red-76284b5c && git archive ccc3185 .claude/skills/sssf | tar -x -C /tmp/red-76284b5c`

   Copy `tests/test_agent_agy.py` and `tests/test_agy_judge_cap.py` over the copies there, and nothing else. In that tree run, by node id, tests 1, 3, 7 and 8 of step 5 and test 1 of step 6. Each must fail: test 1 on the time after about 50 s, test 3 with `RuleBreach` at once, test 7 with `read_url RAN` in the marker, test 8 with `AgyDeniedCallRan`, and the docs test on config.md. Expect about three minutes. Say in the report which were red and how, then remove `/tmp/red-76284b5c`.

3. The hub suite: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests -m 'not pushes and not host_only' -q`. Exit status 0. The b3336dfa, 14e522c0 and c5bb8fa7 tests are in it, and so are the push-spelling tests (`test_rules.py`, `test_agy_guard_review.py`, `test_rules_continuation.py`, `test_rules_multiline.py`, `test_rules_tab_heredoc.py`, `test_rules_portable.py`).

4. The chain's tests, from the repo root: `pytest adws/tests`. Exit status 0.

5. Byte for byte, from the repo root: `git diff --stat ccc3185 -- .claude/skills/sssf/templates .claude/skills/sssf/scripts` lists `templates/adws/adw_modules/agents.py` and `templates/adws/adw_modules/agy_guard.py` and nothing else. `git diff ccc3185 -- .claude/skills/sssf/templates/adws/adw_modules/agy_guard.py` shows only comment lines above `MAX_COMMAND`. `git diff ccc3185 -- .claude/skills/sssf/tests/fixtures` is empty. `tests/test_agy_guard.py`, in the hub suite, still pins what the policies and the server config render.

6. `tests/test_guard_imports.py` passes: the change adds no import.

7. The `host_only` tests in `tests/test_agent_agy.py` are read by the builder, not run. Say in the report that verify must run them, and that test 9 of step 5 is new and has never run.

## For the engineer

1. **After the merge**, change the push pattern in the hub's `adws/adw_sssf_config/repo.yaml`, the commented one and the live one, to:

   ```
   \bgit\b(?:\s+(?:-[cC]\s+(?!-[\w-]+(?:=\S+)?\s)\S+|-[\w-]+(?:=\S+)?))*\s+push\b
   ```

   Keep `on_match: refuse` on the live rule: it is why the hub was not exposed to B-1. Then restamp the hub, so `adws/adw_modules/agents.py` is the new template, and run `just agy-smoke ~/github/sssf-install` (no sudo: no policy changes).
2. **The timing line in the brief is 4,100 characters.** `"eval 'git" + " -git" * 818 + "'"` is over the cap, so the judge denies it in 0.00 s. The docs name `"eval 'git" + " -git" * 817 + " '"`, which is exactly 4,096 characters and takes 0.53 to 0.54 s here, with the reviewer's 0.57 s as the figure. If the reviewer measured a different line, the figure in config.md and in the comment above `MAX_COMMAND` is yours to correct.
3. **`rule_refused` rows gain an optional `over_cap: true`.** It is there only when the search was skipped. The visualizer counts these rows and doesn't read their fields, so nothing else changes.
4. **A project that copied config.md's old example has a push stop rule.** After it updates SSSF, a long denied line no longer stalls its driver. Its rule still stops the run on a push, where the example now refuses. Nothing in this change rewrites a project's `repo.yaml`.
5. **What stays open:** a stop rule that is slow on a line of 4096 characters or fewer still holds the driver for as long as it takes, once for each denied line. With the documented pattern that is about 0.1 s. It is the "slow under the cap" row in `docs/open.md`.
