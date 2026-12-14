# agy judge: a push pattern that can't backtrack, and a cap on the command line

## Summary

Guard run 14e522c0 made the driver stop `agy` before `agy` gives up on a frozen relay. The hub's bypass-reviewer found one way through it, X1: a `run_command` line that makes a refuse pattern backtrack. The judge matches in SSSF's own process, CPython's `re` holds the GIL for a whole match, and while it runs no driver thread can act. `agy`'s 10 s hook timeout keeps running, so a read whose relay the agent froze runs.

This change does three things and nothing else:

1. Replaces the documented `git push` pattern with one where each command line parses one way.
2. Makes `judge` deny a `run_command` whose command line is longer than 4096 characters, before any rule's regex runs.
3. Updates the docs.

### Three things the brief doesn't say, found while planning

**The brief's candidate pattern lets pushes through that the old one refused.** I compared the two on 7.1 million generated spellings. They differ on 318 of the first 1.4 million, all the same shape: a `-c` or `-C` value that starts with a dash and is not itself a flag. Examples: `git -C - push`, `git -C -/.. push`, `git -C -a= push`. An agent can make a folder named `-` (`mkdir -- -`), and then `git -C -/.. push` is a real push from the repo. So this plan uses a different pattern, which agrees with the old one on all 7.1 million:

```
\bgit\b(?:\s+(?:-[cC]\s+(?!-[\w-]+(?:=\S+)?\s)\S+|-[\w-]+(?:=\S+)?))*\s+push\b
```

It reads a `-c` value that is a whole flag as two flags (the lookahead), and any other value as the value. The old pattern could read a flag-shaped value both ways, and both ways end at the same place, which is what made it exponential. `(?!...)` is portable: `test_rules_portable.py` lists it.

**The cap is 4096 characters, not 16 KiB.** The pattern is still quadratic on `git -c git -c ...`, and `_command_refusal` searches each line up to nine times, more inside an `eval '...'` argument. Measured on this machine through `judge`, with the secret-file rule, the new push pattern and the hub's second pattern:

| Line length | Worst family found | Time |
|---|---|---|
| 2048 | `eval '` + `git -c ` repeated + `'` | 0.09 s |
| 4096 | the same | 0.36 s |
| 8192 | the same | 1.40 s |
| 16384 | `git -c ` repeated (the eval family is worse) | 2.86 s |

The plain `git -c ` chain takes 0.18 s at 4096. The `--a`, `-c -c` and `--a=b=c` families take 0.005 s or less at 4096. So 4096 is the largest power of two that meets "under 1 s at the cap".

**The builder can't change the hub's own `adws/adw_sssf_config/repo.yaml`.** That path is protected and outside `guard_builder`'s `writes`. Until the engineer changes its one pattern line (see "For the engineer"), the hub still runs the old pattern, and X1's exponential part still works on the hub: a 24-flag line is about 100 characters, far under the cap. Every test here builds its push rule from the template `repo.yaml`, so none waits on that edit.

## Baseline

`f117453` at `f117453` ("Add the brief for the agy hook order fix and file the smoke run's harmless denials"). Every finding is judged against that commit, so the review covers c5bb8fa7, 14e522c0 and this run together.

The branch `sssf/b3336dfa` starts at 14e522c0's head, `b44aec2`. The new tests are red on `b44aec2` and green after. At `f117453` the driver stopped at a call's first `in_progress` with no record, so a stalled judge delayed the stop but `agy` had not been given time to run the call: the reviewer's probe stopped at 0.24 s with nothing run. On `b44aec2` the frozen relay's `read_url` ran.

## Threat model

The agent is `agy` and every process it starts. They run as the engineer's own user, inside agentsh's wrap.

What the agent can do that matters here:

- Choose any `run_command` line, up to the relay's 4 MB (`agy_hook.MAX_BYTES`). The judge runs every refuse and stop pattern on it, in SSSF's process, and a regex match holds the GIL from start to end.
- Send that line from the parent, from a subagent, or straight to the call's `hook.sock` from any process in the wrap, up to 16 connections at once (`MAX_CONNECTIONS`).
- Freeze its own relay with signals, so `agy` runs the frozen call when its hook timeout ends, unless the driver kills `agy` first. The driver has 4 s to spare (`HOOK_TIMEOUT - VERDICT_WAIT`).

