# Plan: a VM's leftover agent processes end with the call, and SSSF finds its own programs under the system folders

Source brief: `specs/tasks/vm-leftovers-and-path.md`. Builder: `guard_builder`. All module paths below are under `.claude/skills/sssf/`.

## Baseline

`main` at `0d0b1cc` ("Brief the VM leftover-process sweep and SYSTEM_PATH lookups"). Every finding is judged against that commit.

What the baseline does:

- `RemoteProcess.stop_tree` runs `pkill -KILL -s "$(cat <sid_file>)"`. The sid file is in `/tmp`, which the agent can write. A child that left the session (`setsid`) is missed. `agent_cc.run` and `agent_pi.run` call `stop_tree` only on an error or a stop; both call `process.wait()` in a `finally` on every path.
- `Remote.start` wraps the agent in `VM_SETSID -w VM_SH -c 'echo $$ > "$0"; exec "$@"'` and gives it the provider's `PATH` unchanged.
- SSSF's own VM commands name `git`, `tar`, `head`, `stat`, `cat`, `test`, `rm`, `sha256sum`, `base64`, `pkill`, `sed`, `cut`, `awk`, `mkdir`, `chown`, `readlink`, `dirname` bare, on the provider's `PATH`. `_open_relay` starts `"setsid"` bare and `RELAY_SHELL` runs `node` bare. OpenShell's `_SHELL` runs `base64` and `rm` bare, and its ready probe runs `true` bare.
- `_check_bins` resolves `setsid`, `sh`, the agents, `node` and the launcher's Python under `SYSTEM_PATH`; not `bash`, not `git`.
- `Remote._run` maps a caller's bare `sh` to `VM_SH`; `plan_checks._run` sends `["bash", "-c", command]`.

## Threat model

The agent runs arbitrary code in the VM as the VM's user (the same user SSSF's own VM commands run as, except `sudo=True` calls). It can fork, `setsid`, double-fork, change its process group, clear its environment, rename its `comm` (`prctl`, up to 15 bytes, any bytes including newline and `)`), write anywhere the user can (`/tmp`, the clone, `~`, folders on the provider's `PATH` on Vercel/E2B), and rewrite any file SSSF leaves in `/tmp` (the sid file, the relay's files).

What this guard can't stop at its level:

- A process the VM refuses to signal (OpenShell and a non-UTF-8 `comm`). The sweep can only see it and stop the run; the VM's deletion at the run's close ends it.
- An agent with `sudo` (Vercel, E2B): it can rewrite the root-owned files and `/proc` views after the one owner check. Own row.
- Anything a leftover wrote before it was killed. It is charged to the right agent, not prevented.
- A leftover that forks faster than the kill rounds: it is reported as a survivor and the run stops (fail closed), it is not ended.
- A forged `/proc`: the sweep trusts the VM kernel's `/proc`.

## Bar

Against the baseline the change must:

1. After every Claude Code or pi call in a VM (clean exit, error, stop), end every process that is alive, not a zombie, and was not running when the agent started, whatever its session, group, parent, env or `comm`. Before the per-call write check, after the obs relay's stop.
2. Leave alive every process that was running before the agent started.
3. If a leftover is alive after the kill, stop the run before the next agent starts, naming each survivor's pid and escaped `comm`. No other way out is added.
4. Keep the baseline (what counted as "running before") on the host, never in a VM file.
5. Run every program SSSF's own VM scripts start with `PATH` = `SYSTEM_PATH`, or by absolute path. Start the relay with `VM_SETSID` and the resolved `node`. Start a caller's bare `bash` and `git` from the path `_check_bins` resolved.
6. Start an agent with `SYSTEM_PATH` first in `PATH`, the given `PATH` after it.
7. Fail at `open` with `bins_fix` when `bash` (or `git`) under `SYSTEM_PATH` is missing or not root's all the way up.

It must never:

- signal a process on the host, or (in tests) outside the test's own PID namespace;
- change `sssf_refuse.py`, the launcher (`sandbox_remote.launcher`), `containerfile()` output or the image tag;
- change anything under `sandbox: none`;
- keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline does not.

## Out of scope

Old holes a reviewer should file as old:

