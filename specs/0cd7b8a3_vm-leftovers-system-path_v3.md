# Plan (v3): a VM's leftover agent processes end with the call, and SSSF finds its own programs under the system folders

Source brief: `specs/tasks/vm-leftovers-and-path.md`. Builder: `guard_builder`. This follows `specs/0cd7b8a3_vm-leftovers-system-path_v2.md`, whose design the first try built. That try's code is uncommitted in this worktree and its sweep tests pass on the host. **Start from the worktree as it is. Do not rewrite the design.** This plan's work is the tests' shape, so that everything except the PID namespace itself runs where the builder can see it.

The planner did not read the worktree's uncommitted code (budget). Read it first and check it against the Design below; where it differs, the Bar decides.

## Baseline

`main` at `c125c58`. Every finding is judged against that commit. For the six modules this change touches it is what `0d0b1cc` was; the planner did not diff the two commits beyond `git diff --stat`, and this branch is not rebased onto `c125c58`.

What the baseline does:

- `RemoteProcess.stop_tree` runs `pkill -KILL -s "$(cat <sid_file>)"`; the sid file is in `/tmp`, which the agent can write. A child that left the session is missed. `agent_cc.run` and `agent_pi.run` call `stop_tree` only on an error or a stop; both call `process.wait()` in a `finally` on every path.
- `RemoteProcess.wait`, on its quick path (stopped or abandoned), turns a failed `process.wait` into `-1` and returns, so the run can go on.
- `Remote.start` gives the agent the provider's `PATH` unchanged.
- SSSF's own VM commands name `git`, `tar`, `head`, `stat`, `cat`, `test`, `rm`, `sha256sum`, `base64`, `pkill`, `sed`, `cut`, `awk`, `mkdir`, `chown`, `readlink`, `dirname` bare. `_open_relay` starts `"setsid"` bare and `RELAY_SHELL` runs `node` bare. OpenShell's `_SHELL` runs `base64` and `rm` bare; its ready probe runs `true` bare.
- `_check_bins` does not resolve `bash`. `plan_checks._run` sends `["bash", "-c", command]`.
- `agents.py` re-raises every exception from `interface.run`, so an exception out of `wait()` ends the run.

## Threat model

