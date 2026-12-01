# `just kill` whole-command-line plan (session 668dab12)

## Status: plan only

This change adds one file: `specs/668dab12_kill-whole-command-line.md` (179 lines, new). It is a plan for the fix, not the fix. The diff changes no source, test, config, or reference doc. Nothing below describes shipped behaviour yet.

The original request asked for five code and doc changes. None of them is in this diff:

1. `kill._live` passes `-ww` to `ps`.
2. A new `test_kill.py` test pins it by setting `COLUMNS=40`.
3. The `sitecustomize` case in `test_host_python.py` skips when the interpreter already imports a `sitecustomize` from outside the venv.
4. The deep-chain test in `test_rollback_no_programs.py` removes its own 1500-level chain before pytest's cleanup.
5. `references/observability.md` says `just kill` reads the whole command line.

## The problem the plan addresses

- `kill._live` runs `ps -o stat= -o etime= -o args= -p <pid>` with no width flag. Under some contexts procps-ng 4.0.4 cuts the row at 80 columns. The cut line loses the script name, so `kill` refuses to stop a live run with a long command line. Outside the tests this fails safe.
- Under Ubuntu's `/usr/bin/python3.12`, three `test_kill.py` tests fail, two tests in `test_host_python.py` and `test_rollback_no_programs.py` fail or error, and the session ends with a leftover-process error from `conftest.py`.
- Causes, as measured in the plan:
  - `sitecustomize`: `/usr/lib/python3.12/sitecustomize.py` precedes the venv's `site-packages` on `sys.path`, so a planted file never loads.
  - Deep chain: pytest's temp cleanup uses `shutil.rmtree`, which recurses per level before Python 3.13 and raises `RecursionError`.

## Measurements recorded in the plan

These were taken on the unchanged tree in the planner's VM. They are not re-run by this write-up.

- procps honours `COLUMNS` without `-ww`. With `COLUMNS=40`, `ps -o args= -p <pid>` returned 41 of 244 bytes. `ps -ww` returned all 244.
- With `COLUMNS=40`, `kill._live` on `main` returned a truncated args string under both 3.13 and 3.12. A `COLUMNS=40` test is therefore red on `main` under either Python.
- A venv made from `/usr/bin/python3.12` finds `/usr/lib/python3.12/sitecustomize.py` before anything is planted. Under 3.13 `find_spec('sitecustomize')` returns `None`.
- On `main`, the four-file run under 3.12 gave `3 failed, 183 passed, 6 deselected, 2 errors`.

## Files

- In this diff: `specs/668dab12_kill-whole-command-line.md` only.
- Named by the plan as future edits, not changed here:
  - `.claude/skills/sssf/templates/adws/adw_modules/kill.py`
  - `.claude/skills/sssf/tests/test_kill.py`
  - `.claude/skills/sssf/tests/test_host_python.py`
  - `.claude/skills/sssf/tests/test_rollback_no_programs.py`
  - `.claude/skills/sssf/references/observability.md`
- The plan says not to touch `adws/`, `app_docs/`, `specs/`, or `tests/conftest.py`. The hub's installed `adws/adw_modules/kill.py` is protected and keeps the old `ps` call until the hub's SSSF install is updated.

## How to verify (once the code lands)

The plan's commands, run from `.claude/skills/sssf` with `-m 'not pushes and not host_only'`:

1. Before the fix, the two new `test_kill.py` tests (`-k "narrow_ps or would_cut"`) fail. After the fix they pass.
2. Under `uv run --python /usr/bin/python3.12 ...`, the four files pass. The session ends with pytest's summary, with no leftover-process error and no `RecursionError`. If it fails in pytest's cleanup of an old temp folder, clear `/var/tmp/pytest-of-1000` and rerun.
3. Under the default 3.13, the same files pass.
4. The `sitecustomize` case is `host_only`, so runs 2 and 3 deselect it. Run it directly with `-rs`. Expected under 3.12: 2 passed, 1 skipped, with the reason naming `/usr/lib/python3.12/sitecustomize.py`. Under 3.13: 3 passed.
5. `test_a_reused_pid_running_something_else_is_left_alone` and `test_a_process_younger_than_its_row_is_left_alone` still pass.

## Notes for the next engineer

- Nothing in this diff has been run. The verification above is the plan's, not a result.
- Step 5 of the plan (the `observability.md` sentence) depends on whether `just procs` calls `kill._live`. The plan asks the builder to check this first.
- I searched `app_docs/` for `just kill`, `_live`, and `ps -o`. No existing write-up matches, so none describes the old `ps` call.