- Local mode (`sandbox: none`) leftovers and `PATH` (decision 14).
- Processes started by quality checks, plan checks and `worktree_setup`. Not agent calls; no sweep after them.
- The `PATH` a caller's command gets through `Remote.run` (quality checks, `worktree_setup`, the permissions after-call check's `python3 -I` and `env`): still the provider's. Only the program words `sh`, `bash` and `git` are mapped.
- An `sh`, `bash` or other bare name inside a command's own text.
- E2B's SDK shell reading each command line; a `CLAUDE_CODE_PATH`/`PI_PATH` not named `claude`/`pi`.
- `sudo` on Vercel and E2B.
- The rest of the settings-check row.
- The sid file and the relay's sid file in `/tmp` stay agent-writable. After this change the sid file feeds only the `_PROBE` liveness check, and the relay's only `RELAY_STOP`'s session kill of SSSF's own relay.
- A relay `RELAY_STOP` did not reach (VM not answering) stays in later baselines until the VM is deleted, as now.
- `sandbox_vercel.py` and `sandbox_e2b.py` internals.

## Design

### The sweep (`templates/adws/adw_modules/sandbox_remote.py`)

A process is identified by `pid:starttime` (`starttime` is field 22 of `/proc/<pid>/stat`, the 20th after the last `") "`). The pid comes from the folder name; the stat file is read whole (`s=$(cat ...)`, then `${s##*) }`), never line by line, because `comm` can hold a newline or `)`. A stat that can't be parsed counts as not in the baseline (fail closed).

Add two constant scripts (positional arguments only, no interpolation):

- `_PROCS`: prints `pid:starttime` for every non-zombie process.
- `_SWEEP`, `$1` = `kill` or `left`, the rest = the baseline's `pid:starttime` words. It skips zombies, baseline pairs, and its own shell `$$` plus every ancestor (walk ppid to 0). `kill`: sends `kill -KILL` (shell builtin) to each remaining pid, for up to `SWEEP_ROUNDS` (5) rounds with a short `sleep` between, stopping early when none is left. `left`: prints one line per remaining process, `pid` then `base64 -w0 < /proc/<pid>/comm`.

Both run through the new own-command helper below (`PATH` = `SYSTEM_PATH`).

Wiring:

- `Remote.start`: after `_open_relay`, immediately before the agent's `create_process`, read the baseline with `_PROCS` (a failure raises `SandboxFailed`; close the relay first, as the existing `except` does). Pass it to `RemoteProcess`, which keeps it in memory on the host.
- `RemoteProcess.stop_tree`: sets `_stopped`, then runs `_SWEEP kill <baseline>`. The `pkill -s` line is deleted. One kill path.
- `RemoteProcess.wait`: after `_close_relay(reach)` and before `_call_end`/`handoff_out`, when `reach` is true and not yet `_done`: run `_SWEEP kill`, then `_SWEEP left`. Survivors are kept; `_call_end` and `handoff_out` still run; then `wait` raises `LeftoverSurvived`. A sweep call that itself fails (VM silent) raises `LeftoverSurvived` too, saying the sweep could not run, unless `reach` is false (the VM is gone; the existing error stands).
- `class LeftoverSurvived(SandboxFailed)`: message names the VM, each survivor as `pid <n> (<comm>)` with `comm` rendered by `repr(bytes)[2:-1]`, and says the VM's deletion at the run's close ends them. Log a `sandbox_leftovers` event (`killed` count is not needed; `survivors` list) with `type="error"` when any survive. `Remote.start` refuses (raises `SandboxFailed`) once a `LeftoverSurvived` was raised on this box, so no later agent starts even if a caller swallowed the first.
- `wait` is called in a `finally` by both agent modules on every path, so `agent_cc.py` and `agent_pi.py` need no change for the sweep. On an error or stop path the survivor stop replaces what the call was leaving by (Python chains it), as three denials do now. The builder confirms by reading `agents.py` that a `SandboxFailed` from a send is not retried and that the failed-call rollback still runs the write check for that agent; if either is false, stop and report rather than widen the change.
- Code comment (required by the brief), at the baseline read: what SSSF keeps running across calls and why the sweep leaves each alone: the provider's own daemons and per-exec helpers (in the baseline, or ancestors of the sweep's shell); whatever `worktree_setup` started (in the baseline: it ran before the first agent); this call's obs relay and follower (in the baseline because it is read after they start, so a stop's sweep leaves them for `_close_relay`, whose `RELAY_STOP` reports up/down then kills them). Nothing else of SSSF's outlives a call.

