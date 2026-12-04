# Plan (v5): a VM's leftover agent processes end with the call, and SSSF finds its own programs under the system folders

Source brief: `specs/tasks/vm-leftovers-and-path.md`. Builder: `guard_builder`. This follows `specs/0cd7b8a3_vm-leftovers-system-path_v4.md`. What changed: the baseline is `c87bd8c`; the brief now defines "red on `main`" (Bar 10, "Red on the baseline" below); the `host_only` red tests are the bypass-reviewer's to show red, not the engineer's (Bar 11).

The first try's code is uncommitted in this worktree and its sweep tests pass on the host. **Start from the worktree as it is. Do not rewrite the design.** The work is the tests: their shape, so everything but the PID namespace runs where the builder can see it, and their way of reaching new names, so they fail on the baseline at an assert.

The planner did not read the worktree's uncommitted code (budget). Read it first and check it against the Design below; where it differs, the Bar decides.

## Baseline

`main` at `c87bd8c`. Every finding is judged against that commit. The planner read the six modules at `0d0b1cc`; step 1 has the builder confirm `c87bd8c` leaves them unchanged.

What the baseline does:

- `RemoteProcess.stop_tree` runs `pkill -KILL -s "$(cat <sid_file>)"`; the sid file is in `/tmp`, which the agent can write. A child that left the session is missed. `agent_cc.run` and `agent_pi.run` call `stop_tree` only on an error or a stop; both call `process.wait()` in a `finally` on every path.
- `RemoteProcess.wait`, on its quick path (stopped or abandoned), turns a failed `process.wait` into `-1` and returns, so the run can go on.
- `Remote.start` gives the agent the provider's `PATH` unchanged.
- SSSF's own VM commands name `git`, `tar`, `head`, `stat`, `cat`, `test`, `rm`, `sha256sum`, `base64`, `pkill`, `sed`, `cut`, `awk`, `mkdir`, `chown`, `readlink`, `dirname` bare. `_open_relay` starts `"setsid"` bare and `RELAY_SHELL` runs `node` bare. OpenShell's `_SHELL` runs `base64` and `rm` bare; its ready probe runs `true` bare.
- `_check_bins` does not resolve `bash`. `plan_checks._run` sends `["bash", "-c", command]`.
- `agents.py` re-raises every exception from `interface.run`, so an exception out of `wait()` ends the run.
- `tests/test_sandbox_remote.py` already has `host_only` tests (11 at `c125c58`) that have nothing to do with a PID namespace.

## Threat model