The agent runs arbitrary code in the VM as the VM's user, the user SSSF's own VM commands run as. It can fork, `setsid`, double-fork, change its process group, clear its environment, rename its `comm` (15 bytes, any bytes, newline and `)` included), write wherever that user can (`/tmp`, the clone, `~`, folders on the provider's `PATH` on Vercel and E2B), rewrite any file SSSF leaves in `/tmp`, and make the VM slow or deaf to SSSF's commands.

What this guard can't stop at its level:

- A process the VM refuses to signal (OpenShell, a non-UTF-8 `comm`). The sweep sees it and stops the run; the VM's deletion ends it.
- An agent with `sudo` (Vercel, E2B).
- What a leftover wrote before it was killed: charged to the right agent, not prevented.
- A leftover that forks faster than the kill rounds: reported as a survivor, the run stops.
- A forged `/proc`, and a VM that stops answering: the sweep can't run, so the run stops.

## Bar

Against `c125c58` the change must:

1. After every Claude Code or pi call in a VM (clean exit, error, stop), end every live, non-zombie process that was not running when the agent started, whatever its session, group, parent, env or `comm`. After the obs relay's stop, before the per-call write check.
2. Leave alive every process that was running before the agent started.
3. Stop the run before the next agent starts, by an exception out of the call, when a leftover is alive after the kill (the message names each pid and escaped `comm`), and when the sweep could not run or its answer could not be read, `wait()`'s quick path included. No other way out is added.
4. Keep the baseline list on the host, never in a VM file.
5. Run every program SSSF's own VM commands start with `PATH` = `SYSTEM_PATH` or by absolute path; the relay with `VM_SETSID` and the resolved `node`; a plan check's shell in a VM as `/bin/bash`; a caller's bare `git` with `PATH` = `SYSTEM_PATH`.
6. Start an agent with `SYSTEM_PATH` first in `PATH`, the given `PATH` after it.
7. Fail at `open` with `bins_fix` when `bash` under `SYSTEM_PATH` is missing or not root's all the way up.
8. Every sweep test runs and passes in verify's host suite. None is skipped or xfailed. Only the tests that need the PID namespace carry `host_only`.
9. Everything in a `host_only` test except the namespace itself is also run by a test without that marker, under agentsh.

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
- `/bin/bash` in the verify VM is not owner-checked there; no agent runs in it.
- `sandbox_vercel.py` and `sandbox_e2b.py` internals.

## Design (as v2, already built; check, don't redo)

In `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`:

- A process is `pid:starttime` from `/proc/<pid>/stat`, read whole and cut after the last `") "`. `Remote.start` reads the list (`_PROCS`) after the relay opens and just before the agent's `create_process`; `RemoteProcess` holds it in memory.
- `_SWEEP kill|left <baseline>` skips zombies, baseline pairs and its own shell with its ancestors. `stop_tree` runs `kill` in place of the `pkill`. `wait` runs `kill` then `left` once per call, after `_close_relay` and before `_call_end` and `handoff_out`, whatever `reach` is, and raises `LeftoverSurvived(SandboxFailed)` for survivors or a sweep that couldn't run or be read. No flag on the box.
- The code comment at the baseline read says what SSSF keeps running across calls and why the sweep leaves each alone (provider daemons and exec helpers; what `worktree_setup` started; this call's relay and follower).
- `_own` wraps SSSF's own commands as `VM_SH -c 'PATH=$0; export PATH; exec "$@"' SYSTEM_PATH ...`; `_must` and every direct `run_process` call but `_run`'s use it. `_check_tools`' version line gets `SYSTEM_PATH` first; `LOOKUP` keeps the given `PATH`. `_check_bins` adds `bash` and stores `self.node`. `_run` sends a bare `git` through the wrapper. The `start` wrapper prepends `SYSTEM_PATH`. `_open_relay` uses `VM_SETSID` and the node path.

In `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`: `_SHELL` names `/usr/bin/base64` and `/usr/bin/rm`; the ready probe starts `VM_SH`. In `.claude/skills/sssf/templates/adws/adw_modules/plan_checks.py`: `/bin/bash` when `_in_vm()`, `bash` otherwise. No change expected in `agent_cc.py`, `agent_pi.py`, `obs_relay.py`.

## Steps

1. Read the uncommitted diff (`git diff` in the worktree) for the nine changed files. List, for the report, anything that departs from the Design or the Bar, and fix only that.
2. Reshape `.claude/skills/sssf/tests/test_sandbox_remote.py` as "Tests" says.
3. Run the listed test files under agentsh; fix what fails.
4. Check the docs in `.claude/skills/sssf/references/config.md` and the two module docstrings against "Docs"; fix gaps only.

## Tests

The builder runs under agentsh, which blocks `unshare`. So:

- **One fixture owns the namespace**, and nothing else. It starts the server with `unshare --user --map-root-user --pid --fork --mount-proc` and hands back a fake VM whose `run_process` and `create_process` go through it. It never skips or xfails. Only tests that use it carry `@pytest.mark.host_only`.
- **The same fake, without the namespace, for the builder.** Every helper a `host_only` test uses (making the box, the fake VM's file copies, the leftover-making agent scripts, the write-check calls, the asserts) is a plain function, and at least one test without the marker calls each of them. In those tests the fake answers `_PROCS` and `_SWEEP` itself (running nothing), or runs `_SWEEP` against a baseline that names every process, so nothing on the host is signalled. An autouse check fails any test in which a real `_SWEEP kill` ran outside the namespace fixture.
- **File copies inside the namespace keep no owners.** `--map-root-user` maps only root, so `tar` needs `--no-same-owner`, and no `cp -p`, `cp -a` or `rsync -o`. Grep the fakes and the test helpers for each, and add a test without the marker that asserts the fake's copy commands carry none of them.
- Real root's files show as uid 65534 in the namespace, so that fixture adds `"65534"` to `ROOT_UIDS`.

The tests the bar needs (most exist in the worktree; keep, and split as above):

- `host_only`, red on the baseline: a `setsid nohup` child appending to an untracked file, agent exits 0; the child is gone after `wait()`, the write check (shipped `.claude/skills/sssf/templates/sssf.config.yaml`, `jbox`) charges that call's agent, the next call sees none.
- `host_only`, red: {double fork, new process group, `env -i`, renamed `comm`} × {clean exit, error, stop}.
- `host_only`, red: the fake drops `_SWEEP kill`; `wait()` raises `LeftoverSurvived` with pid and escaped `comm`.
- `host_only`, green: a process started in the namespace before `start` survives; a process started outside the fake VM survives.
- No marker, red: the sweep can't run (the fake raises on `_SWEEP`; the quick path after `stop_tree`; an answer without its end line) raises `LeftoverSurvived`. `LeftoverSurvived`'s message for a canned `left` answer names pid and escaped `comm`. The argv `start`, `stop_tree` and `wait` send (the scripts, the baseline words, the order after the relay's stop).
- No marker, red: the widened `planted` fixture (`setsid`, `node`, `git`, `tar`, `pkill`, `bash`) leaves no marker after the run's VM commands, the relay's start and an agent start. A non-root `bash` fails `open` with `bins_fix` and no start.
- No marker, green: a tool in `~/.local/bin` is still found; the relay's up and down report is unchanged.
- `.claude/skills/sssf/tests/test_sandbox_openshell.py`: the image tag and the Containerfile's SHA-256 equal literals computed from the baseline's modules (if the worktree's test computed them after edits, recompute from `git show c125c58:<module>` loaded to a temp folder, and compare).
- `.claude/skills/sssf/tests/test_verify_fresh_vm.py`, `.claude/skills/sssf/tests/test_agent_cc.py`, `.claude/skills/sssf/tests/test_agent_pi.py`: as built (plan check starts `/bin/bash` in a VM; an exception from `wait()` comes out of `run`).

## Docs

- `.claude/skills/sssf/references/config.md`: the sweep and what stops a run, merged into the "After the result" and "In a VM, a dead stream" bullets; the programs now under `SYSTEM_PATH`, merged into the paragraph starting "A third run (spec fe7d1dba)"; the closed items removed from "Still open:". No new section.
- Module docstrings of `sandbox_remote.py` and `sandbox_openshell.py`, and the docstrings of `_check_bins`, `stop_tree`, `wait`, `_open_relay`, `Remote.start`, `Remote._run`.
- For the documenter: the `app_docs/` write-ups for specs fe7d1dba and ac9dc59b now describe old behaviour (`bash`, the relay's `setsid` and `node`, the session `pkill`).

## Verification

From `.claude/skills/sssf`, with the repo's test runner and `-m 'not pushes and not host_only'`: `tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_agent_cc.py tests/test_agent_pi.py tests/test_verify_fresh_vm.py tests/test_sandbox.py`, plus the tests of any other file touched. All pass.

- `--collect-only -m host_only` on `tests/test_sandbox_remote.py` lists the namespace tests and only them; report the count.
- For each helper a `host_only` test calls, name in the report the unmarked test that also calls it.
- The report says plainly that the `host_only` tests did not run under agentsh and are verify's to run.
- `sssf_refuse.py` and `sssf_rules.ts` are the baseline's bytes.

## For the engineer

- `docs/open.md`: close the two P1 rows and the "write after the compare" part of the settings-check row for leftovers; add rows for the caller's `PATH` through `Remote.run` and the agent-writable sid files.
- Confirm verify's host suite ran the `host_only` sweep tests and none was skipped.
- A proof run on real OpenShell: if `openshell sandbox exec` keeps a helper that is neither in the baseline nor an ancestor of the sweep's shell, every call stops with `LeftoverSurvived` naming it. The same is owed on Vercel and E2B.
- This branch sits on `0d0b1cc`, not `c125c58`; rebase if the two differ in more than the brief.
- No `just openshell-setup` is needed.
