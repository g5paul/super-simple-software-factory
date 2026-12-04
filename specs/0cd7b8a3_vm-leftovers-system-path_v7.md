# Plan (v7, fourth try): the sweep keeps `main`'s pkill, reads `/proc` with builtins, runs one at a time, and never hides a stop

Source brief: `specs/tasks/vm-leftovers-and-path.md`, section "Fourth try". Builder: `guard_builder`.

**This spec is `specs/0cd7b8a3_vm-leftovers-system-path_v5.md` plus the changes below.** Keep the branch's design and code (tip `385cd11`). Change only what "Changes" lists. Where v5 and this file differ, this file wins. It replaces the v6 draft, which was never committed.

What the planner read on the branch: `_INFO`, `_PROCS`, `_SWEEP`, `RemoteProcess.wait`, `stop_tree`, `_sweep`, `_own`, `_must`, and the tests' `_canned_sweep` and `no_real_sweep_outside_a_namespace`. Not read: `Remote.sweep`, `Remote._run`, the runners' `finally` blocks as they are on the branch, and the leaver helpers. Read those before editing.

## Baseline

`main` at `da0bea6`. Every finding is judged against that commit. The branch sits on `0d0b1cc`; step 1 confirms `da0bea6` leaves `.claude/skills/sssf` unchanged.

On the baseline: `RemoteProcess.stop_tree` runs `pkill -KILL -s "$(cat <sid_file>)"`, which ends a process whose main thread has exited; nothing is stopped after a clean end; a caller's `git` runs with the VM's own `PATH`; a `RuleBreach`, `SilentStop`, `RateLimitStop` or `BudgetStop` leaves the call with its event and partial spend.

On the branch at `385cd11`, which this try corrects: `stop_tree` runs only the sweep; `_INFO` reads `stat` with `cat` and both scripts skip every state `Z`; `wait()` raises `LeftoverSurvived` in the runners' `finally`; the watchdog's `stop_tree` and `wait()`'s sweep can overlap; a caller's `git` gets `SYSTEM_PATH` only (`OWN`).

## Threat model

As v5: the agent runs arbitrary code in the VM as the VM's user, can leave processes in any session, group or `comm`, and can write wherever that user can, `/tmp` and the sid file included.

Added by the bypass review. The agent can leave:

- a process whose main thread has exited (state `Z`) while other threads run on;
- a process that forks and exits every 2 ms;
- a process that kills others, such as a `cat` the sweep starts;
- leftovers behind a call that ends in a rule breach or in silence.

What this guard can't stop at its level:

- A process the VM won't signal. The run stops; the VM's deletion ends it.
- A fork-and-exit loop fast enough to outrun both the `pkill` and the sweep. No sweep can promise to catch it. No freezer, cgroup or other mechanism is added.
- A leftover that kills every new process, the sweep's shell included. The sweep then fails and the run stops, but the leftover lives until the VM is deleted.
- `sudo` on Vercel and E2B, and a forged `/proc`.

## Bar

v5's Bar 1 to 11 stand, read against `da0bea6`, except that v5's "the `pkill` is deleted" is withdrawn. Added:

12. On an error or a stop, `stop_tree` runs the baseline's session `pkill` first, then the sweep. Whatever the sweep misses ends as it does on the baseline.
13. A process counts as dead only when its state is `Z` and `/proc/<pid>/task` holds at most one entry. This holds in the baseline list and in the sweep.
14. The sweep starts no program for each pid it reads. A pid that has a folder in `/proc` and whose `stat` can't be read counts as left alive: it is reported, the run stops, and it is not killed.
15. Only one sweep runs on a box at a time. Once `wait()` has begun its end-of-call work, a `stop_tree` runs the `pkill` and no sweep. A good call never ends in `LeftoverSurvived` because two sweeps met. A late `stop_tree` never kills the relay's stop, the handoff's `tar` or any other command `wait()` runs.
16. When a call is ending in `RuleBreach`, `SilentStop`, `RateLimitStop` or `BudgetStop`, that stop is what leaves the call, with its trace event and partial spend as on the baseline. The `sandbox_leftovers` event is still logged.
17. In every case, once a sweep found a survivor or could not run, no further agent starts in that VM.
18. A caller's bare `git` gets `SYSTEM_PATH` first and the VM's own `PATH` after it, so a required filter in `~/.local/bin` works as on the baseline, and a planted `git` earlier on the VM's `PATH` still never runs.
19. `no_real_sweep_outside_a_namespace` raises before the command runs.
20. No test leaves a file outside its own folder.

It must never: signal a process outside a test's own PID namespace; change `sssf_refuse.py`, the launcher, `containerfile()`'s output or the image tag; change anything under `sandbox: none`; keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline does not.

## Out of scope

v5's list stands. Added, to be filed as old or accepted:

