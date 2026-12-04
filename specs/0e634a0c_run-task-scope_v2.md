# Each run gets its own process limit: second try

Source brief: `specs/tasks/run-task-limit.md`. First plan: `specs/0e634a0c_run-task-scope.md`.
That plan still holds for everything this one doesn't change; read it for the design of
`task_scope.py`, the `session._start` call and the tests.

## Where the first try stands

The first try built the whole change. Its 16 tests pass on the host, the two real-systemd
ones included. Verify then failed on 18 tests that are not part of the change, so nothing
was committed. Three things are left:

1. Put the first try's code back (step 1).
2. The 18 tests error in an OpenShell VM, because the VM refuses the PID namespace they
   start. They must skip there and still run on the host (step 2).
3. One real-systemd test leaves 98 `sleep 30` programs running (step 3).

The engineer has already added the `no_task_scope` fixture to
`.claude/skills/sssf/tests/conftest.py`. It sets `SSSF_TASK_SCOPE=off` for every test. That
file is protected: **do not touch any `conftest.py`.** The first plan's "For the engineer"
item 1 is done.

## Files

| Path | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/task_scope.py` | new, from the patch, unchanged |
| `.claude/skills/sssf/templates/adws/adw_modules/session.py` | from the patch, unchanged |
| `.claude/skills/sssf/references/config.md` | from the patch, unchanged |
| `.claude/skills/sssf/cookbooks/update_modules.md` | from the patch, unchanged |
| `.claude/skills/sssf/cookbooks/sssf_overview.md` | from the patch, unchanged |
| `.claude/skills/sssf/tests/test_task_scope.py` | new, from the patch, then step 3 |
| `.claude/skills/sssf/tests/test_sandbox_remote.py` | step 2 |

Do not touch: any `conftest.py`, `pytest.ini`, `docs/open.md`, `adws/` (the hub's copy),
`app_docs/`, `specs/`, or any other file in `protected_files`. Neither test file above is
protected.

## Step 1: apply the first try

From the root of the worktree:

```
git apply /home/gpaul/github/super-simple-software-factory/adws/adw_data/sessions/0e634a0c/context_handoff/first_try.patch
```

If your handoff folder is at another path (in a VM it may be), use `first_try.patch` in
that folder. The patch applies cleanly to this tree (`git apply --check` passed when this
plan was written). It adds or changes the first six files in the table. Don't rewrite any
of them by hand, and don't change `task_scope.py`, `session.py` or the three docs after
applying: they are done.

## Step 2: `.claude/skills/sssf/tests/test_sandbox_remote.py`

The 18 tests are the ones that take the `nsbox` fixture (about line 2838), which swaps
`FakeVercel` for `NsVercel`:

- `test_run_297a69b2_a_setsid_child_that_keeps_writing_is_gone_after_the_call` (1)
- `test_every_child_an_agent_left_is_gone_after_wait` (15 cases)
- `test_a_survivor_stops_the_run_naming_pid_and_comm` (1)
- `test_what_ran_before_the_agent_started_is_alive_after_the_sweep` (1)

`NsVercel.__init__` starts
`unshare --user --map-root-user --pid --fork --mount-proc <python> <script>`. In the VM
that ends with `unshare: unshare failed: Operation not permitted`, and each test errors in
its fixture.

Changes:

1. Add a helper beside `NsVercel`, which tries that same command once per pytest process:

   ```python
   _NS = ["unshare", "--user", "--map-root-user", "--pid", "--fork", "--mount-proc"]

   @functools.lru_cache(maxsize=1)
   def _unshare_refused() -> str:
       """Why `unshare` can't start NsVercel's PID namespace here, or "" when it can.
       An OpenShell VM refuses it; the host doesn't."""
       try:
           done = subprocess.run([*_NS, sys.executable, "-c", "pass"], stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True, timeout=30)
       except (OSError, subprocess.TimeoutExpired) as error:
           return str(error) or type(error).__name__
       if done.returncode == 0:
           return ""
       return (done.stderr.strip().splitlines() or [f"exit {done.returncode}"])[0]
   ```

   Add `import functools` if the file doesn't import it. Judge the try by its exit status
   only, never by words in its output.
2. `NsVercel.__init__` builds its command from `_NS` (`[*_NS, sys.executable, str(script)]`),
   so the try and the tests can't drift apart.
3. The first lines of the `nsbox` fixture, before the finalizer and before anything is
   patched or started:

   ```python
   refused = _unshare_refused()
   if refused:
       pytest.skip(f"unshare can't start a PID namespace here: {refused}")
   ```

   The reason must contain the word `unshare`. Call it inside the fixture, not at import
   and not in a `skipif` mark, so a run that deselects these tests never starts `unshare`.
4. Keep `@pytest.mark.host_only` on all four tests. Rewrite the comment above `_NS_SERVER`
   (about line 2721) to say what is now true: the tests start a PID namespace, the agent's
   sandbox and an OpenShell VM refuse it, so they are `host_only` and they skip where one
   try of the same `unshare` command fails; on the host they run.

Nothing else in this file changes. On the host the try exits 0, so all 18 run as before.

## Step 3: `.claude/skills/sssf/tests/test_task_scope.py`

`test_a_second_scope_for_the_same_run` starts two children with `hold=True`. Each one
enters a scope with a limit of 50 and then starts `sleep 30` until it's refused, 49 each.
The test kills the two children with `a.kill(), b.kill()`, which never reaches the
`for k in kids: k.kill()` lines, so 98 `sleep 30` programs outlive it.

Changes, all in the real-systemd part at the end of the file:

1. In `CHILD`, a holding child starts no `sleep` at all. It only needs to be alive in its
   scope while the second child enters. Make the `for i in range(1, 61)` loop run only
   when `{hold}` is false. Wrap everything after the loop in `try` / `finally`, with the
   `for k in kids: k.kill(); k.wait()` in the `finally`, so the limit test's child ends its
   `sleep`s even when a line between fails.
2. `child()` passes `start_new_session=True` to `subprocess.Popen`, so the child and
   everything it starts are one process group that the test can end.
3. Add a helper and use it in both real-systemd tests:

   ```python
   def end(process):
       """Kill the child and everything it started, then reap it."""
       try:
           os.killpg(process.pid, signal.SIGKILL)
       except OSError:
           pass
       process.wait()
   ```

   Add `import signal` if the file doesn't have it.
   - `test_a_second_scope_for_the_same_run`: start `a`, then `b`, inside `try`; call
     `end(a)` and `end(b)` in `finally` (guard `b` being unset when `a` fails first). The
     asserts stay as they are.
   - `test_a_child_is_held_to_its_limit_and_the_test_is_not`: keep the `communicate(timeout=60)`,
     and call `end(process)` in a `finally`, so a timeout or a failed assert leaves nothing.
4. Prove it in the second test: after `end(a)` and `end(b)`, assert that no process is left
   in either scope. Have the holding child's JSON line also carry `scope.cgroup`; after the
   kills, poll for up to 2 seconds until each `<cgroup>/cgroup.procs` is empty or the folder
   is gone, and assert that it is. (A scope with no process left is removed by systemd, so a
   missing folder is the passing case.)

Both tests keep `@pytest.mark.host_only` and the `real` skip. No other test in the file
changes. The `no_task_scope` fixture doesn't get in the way: `child()` already drops
`SSSF_TASK_SCOPE` from the child's environment, and the file's own `scope_on` fixture
deletes it for the stand-in tests.

## Docs

The patch already holds every doc edit the change needs: the paragraph in
`.claude/skills/sssf/references/config.md`, the row in
`.claude/skills/sssf/cookbooks/update_modules.md`, the tree line in
`.claude/skills/sssf/cookbooks/sssf_overview.md`, and the docstrings of `task_scope.py` and
`session.py`. Steps 2 and 3 change tests only; their docs are the rewritten comment in
step 2 and the docstrings of `_unshare_refused` and `end`. The repo keeps no CHANGELOG per
change. `docs/open.md` is the engineer's. No `app_docs/` write-up describes this behaviour,
so the documenter has no older write-up to correct.

## Verification

From `.claude/skills/sssf`:

1. The change's own tests and the files it touches:

   ```
   uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_task_scope.py tests/test_session_files.py tests/test_kill.py tests/test_worktree.py tests/test_sandbox_remote.py -q -p no:cacheprovider -m 'not pushes and not host_only'
   ```

   All pass. The two real-systemd tests are deselected.
2. The 18 namespace tests, selected by name so `host_only` doesn't hide them:

   ```
   uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_sandbox_remote.py -q -p no:cacheprovider -rs -k 'gone_after or survivor_stops_the_run or alive_after_the_sweep'
   ```

   Before step 2, in the VM: `18 errors` (checked while planning). After: `18 skipped`,
   exit 0, and every skip reason names `unshare`. On the host: `18 passed`.
3. The real-systemd tests, where there's no user session (the builder's VM):

   ```
   uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_task_scope.py -q -p no:cacheprovider -rs -m host_only
   ```

   `2 skipped`, reason `no systemd user session`, exit 0. The builder can't run them for
   real; say so in the report rather than claiming they passed.
4. After any of these, nothing the tests started is left: `pgrep -fc 'sleep 30'` is the
   same as before the run.

Leave the whole suite to the verify phase. Every existing test must pass there, or skip as
step 2 says.

## Out of scope

A setting for the limit, memory or CPU limits, killing what's left in a run's scope when
the run ends, a review agent's own tests, and `adws/` (changed later by `just hub-update`).

## For the engineer

1. **Run the two real-systemd tests on the host** before the merge, from
   `.claude/skills/sssf`:
   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_task_scope.py -q -p no:cacheprovider -m host_only`.
   Then `pgrep -fc 'sleep 30'` should count none of theirs. Step 3 can't be proved in the VM.
2. **Run the 18 namespace tests on the host** (command 2 above) and check for `18 passed`,
   not skipped. A host that starts refusing `unshare` would now skip them quietly.
3. **`docs/open.md`**: close the row that starts "An ADW run shares its terminal's task limit".
4. **`just hub-update`** brings the change to the hub's own `adws/`.
5. A review agent's own tests get their limit in the review's brief.
