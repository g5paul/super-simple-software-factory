# Plan (v2): a VM's leftover agent processes end with the call, and SSSF finds its own programs under the system folders

Source brief: `specs/tasks/vm-leftovers-and-path.md`. Builder: `guard_builder`. This revises `specs/0cd7b8a3_vm-leftovers-system-path.md` after spec review 1. What changed: a sweep that can't run now stops the run; a skipped namespace test no longer meets the bar; `git` is out of `_check_bins`, the `fixed` map and the `_run` path map are gone (`plan_checks.py` sends `/bin/bash`, a bare `git` goes through the `PATH` wrapper); the flag that made `Remote.start` refuse is gone.

## Baseline

`main` at `0d0b1cc` ("Brief the VM leftover-process sweep and SYSTEM_PATH lookups"). Every finding is judged against that commit.

What the baseline does:

- `RemoteProcess.stop_tree` (`sandbox_remote.py:744`) runs `pkill -KILL -s "$(cat <sid_file>)"`. The sid file is in `/tmp`, which the agent can write. A child that left the session is missed. `agent_cc.run` and `agent_pi.run` call `stop_tree` only on an error or a stop; both call `process.wait()` in a `finally` on every path.
- `RemoteProcess.wait`, on its quick path (the call was stopped or its stream abandoned), turns a failed `process.wait` into `code = -1` with `reach = False` and returns. A call stopped by the watchdog after its result (`leftovers_stopped`) keeps its result, and the run goes on.
- `Remote.start` wraps the agent in `VM_SETSID -w VM_SH -c 'echo $$ > "$0"; exec "$@"'` and gives it the provider's `PATH` unchanged.
- SSSF's own VM commands name `git`, `tar`, `head`, `stat`, `cat`, `test`, `rm`, `sha256sum`, `base64`, `pkill`, `sed`, `cut`, `awk`, `mkdir`, `chown`, `readlink`, `dirname` bare, on the provider's `PATH`. `_open_relay` starts `"setsid"` bare and `RELAY_SHELL` runs `node` bare. OpenShell's `_SHELL` runs `base64` and `rm` bare, and its ready probe runs `true` bare.
- `_check_bins` resolves `setsid`, `sh`, the agents, `node` and the launcher's Python under `SYSTEM_PATH`; not `bash`.
- `Remote._run` (`:1223`) maps a caller's bare `sh` to `VM_SH`; `plan_checks._run` sends `["bash", "-c", command]`.
- `agents.py:263-267` re-raises every exception from `interface.run`, so an exception out of `wait()` ends the phase and the run.

## Threat model

The agent runs arbitrary code in the VM as the VM's user (the user SSSF's own VM commands run as, except `sudo=True` calls). It can fork, `setsid`, double-fork, change its process group, clear its environment, rename its `comm` (up to 15 bytes, any bytes, newline and `)` included), write anywhere that user can (`/tmp`, the clone, `~`, folders on the provider's `PATH` on Vercel and E2B), and rewrite any file SSSF leaves in `/tmp` (the sid file, the relay's files). It can also make the VM slow or deaf to SSSF's commands (load, a fork storm).

What this guard can't stop at its level:

- A process the VM refuses to signal (OpenShell and a non-UTF-8 `comm`). The sweep can only see it and stop the run; the VM's deletion at the run's close ends it.
- An agent with `sudo` (Vercel, E2B): it can rewrite the root-owned files after the one owner check. Own row.
- Anything a leftover wrote before it was killed. It is charged to the right agent, not prevented.
- A leftover that forks faster than the kill rounds: it is reported as a survivor and the run stops. It is not ended.
- A forged `/proc`: the sweep trusts the VM kernel's `/proc`.
- A VM that stops answering: the sweep can't run there. The run stops instead (Bar 3).

## Bar

Against the baseline the change must:

