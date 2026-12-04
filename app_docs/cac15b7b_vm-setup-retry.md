# A set-up command that fails in a VM gets one more try

## Why

`repo.yaml`'s `worktree_setup` runs in each new VM: once at the start of a run (`set_up`, phase `setup`) and again in each verify round's fresh VM (`open_verify`, phase `verify`). A fresh OpenShell VM is now and then refused one connection to a host its policy allows. `npm ci` then exits with `connect EACCES`, and the run stops before any check runs. At verify this throws away the agents' finished work. The cause is unknown (see `docs/open.md`), and a relaunch has passed.

## What changed

In a VM, a `worktree_setup` command that exits non-zero runs once more in the same VM, after 5 seconds. If the second try passes, set-up goes on to the next command. Each command gets at most one second try.

- **No second try** for:
  - a command that timed out (it has already used `worktree_setup_timeout`);
  - a command on this machine: `sandbox: none`, or `just rebase`, which passes no box;
  - an exception raised by the VM itself, which propagates as before.
- **The failure reported is the first try's.** If the second try also fails, the message says so: ``` `cmd` exited N, and its second try failed too (exit M). ``` followed by the last 15 lines of the first try's output. A later command does not run.
- **The command's log holds both tries.** `NN.log` keeps its name and its first line (`$ command`). Line 2 is the exit code the run acted on: the second try's, when there was one. Both tries follow, each under its own `--- first try` / `--- second try` heading. The first try is written to disk before the wait, so a VM exception during the second try still leaves it there.
- **The trace records each retry.** One `log` event named `setup_retry` per command tried again, with payload `{command, first_exit, passed, phase}`, where `phase` is `setup` or `verify`. Verify's event also carries `host`, as every `_log` event does. A run whose commands all pass first time writes none.

## Where it lives

- `.claude/skills/sssf/templates/adws/adw_modules/worktree.py`
  - `RETRY_WAIT = 5` and `_pause()`. Tests replace `_pause`; they never patch `time.sleep`.
  - `run_setup(..., retried=None)`: an `attempt()` helper, `in_vm = box is not None and box is not sandbox.LOCAL`, and the retry branch. `retried` is a list it appends `{"command", "first_exit", "passed"}` to.
  - `set_up`: passes a `retried` list and writes each entry as a `setup_retry` trace event.
- `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`: `Remote.open_verify` does the same for the verify round's VM and calls `self._log("setup_retry", ...)`.
- `.claude/skills/sssf/references/config.md`: the `worktree_setup` row says a failing command in a VM runs once more, so each command must be safe to run twice.
- `.claude/skills/sssf/cookbooks/run_adw.md`: the `setup` phase bullet describes the retry, the message, the log and the trace event.
- Tests: `.claude/skills/sssf/tests/test_worktree.py` (new tests of `run_setup` and `set_up`) and `.claude/skills/sssf/tests/test_verify_fresh_vm.py` (new `open_verify` tests; one existing test replaces `_pause` so it doesn't wait).
- `specs/cac15b7b_vm-setup-retry.md` is the plan the build followed. Where the code differs from it, the code is right: the plan's `retried` callable is a list, its `exit_code` field is `first_exit`, and it names no `vm` field.

Nothing under `adws/` changed. The hub's own copy gets this change only after `just hub-update`.

## Using and verifying it

- **Run the narrow tests** from `.claude/skills/sssf`:

  ```
  uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_worktree.py tests/test_verify_fresh_vm.py -m 'not pushes and not host_only' -q -p no:cacheprovider
  ```

  The new tests should finish in about the same time as before. A jump of about 5 seconds per test means a test waits the real pause.
- **Find retries in a run:** `setup_retry` in the trace, or `exit:` and `--- second try` in the `NN.log` under the run's `context_handoff/setup` (or `setup_verify`) folder.

This write-up was produced from the source, not from a test run. I did not run the test suite.

## Notes for the next engineer

- The captured diff for this change covers only `specs/cac15b7b_vm-setup-retry.md`. The capture leaves out `.claude/skills/sssf/` and `adws/`, so the code is in commit `123b708`. Read that commit for the implementation.
- `docs/open.md`'s row on fresh VMs refused a connection is unchanged. It still describes the cause as unknown; the retry only covers the symptom.
- `templates/repo.yaml`'s comment above `worktree_setup` does not yet say a command must be safe to run twice. It was left alone because protected tests read that file by line.
