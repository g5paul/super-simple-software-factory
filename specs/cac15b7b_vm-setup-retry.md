# Plan: a set-up command that fails in a VM gets one more try

Brief: `specs/tasks/vm-setup-retry.md`. Baseline: `main` at `fb7badc`.

## Summary

`repo.yaml`'s `worktree_setup` runs in every new VM: at the start of a run (`set_up`) and in each verify round's fresh VM (`open_verify`). A fresh OpenShell VM is now and then refused one connection to an allowed host, the command exits non-zero, and the run fails with no check run. The change: in a VM, a set-up command that exits non-zero runs once more in the same VM after 5 seconds. The first failure is the one reported, the command's log holds both tries, and one `setup_retry` trace event records it.

No guard file is needed. Every code change is in `worktree.py` and `sandbox_remote.py`, neither of which is in `protected_files`.

## One thing the brief has wrong

The brief says the tests of `open_verify` are in `tests/test_sandbox_remote.py`. They are in `.claude/skills/sssf/tests/test_verify_fresh_vm.py` (it imports its stand-in VM from `test_sandbox_remote.py`). `test_sandbox_remote.py` has no test of `open_verify` and none of a failing set-up. So the new verify tests go in `test_verify_fresh_vm.py`, and the narrow test run names that file. `test_sandbox_remote.py` is not edited.

## Files to touch

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/worktree.py` | `run_setup` gets the second try; `set_up` writes the `setup_retry` event |
| `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py` | `open_verify` writes the `setup_retry` event |
| `.claude/skills/sssf/tests/test_worktree.py` | new tests of `run_setup` and `set_up` |
| `.claude/skills/sssf/tests/test_verify_fresh_vm.py` | new tests of `open_verify`; one existing test stops the 5-second wait |
| `.claude/skills/sssf/references/config.md` | the `worktree_setup` row |
| `.claude/skills/sssf/cookbooks/run_adw.md` | one sentence in the `setup` phase bullet |

Do not touch: `adws/` (the hub's copy), `docs/open.md`, `app_docs/`, `.claude/skills/sssf/templates/repo.yaml` (protected tests read that file by line, and the brief asks only for `config.md`), and any file in `protected_files`. `.claude/skills/sssf/tests/test_agentsh_guard.py` is protected and calls `run_setup(["true"], tmp_path, 5, logs, tmp_path, box, copy=copy)` with a box whose `run` takes only `cmd, cwd, env, timeout`: the positional order of `run_setup`'s parameters and the way it calls `box.run` must stay as they are.

## Step 1: `run_setup` in `.claude/skills/sssf/templates/adws/adw_modules/worktree.py`

Add near `run_setup`:

```python
SETUP_RETRY_SECONDS = 5


def _pause(seconds: float) -> None:
    """The wait before a set-up command's second try. Its own function so a test can replace it."""
    time.sleep(seconds)
```

`time` is already imported. Tests replace `worktree._pause`; never patch `time.sleep` itself.

New signature, one keyword added at the end:

```python
def run_setup(commands, cwd, timeout, log_dir, root, box=None, copy=False, retried=None) -> str:
```

`retried` is an optional callable `retried(command: str, exit_code: int, passed: bool)`, called once per command that got a second try, after that second try ended.

Behaviour:

1. Move the existing `try: box.run(...) / except subprocess.TimeoutExpired` block into a local helper `once(command)` that returns `(code, out, timed_out)`. `timed_out` is True only in the `TimeoutExpired` branch. Decide on that flag, not on `code == 124`, because a command may itself exit 124. Any other exception from `box.run` still propagates, on either try, as now.
2. `in_vm = box is not sandbox.LOCAL`, taken after `box = box or sandbox.LOCAL`. This is the one test of "in a VM": the rebase passes no box and `sandbox: none` passes `sandbox.LOCAL`, so neither retries, and no caller can forget a flag.
3. Per command: run `once`. Write `NN.log` exactly as now (`f"$ {command}\nexit: {code}\n\n{out}"`), before anything else, so a VM exception during the second try still leaves the first try on disk. If `code == 0`, go on.
4. If `code != 0` and (`not in_vm` or `timed_out`): return the message as it is today, byte for byte.
5. Otherwise: `_pause(SETUP_RETRY_SECONDS)`, run `once` again for `(code2, out2, _)`, then rewrite `NN.log` (step below), then call `retried(command, code, code2 == 0)` if given.
   - `code2 == 0`: go on to the next command.
   - `code2 != 0` (a time-out of the second try included): return, with the tail taken from the **first** try's `out`:

     ```
     `{command}` exited {code}, and a second try {SETUP_RETRY_SECONDS}s later failed too (exit {code2}). The last of the first try's output ({log}):
     {tail of the first try, last 15 lines}
     ```

   Never a third try. A later command does not run.

The log after a second try, written with `session_files.write(log, text, root)` as now:

```
$ {command}
exit: {code2}