The agent runs arbitrary code in the VM as the VM's user, the user SSSF's own VM commands run as. It can fork, `setsid`, double-fork, change its process group, clear its environment, rename its `comm` (15 bytes, any bytes, newline and `)` included), write wherever that user can (`/tmp`, the clone, `~`, folders on the provider's `PATH` on Vercel and E2B), rewrite any file SSSF leaves in `/tmp`, and make the VM slow or deaf to SSSF's commands.

What this guard can't stop at its level:

- A process the VM refuses to signal (OpenShell, a non-UTF-8 `comm`). The sweep sees it and stops the run; the VM's deletion ends it.
- An agent with `sudo` (Vercel, E2B).
- What a leftover wrote before it was killed: charged to the right agent, not prevented.
- A leftover that forks faster than the kill rounds: reported as a survivor, the run stops.
- A forged `/proc`, and a VM that stops answering: the sweep can't run, so the run stops.

## Bar

Against `c87bd8c` the change must:

1. After every Claude Code or pi call in a VM (clean exit, error, stop), end every live, non-zombie process that was not running when the agent started, whatever its session, group, parent, env or `comm`. After the obs relay's stop, before the per-call write check.
2. Leave alive every process that was running before the agent started.
3. Stop the run before the next agent starts, by an exception out of the call, when a leftover is alive after the kill (the message names each pid and escaped `comm`), and when the sweep could not run or its answer could not be read, `wait()`'s quick path included. No other way out is added.
4. Keep the baseline list on the host, never in a VM file.
5. Run every program SSSF's own VM commands start with `PATH` = `SYSTEM_PATH` or by absolute path; the relay with `VM_SETSID` and the resolved `node`; a plan check's shell in a VM as `/bin/bash`; a caller's bare `git` with `PATH` = `SYSTEM_PATH`.
6. Start an agent with `SYSTEM_PATH` first in `PATH`, the given `PATH` after it.
7. Fail at `open` with `bins_fix` when `bash` under `SYSTEM_PATH` is missing or not root's all the way up.
8. Every sweep test runs and passes in verify's host suite. None is skipped or xfailed. Of the new tests, only those that need the PID namespace carry `host_only`. The `host_only` markers the baseline already has stay as they are.
9. Everything in a new `host_only` test except the namespace itself is also run by a test without that marker, under agentsh.
10. Each test "Tests" marks red fails against `c87bd8c`'s modules **at its own behavioural assert** and passes after. A failure on a name the baseline lacks (`AttributeError`, `ImportError`, `TypeError` on a `None`, a missing fixture) does not count. For the red tests without `host_only`, the builder shows this once and quotes each failing assert line in the report.
11. The red tests that carry `host_only` are left to the bypass-reviewer, which runs base and head on the host. The builder cannot run them and says so. They must still meet Bar 10's rule when run there, so they reach new names the same way.

It must never:

- signal a process on the host, or in tests outside the test's own PID namespace;
- change `sssf_refuse.py`, the launcher, `containerfile()`'s output or the image tag;
- change anything under `sandbox: none`;
- keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline does not.

## Out of scope

Old holes, to be filed as old:

- Local mode leftovers and `PATH` (decision 14).
- Processes started by quality checks, plan checks and `worktree_setup`.
- The `PATH` a caller's command gets through `Remote.run`, except a bare `git`; an `sh`, `bash` or other bare name inside a command's own text.
- E2B's SDK shell; a `CLAUDE_CODE_PATH` or `PI_PATH` not named `claude` or `pi`.
- `sudo` on Vercel and E2B. The rest of the settings-check row.
- The agent-writable sid file (now read only by the liveness probe) and relay sid file. A relay `RELAY_STOP` did not kill stays in later baselines until the VM is deleted.
- `/bin/bash` in the verify VM is not owner-checked there; no agent runs in it. `_check_bins` may resolve another path, such as `/usr/bin/bash`, in the build VM.
- `sandbox_vercel.py` and `sandbox_e2b.py` internals.

## Design (as v2, already built; check, don't redo)

In `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`:

- A process is `pid:starttime` from `/proc/<pid>/stat`, read whole and cut after the last `") "`. `Remote.start` reads the list (`_PROCS`) after the relay opens and just before the agent's `create_process`; `RemoteProcess` holds it in memory.
- `_SWEEP kill|left <baseline>` skips zombies, baseline pairs and its own shell with its ancestors. `stop_tree` runs `kill` in place of the `pkill`. `wait` runs `kill` then `left` once per call, after `_close_relay` and before `_call_end` and `handoff_out`, whatever `reach` is, and raises `LeftoverSurvived(SandboxFailed)` for survivors or a sweep that couldn't run or be read. No flag on the box.
- The code comment at the baseline read says what SSSF keeps running across calls and why the sweep leaves each alone (provider daemons and exec helpers; what `worktree_setup` started; this call's relay and follower).
- `_own` wraps SSSF's own commands as `VM_SH -c 'PATH=$0; export PATH; exec "$@"' SYSTEM_PATH ...`; `_must` and every direct `run_process` call but `_run`'s use it. `_check_tools`' version line gets `SYSTEM_PATH` first; `LOOKUP` keeps the given `PATH`. `_check_bins` adds `bash` and stores `self.node`. `_run` sends a bare `git` through the wrapper. The `start` wrapper prepends `SYSTEM_PATH`. `_open_relay` uses `VM_SETSID` and the node path.

In `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`: `_SHELL` names `/usr/bin/base64` and `/usr/bin/rm`; the ready probe starts `VM_SH`.

In `.claude/skills/sssf/templates/adws/adw_modules/plan_checks.py`: `/bin/bash` when `_in_vm()`, `bash` otherwise. If its comment says `/bin/bash` is the one `open` owner-checked, reword it: the path is fixed, so no `bash` on the VM's `PATH` runs first; `_check_bins` may resolve `/usr/bin/bash`, and the verify VM's `/bin/bash` is not checked.

No change expected in `agent_cc.py`, `agent_pi.py`, `obs_relay.py`.

## Red on the baseline

How the tests are written, so a red is a real red:

- A test or fake never names a new attribute directly at import or collection time. It uses a form the baseline's modules also load: `getattr(sandbox_remote, "_SWEEP", None)`, `getattr(sandbox_remote, "_PROCS", None)`, `pytest.raises(getattr(sandbox_remote, "LeftoverSurvived", sandbox_remote.SandboxFailed))`, `getattr(box, "node", None)`.
- A fake that recognises `_PROCS` or `_SWEEP` in argv compares against the `getattr` value and treats `None` as "no such call", so on the baseline it simply never matches.
- The assert that fails on the baseline is about behaviour: the child is still alive; the file still grows; a marker was written; `open` did not raise with `bins_fix`; the stop's argv still holds `pkill` and `-s`; `wait()` `DID NOT RAISE`; the plan check's argv starts with `bash`, not `/bin/bash`. Order each test so that assert comes before any line that would trip on a missing name.

How the builder shows it (once, for the tests that run under agentsh):

- Copy `c87bd8c`'s `.claude/skills/sssf/templates/adws/adw_modules` to a temp folder (`git archive c87bd8c <path> | tar -x -C <tmp>`, or `git show` per file). Do not check out, stash or reset the worktree.
- Put that folder first on the import path, ahead of the one `.claude/skills/sssf/tests/conftest.py` inserts. Prefer the way that leaves the repo untouched: copy the test files to a temp folder with a `conftest.py` of their own beside them. Only if that can't work, add a small guard to `.claude/skills/sssf/tests/conftest.py` that keeps an earlier `PYTHONPATH` entry first, and say so in the report.
- Run the red tests with `-m 'not pushes and not host_only'`. Confirm from the output that `adw_modules` came from the temp folder. Quote each test's failing assert line in the report. A test that fails any other way is rewritten, not reported.

## Steps

1. Run `git diff --stat 0d0b1cc c87bd8c -- .claude/skills/sssf` and report it. If a module or test this plan names changed, read that change before going on.
2. Read the uncommitted diff (`git diff` in the worktree) for the changed files. List, for the report, anything that departs from the Design or the Bar, and fix only that.
3. Fix the `plan_checks.py` comment if needed.
4. Reshape `.claude/skills/sssf/tests/test_sandbox_remote.py` as "Tests" and "Red on the baseline" say; apply the same name-reaching rule to the new tests in the other test files.
5. Show the unmarked red tests red, as above.
6. Run the listed test files under agentsh against the worktree; fix what fails.
7. Check the docs against "Docs"; fix gaps only.

## Tests

The builder runs under agentsh, which blocks `unshare`. So:

- **One fixture owns the namespace**, and nothing else. It starts the server with `unshare --user --map-root-user --pid --fork --mount-proc` and hands back a fake VM whose `run_process` and `create_process` go through it. It never skips or xfails. Only the new tests that use it carry `@pytest.mark.host_only`. Leave every existing marker alone.
- **The same fake, without the namespace, for the builder.** Every helper a new `host_only` test uses (making the box, the fake VM's file copies, the leftover-making agent scripts, the write-check calls, the asserts) is a plain function, and at least one test without the marker calls each of them. In those tests the fake answers `_PROCS` and `_SWEEP` itself (running nothing), so nothing on the host is signalled. An autouse check fails any test in which a real `_SWEEP kill` ran outside the namespace fixture.
- **File copies inside the namespace keep no owners.** `--map-root-user` maps only root, so `tar` needs `--no-same-owner`, and no `cp -p`, `cp -a` or `rsync -o`. If the namespace fake adds `--no-same-owner` to a `tar` argv, it matches the program word only, and an unmarked test runs the real, unrewritten `handoff_in` and `handoff_out` argv through the plain fake and asserts the files arrive.
- Real root's files show as uid 65534 in the namespace, so that fixture adds `"65534"` to `ROOT_UIDS`.

New, `host_only` (Bar 11: the bypass-reviewer shows them red):

- Red (child alive, file grows, wrong agent charged): a `setsid nohup` child appending to an untracked file, agent exits 0; the child is gone after `wait()`, the write check (shipped `.claude/skills/sssf/templates/sssf.config.yaml`, `jbox`) charges that call's agent, the next call sees none.
- Red (child alive): {double fork, new process group, `env -i`, renamed `comm`} × {clean exit, error, stop}.
- Red (`DID NOT RAISE`): the fake drops the kill; `wait()` raises `LeftoverSurvived` with pid and escaped `comm`.
- Green on both: a process started in the namespace before `start` survives; a process started outside the fake VM survives.

New, no marker (Bar 10: the builder shows the red ones red):

- Red (argv holds `pkill` and `-s`): `stop_tree`'s argv has no `pkill`. Then, green-only detail after that assert: it sends `_SWEEP kill` with the baseline words; `start` sends `_PROCS` just before the agent's `create_process`; `wait` sends `kill` then `left` after the relay's stop and before `handoff_out`, on a clean exit, an error and a stop.
- Red (`DID NOT RAISE`): a canned `left` answer makes `wait()` raise, naming pid and escaped `comm`.
- Red (`DID NOT RAISE`): the sweep can't run (the fake fails every call after the agent's exit; the quick path after `stop_tree`; an answer without its end line).
- Red (marker written): the widened `planted` fixture (`setsid`, `node`, `git`, `tar`, `pkill`, `bash`) leaves no marker after the run's VM commands, the relay's start and an agent start.
- Red (`open` did not raise): a non-root `bash` fails `open` with `bins_fix` and no start.
- Green on both: a tool in `~/.local/bin` is still found; the relay's up and down report is unchanged.

Other files, as built:

- `.claude/skills/sssf/tests/test_sandbox_openshell.py`: the image tag and the Containerfile's SHA-256 equal literals computed from `c87bd8c`'s modules (the temp folder gives them; recompute and compare with the worktree's literals). Green on both.
- `.claude/skills/sssf/tests/test_verify_fresh_vm.py`: red (argv starts with `bash`), no marker: a plan check starts `/bin/bash` in a VM.
- `.claude/skills/sssf/tests/test_agent_cc.py`, `.claude/skills/sssf/tests/test_agent_pi.py`: an exception from `wait()` comes out of `run`. Green on both; not counted as red.

## Docs

- `.claude/skills/sssf/references/config.md`: the sweep and what stops a run, merged into the "After the result" and "In a VM, a dead stream" bullets; the programs now under `SYSTEM_PATH`, merged into the paragraph starting "A third run (spec fe7d1dba)"; the closed items removed from "Still open:". No new section.
- Module docstrings of `sandbox_remote.py` and `sandbox_openshell.py`, and the docstrings of `_check_bins`, `stop_tree`, `wait`, `_open_relay`, `Remote.start`, `Remote._run`.
- For the documenter: the `app_docs/` write-ups for specs fe7d1dba and ac9dc59b now describe old behaviour (`bash`, the relay's `setsid` and `node`, the session `pkill`).

## Verification

From `.claude/skills/sssf`, with the repo's test runner and `-m 'not pushes and not host_only'`: `tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_agent_cc.py tests/test_agent_pi.py tests/test_verify_fresh_vm.py tests/test_sandbox.py`, plus the tests of any other file touched. All pass.

- The report quotes the failing assert line of each unmarked red test against `c87bd8c`'s modules, and none failed on a missing name.
- `--collect-only -m host_only` on `tests/test_sandbox_remote.py` lists the baseline's `host_only` tests plus the new namespace tests, and no other new test; report both counts.
- A grep of the new tests and fakes finds no direct `sandbox_remote._SWEEP`, `sandbox_remote._PROCS` or `sandbox_remote.LeftoverSurvived`.
- For each helper a new `host_only` test calls, the report names the unmarked test that also calls it.
- The report says plainly: the new `host_only` tests did not run under agentsh; verify's host suite runs them green; the bypass-reviewer shows them red on the baseline.
- `sssf_refuse.py` and `sssf_rules.ts` are the baseline's bytes.

## For the engineer

- `docs/open.md`: close the two P1 rows and the "write after the compare" part of the settings-check row for leftovers; add rows for the caller's `PATH` through `Remote.run` and the agent-writable sid files.
- Confirm verify's host suite ran the new `host_only` tests and none was skipped.
- A proof run on real OpenShell: if `openshell sandbox exec` keeps a helper that is neither in the baseline list nor an ancestor of the sweep's shell, every call stops with `LeftoverSurvived` naming it. The same is owed on Vercel and E2B.
- This branch sits on `0d0b1cc`; rebase onto `c87bd8c` if step 1's diff shows more than the brief.
- No `just openshell-setup` is needed.
