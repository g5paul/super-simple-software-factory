# Plan: `just kill` reads the whole command line; two tests pass on Ubuntu's Python 3.12

## Goal

1. `kill._live` passes `-ww` to `ps`, so a long command line is never cut and `just kill` stops the run it was asked to stop.
2. A `test_kill.py` test pins that, whichever Python runs the suite.
3. `test_startup_code_no_longer_reaches_the_answer[sitecustomize]` skips, with a reason naming the file, when the interpreter already imports a `sitecustomize` from outside the venv.
4. `test_a_very_deep_folder_chain_is_unread_not_a_crash` removes its own 1500-deep chain before pytest's cleanup sees it.
5. The docs say `just kill` reads the whole command line.

Out of scope: why `ps` picks 80 columns in one context and not another; pinning a Python for the hub's checks.

## What the planner measured (in this VM, on the unchanged tree)

- `ps` is procps-ng 4.0.4. `/usr/bin/python3.12` (3.12.3) is here, and `/usr/lib/python3.12/sitecustomize.py` exists. uv's managed 3.13 is the default.
- procps honours `COLUMNS` without `-ww`: with `COLUMNS=40`, `ps -o args= -p <pid>` gave 41 bytes of a 244-byte line, and `ps -ww -o args= -p <pid>` gave all 244.
- With `COLUMNS=40` in `os.environ`, `kill._live(pid)` on `main` returned `(0, '/sandbox/.cache/uv/buil')` under **both** 3.13 and 3.12. The whole `ps` row (stat, etime and args together) is cut at 40 columns. So a test that sets `COLUMNS=40` is red on `main` under either Python.
- A venv made from `/usr/bin/python3.12` answers `importlib.util.find_spec('sitecustomize').origin` with `/usr/lib/python3.12/sitecustomize.py` before anything is planted. Under 3.13 `find_spec` returns `None`.
- The 3.12 run of the four files on `main` (the command under Verification) exited 1 with `3 failed, 183 passed, 6 deselected, 2 errors`: the three `test_kill.py` tests, an error at `test_a_very_deep_folder_chain_is_unread_not_a_crash` (a `RecursionError` in `shutil._rmtree_safe_fd`, raised while pytest removed the test's `tmp_path`), and the leftover-process error at `test_worktree.py::test_the_merge_refusal_says_to_check_the_status_before_committing_by_hand`.
- In this VM pytest's base temp is `/var/tmp/pytest-of-1000/`. A 3.12 run on the unfixed tree leaves the deep chain there, and later 3.12 sessions then fail in pytest's cleanup of old temp folders. The planner removed its own. If the builder runs the deep-chain test under 3.12 before step 4 is in place, clear it with `rm -rf /var/tmp/pytest-of-1000` before the verification runs.

## Files to touch

All are writable by the builder (`.claude/skills/sssf/` is in its `writes`; none is on the guard list).

- `.claude/skills/sssf/templates/adws/adw_modules/kill.py`
- `.claude/skills/sssf/tests/test_kill.py`
- `.claude/skills/sssf/tests/test_host_python.py`
- `.claude/skills/sssf/tests/test_rollback_no_programs.py`
- `.claude/skills/sssf/references/observability.md`

Do not touch `adws/` (the hub's installed copy of `kill.py` is protected; see "For the engineer"), `app_docs/`, `specs/`, or `tests/conftest.py`.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/kill.py`: `_live` reads the whole line

In `_live`, add `-ww` to the `ps` call and nothing else:

```python
done = subprocess.run(["ps", "-ww", "-o", "stat=", "-o", "etime=", "-o", "args=", "-p", str(pid)],
                      capture_output=True, text=True)
```

`-ww` means unlimited width in procps and in macOS's BSD `ps` alike, so the "on Linux and macOS alike" claim in `_seconds` still holds.

Extend `_live`'s docstring with two short sentences in the file's plain style, for example: "`-ww` asks for the whole command line. Without it `ps` can cut the line at 80 columns, or at `COLUMNS`, and a cut line loses the script name `identify` looks for."

In the module docstring's last paragraph (the one starting "A pid can be reused"), say the check reads the whole command line, for example by changing "its command has to name what was recorded" to "its whole command line (`ps -ww`) has to name what was recorded".

`identify`, `_expected`, the age check, the messages and `kill` stay exactly as they are.

### 2. `.claude/skills/sssf/tests/test_kill.py`: pin it

Add two tests after `test_a_wrapped_age_reads_as_just_started`. Both set `COLUMNS` with `monkeypatch.setenv` (the `ps` child inherits `os.environ`), and both must leave no process behind, because `conftest.py`'s `no_processes_left` fails the session for any process whose command line names the base temp folder.

```python
def test_a_narrow_ps_still_gives_the_whole_command_line(tmp_path, monkeypatch):
    """Without -ww, ps cuts each row at COLUMNS, or at 80 in some contexts,
    and the script name is lost from the end of the line."""
    chain = spawn(tmp_path, "adw_fake.py")
    monkeypatch.setenv("COLUMNS", "40")
    try:
        _, args = kill._live(chain.pid)
        assert args.split()[-1] == str(tmp_path / "adw_fake.py")
    finally:
        chain.kill()
        chain.wait()


def test_a_run_is_stopped_when_ps_would_cut_its_command_line(tmp_path, trace, monkeypatch):
    db, tracer = trace
    chain = spawn(tmp_path, "adw_fake.py")
    tracer.process_start("k1", "adw", "", chain.pid, "adw_fake.py do the thing")
    monkeypatch.setenv("COLUMNS", "40")
    try:
        assert kill.kill(str(db), "k1") == [f"adw {chain.pid}: stopped"]
        assert status(db) == "fail"
    finally:
        chain.kill()
        chain.wait()
```

Adjust names and wording to the file's style if needed, but keep: `COLUMNS=40`, the assertion on the script path at the end of the line, the assertion on `stopped`, and the `finally` that kills and reaps the process.

Before making step 1's change, run these two on the unchanged `kill.py` and confirm both fail (the planner saw `_live` return `'/sandbox/.cache/uv/buil'` there). Then make the change and confirm they pass. Report both results.

Existing tests stay untouched. `test_a_reused_pid_running_something_else_is_left_alone` and `test_a_process_younger_than_its_row_is_left_alone` are the proof that `kill` still refuses a reused pid and a process running something else.

### 3. `.claude/skills/sssf/tests/test_host_python.py`: the `sitecustomize` case

In `test_startup_code_no_longer_reaches_the_answer`, in the `route == "sitecustomize"` branch, ask the venv's Python which `sitecustomize` it already imports **before** planting one, and skip when there is one:

```python
        if route == "sitecustomize":
            probe = ("import importlib.util as u; s = u.find_spec('sitecustomize'); "
                     "print(s.origin if s else '')")
            shadow = subprocess.run([str(python), "-c", probe], capture_output=True,
                                    text=True, check=True).stdout.strip()
            if shadow:
                pytest.skip(f"{shadow} comes before the venv's site-packages on sys.path, "
                            "so a sitecustomize.py planted there never loads")
            (site / "sitecustomize.py").write_text("print('hello')\n")
```

A skip, not another route: the stdlib folder precedes `site-packages` on `sys.path`, and the only way to get ahead of it is `PYTHONPATH`, which the `pythonpath` case already covers. The `pythonpath` and `pth` branches, the control assertion, the marker and the comment above it stay as they are.

### 4. `.claude/skills/sssf/tests/test_rollback_no_programs.py`: the deep chain removes itself

Add a helper just above `test_a_very_deep_folder_chain_is_unread_not_a_crash`. It walks down to the bottom, then back up through `..`, removing one level at each step, with at most two descriptors open:

```python
def remove_chain(top: Path) -> None:
    """Remove the chain of `d` folders under `top`, deepest first. pytest's own
    cleanup uses shutil.rmtree, which before Python 3.13 recurses once per level
    and raises RecursionError on a chain this deep."""
    fd = os.open(top, os.O_RDONLY | os.O_DIRECTORY)
    try:
        depth = 0
        while True:
            try:
                nxt = os.open("d", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            except FileNotFoundError:
                break
            os.close(fd)
            fd = nxt
            depth += 1
        for _ in range(depth):
            parent = os.open("..", os.O_RDONLY | os.O_DIRECTORY, dir_fd=fd)
            os.close(fd)
            fd = parent
            os.rmdir("d", dir_fd=fd)
    finally:
        os.close(fd)
```

In the test, wrap everything after `top.mkdir()` in `try:` and call `remove_chain(top)` in `finally:`, so the chain is gone before the `tmp_path` fixture's teardown runs, whether the test passed or failed. The build loop keeps its own inner `try/finally` that closes `fd`. The two lines `found = digest(tmp_path, "d")["d"]` and `assert found[1].startswith("d/d/")` stay unchanged. After the test, `tmp_path/d` is an empty folder.

### 5. `.claude/skills/sssf/references/observability.md`: say it reads the whole line

Line 134, the paragraph starting "**A hung agent emits nothing**". It says both commands "verify the recorded `command` still matches the pid before signalling it". Add that the check reads the process's whole command line, for example: "...and both verify the recorded `command` still matches the pid before signalling it. `just kill` reads the process's whole command line for that (`ps -ww`), so a long one is not cut before the name it looks for." Keep it to one added sentence. First check with a read of `templates/adws/adw_modules/` what `just procs` does; if it does not call `kill._live`, the sentence must name only `just kill`, as above.

No other doc describes how `kill` identifies a process: `references/config.md` mentions `just kill` only as a command that still works. The repo has no `CHANGELOG.md`. No README usage or help text changes.

For the documenter: if an `app_docs/` write-up describes `just kill`'s `ps` call without `-ww`, note that it describes the old behaviour. The builder does not edit `app_docs/`.

## Verification

Run from `.claude/skills/sssf`. Run only the four files, with `-m 'not pushes and not host_only'`, and leave the whole suite to the verify phase. Judge each run by its exit status.

1. **Red on `main`, green after.** With the new tests written and `kill.py` unchanged:

   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_kill.py -q -p no:cacheprovider -k "narrow_ps or would_cut"`

   exits non-zero with both failing. After step 1 the same command exits 0.

2. **Under Ubuntu's 3.12** (present in the VM at `/usr/bin/python3.12`):

   `uv run --python /usr/bin/python3.12 --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_kill.py tests/test_host_python.py tests/test_rollback_no_programs.py tests/test_worktree.py -q -p no:cacheprovider -m 'not pushes and not host_only'`

   exits 0, ends with pytest's summary line (on `main`: `3 failed, 183 passed, 6 deselected, 2 errors`; after: no failures and no errors), and shows no "tests left processes running" error and no `RecursionError`. If it fails in pytest's cleanup of an old temp folder, a chain from a pre-fix run is still there: `rm -rf /var/tmp/pytest-of-1000` and run again.

3. **Under 3.13** the same command without `--python /usr/bin/python3.12` exits 0, with the same tests passing as on `main` plus the two new ones.

4. **The `sitecustomize` case.** It is `host_only`, so runs 2 and 3 deselect it. Try it directly in the VM under each Python, with `-rs` to print skip reasons:

   `uv run --python /usr/bin/python3.12 --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_host_python.py -q -p no:cacheprovider -rs -k test_startup_code_no_longer_reaches_the_answer`

   Expected under 3.12: 2 passed, 1 skipped, the reason naming `/usr/lib/python3.12/sitecustomize.py`. Under 3.13 (drop `--python ...`): 3 passed. If the VM can't run these tests at all (the marker's comment says they fail under agentsh), say so in the report and show instead the probe from step 3 run by a venv made from each Python: `/usr/lib/python3.12/sitecustomize.py` under 3.12 and an empty line under 3.13, as the planner measured.

5. **`kill` still refuses**: `test_a_reused_pid_running_something_else_is_left_alone` and `test_a_process_younger_than_its_row_is_left_alone` pass in runs 2 and 3.

6. **The deep chain is gone**: after run 2, no `RecursionError` anywhere in the output is the proof. Optionally assert it by hand: `find /var/tmp/pytest-of-1000 -maxdepth 4 -path '*deep_folder_chain*/d/d'` prints nothing.

The plan's `checks` entry is run 2, from the repo root with `--directory .claude/skills/sssf`. It needs `/usr/bin/python3.12`, which the hub's host and the OpenShell image both have; it is not a new dependency of the suite, only of this check.

## For the engineer

- The hub's installed copy, `adws/adw_modules/kill.py`, is protected and keeps the old `ps` call until the hub's SSSF install is updated to the commit this run lands. Until then the hub's own `just kill` can still refuse a run whose command line `ps` cuts.