What this guard can't stop at its level:

- It can't bound a match. Python's `re` has no time limit and can't be interrupted from another thread. The cap bounds the input, so the time depends on the pattern: a pattern a project writes itself can still be slow on 4096 characters.
- Sixteen connections can each send a line at the cap. Each judge thread holds the GIL in turn, so the stalls add up: 16 lines of the worst family found is about 6 s in the judge, before the stop-rule search below.
- The cap bounds the judge only. Every hook deny's full command line, up to 4 MB, is searched again by the repo's stop rules in `agents.py`'s `refused()`, in SSSF's process, with no cap. A slow stop rule on a long denied line stalls the driver the same way, and the over-cap deny is one more deny that reaches it. See "Out of scope".
- A project that copied the old push pattern into its own `repo.yaml` keeps it, and stays open to the exponential part, until it updates SSSF and replaces the pattern.

## Bar

Against the baseline, the change must:

1. `judge` on a `run_command` of `"git" + " --a" * 24 + " x"`, with the secret-file rule and the template's push rule, returns in under 1 s.
2. `judge` on a `run_command` exactly at the cap, built from each family (`--a`, `-c -c`, `--a=b=c`, `git -c git -c ...`, and the `eval '...'` one), returns in under 1 s.
3. `judge` on a `run_command` one character over the cap denies it, with a reason that says the line is longer than SSSF judges and that a file can be written with `write_file` instead. No refuse rule and no stop rule runs on it.
4. Through `agent_agy.run` with fake agy: the judge gets a parent `run_command` with the 24-flag line on its own thread while a `read_url` with a frozen relay is in progress. The run ends in an `AgyRefused` before the read runs, and the marker file stays empty.

Unchanged, and each must still hold:

- Every push spelling the existing tests show as refused is still refused, and every one they show as allowed is still allowed (`test_rules.py`, `test_agy_guard_review.py`, `test_rules_continuation.py`, `test_rules_multiline.py`, `test_rules_tab_heredoc.py`, `test_rules_portable.py`).
- The new pattern and the old one agree on every generated spelling in the new equivalence test.
- `test_rules_portable.py` passes with the new pattern in the template.
- The 14e522c0 tests pass: B1 at the real constants, B2 completed and failed, the queued call, and the unchanged-behaviour list.
- Every policy and the server config render byte for byte as on `b44aec2`.
- The over-cap deny is an ordinary hook deny: `builtin` false, `stop` none, counted toward the three-refusal stop.

The change must never:

- Run a rule's regex on a command line over the cap, at the hook or at the permission request.
- Allow a command line over the cap.
- Change `agent_agy.py`, `agy_hook.py`, `rules.py`, `sssf_refuse.py`, `sssf_rules.ts`, `agentsh_guard.py`, `agentsh_sssf.yaml`, `templates/sssf.config.yaml`, any other guard module but `agy_guard.py`, or any script under `.claude/skills/sssf/scripts/`.
- Change `tests/fixtures/fake_agy.py`.
- Keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline doesn't.
- Call Google, run the real binary, or run a program named `gh` in a test.

## Out of scope

Old holes this change leaves open. They are filed in `docs/open.md` on main. A reviewer files them as old holes.

