# Make `just kill` read the whole command line, and make two tests pass on Ubuntu's Python 3.12

Run it with `--worktree --sandbox openshell`, on the hub's own config. None of the files here is on the guard list or in `protected_files`. The code is in `.claude/skills/sssf/templates/adws/adw_modules/kill.py`. The tests are `.claude/skills/sssf/tests/test_kill.py`, `test_host_python.py` and `test_rollback_no_programs.py`.

## What's wrong

A project session ran the skill's tests with `uv run --python 3.12 ...` on 2026-11-30, which on this machine is Ubuntu's `/usr/bin/python3.12`. Four tests failed and two errored, the same on every run and on the previous skill copy. The hub reproduces all six under that Python. Under uv's managed 3.13 they pass. Three causes:

1. **`kill._live` reads a cut-off command line.** It runs `ps -o stat= -o etime= -o args= -p <pid>` with no width flag. In some contexts `ps` (procps-ng 4.0.4) uses 80 columns. Inside pytest under 3.12 it does, and under 3.13 it doesn't, with the same `/usr/bin/ps`, the same environment and no stream a terminal. Why it differs isn't known. The cut line loses the script name, so `identify` says "its command is now '.../bin/python /tmp/pyte', not adw_fake.py" and `kill` refuses to stop the process. `test_it_stops_the_chain_and_its_agent_and_closes_the_run`, `test_the_agent_is_stopped_while_the_chain_waits_on_it` and `test_a_process_younger_than_its_row_is_left_alone` fail on it. The stand-ins `kill` left running then fail the session's leftover-process check, which `conftest.py` reports at the session's last test (in the full suite, `test_worktree.py::test_the_merge_refusal_says_to_check_the_status_before_committing_by_hand`). Adding `-ww` to the same `ps` call gives the whole line in that context. Outside the tests this fails safe, but `just kill` could refuse to stop a live run whose command line is long.
2. **`test_startup_code_no_longer_reaches_the_answer[sitecustomize]`** plants `sitecustomize.py` in a venv's `site-packages` and expects `python -c pass` to print from it. Ubuntu ships `/usr/lib/python3.12/sitecustomize.py` (a link to `/etc/python3.12/sitecustomize.py`), which comes first on `sys.path`, so the planted one never loads and the control assertion fails before the code under test runs.
3. **`test_a_very_deep_folder_chain_is_unread_not_a_crash`** passes, then pytest's end-of-session cleanup of old temp folders (`_pytest/pathlib.py` `rm_rf`, from `tmpdir.py`'s `pytest_sessionfinish`) deletes its 1500-deep chain with `shutil.rmtree`. In 3.12 `rmtree` recurses once per level and raises `RecursionError`; 3.13 made it iterative. The error ends the session and hides pytest's summary.

## The change

1. **`kill._live` reads the whole line.** Pass `-ww` to `ps`. Nothing else in `kill` changes: the name check, the age check and the messages stay.
2. **A test that pins it.** A `test_kill.py` test that goes red on `main` when `ps` would cut the line, for example by setting `COLUMNS` to a narrow width for the call, so it doesn't depend on which Python runs the suite. Check that procps honors `COLUMNS` without `-ww` before relying on it.
3. **The `sitecustomize` case.** When the interpreter already imports a `sitecustomize` from outside the venv's `site-packages`, the case can't show what it means to show. Make it work there by another route, or skip it with a reason that names the shadowing file. The `pythonpath` and `pth` cases stay as they are.
4. **The deep chain.** The test removes its own chain in its teardown, one level at a time from the bottom (or by `dir_fd`, as it built it), so nothing deep is left for pytest's cleanup. The assertion stays.
5. **Docs.** If `references/` describes how `just kill` identifies a process, say it reads the whole command line.

## The bar

- **Red on `main`, green after:** the new `test_kill.py` test.
- **Under Ubuntu's 3.12** (`uv run --python /usr/bin/python3.12 ...` from `.claude/skills/sssf`, if that Python is in the VM; otherwise say so and show the run under the closest 3.12 there): `test_kill.py`, `test_host_python.py`, `test_rollback_no_programs.py` and `test_worktree.py` pass, and the session ends with pytest's summary and no leftover-process error.
- **Under 3.13** the same files pass as on `main`.
- **`kill` still refuses a reused pid** and a process running something else, as its existing tests check.
- **Every existing test passes.**

## Running the tests

Run only the four files above, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify. `test_startup_code_no_longer_reaches_the_answer` is `host_only`; say how the `sitecustomize` change was checked if the VM can't run it.

## Out of scope

- Why `ps` picks 80 columns in one context and not the other.
- Pinning a Python for the hub's own checks.
