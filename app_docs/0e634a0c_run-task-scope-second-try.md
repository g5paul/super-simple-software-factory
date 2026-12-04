# Each run's own process limit: second try (spec only)

## What this change is

This diff adds one file: `specs/0e634a0c_run-task-scope_v2.md`. It is a plan for the second try of the
"each run gets its own process limit" work, not the implementation. No code, test or doc file changes
in this diff. The code from the first try lives in `first_try.patch` in this run's context handoff
folder; the plan says to apply it, and it has not been applied in this diff.

The problem being addressed (from the brief, `specs/tasks/run-task-limit.md`): a run started from a
terminal pane stays in that terminal's systemd service, so it shares one task limit with every other pane.
A run that starts processes without end can use up that limit, and other panes then cannot start threads.

## What the plan says

The first try built the whole change: `task_scope.py`, the `session._start` call, the tests and the docs.
Its 16 tests pass on the host, including two real-systemd tests. Verify then failed on 18 tests that are
not part of the change, so nothing was committed. The plan lists three things left to do:

1. **Apply the first try.** `git apply <context_handoff>/first_try.patch` from the worktree root. The
   plan says it applies cleanly and must not be hand-edited after applying.
2. **Skip the 18 namespace tests where `unshare` is refused.** These are the tests in
   `.claude/skills/sssf/tests/test_sandbox_remote.py` that use `NsVercel` and the `nsbox` fixture. The plan
   adds a helper, `_unshare_refused()`, that runs the same `unshare` command once per pytest process and
   judges it by exit status only. The `nsbox` fixture skips with a reason naming `unshare` when it is refused.
   The tests keep `@pytest.mark.host_only`. On the host they still run.
3. **Stop what a test starts.** In `.claude/skills/sssf/tests/test_task_scope.py`,
   `test_a_second_scope_for_the_same_run` kills its two children but leaves 98 `sleep 30` programs running.
   The plan makes holding children start no `sleep`, starts children in their own process group
   (`start_new_session=True`), adds an `end()` helper that kills the group and reaps the child, and adds a
   check that each scope's `cgroup.procs` is empty (or its folder gone) after the kills.

The plan also says the `no_task_scope` fixture in `tests/conftest.py` is already in place. It is a
protected file and no agent may change it. The plan's list of files it must not touch includes every
`conftest.py`, `pytest.ini`, `docs/open.md`, `adws/`, `app_docs/`, and `specs/` (other than the plan itself).

## Files

- `specs/0e634a0c_run-task-scope_v2.md`: the only file this diff changes (new, 215 lines).

The plan names other files (the first try's code and docs, and the two test files above). This diff does
not change them. They are named here only because the plan refers to them.

## How to use or verify it

Nothing in this diff runs. To check the plan:

- Read `specs/0e634a0c_run-task-scope_v2.md`.
- Check that `first_try.patch` in the handoff folder applies with `git apply --check` from the worktree root.
- After the second try is built, the plan's verification steps are:
  - The change's own tests, plus `test_session_files.py`, `test_kill.py`, `test_worktree.py` and
    `test_sandbox_remote.py`, with `-m 'not pushes and not host_only'`.
  - The 18 namespace tests by name, with `-rs`: 18 skipped with reasons naming `unshare` in the VM, and
    18 passed on the host.
  - The two real-systemd tests on the host with `-m host_only`. The builder's VM has no systemd user
    session, so these cannot be run there and the plan says to report them as not run.

## Notes for the engineer

- The two real-systemd tests and the 18 namespace tests on the host must be run by a person on the host
  before merge. A host that starts refusing `unshare` would skip the 18 quietly.
- `docs/open.md`: the row that starts "An ADW run shares its terminal's task limit" is left for the engineer to close.
- `just hub-update` brings the change to the hub's own `adws/` copy later.
- The plan's statements about the first try's test counts, the VM's errors and the leftover `sleep` processes
  are the plan's own claims. This write-up does not re-check them.
