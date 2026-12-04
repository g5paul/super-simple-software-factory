# Each run gets its own process limit

Source brief: `specs/tasks/run-task-limit.md`. Baseline: `main` at 79711da.

## What this plan does

A run started from a terminal pane shares that terminal's systemd task limit with every
other pane. This change has the run move itself, by its own pid, into a systemd scope of
its own (`sssf-<adw_id>-<pid>.scope`, `TasksMax=4000`) before it starts anything else, record
that in the trace, and say at its end whether the kernel refused a process there.

## One thing the brief asks for that the builder can't do

The brief says to add an autouse fixture to `.claude/skills/sssf/tests/conftest.py`. That
file is in `protected_files` (`.claude/skills/sssf/**/conftest.py`), and the builder's
`writes` doesn't unlock it. `CLAUDE.md` does not list it as guard code, so this is not the
brief's "stop and say why" case. The fixture is the engineer's edit; see
`## For the engineer`. **The builder must not touch any `conftest.py`.**

So the plan is shaped to work with or without that fixture:

- The switch the fixture will use is an environment variable, `SSSF_TASK_SCOPE=off`, read
  by the new module. An environment variable also reaches the ADW processes that tests start
  as subprocesses (for example `tests/test_agentsh_guard.py`), which a patched module
  attribute would not.
- Every new test sets the state it needs itself: it deletes `SSSF_TASK_SCOPE` and installs
  a stand-in for the `busctl` call. None depends on the fixture being there or not.
- Until the engineer adds the fixture, an existing test that calls `session.ensure`
  in-process does try the real call. In the builder's VM that ends as "no scope" (no
  `busctl`, or no user session), so nothing moves and every test must still pass there. On
  a machine with a user session it would move pytest; that is why the fixture must land
  before the merge.

## Files

| Path | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/task_scope.py` | new module |
| `.claude/skills/sssf/templates/adws/adw_modules/session.py` | call it in `_start`; docstring |
| `.claude/skills/sssf/tests/test_task_scope.py` | new tests |
| `.claude/skills/sssf/references/config.md` | one or two sentences |
| `.claude/skills/sssf/cookbooks/update_modules.md` | one table row for the new module |
| `.claude/skills/sssf/cookbooks/sssf_overview.md` | add the module to the tree (line 39 lists `silence.py, kill.py`) |

Do not touch: any `conftest.py`, `docs/open.md`, `adws/` (the hub's copy), `app_docs/`,
`runner.py`, `kill.py`, `tracer.py`, or any file in `protected_files`.

## Step 1: `.claude/skills/sssf/templates/adws/adw_modules/task_scope.py`

Standard library only. Nothing in it may raise out of `enter` or `report`: a machine
without a systemd user session runs as it does today.

Constants (module level, so tests can patch them):

```python
BUSCTL = "/usr/bin/busctl"        # absolute, never looked up on PATH
TASKS_MAX = 4000                  # the busiest this machine's panes have been together is 501
CALL_SECONDS = 6                  # subprocess timeout; busctl's own is --timeout=5
MOVE_SECONDS = 1.0                # how long to wait for /proc/self/cgroup to name the scope
OFF_VAR = "SSSF_TASK_SCOPE"       # "off" turns the move off (the test suite sets it)
PROC_CGROUP = Path("/proc/self/cgroup")
CGROUP_ROOT = Path("/sys/fs/cgroup")
```

`Scope`, a frozen dataclass: `name: str = ""`, `limit: int = 0`, `cgroup: str = ""`
(the scope's folder under `CGROUP_ROOT`), `reason: str = ""` (why there is no scope; empty
when there is one).

Functions:

- `unit_name(adw_id: str, pid: int) -> str`: `f"sssf-{safe}-{pid}.scope"`, where `safe` is
  `adw_id` with every character outside `[A-Za-z0-9_.-]` replaced by `_` (a pinned adw_id
  can hold characters systemd refuses in a unit name). The pid makes a resumed run's name
  differ from an older scope of the same run.
- `argv(name: str, pid: int, limit: int) -> list[str]`: exactly the tested form:

  ```
  [BUSCTL, "--user", "--timeout=5", "call", "org.freedesktop.systemd1",
   "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager", "StartTransientUnit",
   "ssa(sv)a(sa(sv))", name, "fail", "2", "PIDs", "au", "1", str(pid),
   "TasksMax", "t", str(limit), "0"]
  ```
- `_call(args: list[str]) -> subprocess.CompletedProcess`: the one place a process is
  started. `subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
  timeout=CALL_SECONDS)`. Tests replace this function as the stand-in.
- `enter(adw_id: str, limit: int = TASKS_MAX) -> Scope`: in this order, each failure
  returning `Scope(reason=...)`:
  1. `os.environ.get(OFF_VAR) == "off"` → reason `"turned off by SSSF_TASK_SCOPE=off"`.
  2. `not Path(BUSCTL).is_file()` → `"no /usr/bin/busctl on this machine"` (use the constant
     in the text). This covers macOS, most containers and VMs.
  3. `_call(argv(name, os.getpid(), limit))`:
     - `subprocess.TimeoutExpired` → `f"busctl did not answer in {CALL_SECONDS} seconds"`.
     - `OSError` → `f"busctl could not start: {error}"`.
     - non-zero exit → `"systemd refused the scope: "` plus the first line of stderr,
       clipped to 200 characters (no user session lands here: "Failed to connect to bus").
  4. Poll `PROC_CGROUP` about every 10 ms until `time.monotonic()` passes `MOVE_SECONDS`.
     The process has moved when a line's third `:`-separated field ends with `"/" + name`.
     Never moved, or the file can't be read → `f"the process was not in {name} after
     {MOVE_SECONDS:g} second"`.
  5. Return `Scope(name=name, limit=limit, cgroup=str(CGROUP_ROOT / path.lstrip("/")))`.