- The 2 ms forker beyond what Bar 12 to 15 give.
- Code an agent injects into the obs relay's `node`; a leftover that kills every new process. Both have their own rows.
- The sid file is agent-writable, so the kept `pkill -s` can be pointed at another session, as on the baseline.
- A sweep that the watchdog's `stop_tree` runs mid-call can kill a liveness probe (`_PROBE`) that the stream thread started at the same moment. The probe then can't tell, which counts as alive, as now.
- A tool `worktree_setup` installs under a system tool's name is found by a check but not by a bare name in the agent's command. Accepted and documented, not fixed.

## Changes

In `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py` unless another file is named.

1. **`_INFO`.** Replace it with the brief's two functions, copied exactly (tested under `dash` and `bash`):

   ```sh
   info() { s=; { while IFS= read -r l || [ -n "$l" ]; do s="$s $l"; done < "/proc/$1/stat"; } 2>/dev/null
            [ -n "$s" ] || return 1; r=${s##*) }; set -- "$1" $r; st=$2; pp=$3; start=${21}; }
   dead() { [ "$st" = Z ] || return 1; set -- /proc/$1/task/[0-9]*; [ $# -le 1 ]; }
   ```

   No `cat`, no `$(...)` per pid.
2. **`_PROCS`.** Skip a pid only when `dead "$p"`. A pid whose `info` fails is left out of the list.
3. **`_SWEEP`.** `targets` skips only `dead` pids, the baseline pairs and the ancestors. A pid whose `info` fails while `/proc/<pid>` still exists goes to a second list, `unread`: never killed, and `left` prints it as `<pid> ?`. A pid whose folder is gone is skipped. `base64` of `comm` stays, because it runs only for a survivor being reported, not for each pid read; a survivor line with an empty `comm` still counts. Update the comment block above `SWEEP_ROUNDS`.
4. **`_sweep` (the host side).** A `<pid> ?` line reads as `pid <n> (unreadable, not killed)`. Any line is a failure, as now.
5. **`stop_tree`.** Set `_stopped`. Run `pkill -KILL -s "$(cat <sid_file>)"` through `_own`, as the baseline's line but with `PATH` = `SYSTEM_PATH`. Then run the kill sweep, unless `wait()` has begun its end-of-call work.
6. **One sweep at a time.** A `threading.Lock` on the `Remote` box, taken inside `Remote.sweep`. `RemoteProcess` has a flag `_ending`. `wait()` sets it while holding the lock, after `process.wait` returns and before its first VM command (`_close_relay`), on every path that goes on to sweep. `stop_tree` reads the flag while holding the lock and skips its sweep when set. So a `stop_tree` sweep in flight finishes before `wait()` goes on, and none starts after.
7. **The stop that leaves the call.**
   - `wait()` no longer decides alone. When `_sweep` reports a failure it logs `sandbox_leftovers`, sets `self._box.leftovers = <failure>`, and raises `LeftoverSurvived` as now.
   - Move the `LeftoverSurvived` class to `.claude/skills/sssf/templates/adws/adw_modules/sandbox.py`, beside `SandboxFailed`, and import it into `sandbox_remote.py` so `sandbox_remote.LeftoverSurvived` still resolves. The runners import `sandbox`, not `sandbox_remote`.
   - In `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py` and `.claude/skills/sssf/templates/adws/adw_modules/agent_pi.py`, around `process.wait()` in the `finally`: catch `sandbox.LeftoverSurvived`. Re-raise it unless the call is leaving by `rules.RuleBreach`, `account.RateLimitStop` or `budget.BudgetStop` (`left_by`), or the watchdog reports silence (`dog.hung`, when `dog` is bound), in which case set the return code to `-1` and go on, so the stop, its event and its spend leave the call as on the baseline. Nothing else in the runners changes, and a local process never raises it.
   - `Remote.start` raises `LeftoverSurvived` when `self.leftovers` is set. This flag was dropped in v2; it is back because a recorded stop now leaves the call in place of `LeftoverSurvived`, and Bar 17 must hold whatever a caller does with that stop.
8. **`_run`.** A bare `git` goes through `OWN_THEN`, not `OWN`.
9. **Docs.** In `.claude/skills/sssf/references/config.md`:
   - the settings paragraph (near line 830): replace "nothing is stopped after a clean end" with what happens now;
   - in the same place: an agent's `PATH` starts with the system folders, so a tool `worktree_setup` installs under a system tool's name is found by a check but not by a bare name in the agent's command, and that is accepted;
   - the stop sentences: on a stop SSSF runs the session `pkill`, then the sweep; no sweep can promise to catch a process that forks and exits faster than it reads; an unreadable pid stops the run; a recorded stop still leaves the call while `sandbox_leftovers` is logged and no further agent starts in that VM;
   - the `PATH` paragraph: a caller's `git` gets the system folders first, then the VM's `PATH`.
   Update the `sandbox_remote.py` module docstring and the docstrings of `stop_tree`, `wait`, `_sweep`, `Remote.sweep`, `Remote.start`, `Remote._run`, `LeftoverSurvived`. Merge into the existing sentences; add no section.

## Steps

