# Make `just kill` read the whole command line, and fix two tests on Python 3.12

Session `668dab12`. Spec: `specs/668dab12_kill-whole-command-line.md`.

This write-up replaces the run's own. The run's documenter saw only the plan file, because the `changes` phase leaves out `adws/` and `.claude/skills/sssf/`, and in the hub that is the whole change (`docs/open.md` has the row).

## What was wrong

Under Ubuntu's `/usr/bin/python3.12`, six skill tests failed. Under uv's 3.13 they passed. There were three causes.

1. **`kill._live` read a cut-off command line.** It ran `ps -o stat= -o etime= -o args= -p <pid>` with no width flag. Inside pytest under 3.12, `ps` cut each row at 80 columns. Why 3.12 and not 3.13 isn't known: same `ps`, same environment, no terminal on any stream. The cut line lost the script name, so `identify` refused to stop the process ("its command is now '.../bin/python /tmp/pyte', not adw_fake.py"). Three `test_kill.py` tests failed on it. The stand-ins `kill` left running then failed `conftest.py`'s leftover-process check, which reported at the session's last test (`test_worktree.py`, in the full suite). Outside the tests it failed safe, but `just kill` could refuse to stop a live run with a long command line.
2. **Ubuntu ships its own `sitecustomize.py`** in `/usr/lib/python3.12/`, which comes before a venv's `site-packages` on `sys.path`. The `sitecustomize` case of `test_startup_code_no_longer_reaches_the_answer` planted one in a venv and its control step never saw it load.
3. **pytest couldn't delete the deep-folder test's chain.** `test_a_very_deep_folder_chain_is_unread_not_a_crash` passed, then pytest's end-of-session temp cleanup removed its 1500-level chain with `shutil.rmtree`, which recurses once per level before 3.13. The `RecursionError` ended the session and hid pytest's summary.

## What changed

- `kill._live` passes `-ww` to `ps`, so it gets the whole line whatever width `ps` picks. The name check, the age check and the messages are as before.
- `test_kill.py` has two new tests that set `COLUMNS=40`: one reads a stand-in's command line through `_live`, one stops a recorded run through `kill`. Both fail against the old `kill.py`.
- The `sitecustomize` case asks the venv's Python where it finds `sitecustomize`. When it finds one outside the venv, the case skips and names the file. The `pythonpath` and `pth` cases are unchanged.
- The deep-folder test removes its chain in a `finally`, deepest level first, through `dir_fd`, so nothing deep is left for pytest's cleanup.
- `test_verify_fresh_vm.py`: two plant tests ran pytest with `--confcutdir=/`, which makes pytest list `/`. The OpenShell VM refuses that, so one failed there on an unchanged tree. They now pass `--confcutdir="$TMPDIR"`. pytest still loads a `conftest.py` in that folder itself, so the plant still loads in the build VM and the tests still mean what they did.
- `references/observability.md` says `just kill` reads the whole command line.

## Checked

On the host, the five changed or affected test files (`test_kill.py`, `test_host_python.py`, `test_rollback_no_programs.py`, `test_worktree.py`, `test_verify_fresh_vm.py`):
- Ubuntu's 3.12: 210 passed, 1 skipped (the `sitecustomize` case, naming `/usr/lib/python3.12/sitecustomize.py`), with pytest's summary and no leftover-process error.
- uv's 3.13: 211 passed.

The run's own full suite passed in the VM on its third verify round.