1. After every Claude Code or pi call in a VM (clean exit, error, stop), end every process that is alive, not a zombie, and was not running when the agent started, whatever its session, group, parent, env or `comm`. After the obs relay's stop, before the per-call write check.
2. Leave alive every process that was running before the agent started.
3. Stop the run before the next agent starts, the way a guard stop does (an exception out of the call), in each of these cases, with no exception:
   - a leftover is alive after the kill: the message names each survivor's pid and escaped `comm`;
   - the sweep could not run or could not be read: the VM didn't answer, the command failed, or its answer can't be parsed. This includes `wait()`'s quick path, where the baseline returns `-1` and the run can go on.
   No other way out is added; the VM's deletion at the run's close is the only end for a survivor.
4. Keep the baseline list (what was running before) on the host, never in a VM file.
5. Run every program SSSF's own VM commands start with `PATH` = `SYSTEM_PATH`, or by absolute path. Start the relay with `VM_SETSID` and the `node` path `_check_bins` resolved. Start a plan check's shell in a VM as `/bin/bash`. Start a caller's bare `git` with `PATH` = `SYSTEM_PATH`.
6. Start an agent with `SYSTEM_PATH` first in `PATH`, the given `PATH` after it.
7. Fail at `open` with `bins_fix` when `bash` under `SYSTEM_PATH` is missing or not root's all the way up.
8. In verify, every sweep test runs and passes. A sweep test that is skipped or xfailed does not meet the bar.

It must never:

- signal a process on the host, or (in tests) outside the test's own PID namespace;
- change `sssf_refuse.py`, the launcher (`sandbox_remote.launcher`), `containerfile()`'s output or the image tag;
- change anything under `sandbox: none`;
- keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline does not.

## Out of scope

Old holes a reviewer should file as old:

- Local mode (`sandbox: none`) leftovers and `PATH` (decision 14).
- Processes started by quality checks, plan checks and `worktree_setup`. Not agent calls; no sweep after them.
- The `PATH` a caller's command gets through `Remote.run` (quality checks, `worktree_setup`, the permissions after-call check's `python3 -I` and `env`): still the provider's, except a bare `git`.
- An `sh`, `bash` or other bare name inside a command's own text.
- E2B's SDK shell reading each command line; a `CLAUDE_CODE_PATH` or `PI_PATH` not named `claude` or `pi`.
- `sudo` on Vercel and E2B.
- The rest of the settings-check row.
- The sid file and the relay's sid file in `/tmp` stay agent-writable. After this change the sid file feeds only the `_PROBE` liveness check, and the relay's only `RELAY_STOP`'s session kill of SSSF's own relay.
- A relay that `RELAY_STOP` did not kill stays in later baselines until the VM is deleted, as now.
- `/bin/bash` in the verify VM is not owner-checked there; no agent runs in that VM.
- `sandbox_vercel.py` and `sandbox_e2b.py` internals.

## Design

Module paths are under `.claude/skills/sssf/templates/adws/adw_modules/`.

### The sweep (`sandbox_remote.py`)

A process is identified by `pid:starttime` (`starttime` is field 22 of `/proc/<pid>/stat`, the 20th word after the last `") "`). The pid comes from the folder's name. The stat file is read whole (`s=$(cat ...)`, then `${s##*) }`), never line by line, because `comm` can hold a newline or `)`. A stat that can't be parsed counts as not in the baseline.

Two constant scripts, positional arguments only:

- `_PROCS`: prints `pid:starttime` for every non-zombie process, then a last line `done`.
- `_SWEEP`, `$1` = `kill` or `left`, the rest = the baseline's `pid:starttime` words. It skips zombies, baseline pairs, and its own shell `$$` with every ancestor (walk ppid to 0). `kill`: sends `kill -KILL` (the shell's builtin) to each remaining pid, for up to `SWEEP_ROUNDS` (5) rounds with a short `sleep` between, ending early when none is left. `left`: prints one line per remaining process, `pid` then `base64 -w0 < /proc/<pid>/comm`, then a last line `done`.