- `payload(scope: Scope) -> dict`: `{"scope": scope.name, "tasks_max": scope.limit}` with a
  scope, `{"scope": None, "reason": scope.reason}` without.
- `refused(scope: Scope) -> tuple[int, int | None]`: read `<cgroup>/pids.events`, take the
  integer on the line whose first word is exactly `max` (the file may hold other lines);
  read `<cgroup>/pids.peak` as an int, or `None` when it's missing or unreadable. A missing
  or unreadable `pids.events`, or no scope, gives `(0, None)`.
- `report(scope: Scope, tracer, console, adw_id: str) -> None`: `count, peak =
  refused(scope)`. When `count` is 0, do nothing. Otherwise:
  - `console.advise(...)` with one line that contains the words
    `reached its own limit of 4000 processes` (built from `scope.limit`), says the kernel
    refused a new process `count` time(s), and that other terminals were not affected.
  - one event: `EventRecord(adw_id=adw_id, phase_id="", type="error", name="task_limit",
    payload={"refused": count, "peak": peak, "scope": scope.name, "tasks_max": scope.limit})`.
  - Wrap the body in `try/except Exception: pass`: this runs while the process exits, and a
    failed report must not change the run's exit code or print a traceback.

Module docstring: what the scope is for, that the call names this pid so nothing is
launched again and `just kill` and the trace keep the same pid, and that a machine without
a systemd user session runs where it is.

## Step 2: `.claude/skills/sssf/templates/adws/adw_modules/session.py`

- Add `task_scope` to the `from . import (...)` list.
- In `_start`, directly after the `tracer.process_start(...)` call and before the
  `worktree` event:

  ```python
  # Before this run starts any other process, so everything it starts later is in the scope.
  scope = task_scope.enter(adw_id)
  tracer.event(EventRecord(adw_id=adw_id, phase_id="", type="log", name="task_scope",
                           payload=task_scope.payload(scope)))
  if scope.name:
      atexit.register(task_scope.report, scope, tracer, run.console, adw_id)
  ```

  `atexit` is already imported. It is the one hook that covers every way a run ends:
  `Run.finish`, a failed phase, the SIGTERM/SIGINT handler's `SystemExit`, and a stop
  through the excepthook. The report therefore comes after the run's banner and after
  `session_finish`; the tracer's connection is still open (`isolation_level=None`, never
  closed), and the event is written with `phase_id=""`. Registering only when there is a
  scope keeps in-process tests from piling up handlers.
- Add two or three lines to the module docstring: `_start` moves the run into its own
  systemd scope (`task_scope.py`) right after the run's process row is written, and reports
  at exit if the scope's limit was reached.

Nothing else in `session.py` changes. `_start` runs under `worktree.launching()`, so a hung
`busctl` holds the launch lock for at most `CALL_SECONDS`; that is accepted.

## Step 3: `.claude/skills/sssf/tests/test_task_scope.py`

Follow the header of `tests/test_kill.py` (`SKILL`, `sys.path.insert`, imports from
`adw_modules`). Build a run for the session tests the way `tests/test_worktree.py`'s
`start()` does: `os.chdir(tmp_path)` (the `keep_the_working_folder` fixture puts it back),
`SSSFConfig()` with its `observability.db` and `defaults.data_root` under `tmp_path`, then
`session._start(cfg, adw_id, None)`. Set `ENGINEER_NAME` so `_start` doesn't run `git`.
Read events back from the db with `sqlite3`, as `tests/test_kill.py`'s `status()` does.

