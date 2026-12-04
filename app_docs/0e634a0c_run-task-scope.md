# Each run's own process limit

A run started from a terminal pane used to stay in that terminal's systemd service and share one task limit with every other pane. A run that started processes without end could use the limit up, and programs in other panes then crashed.

Each run now moves itself into its own systemd scope, `sssf-<adw_id>-<pid>.scope`, with a limit of 4000 processes.

## How it works

- `session._start` calls `task_scope.enter` right after it records the run's process, so everything the run starts later is in the scope. One `busctl` call moves the process by its pid. The pid stays the same, so `just kill` works as before.
- Where there's no systemd user session (macOS, a container, a VM, WSL without systemd), the run goes on where it is.
- The trace's `task_scope` event holds the scope's name and limit, or why there is none.
- If the kernel refused the run a process, the run says so when it ends and records a `task_limit` event with the count and the peak.

## Files

- `templates/adws/adw_modules/task_scope.py` is the new module, and `session.py` calls it.
- `tests/test_task_scope.py` tests it. Two of its tests use a real systemd user session.
- `tests/conftest.py` sets `SSSF_TASK_SCOPE=off` for every test, so no test moves pytest itself.
- `tests/test_sandbox_remote.py` skips its 18 PID namespace tests where `unshare` is refused, as in an OpenShell VM. On the host they run. A host that starts refusing `unshare` would skip them too.
- `references/config.md` describes the limit.

The engineer rewrote this page at the merge. The documenter's diff leaves out the skill's own folder in the hub, so it had seen only the plan.