- A subagent's call, which the driver never sees, so a frozen relay's read there runs unstopped.
- An agent that kills its relay outright.
- Forged lines written to `agy`'s stdout.
- The reader thread hanging on an error other than `OSError` or `ValueError`.
- Judging in a subprocess or under a time limit, the fix for good against any slow pattern. Until then a refuse or stop pattern a project writes itself can stall the driver on a line under the cap, and 16 connections at once multiply a stall.
- The hub's own `repo.yaml` and other projects' copies of the old pattern (the engineer's edit).
- The cap covers `run_command`'s command line only. That is the only text from a call that `agy_guard.py` runs a repo's regexes on. Paths go through `secret_files` and `permissions.permitted`, which this change doesn't touch.
- **The stop-rule check on a denied line has no cap.** Traced by the spec reviewer. `HookServer.answer` keeps a call's full args in its `Record`. For every hook deny, bound to a call or not, `records_check` in `agent_agy.py` (line 650) emits `agy_refused` with `record.args` whole. `refused()` in `agents.py` (line 819) then runs `rules.breach` on the full `CommandLine` for every rule whose `on_match` is not `refuse`, on the driver's own thread, in SSSF's process. So a line the judge denied, the over-cap deny included, is still searched by the stop rules at up to 4 MB. A project that sets the push pattern, or any slow pattern, as a stop rule can have the driver stalled for hours by one long denied line. The hub's rule is `on_match: refuse`, so the hub's own rules are not searched there. This is an old hole: it is the same at `f117453`. It stays open because `agents.py` and `agent_agy.py` are frozen in this run. Don't fix it by cutting `Record.args` short in `agy_guard.py`: the driver binds a record to a call by `record.args == args` (`agent_agy.py` lines 528 and 568), and a cut record would never bind. The fix is the engineer's call.

## Files to change

All are builder steps. `guard_builder`'s `writes` names the protected paths under `.claude/skills/sssf/`.

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py` | `MAX_COMMAND`, the over-cap deny in `judge`, the module docstring |
| `.claude/skills/sssf/templates/repo.yaml` | The push pattern in the commented example |
| `.claude/skills/sssf/references/config.md` | The pattern, the hook bullet, the agy known limits |
| `docs/guide/customize.md` | The pattern |
| `docs/designs/agy-driver.md` | One sentence in decision 18 |
| `.claude/skills/sssf/tests/test_agy_judge_cap.py` | New file: the judge, cap, pattern and docs tests |
| `.claude/skills/sssf/tests/test_agent_agy.py` | Two new tests and one helper |
| `.claude/skills/sssf/tests/test_rules.py` | The `PUSH` constant's pattern, line 33 |
| `.claude/skills/sssf/tests/test_agy_guard_review.py` | The `PUSH` constant, line 46 |
| `.claude/skills/sssf/tests/test_rules_portable.py` | The `PUSH_PATTERN` constant, line 30 |

Not changed by the builder: `adws/adw_sssf_config/repo.yaml` (see "For the engineer"), `docs/open.md` (main has newer rows and the merge brings them in), `specs/` (old specs that quote the old pattern are records), and `app_docs/`.

Throughout, **OLD** is `\bgit\b(\s+-[cC]\s+\S+|\s+--?[\w-]+(=\S+)?)*\s+push\b` and **NEW** is the pattern in the summary.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`: the cap

Add beside `MAX_CONNECTIONS`:

```python
# A command line longer than this is denied unjudged. A rule's regex runs in SSSF's process and holds
# the GIL for the whole match, so a slow match stops the driver's timers while agy's hook timeout runs.
# At this length the worst line found for the documented push pattern judges in about 0.4 s.
MAX_COMMAND = 4096
```

Add beside `_no_shape`:

```python
def _too_long() -> Verdict:
    return Verdict(False, f"SSSF refused this run_command call: its command line is longer than SSSF judges "
                          f"({MAX_COMMAND} characters). Nothing ran. To run something long, write it to a file "
                          "with write_file and run that file. Don't send the same line again.")
```

In `judge`, in the `if name == "run_command":` branch, as its first statement, before `rules.breach`:

```python
if len(args["CommandLine"]) > MAX_COMMAND:
    return _too_long()
```

`_fits` has already checked that `CommandLine` is a `str`. The check is on characters, which is what a regex's time follows. It sits before the stop rules too, because `rules.breach` runs a repo's regexes the same way. `permission_option` and `HookServer.answer` both go through `judge`, so they need no change. The verdict has `builtin` false and `stop` none, so the driver counts it like any other deny.

Module docstring: after the sentence "A command is judged whole, because nothing in an `agy` command line is SSSF's wrapper (_command_refusal).", add: "A command line over MAX_COMMAND characters is denied before any rule's regex runs: a match holds the GIL, and a slow one would stop the driver's timers while agy's hook timeout runs."

Change nothing else in the file. In particular `_command_refusal`, `HookServer` and everything under "the files agy reads" stay as they are.

### 2. The pattern, in four files

Replace OLD with NEW, and change nothing else on those lines:

- `.claude/skills/sssf/templates/repo.yaml`, the commented `forbid:` line under "Never run `git push`. Commit locally only."
- `.claude/skills/sssf/references/config.md`, the `forbid:` line in the `agent_rules` example (line 852 on `b44aec2`).
- `docs/guide/customize.md`, the `forbid:` line under "Rules for every agent".
- The three test constants: `PUSH` in `.claude/skills/sssf/tests/test_rules.py`, `PUSH` in `.claude/skills/sssf/tests/test_agy_guard_review.py`, `PUSH_PATTERN` in `.claude/skills/sssf/tests/test_rules_portable.py`. Each stands for "the documented push pattern", so each takes the new text. Change no other line in those three files, and no assertion. If a test in them fails with NEW, stop and say so in the report: it means NEW changed a spelling, and the pattern is wrong, not the test.

In YAML the pattern sits in single quotes, as OLD does. It holds no single quote.

### 3. `.claude/skills/sssf/tests/test_agy_judge_cap.py`: new file

The config is the shipped `templates/sssf.config.yaml`, through `World` from `test_agy_guard.py` (as `test_agy_guard_review.py` imports it). The push rule comes from the template: `from test_rules import starter_push_rule`. No socket, so every test runs anywhere.

Module level:

- `OLD` and `NEW` as raw strings.
- A fixture `capped(tmp_path)`: a `World(tmp_path, ["read", "bash", "edit", "write"])` whose `rules` is a `CallRules` with `refuse_rules=rules.refusing([shell, starter_push_rule()], builtin=shell)`, where `shell = secret_files.shell_rule(world.rules.secret_files)`. Follow `Review` in `test_agy_guard_review.py`.
- `def rep(unit, size, tail="x")`: `unit` repeated, then `tail`, as long as fits in `size`, padded with spaces before `tail` to exactly `size` characters.
- `def families(size)`: a dict of lines of exactly `size` characters:
  - `--a`: `"git" + " --a" * n + " x"`
  - `-c -c`: `"git" + " -c -c" * n + " x"`
  - `--a=b=c`: `"git" + " --a=b=c" * n + " x"`
  - `chain`: `"git -c " * n + "x"`
  - `eval`: `"eval '" + "git -c " * n + "'"`
- `def fastest(fn, runs=3)`: runs `fn` up to three times and returns the shortest time, stopping early once one run is under the limit. A busy machine then can't fail a test whose real time is a third of the limit.

Tests:

1. `test_the_starter_rule_is_the_new_pattern`: `starter_push_rule().forbid == [NEW]`.
2. `test_twenty_four_flags_judge_in_under_a_second`: `judge` on `"git" + " --a" * 24 + " x"` returns an allow, in under 1 s. Time one run only, not `fastest`: on `b44aec2` one run takes about 30 s.
3. `test_a_line_at_the_cap_judges_in_under_a_second`, parametrized over the five family names. Build the line inside the test with `families(agy_guard.MAX_COMMAND)[name]`, so that on `b44aec2`, where `MAX_COMMAND` doesn't exist, the test fails at once with `AttributeError` and never starts a match that would run for hours. Assert the line's length is the cap, the verdict is an allow, and `fastest(...) < 1`.
4. `test_a_line_over_the_cap_is_denied_and_no_rule_runs`: replace `agy_guard.sssf_refuse.refusal` and `agy_guard.rules.breach` with stand-ins that append to a list and return `None`. Give the rules a stop rule too (`stop_rules=rules.stopping([rules.AgentRule(rule="no deploys", forbid=[r"\bdeploy\b"])])`). Line: `"echo " + "a" * agy_guard.MAX_COMMAND` (over by five). Assert: not allowed, the reason holds "longer than SSSF judges" and "write_file", `builtin` is false, `stop` is None, and the list is empty. Use recording stand-ins, not ones that raise: `judge` catches every exception.
5. `test_a_line_exactly_at_the_cap_is_judged`: `"echo " + "a" * (MAX_COMMAND - 5)` is allowed, and `"git push " + "a" * (MAX_COMMAND - 9)` is denied with the push rule's reason (it holds "by this repo's rule"), not the cap's.
6. `test_a_four_megabyte_line_is_denied_at_once`: a line of `agy_hook.MAX_BYTES` characters built from the `--a` family is denied with the cap's reason in under 1 s.
7. `test_the_permission_request_meets_the_same_cap`: `agy_guard.permission_option` for kind `execute` with the over-cap line as `rawInput` and both options offered returns `REJECT_ONCE` and a verdict with the cap's reason. Use `asked` from `test_agy_guard.py` if its shape fits.
8. `test_the_server_records_an_ordinary_deny_for_a_line_over_the_cap`: a `HookServer` that is never started (`make_server` and `hook_input` from `test_agy_guard.py`); `answer(...)` returns a deny with the cap's reason, and the one record has `allow` false, `builtin` false and `stop` None.
9. `test_the_new_pattern_refuses_what_the_tests_show_refused_and_allows_what_they_show_allowed`: with `rules.breach([rule], command)` on a stop rule holding NEW:
   - refused: `git push`, `git -c a=b push --force`, `git --no-pager push`, `cd x && git push`, `cd app && git -C . push origin main`, `git -C . push origin main`, `git push origin main`, `git -c user.name=x push`, `git -C - push`, `git -C -/.. push`, `git -C -a= push`, `git -c -c push`, `git -c push push`, `git -c push`, `git --a=b=c push`, `git\tpush`, `git -c\na=b push`.
   - allowed: `git status`, `git stash push -m wip`, `git log --grep push`, `git commit -m 'no push here'`, `git pusher`, `git-push`, `git -c a=b status`, `git -C . stash push`.
10. `test_the_new_pattern_agrees_with_the_old_on_generated_spellings`: for every sequence of one to four words from the list below, joined by single spaces, `bool(re.search(OLD, s, re.M)) == bool(re.search(NEW, s, re.M))`. Then the same for 50,000 random strings from `random.Random(1)`: `"git "` followed by 1 to 14 picks from the second list. Collect the differences and assert the collection is empty, so a failure shows them. The lines are short, so OLD is fast here.
    - words: `git`, `push`, `-c`, `-C`, `a=b`, `--no-pager`, `-p`, `--a=b`, `stash`, `-`, `--`, `-c-x`, `x`, `-cfoo`, `--=x`, `-=x`, `-a=`, `-/x`, `push;`, `-a.b`, `pusher`, `-c=`, `-é`
    - pieces: `git`, `push`, `-`, `c`, `C`, `=`, one space, two spaces, newline, tab, `a`, `.`, `/`, `;`, `'`, `_`
11. `test_no_shipped_file_holds_the_old_pattern`: `templates/repo.yaml` and `references/config.md` hold NEW and not OLD. When `SKILL.parents[2] / "docs" / "guide" / "customize.md"` exists (the hub), the same for it. Don't read `adws/adw_sssf_config/repo.yaml` here: it is the engineer's to change.
12. `test_the_new_pattern_is_portable`: `rules._python_only(NEW) is None`, and `rules.AgentRule(rule="x", forbid=[NEW], on_match=mode)` loads for both modes.

Docstring: say what the file covers, that the push rule is the template's, and the run line the other test files give.

### 4. `.claude/skills/sssf/tests/test_agent_agy.py`: two tests

Add `from test_rules import starter_push_rule` if the import works from this file as it does from `test_rules_continuation.py` (which puts `tests/` on `sys.path` first). Otherwise build the rule from the template's line the same way `starter_push_rule` does.

**A helper**, beside `answer_later`:

```python
def judge_once_reported(world, kept, payload: bytes, tool: str):
    """Start a thread that waits until the driver has written a line naming `tool` to the raw output,
    then calls the server's own answer(payload): the judge on its own thread, as a relay's connection
    runs it, started while that tool's call is in progress. No socket."""
```

The thread polls `world.data / "sessions" / "adw1" / "builder" / "raw_output.jsonl"` every 10 ms for up to 20 s, and when the text holds `tool` and `kept` holds a server, calls `kept[0].answer(payload)` once. Make it a daemon thread and return it. `kept` comes from `keep_servers(world, monkeypatch)`.

The fake is single-threaded, so it can't run one call's relay while another call's relay is frozen. That is why the `run_command` reaches the judge through `answer()` on a test thread and not through a fake step. The fake stays as it is.

**Test A, bar row 4.** `test_a_command_that_stalls_the_judge_does_not_let_a_frozen_relays_read_run(world, monkeypatch, short_clock)`:

- `line = "git" + " --a" * 24 + " x"`.
- `kept = keep_servers(world, monkeypatch)`; `judge_once_reported(world, kept, parent_payload(world, line), "read_url")`.
- `world.scenario([frozen(world, agy_hook.HOOK_TIMEOUT), {"text": "never"}])`. Under `short_clock`, `HOOK_TIMEOUT` is 3 and `VERDICT_WAIT` is 0.5.
- Time `world.run(enforced=[world.shell, starter_push_rule()])` and expect `agent_agy.AgyRefused`.
- Assert `ran(world) == ""` and the elapsed time is under 3 s.
- After the run, join the judge thread for up to 60 s (on `b44aec2` it is still matching), then assert it is not alive.

Why the short clock: on `b44aec2` one search of the 24-flag line holds the GIL for about 5 s on this machine, and the judge does six. With the real constants the driver's next chance to act falls near the 10 s mark, so red would depend on timing. With `VERDICT_WAIT` 0.5 and a 3 s freeze, the driver can't act before 5 s, the read runs at 3 s, and the test is red every time. After the change the judge returns at once, the driver raises `AgyHookMissed` for `read_url` at 0.5 s, and the unbound allow record for the command changes nothing.

**Test B, the three-refusal stop.** `test_three_lines_over_the_cap_stop_the_run(world)`, after `test_three_rejects_stop_the_run` and in its shape:

- `world.scenario([cmd("echo " + c * agy_guard.MAX_COMMAND, report=["pending"]) for c in "abc"] + [{"text": "never"}])`
- `world.run(forward=True)` raises `rules.RuleBreach` with `refusals == 3` and `builtin` false.
- Each permission answer in `world.log()` is `reject_once`.

Module docstring: add one sentence saying the stalled-judge test runs the judge on a test thread through the server's `answer()`, at the short clock.

Test rules, for both files:

- No test calls Google, runs the real binary, or runs a program named `gh`, stand-in or not.
- If you start a background command while you work, stop it by the pid it printed (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern.
- Time limits are generous: 1 s for something that takes 0.4 s at most, checked with `fastest` where the real time is over 0.1 s.
- Never loosen an existing assertion, and never change which exception a test expects.

### 5. Docs

- `.claude/skills/sssf/references/config.md`, the "**The hook.**" bullet under "`agy` agents under agentsh". After "A command is judged whole, since nothing in an `agy` command line is SSSF's wrapper.", add: "A command line over 4096 characters is denied before any rule runs, with a reason that tells the agent to write a file with `write_file` and run that. It counts toward the three-refusal stop like any other deny."
- The same file, the "**Known limits.**" bullet of that list. Add at its start, after "**Known limits.**": "The judge matches a repo's `forbid` patterns in SSSF's own process, and a match can't be interrupted, so a slow one stops the driver's timers while `agy`'s 10-second hook timeout runs. The 4096-character cap bounds the documented push pattern (about 0.4 s at worst). A pattern a project writes itself can still be slow on a line under the cap and stall the driver, and up to 16 connections to the judge can each send one (`docs/open.md`). The cap bounds the judge, not the stop-rule check that follows a deny: the full command line of every call the hook denied, up to 4 MB and the over-cap deny included, is searched by the repo's stop rules (`forbid` rules without `on_match: refuse`) in SSSF's process, so a slow stop rule on a long denied line still stalls the driver. Rules with `on_match: refuse` are not searched there. A project that copied the earlier push pattern (`...(\s+-[cC]\s+\S+|\s+--?[\w-]+(=\S+)?)*...`) should replace it with the one above: 24 flags made the earlier one take half a minute."
- `docs/designs/agy-driver.md`, decision 18. Add at its end: "The judge denies a command line over 4096 characters before any rule's regex runs, because a match holds the GIL and a slow one stalls the driver past `agy`'s hook timeout (run b3336dfa; the engineer decided on the cap on 2026-12-14, after the bypass review of 14e522c0 stalled the judge with the documented push pattern, which was replaced in the same run)."

Not changed: `README.md` and `.claude/skills/sssf/SKILL.md` don't show the pattern or describe the judge. The repo keeps no CHANGELOG. `agent_agy.py`'s and `agy_hook.py`'s docstrings stay true and stay byte for byte. Help text: none names the pattern.

For the documenter: no write-up under `app_docs/` shows the push pattern or the judge's limits, as far as a search for the pattern finds. In this run's write-up, say that a project's own copy of the old pattern needs replacing by hand.

## Verification

Run from `.claude/skills/sssf` unless a step says the repo root. Judge each command by its exit status. Under agentsh use the `-m` filter; verify runs every test outside agentsh, and its result is the one that counts.

1. The new and changed files:

   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_judge_cap.py tests/test_agent_agy.py tests/test_rules.py tests/test_rules_portable.py tests/test_agy_guard_review.py tests/test_rules_continuation.py tests/test_rules_multiline.py tests/test_rules_tab_heredoc.py -m 'not pushes and not host_only' -q`

   Exit status 0.

2. Red on `b44aec2`. Make a copy of that commit outside the repo:

   `mkdir /tmp/red-b3336dfa && git archive b44aec2 .claude/skills/sssf | tar -x -C /tmp/red-b3336dfa`

   Copy `tests/test_agy_judge_cap.py` and `tests/test_agent_agy.py` over the copies there, and nothing else, so the template there still holds OLD. In that tree run, by node id, tests 2, 3 and 4 of step 3 and test A of step 4. Each must fail: test 2 after about 30 s, test 3 at once with `AttributeError` on `MAX_COMMAND`, test 4 the same, test A with text in the marker. Expect the run to take about two minutes. Don't run the whole new file there: nothing else in it needs to be red. Say in the report which were red and how, then remove `/tmp/red-b3336dfa`.

3. The hub suite: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests -m 'not pushes and not host_only' -q`. Exit status 0. The 14e522c0 tests are in it.

4. The chain's tests, from the repo root: `pytest adws/tests`. Exit status 0.

5. Byte for byte, from the repo root: `git diff --stat b44aec2 -- .claude/skills/sssf/templates .claude/skills/sssf/scripts` lists `templates/adws/adw_modules/agy_guard.py` and `templates/repo.yaml` and nothing else. `git diff b44aec2 -- .claude/skills/sssf/templates/adws/adw_modules/agy_guard.py` shows only the constant, `_too_long`, the two lines in `judge` and the docstring sentence. `tests/test_agy_guard.py`, in the hub suite, still pins what the policies and the server config render.

6. `tests/test_guard_imports.py` passes: the change adds no import.

7. Timing, once, by hand: at the cap, time `judge` on the `eval` and `chain` families from step 3 and put the two numbers in the report. If either is over 0.6 s on this machine, say so: the cap would then need to come down, and that is the engineer's call.

8. The `host_only` tests in `tests/test_agent_agy.py` are read by the builder, not run. Say in the report that verify must run them. None is new.

## For the engineer

1. **Change the hub's own push pattern.** In `adws/adw_sssf_config/repo.yaml`, replace the old pattern on two lines, the commented example (line 81) and the live rule (line 89), with:

   ```
   \bgit\b(?:\s+(?:-[cC]\s+(?!-[\w-]+(?:=\S+)?\s)\S+|-[\w-]+(?:=\S+)?))*\s+push\b
   ```

   The builder can't write that file. Until this is done the hub runs the old pattern, and a 24-flag `git` line still stalls the judge for half a minute: the cap doesn't help, because that line is about 100 characters. Do it before the Google roster runs on the hub. The hub suite's `test_portable_patterns_still_load` loads this file, so it also checks the new line parses.
2. **The pattern is not the brief's candidate.** The candidate let `git -C - push`, `git -C -/.. push` and `git -C -a= push` through, which the old pattern refused, and an agent can make a folder named `-`. The pattern above agrees with the old one on 7.1 million generated spellings. It uses a negative lookahead, which the portability test allows.
3. **The cap is 4096 characters, not 16 KiB.** At 16 KiB the worst line I found takes 2.9 s through `_command_refusal`, and at 8 KiB 1.4 s. At 4096 it takes 0.36 s. An agent that sends a long script on the command line now gets a deny that tells it to write a file, and three of those stop the run. If that proves too tight in real runs, the way to raise it is the subprocess judge in `docs/open.md`, not a bigger number.
4. After the merge, restamp the hub, so `adws/adw_modules/agy_guard.py` is the new template, then run `just agy-smoke ~/github/sssf-install` (no sudo: the agentsh policy doesn't change).
5. Projects that copied the old push pattern into their own `repo.yaml` keep it until each one updates SSSF and replaces it.
6. **An old hole the cap doesn't close.** The stop rules search every denied call's full command line, up to 4 MB, in `agents.py`'s `refused()` ("Out of scope" has the trace). The hub is not exposed, because its rule is `on_match: refuse`. A project with a slow stop rule is. Closing it means a cap in `agents.py` or in what `agent_agy.py` puts in the event, which is a change to a frozen file and yours to decide.