first try, exit {code}:
{out}

second try, {SETUP_RETRY_SECONDS}s later, exit {code2}:
{out2}
```

The file keeps its name and its first two lines' shape (`$ command`, `exit: N`). Line 2 is the exit code set-up acted on, which is the second try's; the first try's code is in its own section. A command that ran once writes the same log as today.

Update the docstring: in a VM a command that exits non-zero runs once more after `SETUP_RETRY_SECONDS`; a timed-out command and a command on this machine do not; the reason returned is the first try's; `retried` is told of each second try.

## Step 2: `set_up` in the same file

Pass a `retried` that writes the event. `ph.log` cannot be used: it names the event after the phase (`setup`). Write through the tracer, as `_log` in this file does:

```python
def retried(command, code, passed):
    run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=ph.phase.phase_id, type="log",
                                 name="setup_retry",
                                 payload={"command": command, "phase": "setup",
                                          "exit_code": code, "passed": passed}))
```

`EventRecord` is already imported in `worktree.py`. Nothing else in `set_up` changes: the `ph.log(commands=..., passed=not why)` line and the `SetupFailed` message stay.

## Step 3: `open_verify` in `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`

In the `worktree.run_setup(...)` call (near line 1816), add:

```python
retried=lambda command, code, passed: self._log(
    "setup_retry", {"command": command, "phase": "verify", "exit_code": code,
                    "passed": passed, "vm": inner.vm})