Both go through `_own` (below), with a deadline of their own (`SWEEP_SECONDS`, 60). An answer without its `done` line is unread.

Wiring:

- `Remote.start`: after `_open_relay`, immediately before the agent's `create_process`, read the baseline with `_PROCS`. A failure raises `SandboxFailed` and the agent does not start (close the relay first, as the existing `except` does). `RemoteProcess` keeps the list in memory.
- `RemoteProcess.stop_tree`: sets `_stopped`, then runs `_SWEEP kill <baseline>`. The `pkill -s` line is deleted. One kill path. It raises what the VM call raises, as now.
- `RemoteProcess.wait`, once per call (guarded by `_done`), after `_close_relay` and before `_call_end` and `handoff_out`:
  - Always try `_SWEEP kill` then `_SWEEP left`, whatever `reach` is. `reach` only decides whether the relay is asked.
  - Survivors, or a sweep that raised, exited non-zero or gave an unread answer, are kept as the call's sweep failure. `_call_end` and `handoff_out` still run as now; then `wait` raises `LeftoverSurvived`.
  - On the non-quick path, where `process.wait` itself raised, try the sweep too, then re-raise that error as now (it already stops the run).
  - On the quick path with `code = -1`, a sweep that can't run raises `LeftoverSurvived`; a sweep that ran clean lets `-1` return as now.
- `class LeftoverSurvived(SandboxFailed)`: for survivors, the message names the VM and each as `pid <n> (<comm>)`, `comm` rendered with `repr(bytes)[2:-1]`; for a sweep that couldn't run, it says so and why. Both say the VM's deletion at the run's close is what ends them. Log a `sandbox_leftovers` event, `type="error"`, with the survivors or the reason.
- No flag on the box. `wait` is called in a `finally` by both agent modules on every path, and `agents.py:263-267` re-raises every exception from `interface.run`, so the exception ends the run before another agent starts. `agent_cc.py` and `agent_pi.py` need no change. On an error or stop path the survivor stop replaces what the call was leaving by (Python chains it), as three denials do now.
- Code comment (the brief asks for it), at the baseline read: what SSSF keeps running across calls and why the sweep leaves each alone. The provider's own daemons and per-exec helpers are in the baseline or are ancestors of the sweep's shell. Whatever `worktree_setup` started is in the baseline: it ran before the first agent. This call's obs relay and follower are in the baseline because it is read after they start, so a stop's sweep leaves them for `_close_relay`, whose `RELAY_STOP` reports up or down and then kills them. Nothing else of SSSF's outlives a call.

### `SYSTEM_PATH` for SSSF's own commands

`sandbox_remote.py`:

- Add `OWN = 'PATH=$0; export PATH; exec "$@"'` and `Remote._own(program, args, **kwargs)` = `self._call(self.sandbox.run_process, VM_SH, ["-c", OWN, SYSTEM_PATH, program, *args], capture_output=True, **kwargs)`. `SYSTEM_PATH` is read at call time (tests patch it).
- `_must` goes through `_own`. Replace every other direct `self._call(self.sandbox.run_process, ...)` with `_own`: `RemoteProcess._alive`, `close` (the `git add -A && git diff` line), `_stop_relay`, `_close_relay` (`head`), `size`, `read_text`, `install` (the Python probe and `sha256sum`), `remove`, `_cpu_now`, `_test`. The only direct call left is in `_run`.
- `_check_tools`: the version line runs with `SYSTEM_PATH` first and the given `PATH` after it (it must still find `uv` outside the system folders). `LOOKUP` keeps the given `PATH`: it answers for the `PATH` the repo's commands get and starts nothing. Give `_must` a keyword for these two, and update the `TOOLS` comment.
- `_check_bins`: add `bash` to the `RESOLVE` names. A missing one is a problem (`bash is not in <SYSTEM_PATH>`); a found one joins `checked` for `OWNERS`. Keep `node` in `checked` whenever it was found, and store its path as `self.node`. Nothing else is added. Update the docstring and the comment above `bins_fix`.
- `_run`: `sh` → `VM_SH` as now. When the program word is the bare `git`, send it as `VM_SH -c OWN SYSTEM_PATH git <args>`, so it and what it starts get `PATH` = `SYSTEM_PATH`; env, cwd, timeout and the commit sync are unchanged. Nothing else is mapped.
- `start`: the wrapper script becomes `'echo $$ > "$0"; PATH="$1${PATH:+:$PATH}"; export PATH; shift; exec "$@"'` with `SYSTEM_PATH` as `$1`. Keep the `exec "$@"` text (a test stub matches it).
- `_open_relay`: `create_process(VM_SETSID, ...)`. `RELAY_SHELL` takes the node path as an argument (`"$3" "$1" "$2" & ... exec "$3" "$1" --follow "$2"`), from `self.node`. With no node resolved the relay does not start and the existing `start` warning is logged.