1. From the repo root: `git diff --stat 0d0b1cc da0bea6 -- .claude/skills/sssf`. Report it; if a file this plan names changed, read the change first.
2. Changes 1 to 8, then the tests, then change 9.
3. Show the unmarked red tests red on `da0bea6`'s modules, the way v5's "Red on the baseline" says (modules copied to a temp folder, first on the import path; no checkout, stash or reset).
4. Run the listed test files under agentsh.

## Tests

v5's rules stand: new names are reached by `getattr`; only tests that need the namespace are `host_only`; every helper they call is also called by an unmarked test; file copies in the namespace keep no owners; a guard test builds its config from `.claude/skills/sssf/templates/sssf.config.yaml`.

In `.claude/skills/sssf/tests/test_sandbox_remote.py`:

- **The guard.** `no_real_sweep_outside_a_namespace` raises inside its `subprocess.run` wrapper, before the real call, and wraps `subprocess.Popen` the same way. New unmarked test: hand the wrapper `sh -c` with the sweep's text followed by a command that writes a marker in `tmp_path`; it raises, and the marker is absent.
- **The `renamed comm` leaver.** The writer itself is the renamed process (for example a copy of `sh` under another name in `tmp_path` that runs the loop, or `python3` calling `prctl` before it writes). Its files are under `tmp_path`; nothing is written to `/tmp`. An unmarked test runs the leaver's script without a sweep, reads the writer's `comm`, and kills that one pid it started.
- **Item 1**, `host_only`: a process whose main thread has exited while another thread keeps appending (for example `python3` with a writer thread and `ctypes` calling `syscall(60, 0)` from the main thread). After a stop it is gone: stays green on the baseline, red on `385cd11`. After a clean exit it is gone: red on the baseline. Unmarked: `stop_tree`'s calls are the `pkill -KILL -s` line, then `_SWEEP kill`; `_PROCS` and `_SWEEP` hold `dead` and no bare `[ "$st" = Z ] && continue`.
- **Item 3**, `host_only`: a leftover that kills every `cat` it sees is still ended. Unmarked: the two scripts hold no `cat` and no `$(`; a canned `left` answer with a `<pid> ?` line makes `wait()` raise naming that pid as unreadable (red on the baseline: `DID NOT RAISE`); in that case the fake saw no `kill` aimed at that pid.
- **Item 4**, unmarked, with the plain fake: a `stop_tree` from a second thread while `wait()`'s sweep is held open sends the `pkill` and no second `_SWEEP`; a `stop_tree` after `wait()` began sends the `pkill` and no `_SWEEP`; a `stop_tree` before `wait()` sends both. No call order ends a good call in `LeftoverSurvived`.
- **Item 5**, unmarked. In `.claude/skills/sssf/tests/test_agent_cc.py` and `.claude/skills/sssf/tests/test_agent_pi.py`, with a stub process whose `wait()` raises `LeftoverSurvived`: a call ending in `RuleBreach` raises `RuleBreach` with its partial spend; a call the watchdog found silent raises `SilentStop`; a clean call raises `LeftoverSurvived`. These stay green on the baseline for the two stops. In `test_sandbox_remote.py`: after a failed sweep, `sandbox_leftovers` is logged and the next `start` raises (red on the baseline: `DID NOT RAISE`).
- **Item 6**, unmarked: with a required clean filter that lives only in the fake VM's `~/.local/bin`, `box.run(["git", "add", "-A"])` returns 0 (stays green on the baseline, red on `385cd11`). The widened `planted` test still leaves no `git` marker.
- **Labels.** After a stop, the `double fork`, `env -i` and `renamed comm` leavers are "stays green" on the baseline; after a clean exit and after an error they are red. The `setsid` and new-process-group leavers keep v5's labels. Say so in each test's id or comment.

## Verification

From `.claude/skills/sssf`, with the repo's test runner and `-m 'not pushes and not host_only'`: `tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_agent_cc.py tests/test_agent_pi.py tests/test_verify_fresh_vm.py tests/test_sandbox.py`, plus the tests of any other file touched (`sandbox.py` is touched). All pass.

- The report quotes each unmarked red test's failing assert line on `da0bea6`'s modules; none failed on a missing name.
- The report lists the new `host_only` tests and says they did not run under agentsh. Verify's host suite runs them; the bypass-reviewer runs them on base and head.
- After the run, nothing of the tests' is left in `/tmp` and no process of theirs is alive on the host.
- The image tag test passes; `sssf_refuse.py` and `sssf_rules.ts` are the baseline's bytes.

## For the engineer

- `docs/open.md`: close the two P1 rows and the "write after the compare" part of the settings-check row for leftovers. Add rows for the fast fork-and-exit loop, the caller's `PATH` through `Remote.run`, the agent-writable sid file that the `pkill` reads, and the same-named-tool difference.
- On the host, run the item 1 and item 3 `host_only` tests against `da0bea6` and against `385cd11`. Repeat the bypass-reviewer's counts for the thread-only process (5 of 5) and the 2 ms forker (2 of 11 on `main`) to see where this try lands.
- A proof run on real OpenShell is still owed: a provider helper that is neither in the baseline list nor an ancestor of the sweep's shell would stop every call.
- No `just openshell-setup` is needed: the image tag is unchanged.