A module-level autouse fixture, `scope_on`, in this file: `monkeypatch.delenv("SSSF_TASK_SCOPE",
raising=False)`, point `task_scope.BUSCTL` at a real file under `tmp_path` (so the
`is_file` check passes in the VM), and replace `task_scope._call` with a stand-in that
records its argv and returns `CompletedProcess(args, 0, "", "")`. To make "the process
moved" true, the stand-in also writes `0::/user.slice/x/<name>\n` to a `tmp_path` file that
`task_scope.PROC_CGROUP` is patched to. Tests that need another case override pieces of
this. **No test here may run a real `busctl` in the pytest process**; only the real-systemd
tests do, and only from a child process.

Tests (names are a guide):

1. **One call, this pid, the name, 4000, before any other process.** `_start` with the
   stand-in. Assert exactly one call; its argv equals `task_scope.argv(
   f"sssf-{adw_id}-{os.getpid()}.scope", os.getpid(), 4000)`, and written out literally at
   least `argv[0] == "/usr/bin/busctl"`-shaped (the patched `BUSCTL`), `"PIDs","au","1",
   str(os.getpid())` and `"TasksMax","t","4000"` appear in order. For "before any other
   process": record order in one list. Wrap `Tracer.process_start` to append
   `"process_row"`, have the stand-in append `"scope"`, and wrap `subprocess.Popen` (a
   subclass whose `__init__` appends `"popen"`) for the length of `_start`. Assert `"scope"`
   comes right after `"process_row"` with no `"popen"` between them. Assert the
   `task_scope` log event's payload is `{"scope": <name>, "tasks_max": 4000}`.
2. **Each no-scope case: the run starts and `task_scope` says why.** Parametrize; in each,
   `_start` returns a run, the session row exists, the `task_scope` event's payload has
   `scope` null and a `reason` naming the case, and no `atexit` handler is registered
   (patch `session.atexit` with a `SimpleNamespace(register=...)` recorder):
   - no `busctl`: `BUSCTL` patched to a path that doesn't exist; the stand-in is never called.
   - refused: the stand-in returns exit 1 with stderr `Failed to connect to bus: No medium found`.
   - timed out: the stand-in raises `subprocess.TimeoutExpired`.
   - `busctl` can't start: the stand-in raises `OSError`.
   - never moved: the stand-in returns 0 and `PROC_CGROUP` keeps naming another cgroup;
     patch `MOVE_SECONDS` to 0.05 so the test is fast.
   - turned off: `SSSF_TASK_SCOPE=off`; the stand-in is never called.
3. **A call that hangs holds the run up for 6 seconds at most.** Assert
   `task_scope.CALL_SECONDS == 6` and that `argv(...)` holds `--timeout=5`. Then, with the
   real `_call` (undo the stand-in), `BUSCTL` pointed at an executable `tmp_path` script
   `#!/bin/sh` + `exec sleep 30` (`exec`, so the timeout's kill leaves no orphan for
   `no_processes_left`), and `CALL_SECONDS` patched to 0.5: `enter` returns within 3
   seconds with the timed-out reason.
4. **The move waits for `/proc/self/cgroup`.** The stand-in returns 0 and starts a
   `threading.Timer(0.1, ...)` that writes the scope's line to the patched `PROC_CGROUP`.
   `enter` returns a scope whose `cgroup` is `CGROUP_ROOT` joined with that path.