`sandbox_openshell.py`:

- `_SHELL`: `base64` and `rm` by absolute path (`/usr/bin/base64`, `/usr/bin/rm`; the image is SSSF's own Ubuntu 24.04 with `/usr` read-only). It must not change the `PATH` the command it execs gets.
- The ready probe: `vm.run_process(sandbox_remote.VM_SH, ["-c", ":"], kill_after=10)`.
- Do not touch `containerfile`, `image_tag`, `GUARD_FILES` or anything they read.

`plan_checks.py`: `_run` sends `["/bin/bash", "-c", command]` when `_in_vm()`, and `["bash", "-c", command]` otherwise, so local mode is unchanged. Extend the comment there.

`agent_cc.py`: `_VM_SCRIPT` already sets `PATH=/usr/bin:/bin`, inside `SYSTEM_PATH`; no change expected. `agent_pi.py`: no change expected. `obs_relay.py`: it holds no VM script (the relay's are in `sandbox_remote.py`); no change expected. The builder greps all six modules for a bare program name this plan missed.

If the bar can't be met without changing `sssf_refuse.py`, the launcher or the Containerfile, stop and say why.

## Steps

1. Before editing anything, record the baseline's image values: call `sandbox_openshell.image_tag(folder, python)` and take the SHA-256 of `sandbox_openshell.containerfile(folder, python)` for one fixed folder and Python, from the unedited modules. Keep the two literal values for the test in step 4.
2. `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`: `OWN`, `_own`, `_must`; the direct calls; `_check_tools`; `_check_bins` and `self.node`; `_run`'s `git`; the `start` wrapper and the baseline read; `_PROCS`, `_SWEEP`, `SWEEP_ROUNDS`, `SWEEP_SECONDS`, `LeftoverSurvived`; `stop_tree`; `wait`; `_open_relay` and `RELAY_SHELL`; the module docstring.
3. `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py` (`_SHELL`, the ready probe, the module docstring) and `.claude/skills/sssf/templates/adws/adw_modules/plan_checks.py` (`/bin/bash` in a VM).
4. Tests (below).
5. Docs (below).

## Tests

All on the host, no network. A test that needs a config builds it from the shipped `.claude/skills/sssf/templates/sssf.config.yaml`.

**No test may signal a process outside its own.** In `.claude/skills/sssf/tests/test_sandbox_remote.py` add a fake VM that runs every command inside one PID namespace. The fixture starts one server process with `unshare --user --map-root-user --pid --fork --mount-proc <python> <server script>`; the fake's `run_process` and `create_process` send each argv, cwd, env and stdin to it over pipes or a Unix socket, and the server spawns them, so they share its `/proc`. Do not rely on `nsenter`. In that namespace the real root's files show as uid 65534, so the fixture adds `"65534"` to `ROOT_UIDS` (the existing stand-in rule). Teardown kills the server, which ends the namespace.

The fixture never calls `pytest.skip` or `xfail`. If `unshare` is refused, the test fails with `unshare`'s error. If the builder's own sandbox refuses `unshare` (the planner's did: "Operation not permitted"), mark only those tests `host_only`, the repo's marker for a test that passes outside the agent's sandbox, so the builder's `-m 'not pushes and not host_only'` run leaves them out and verify runs them; say so in the report with the error.

Every other test whose fake would now run `_PROCS` or `_SWEEP` on the host's `/proc` (any that calls `start(...)`) must not: the fakes in `tests/test_sandbox_remote.py` and the `cli` fake in `tests/test_sandbox_openshell.py` answer those two scripts themselves outside a namespace (`_PROCS` → `done`, `_SWEEP` → `done`, running nothing), recognised by the script constant in argv. An autouse check fails any test in which a real `_SWEEP kill` ran outside the namespace fake.

New tests in `.claude/skills/sssf/tests/test_sandbox_remote.py`:

- Red on `0d0b1cc`: run 297a69b2 in small. A fake agent starts `setsid nohup sh -c 'while :; do echo x >> left.txt; sleep 0.1; done' &` in the clone and exits 0. After `wait()` the child is gone and `left.txt` no longer grows. The write check for that call (`jbox`, the shipped roster, `permissions.snapshot` before and `enforce` after) names `left.txt` for that call's agent; a second agent's call, checked the same way, sees no write.
- Red on `0d0b1cc`, parametrised over {double fork with the parent gone, new process group, `env -i`, renamed `comm`} × {clean exit, error, stop (`stop_tree` then `wait`)}: the child is gone after `wait()`.
- Red on `0d0b1cc`: the fake drops the `_SWEEP kill` call. `wait()` raises `LeftoverSurvived` naming the pid and the `comm`; use a `comm` with a non-printing byte and assert the escaped form.
- Red on `0d0b1cc`: the sweep can't run. (a) The fake raises on `_SWEEP`; `wait()` raises `LeftoverSurvived`. (b) The quick path: after `stop_tree`, the fake's `process.wait` and `_SWEEP` both fail; `wait()` raises `LeftoverSurvived`, where the baseline returns `-1`. (c) A `left` answer without its `done` line raises too.
- Stays green: a process started in the namespace before `start` (as `worktree_setup` would leave) is alive after the sweep. A process the test starts outside the fake VM is alive after the sweep. The relay tests' `relay=up|down follower=up|down` are unchanged, and after a `stop_tree` mid-call the relay still reports `relay=up`.
- Red on `0d0b1cc`: widen `planted`. `userbin` also holds marking `git`, `tar`, `pkill` and `bash`, beside the marking `setsid` and `node`. `handoff_in`, `handoff_out`, `read_text`, `exists`, `commit` of a real change, `close`, the relay's start and stop, and an agent start with its sweep leave no marker.
- Red on `0d0b1cc`: a box whose only `bash` under `SYSTEM_PATH` is not owned by a `ROOT_UIDS` uid fails at `open` with `bins_fix` in the message, and the fake got no `start` call.
- Stays green: an agent's command finds a tool in `~/.local/bin` on the `PATH` it was given; the agent's `PATH` starts with `SYSTEM_PATH`.

`.claude/skills/sssf/tests/test_sandbox_openshell.py`: `image_tag` and the Containerfile's SHA-256 equal the two literal values step 1 recorded. `_SHELL` names `/usr/bin/base64` and `/usr/bin/rm`. The ready probe starts `VM_SH`. Update any assertion that pins an old argv shape.

`.claude/skills/sssf/tests/test_verify_fresh_vm.py`: a plan check's argv starts with `/bin/bash` in a VM and with `bash` under `Local`; with a marking `bash` planted first on the fake VM's `PATH`, a plan check leaves no marker.

`.claude/skills/sssf/tests/test_agent_cc.py` and `.claude/skills/sssf/tests/test_agent_pi.py`: one test each that an exception raised by `process.wait()` (a stub raising `LeftoverSurvived`) comes out of `run` on a clean call. `.claude/skills/sssf/tests/test_sandbox.py`: update only what the new argv shapes break.

## Docs

- `.claude/skills/sssf/references/config.md`:
  - In the bullets "After the result" and "In a VM, a dead stream" (the sentences on stops): every agent call in a VM ends with the sweep; what counts as left by the call; a survivor, or a sweep that can't run, stops the run naming pid and `comm`, and the VM's deletion ends it.
  - In the paragraph that starts "A third run (spec fe7d1dba)": SSSF's own VM commands run with `PATH` set to the system folders, the relay starts with `/usr/bin/setsid` and the resolved `node`, `bash` is resolved and owner-checked at `open`, an agent's `PATH` starts with the system folders, a caller's bare `git` gets the system `PATH`, and plan checks start `/bin/bash`. Drop "(plan checks still start `bash` by its bare name)".
  - In "Still open:": remove `bash` for `sssf_refuse.py`, the relay's `setsid` and `node`, plan checks' `bash -c`, and each program now run through `_own` (`sha256sum`, `rm`, and `mktemp`, `getconf` if the builder confirms they are). Keep the rest.
  - The `CLAUDE_CODE_PATH` sentence near line 1140: a name other than `claude` now resolves under the system folders first.
  - Merge into those sentences; add no section.
- Module docstrings of `sandbox_remote.py` and `sandbox_openshell.py`: the same facts, merged into the `start` bullets and the `PATH` sentences.
- Docstrings: `_check_bins`, `stop_tree`, `wait`, `_open_relay`, `Remote.start`, `Remote._run`, `plan_checks._run`'s comment.
- No CHANGELOG entry unless the builder finds one kept for this skill. `docs/open.md` is the engineer's.
- For the documenter: the `app_docs/` write-ups for specs fe7d1dba and ac9dc59b describe `bash`, the relay's `setsid` and `node` and SSSF's own programs as found through `PATH`, and the session `pkill` as the stop. After this change they describe old behaviour.

## Verification

From `.claude/skills/sssf`, with the repo's own test runner and `-m 'not pushes and not host_only'`:

`tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_agent_cc.py tests/test_agent_pi.py tests/test_verify_fresh_vm.py tests/test_sandbox.py`, plus the tests of any other file touched. The whole suite is left to verify.

- Each "Red on `0d0b1cc`" test is shown red first, against the unedited modules, and the failing output goes in the report.
- The namespace tests' result lines show `passed`, not `skipped`. If they were marked `host_only`, run them once without the marker filter where `unshare` works and report the result; if nowhere the builder can reach allows it, say so plainly.
- `sssf_refuse.py` and `sssf_rules.ts` are byte for byte the baseline's, and the image tag test passes.
- After the run, no process of the tests' is left on the host, and the outside-process test passed.

## For the engineer

- `docs/open.md`: close the two P1 rows ("An agent's processes can outlive its call in a VM", "In a VM, `bash` is found through `PATH`") and the "write after the compare" part of the settings-check row for leftovers. Add rows for what Out of scope newly names: the caller's `PATH` through `Remote.run`, and the agent-writable sid files.
- A proof run on real OpenShell: the sweep assumes every provider helper alive after a call is in the baseline or an ancestor of the sweep's shell. If `openshell sandbox exec` keeps a helper that is neither, every call stops with `LeftoverSurvived` naming it. The same is owed on Vercel and E2B before remote VMs ship.
- A VM that stops answering at the end of a stopped call now stops the run where it went on before. That is Bar 3; expect it after a dropped connection.
- Confirm the namespace tests ran, not skipped, in verify. If they carry `host_only`, confirm verify's run includes that marker.
- No `just openshell-setup` is needed: the image tag is unchanged.