### `SYSTEM_PATH` for SSSF's own commands

`sandbox_remote.py`:

- Add `OWN = 'PATH=$0; export PATH; exec "$@"'` and `Remote._own(program, args, **kwargs)` = `self._call(self.sandbox.run_process, VM_SH, ["-c", OWN, SYSTEM_PATH, program, *args], capture_output=True, **kwargs)`. `SYSTEM_PATH` is read at call time (tests patch it).
- `_must` goes through `_own`. Replace every other direct `self._call(self.sandbox.run_process, ...)` with `_own`: `RemoteProcess._alive`, `close` (the `git add -A && git diff` line), `_stop_relay`, `_close_relay` (`head`), `size`, `read_text`, `install` (the python probe and `sha256sum`), `remove`, `_cpu_now`, `_test`. The only direct call left is `_run` (callers' commands).
- `_check_tools`: the version line runs with `SYSTEM_PATH` first and the given `PATH` after (it must still find `uv` outside the system folders); `LOOKUP` keeps the given `PATH`, since it answers for the `PATH` the repo's commands get and starts nothing. Give `_must` a keyword for these two, and update the `TOOLS` comment.
- `_check_bins`: add `bash` and `git` to the `RESOLVE` names; a missing one is a problem (`bash is not in <SYSTEM_PATH>`); each found path joins `checked` for `OWNERS`. Keep `node` in `checked` whenever it was found, and store it. Store results as `self.fixed = {"bash": ..., "git": ..., "node": ...}`. Update the docstring and the `bins_fix` comment.
- `_run`: the program-word map becomes `sh` → `VM_SH`, `bash` → `self.fixed["bash"]`, `git` → `self.fixed["git"]` when set. Only the program word changes; env and `PATH` stay the caller's. This is what makes plan checks' `bash -c` and `commit()`'s `git` safe.
- `open_verify`: copy `fixed` to `inner` beside `python` (same image; no agent runs there).
- `start`: wrapper script becomes `'echo $$ > "$0"; PATH="$1${PATH:+:$PATH}"; export PATH; shift; exec "$@"'` with `SYSTEM_PATH` as `$1`. Keep the `exec "$@"` text (a test stub matches it).
- `_open_relay`: `create_process(VM_SETSID, ...)`; `RELAY_SHELL` takes the node path as an argument (`"$3" "$1" "$2" & ... exec "$3" "$1" --follow "$2"`), from `self.fixed["node"]`; with no node resolved the relay does not start and the existing `start` warning is logged. The `mkdir`/`cat` line already goes through `_must`.

`templates/adws/adw_modules/sandbox_openshell.py`:

- `_SHELL`: `base64` and `rm` by absolute path (`/usr/bin/base64`, `/usr/bin/rm`; the image is SSSF's own Ubuntu 24.04, `/usr` read-only). It must not change the `PATH` the command it execs gets.
- The ready probe: `vm.run_process(sandbox_remote.VM_SH, ["-c", ":"], kill_after=10)`.
- Do not touch `containerfile`, `image_tag`, `GUARD_FILES`, or anything they read.

`templates/adws/adw_modules/agent_cc.py`: `_VM_SCRIPT` already sets `PATH=/usr/bin:/bin`, inside `SYSTEM_PATH`. No change expected. `templates/adws/adw_modules/agent_pi.py`: no change expected. `templates/adws/adw_modules/obs_relay.py`: holds no VM script (the relay's are in `sandbox_remote.py`); no change expected. `templates/adws/adw_modules/plan_checks.py`: code unchanged (`Remote._run` maps `bash`); extend the comment above the `["bash", "-c", command]` call to say so. The builder greps all six for a bare program name it missed.

If the bar can't be met without changing `sssf_refuse.py`, the launcher or the Containerfile, stop and say why.

## Steps

1. `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`: `OWN`, `_own`, `_must`; replace the direct calls; `_check_tools`; `_check_bins` + `fixed`; `_run` map; `open_verify`; `start` wrapper and baseline; `_PROCS`, `_SWEEP`, `SWEEP_ROUNDS`, `LeftoverSurvived`; `stop_tree`; `wait`; `_open_relay`, `RELAY_SHELL`; module docstring.
2. `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`: `_SHELL`, ready probe, module docstring.
3. `.claude/skills/sssf/templates/adws/adw_modules/plan_checks.py`: comment only.
4. Tests (below).
5. Docs (below).

## Tests

All on the host, no network, config from the shipped `.claude/skills/sssf/templates/sssf.config.yaml` where one is needed.

**No test may signal a process outside its own.** In `.claude/skills/sssf/tests/test_sandbox_remote.py` add a fake VM that runs every command inside one PID namespace: the fixture starts one server process with `unshare --user --map-root-user --pid --fork --mount-proc <python> <server>` (a small script in the test file's folder or written to `tmp_path`) and the fake's `run_process`/`create_process` send each argv, cwd, env and stdin to it over pipes or a Unix socket; the server spawns them, so they share its `/proc`. Do not rely on `nsenter`. In that namespace files of the real root show as uid 65534, so the fixture adds `"65534"` to `ROOT_UIDS` (the existing stand-in rule). The fixture's teardown kills the server, which ends the namespace. When `unshare` exits non-zero (a builder's sandbox may refuse it; it did in the planner's) the fixture calls `pytest.skip` with that reason. Any existing test whose fake would now run `_SWEEP` on the host's `/proc` (every test that calls `start(...)` then `wait()`) must move to the namespace fake, or its fake must refuse `_PROCS`/`_SWEEP` outside a namespace: add an autouse guard in the test module that fails any `_SWEEP` call whose fake is not the namespace one, and patch the sweep off (a module switch the tests set, e.g. baseline `None` means no sweep) for tests that are not about it. `tests/test_sandbox_openshell.py`'s `cli` fake gets the same guard.

New tests in `.claude/skills/sssf/tests/test_sandbox_remote.py`:

- Red on `0d0b1cc`: run 297a69b2 in small. A fake agent starts `setsid nohup sh -c 'while :; do echo x >> left.txt; sleep 0.1; done' &` in the clone and exits 0. After `wait()` the child is gone and `left.txt` stops growing; `permissions.snapshot`/`enforce` for that call (jbox, shipped roster) sees `left.txt`; a second agent call's snapshot pair sees no new write.
- Red on `0d0b1cc`, parametrised over {double fork with parent gone, new process group, `env -i`, renamed `comm` (a copied `sleep` under another name, or `prctl` via `python3`)} × {clean exit, error (`process.kill()` mid-read then `wait`), stop (`stop_tree` then `wait`)}: the child is gone after `wait()`.
- Red on `0d0b1cc`: the fake drops the `_SWEEP kill` call; `wait()` raises `LeftoverSurvived` naming the pid and `comm` (use a `comm` with a non-printing byte and assert the escaped form); a following `start` raises `SandboxFailed`.
- Stays green: a process started in the namespace before `start` (as `worktree_setup` would) is alive after the sweep; a process the test starts outside the fake VM is alive after the sweep; the relay tests' `relay=up|down follower=up|down` are unchanged.
- Red on `0d0b1cc`: widen `planted`: `userbin` also holds marking `git`, `tar`, `pkill`, `bash`, plus the marking `setsid` and `node`. `handoff_in`, `handoff_out`, `read_text`, `exists`, `commit` of a real change, `close`, the relay's start and stop, an agent start and its sweep, and a `run(["bash", "-c", "true"])` leave no marker.
- Red on `0d0b1cc`: a box whose `SYSTEM_PATH` holds only a `bash` not owned by a `ROOT_UIDS` uid (drop the test uid from `ROOT_UIDS` and put the stub first) fails at `open` with `bins_fix` in the message; no `start` call reached the fake.
- Stays green: an agent command finds a tool in `~/.local/bin` (on the given `PATH`, outside `SYSTEM_PATH`); assert the agent's `PATH` starts with `SYSTEM_PATH`.

`.claude/skills/sssf/tests/test_sandbox_openshell.py`: `image_tag` and `containerfile` for a fixed folder and Python equal literal values recorded from `0d0b1cc` (compute them at the baseline with `git stash`-free means: `git worktree`-free too; read them by running the function before editing and pasting the tag and the Containerfile's SHA-256); `_SHELL` names `/usr/bin/base64` and `/usr/bin/rm`; the ready probe starts `VM_SH`. Update any existing assertion that pins the old argv shapes (`"true"`, `_must` argv, `"setsid"`).

`.claude/skills/sssf/tests/test_verify_fresh_vm.py`: a plan check's `bash` starts from `fixed["bash"]` in the verify VM. `.claude/skills/sssf/tests/test_agent_cc.py`, `.claude/skills/sssf/tests/test_agent_pi.py`, `.claude/skills/sssf/tests/test_sandbox.py`: update only what the new argv shapes break.

## Docs

- `.claude/skills/sssf/references/config.md`: in "In a VM, a dead stream" / "After the result" (the sentences on stops), say every agent call in a VM ends with the sweep, what counts as left by the call, and that a survivor stops the run with its pid and `comm` until the VM's deletion. In the paragraph that starts "A third run (spec fe7d1dba)", say which programs are now found under `SYSTEM_PATH` (SSSF's own VM commands, the relay's `setsid` and `node`, a caller's bare `bash` and `git`, and the agent's `PATH` starting with the system folders); drop "(plan checks still start `bash` by its bare name)". In "Still open:", remove `bash` for `sssf_refuse.py`, the relay's `setsid` and `node`, plan checks' `bash -c`, and `sha256sum`, `rm` from the `PATH` list; keep `mktemp`/`getconf` only if still true after the change; keep the rest. Merge into those sentences; add no section. Line 1140's `CLAUDE_CODE_PATH` sentence: a bare name now resolves under the system folders first.
- Module docstrings of `sandbox_remote.py` (the `start` bullets) and `sandbox_openshell.py`: the same two facts, merged in.
- Docstrings: `_check_bins`, `stop_tree`, `wait`, `_open_relay`, `Remote.start`, `Remote._run`.
- No CHANGELOG is kept for this skill unless the builder finds one. `docs/open.md` is the engineer's.
- For the documenter: `app_docs/` write-ups for specs fe7d1dba and ac9dc59b describe `bash`, the relay's `setsid`/`node` and SSSF's own programs as still found through `PATH`, and the session `pkill` as the stop; after this change they describe old behaviour.

## Verification

From `.claude/skills/sssf`, with the repo's own test runner and `-m 'not pushes and not host_only'`:

`tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_agent_cc.py tests/test_agent_pi.py tests/test_verify_fresh_vm.py tests/test_sandbox.py`, plus the tests of any other file touched. The whole suite is left to verify.

- Each "Red on `0d0b1cc`" test is shown red first: run it against the baseline's modules (before editing them) and keep the failing output for the report.
- `git diff 0d0b1cc -- .claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py .claude/skills/sssf/templates/adws/adw_modules/sssf_rules.ts` is empty, and the image tag test passes.
- After the run, `pgrep -f` for the test's marker names on the host finds nothing left, and the engineer's own sessions are alive (the outside-process test).
- If the namespace tests skipped in the builder's sandbox, say so in the report with the `unshare` error.

## For the engineer

- `docs/open.md`: close the two P1 rows ("An agent's processes can outlive its call in a VM", "In a VM, `bash` is found through `PATH`") and the "write after the compare" part of the settings-check row for leftovers; add rows for what Out of scope lists as newly visible (the caller's `PATH` through `Remote.run`; the agent-writable sid files).
- A proof run on real OpenShell before relying on it: the sweep assumes every provider helper alive after a call is in the baseline or an ancestor of the sweep's shell. If `openshell sandbox exec` keeps a per-exec helper that is neither, every call would stop with `LeftoverSurvived` naming it. The same check is owed on Vercel and E2B before remote VMs ship.
- The namespace tests skip where `unshare --user` is refused. Confirm they run (not skip) in verify on this machine.
- No `just openshell-setup` is needed: the image tag is unchanged.