5. **`pids.events` says `max 3`.** A `tmp_path` folder with `pids.events` = `max 3\n` and
   `pids.peak` = `4000\n`; `Scope(name=..., limit=4000, cgroup=<folder>)`; a real `Tracer`
   and `Console` (take them from a `_start` run: `run.tracer`, `run.console`). Call
   `task_scope.report(...)`. Assert one `error` event named `task_limit` with
   `refused == 3` and `peak == 4000`, and that the console output (capsys, or the console's
   own `log` event's `message`) contains `reached its own limit of 4000 processes`.
6. **`max 0` writes neither.** Same folder with `max 0\n`: no `task_limit` event, no line.
   Also: a folder with no `pids.events` writes neither and doesn't raise; a missing
   `pids.peak` with `max 3` records `peak` null.
7. **`_start` registers the report when there is a scope.** With the `session.atexit`
   recorder: one registration, of `task_scope.report` with that scope.
8. **A resumed run's name differs.** `unit_name("a", 1) != unit_name("a", 2)`, and an
   adw_id with `/` or a space gives a name with only `[A-Za-z0-9_.-]`.
9. **Real systemd, two tests**, each marked `@pytest.mark.host_only` and skipped unless a
   user session answers. The skip check, a module-level helper: `/usr/bin/busctl` is a
   file, and `subprocess.run(["/usr/bin/busctl", "--user", "--timeout=5", "status"], ...)`
   exits 0 within 6 seconds (any exception → skip). The builder's VM has none, so these
   skip there; the engineer runs them on the host.
   - *The child is held to its limit and the test is not.* Write a script to `tmp_path`
     that inserts `templates/adws` in `sys.path`, calls `task_scope.enter("lim", limit=50)`,
     then starts up to 60 `sleep 30` children with `subprocess.Popen`, catching `OSError`,
     and stops at the first refusal. It kills and waits for its children, then prints JSON:
     the scope's `name` and `reason`, the 1-based index of the refused start (or null), and
     `task_scope.refused(scope)`. Run it with `sys.executable` and an env without
     `SSSF_TASK_SCOPE`. Assert the scope has a name, a start at or before the 60th was
     refused, and `refused(scope)[0] >= 1`. Then assert the test itself can still start a
     process: `subprocess.run([sys.executable, "-c", "pass"]).returncode == 0`.
   - *A second scope for the same run.* Child A enters with adw_id `again` and sleeps;
     while it lives, child B enters with the same adw_id. Both report a scope name, and the
     names differ. Stop A.

`just kill` staying green is covered by the existing `tests/test_kill.py`, unchanged: the
move keeps the pid and the command line, which is all `kill.py` reads.

## Step 4: docs

- `.claude/skills/sssf/references/config.md`: directly after the `repo.yaml` key table that
  holds the `max_worktree_runs` row ("How many `--worktree` runs may be alive at once"), add
  one short paragraph, one or two sentences: where systemd has a user session, each run
  moves itself into its own scope with a limit of 4000 processes, so a runaway run can't use
  up the terminal's limit; elsewhere (macOS, a container, a VM, WSL without systemd) a run
  stays where it started, and the trace's `task_scope` event says which.
- `.claude/skills/sssf/cookbooks/update_modules.md`: a row after `kill.py`'s:
  `task_scope.py` | moves a run into its own systemd scope with a limit of 4000 processes,
  where there is a user session.
- `.claude/skills/sssf/cookbooks/sssf_overview.md`: add `task_scope.py` to the tree line
  that lists `silence.py, kill.py`, and "a run's process limit" to its gloss.
- Docstrings: the new module's, and `session.py`'s (step 2).
- No CHANGELOG entry: `docs/fork.md` stopped at 2026-11-07 and isn't kept per change.
- `docs/open.md` is the engineer's (below). No `app_docs/` write-up describes this
  behaviour, so the documenter has no older write-up to correct.

## Verification

From `.claude/skills/sssf`:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_task_scope.py tests/test_session_files.py tests/test_kill.py tests/test_worktree.py tests/test_host_agents.py tests/test_sandbox_extensions.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

Expected in the builder's VM:

- `tests/test_task_scope.py`: every test passes except the two real-systemd tests, which
  are deselected by `host_only` (and would skip without it).
- The other files, which call `session.ensure`, `_start`'s neighbours or `kill`, pass as
  before.
- Red on `main`: `tests/test_task_scope.py` fails at import (`task_scope` doesn't exist),
  and with the module alone but without step 2, tests 1, 2 and 7 fail.
- The pytest process's own cgroup is the same after the run as before
  (`cat /proc/self/cgroup` in the shell that ran it never names an `sssf-` scope).

Leave the whole suite to the verify phase; it runs `pytest tests` over the skill, and every
existing test must pass.

## Out of scope

A setting for the limit, memory or CPU limits, killing what's left in the scope at the end
of a run, a review agent's own tests, and `adws/` (changed later by `just hub-update`).

## For the engineer

1. **The autouse fixture in `.claude/skills/sssf/tests/conftest.py`** (protected:
   `.claude/skills/sssf/**/conftest.py`). Without it, on a machine with a systemd user
   session, the first test that calls `session.ensure` in-process moves pytest into a
   4000-task scope. Add before running the suite on the host, and before the merge:

   ```python
   @pytest.fixture(autouse=True)
   def no_task_scope(monkeypatch):
       """session.ensure moves its process into a systemd scope of its own (task_scope.py).
       No test may move pytest, so the move is off for every test and for the ADW processes
       a test starts. tests/test_task_scope.py turns it on again with a stand-in for busctl."""
       monkeypatch.setenv("SSSF_TASK_SCOPE", "off")
   ```

   The new tests delete the variable themselves, so they pass before and after this edit.
2. **Run the two real-systemd tests on the host** (the VM has no user session, and they are
   marked `host_only`): from `.claude/skills/sssf`,
   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_task_scope.py -q -p no:cacheprovider -m host_only`.
3. **`docs/open.md`**: close the row that starts "An ADW run shares its terminal's task limit".
4. **`just hub-update`** brings the change to the hub's own `adws/`.
5. A review agent's own tests get their limit in the review's brief, as the task says.