```

`self._log` writes a `log` event and adds `host`. The `SandboxFailed` message and the `except BaseException` block stay as they are. Update the method's docstring line "`worktree_setup` is run in it" to say a command that fails there runs once more.

## Step 4: tests in `.claude/skills/sssf/tests/test_worktree.py`

Add a small stand-in box in the test file: a class that is not `sandbox.LOCAL`, whose `run(self, command, *, cwd=None, env=None, timeout=None, shell=False, text=True)` runs the command with `subprocess.run(..., capture_output=True, text=True, timeout=timeout)` and appends it to `self.calls`. Add a fixture or helper that replaces `worktree._pause` with one that appends its argument to a list. Every test below that uses the stand-in box uses it, so no test waits.

A command that fails once then passes, for these tests: `test -e tried || { touch tried; echo first >&2; exit 7; }`. One that fails twice with different output: a counter file, for example `n=$(($(cat n 2>/dev/null || echo 0)+1)); echo $n > n; echo "try $n" >&2; exit $((n+2))`, which exits 3 saying `try 1`, then 4 saying `try 2`.

New tests (names may be adjusted, each behaviour must be there):

1. `test_in_a_vm_a_command_that_fails_once_runs_again_and_setup_goes_on`: `run_setup([fails_once, "touch after"], ..., box=stand_in, retried=seen.append-style)` returns `""`; `after` exists; the box ran 3 commands; `_pause` was called once with `5`; `retried` got `(command, 7, True)` once; `01.log` starts with `$ ` + the command, its second line is `exit: 0`, and it holds `first try, exit 7`, `first`, and `second try`.
2. `test_in_a_vm_a_command_that_fails_twice_stops_with_the_first_failure`: with `[fails_twice, "touch never"]`: the reason holds `exited 3`, `try 1` and `failed too`, and does not hold `try 2` in its tail; the counter file reads `2` (ran exactly twice); `never` does not exist; `retried` got `(command, 3, False)`; the log holds both `try 1` and `try 2` and both exit codes.
3. `test_each_command_gets_its_own_second_try`: two commands that each fail once (two marker files) pass; `_pause` called twice; `retried` called twice.
4. `test_a_timed_out_command_in_a_vm_runs_once`: a stand-in box whose `run` raises `subprocess.TimeoutExpired(cmd, 1, output=b"started\n")`; the reason holds `exited 124` and `Timed out after`; the box was called once; `_pause` and `retried` never called.
5. `test_an_exception_from_the_vm_ends_setup_as_before`: a stand-in whose `run` raises `RuntimeError("vm gone")`; `run_setup` raises it; one call; no pause.
6. `test_a_failing_command_on_this_machine_runs_once`: `run_setup([fails_twice], tmp_path, 10, logs, tmp_path)` with no box: the counter file reads `1`, the message is today's (`exited 3. The last of its output`), `_pause` not called. The existing `test_setup_runs_each_command_in_order_and_stops_at_the_first_failure` and `test_a_setup_command_over_its_time_fails` stay unchanged and green.
7. Rebase: extend `test_a_rebase_reruns_setup_and_a_failed_setup_puts_the_branch_back`, or add a test beside it, so the failing `worktree_setup` is a counting command and the count after `worktree.rebase` is `1`. If extending changes that test's `exit 7` line, keep its `match="worktree_setup failed.*back at.*exited 7"` true.
8. `test_set_up_in_a_vm_writes_setup_retry`: call `worktree.set_up(run)` with `sandbox.current` monkeypatched to return the stand-in box, `repo_settings.load` monkeypatched to return `types.SimpleNamespace(worktree_setup=[fails_once], worktree_setup_timeout=60)`, `worktree.main_checkout` monkeypatched, and a small fake `run`: `adw_id`, `data_root=tmp_path`, `context_handoff_dir`, `tracer` with an `event` that records, and `phase(params)` as a context manager yielding an object with `log(**kw)` and `phase.phase_id`. It returns without raising, and exactly one recorded event has `type == "log"`, `name == "setup_retry"` and payload `{"command": ..., "phase": "setup", "exit_code": 7, "passed": True}`. With a command that passes first time, no `setup_retry` event is recorded. With one that fails twice, `SetupFailed` is raised, its text holds the first output, and the event has `passed: False`.

Tests 1, 2 and 8 are red on `main`. Tests 4, 5, 6 and 7 pass on `main` once the `retried`/`_pause` parts they don't need are left out; they must stay green.

## Step 5: tests in `.claude/skills/sssf/tests/test_verify_fresh_vm.py`

Use the file's `rig`. Each fresh stand-in VM has its own `TMPDIR`, so keep the marker and counter files under `"$TMPDIR"`, not in the tree. Replace `worktree._pause` with a recorder via `monkeypatch` in each. Set the commands as the existing test does: `monkeypatch.setattr(repo_settings, "load", lambda root: types.SimpleNamespace(worktree_setup=[...], worktree_setup_timeout=60))`.

1. `test_a_setup_command_that_fails_once_in_the_fresh_vm_runs_again_and_the_round_goes_on`: `_verify(rig, "true")` passes; `dict(rig.events)["setup_retry"]` has `phase == "verify"`, `exit_code == 7`, `passed is True` and the command; a `sandbox_verify` event was written; the pause recorder holds `[5]`. Red on `main`.
2. `test_a_setup_command_that_fails_twice_in_the_fresh_vm_stops_the_run_with_the_first_failure`: `pytest.raises(sandbox.SandboxFailed)`; the message holds `try 1` and `failed too`; the base block never ran; `rig.made[1].destroyed`; the counter under `rig.made[1].tmp` reads `2`; the `setup_retry` event has `passed is False`. Red on `main`.
3. A round whose set-up passes first time writes no `setup_retry` event (an assertion in an existing passing-set-up path or a small new test).

**The one existing test that changes:** `test_a_failing_worktree_setup_in_the_fresh_vm_stops_the_run`. Its `exit 3` now runs twice, so without a change it would wait the real 5 seconds. Add the `_pause` replacement to it; its assertions stay as they are and still hold. No existing test counts the commands a failing set-up runs in a VM, so no count changes anywhere. No other existing test runs a failing set-up through a box that is not `sandbox.LOCAL`: `tests/test_trial.py`'s VM stand-in set-ups all exit 0, and the protected `tests/test_agentsh_guard.py` runs `true`.

## Step 6: docs

1. `.claude/skills/sssf/references/config.md`, the `worktree_setup` row of the `repo.yaml` table (near line 770): add that in a VM a command that exits non-zero runs once more in the same VM after 5 seconds, so every command must be safe to run twice; a timed-out command and a command on this machine get no second try. Leave the bullet "A `worktree_setup` the builder's change breaks stops the run, with `SandboxFailed`." as it is; it stays true.
2. `.claude/skills/sssf/cookbooks/run_adw.md`, the bullet that starts "If `repo.yaml` has `worktree_setup`" (near line 90): add one sentence: in a VM a failing command is tried once more, the message shows the first failure, the log it names holds both tries, and the trace has a `setup_retry` event.
3. Docstrings of `run_setup` and `open_verify`, as in steps 1 and 3.

The repo keeps no CHANGELOG. No `app_docs/` edit: the documenter writes this change up after the build, and should note there if an older write-up says a failing set-up command in a VM stops the run at once.

## Verification

From the repo root, with the repo's own runner and flags:

```
uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_worktree.py tests/test_verify_fresh_vm.py -m 'not pushes and not host_only' -q -p no:cacheprovider
```

On `main` this is 60 passed in about 21 s. After the build it must exit 0 with the new tests in the count, and the time must not grow by 5 s per retry test: a jump of that size means a test waits the real pause.

Check by hand before handing in:

- The new tests named red in steps 4 and 5 fail on the baseline code (stash the two module edits, or read the failure once before writing the code) and pass after.
- `test_setup_runs_each_command_in_order_and_stops_at_the_first_failure`, `test_a_setup_command_over_its_time_fails` and `test_a_rebase_reruns_setup_and_a_failed_setup_puts_the_branch_back` pass, the first two unedited.
- The protected `tests/test_agentsh_guard.py::test_run_setup_copies_only_when_asked` passes unedited: run it with the same command, naming that file and `-k run_setup_copies`.
- Nothing under `adws/`, `docs/open.md`, `app_docs/` or `protected_files` is in the diff.

The whole skill suite is left to the verify step.

## Out of scope

- Why the VM refuses the connection.
- A setting for the number of tries or the wait; a second try for checks or agents.
- `adws/`, the hub's own copy.

## For the engineer

- **`docs/open.md`**: the row that starts "A fresh VM is sometimes refused a connection" is left as it is, as the brief asks. After this lands, close it or cut it to what stays open (the cause is still unknown).
- **The hub's own copy** under `adws/` still fails at the first try until `just hub-update` brings this change in.
- **The brief names the wrong test file** for `open_verify`: the tests are in `tests/test_verify_fresh_vm.py`, not `tests/test_sandbox_remote.py`. The plan uses the real file. Correct `specs/tasks/vm-setup-retry.md` if it is to be run again.
- **Two choices the brief left open**, made here: (1) after a second try, line 2 of `NN.log` (`exit: N`) is the second try's code, and the first try's code is in its own section below; (2) if the VM itself raises during the second try, the run ends as it does now, `NN.log` holds the first try only, and no `setup_retry` event is written.
- **`templates/repo.yaml`'s comment** above `worktree_setup` does not say a command must be safe to run twice. It is left alone because protected tests read that file by line. Add the sentence by hand if wanted.
