# Each run gets its own process limit

Run it with `just simple-sdlc specs/tasks/run-task-limit.md --worktree --sandbox openshell`, on the hub's own config. The baseline is `main` at the commit that adds this brief. It's the `docs/open.md` row that starts "An ADW run shares its terminal's task limit". The code is `templates/adws/adw_modules/session.py` and one new module beside it. Neither is guard code. If the change seems to need a guard file that `CLAUDE.md` lists, stop and say why.

## What's wrong

A run started from a terminal pane stays in that terminal's systemd service, so it shares one task limit with every other pane. On this machine that's `cmux-agents.service`, at 19,027. A run that starts processes without end uses the limit up, and programs in other panes can't start a thread. Claude Code then aborts with signal 6. It happened on 2026-11-18, and probably again on 2026-12-03.

## The change

1. **The run moves itself into its own systemd scope** before it starts any other process. The place is `session._start`, right after `tracer.process_start`. Everything the run starts later is then in the scope too.
   - The scope is `sssf-<adw_id>-<pid>.scope`, with `TasksMax` 4000, a constant in the new module. The busiest this machine's panes have been together, with the hub's whole test suite running, is 501 tasks.
   - It's done with one `busctl` call that names this process's pid, so nothing is launched again and the pid stays the same. `just kill` and the trace depend on that pid. This form was tested on 2026-12-04 on the host. It took 4 ms, and the 50th child was refused at a limit of 50:

     ```
     /usr/bin/busctl --user --timeout=5 call org.freedesktop.systemd1 /org/freedesktop/systemd1 \
       org.freedesktop.systemd1.Manager StartTransientUnit "ssa(sv)a(sa(sv))" \
       <name>.scope fail 2 PIDs au 1 <pid> TasksMax t 4000 0
     ```
   - systemd moves the process just after the call returns. Wait until `/proc/self/cgroup` names the scope, for at most 1 second, before going on.
   - `busctl` is started by its absolute path, never looked up.
2. **A machine without a systemd user session runs as it does now.** That covers macOS, a container, a VM, and WSL without systemd. A missing `busctl`, a refused or timed-out call, or a process that never moved is not an error. The run goes on where it is.
3. **The trace says what happened.** One `log` event, `task_scope`, holds the scope's name and limit, or why there is none. When the run ends, SSSF reads the scope's `pids.events`. If the kernel refused a process there, the run's console says the run reached its own limit of 4000 processes, and one `error` event, `task_limit`, records the count and `pids.peak`.
4. **The docs.** `references/config.md` says in one or two sentences, beside what it says about `just kill` or runs at once, that each run has its own limit of 4000 processes where systemd has a user session. Leave `docs/open.md` to the engineer.

## The bar

- **No test may move pytest itself into a scope.** Many tests call `session.ensure` in-process. Add an autouse fixture in `tests/conftest.py`, as `private_settings_snapshots` does, that turns the move off, and have the new module's own tests turn it on again with a stand-in for the `busctl` call.
- **Red on `main`, green after:** with the stand-in, starting a run makes one call that names this pid, the scope name and 4000, before any other process starts.
- **Red on `main`, green after:** for each case in item 2, the run starts, and `task_scope` says why there's no scope. A call that hangs holds the run up for 6 seconds at most.
- **Red on `main`, green after:** with a stand-in cgroup folder whose `pids.events` says `max 3`, the end of the run writes `task_limit` and the console line. With `max 0` it writes neither.
- **On a real systemd user session:** a test that starts a child Python process, has it move itself with a limit of 50, and checks that the child's 60th process is refused while the test itself can still start one. Skip it where there's no user session. The builder's VM has none, so the engineer runs this one on the host before the merge. Every other test must run in the VM.
- **Stays green:** `just kill` ends a run by its adw_id, and a resumed run starts while an older scope of the same run is still there.
- **Every existing test passes.**

## Running the tests

From `.claude/skills/sssf`, run the new test file, `tests/test_session*.py`, and the tests of any file the change touches, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- A setting for the limit, memory or CPU limits, and killing what's left in the scope when a run ends.
- A review agent's own tests, which aren't a run. The engineer puts their limit in the review's brief.
- `adws/`, the hub's own copy, which `just hub-update` changes later.
