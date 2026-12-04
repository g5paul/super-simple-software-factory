# Plan (v6, fourth try): the sweep keeps `main`'s pkill, reads `/proc` with builtins, and never hides a stop

Source brief: `specs/tasks/vm-leftovers-and-path.md`, section "Fourth try". Builder: `guard_builder`. **This spec is `specs/0cd7b8a3_vm-leftovers-system-path_v5.md` plus the changes below.** Keep the branch's design and code (tip `385cd11`). Change only what "Changes" lists. Where v5 and this file differ, this file wins. The planner read only the branch's `_PROCS`, `_SWEEP` and `RemoteProcess.wait` (budget); read the rest before editing.

## Baseline

`main` at `da0bea6`. Every finding is judged against it. The branch sits on `0d0b1cc`; step 1 confirms `da0bea6` leaves `.claude/skills/sssf` unchanged. On the baseline, `stop_tree` runs `pkill -KILL -s <session>`, nothing is stopped after a clean end, and a caller's `git` gets the VM's own `PATH`.

## Threat model

As v5, plus what the bypass-reviewer showed. The agent can leave a process whose main thread has exited (state `Z`, other threads running); one that forks and exits every 2 ms; one that kills other processes, such as the sweep's `cat`. It can end its call by a rule breach or by silence while leftovers survive.

The guard can't stop: a process the VM won't signal; a fork-and-exit loop fast enough to outrun both the `pkill` and the sweep (no sweep can promise to catch it; no freezer or cgroup is added); a leftover that kills every new process, the sweep's shell included; `sudo`; a forged `/proc`.

## Bar

v5's Bar 1 to 11 stand, read against `da0bea6`, with these changes and additions:

- (replaces "the `pkill` is deleted") On an error or a stop, `stop_tree` runs the baseline's session `pkill` first, then the sweep. Whatever the sweep misses ends as on the baseline.
- 12. A process counts as dead only when its state is `Z` and `/proc/<pid>/task` holds at most one entry, in the baseline list and in the sweep.
- 13. The sweep starts no program per pid it reads. A pid with a folder in `/proc` whose `stat` can't be read counts as left alive: it is reported, the run stops, and it is not killed.
- 14. Only one sweep runs at a time on a box. Once `wait()` has begun its end-of-call work, `stop_tree` runs the `pkill` and no sweep. A good call never ends in `LeftoverSurvived` because two sweeps met, and a late `stop_tree` never kills the handoff's `tar`.
- 15. When the call is ending in `RuleBreach`, `SilentStop`, `RateLimitStop` or `BudgetStop`, that stop leaves the call, with its event and partial spend as on the baseline. `sandbox_leftovers` is still logged. In every case no further agent starts in that VM.
- 16. A caller's bare `git` gets `SYSTEM_PATH` first and the VM's `PATH` after it (`OWN_THEN`), so a required filter in `~/.local/bin` works as on the baseline.
- 17. `no_real_sweep_outside_a_namespace` raises before the command runs.

Never: signal a process outside a test's own namespace; leave a test file outside the test's folder; change `sssf_refuse.py`, the launcher, `containerfile()` or the image tag; change `sandbox: none`.

## Out of scope

v5's list, plus: the 2 ms forker beyond what Bar 12 to 14 give; code an agent injects into the obs relay's `node`; a leftover that kills every new process. A tool `worktree_setup` installs under a system tool's name is found by a check but not by a bare name in the agent's command: accepted, documented, not fixed.

## Changes

All in `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py` unless said.

1. `_INFO`: replace it with the brief's builtin-only `info` and add `dead` (copy both exactly; tested under `dash` and `bash`). No `cat`, no `$(...)` per pid.
2. `_PROCS`: skip a pid only when `dead`. A pid whose `info` fails is left out of the list, so the sweep later treats it as not in the baseline.
3. `_SWEEP`: `targets` skips only `dead` pids. A pid whose folder exists and whose `info` fails goes to a second list, `unread`: never killed; `left` prints it as `pid ?`. Read `comm` with a builtin `read` too, and have the host escape it; if `base64` must stay, it runs once for the whole answer, not per pid. `sleep` between rounds may stay (one per round).
4. `stop_tree`: set `_stopped`; run the baseline's `pkill -KILL -s "$(cat <sid_file>)"` through `_own`; then, unless `wait()` has begun its end-of-call work, run `_SWEEP kill` under the box's sweep lock.
5. A `threading.Lock` on the `Remote` box guards every `_sweep`. `RemoteProcess` sets a flag (`_ending`) under that lock at the top of `wait()`'s end-of-call block; `stop_tree` checks it under the same lock.
6. `wait()`: when survivors or a failed sweep are found, log `sandbox_leftovers`, mark the box (`self._box.leftovers = failure`), and raise `LeftoverSurvived` only if the call is not leaving by a recorded stop. `Remote.start` raises `LeftoverSurvived` when the box is marked. This flag is needed now: a recorded stop that a caller handles must still start no agent in that VM. How `wait()` knows: in `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py` and `.claude/skills/sssf/templates/adws/adw_modules/agent_pi.py`, catch `LeftoverSurvived` around `process.wait()` in the `finally` and re-raise it only when `left_by` is not one of the four stops; and where `SilentStop` is raised after `wait()` (`dog.hung`), raise `SilentStop` in preference. Smallest form: a helper in `sandbox_remote.py` both runners call. `sandbox: none` paths must not change.
7. `_run`: a bare `git` goes through `OWN_THEN`, not `OWN`.
8. `.claude/skills/sssf/references/config.md`: fix "nothing is stopped after a clean end" in the settings paragraph (line 830); say an agent's `PATH` starts with the system folders and what that means for a same-named tool; say `stop_tree` runs the `pkill` then the sweep; say no sweep can promise to catch a fast fork-and-exit loop. Update the `sandbox_remote.py` module docstring and the docstrings of `stop_tree`, `wait`, `_sweep`, `Remote.start`, `Remote._run` to match.

## Steps

1. `git diff --stat 0d0b1cc da0bea6 -- .claude/skills/sssf`; report it.
2. Make changes 1 to 8.
3. Tests, below.
4. Show the unmarked red tests red on `da0bea6`'s modules, as v5's "Red on the baseline" says.

## Tests

In `.claude/skills/sssf/tests/test_sandbox_remote.py`, following v5's rules (new names by `getattr`; namespace tests `host_only`; helpers also run unmarked; copies keep no owners).

- `no_real_sweep_outside_a_namespace`: raise before the fake runs the command. New unmarked test: hand the fake a harmless command holding the sweep's text that would write a marker; it raises and the marker is absent.
- `renamed comm` leaver: the writer itself is the renamed process; its files live under `tmp_path`, none in `/tmp`.
- Item 1, `host_only`: a process whose main thread exited while a thread keeps writing. After a stop it is gone (stays green on the baseline, red on `385cd11`). After a clean exit it is gone (red on the baseline). Unmarked: `stop_tree`'s argv holds the `pkill` and then `_SWEEP kill`.
- Item 3, `host_only`: a leftover that kills `cat` is still found and killed. Unmarked: `_SWEEP`'s text holds no `cat` and no `$(`; a canned `left` answer with a `pid ?` line makes `wait()` raise, naming that pid (red on the baseline: `DID NOT RAISE`).
- Item 4, unmarked: a `stop_tree` from another thread during `wait()`'s sweep sends the `pkill` and no second `_SWEEP`; a `stop_tree` after `wait()` began sends no sweep.
- Item 5, unmarked, in `.claude/skills/sssf/tests/test_agent_cc.py` and `.claude/skills/sssf/tests/test_agent_pi.py`: with a stub process whose `wait()` reports leftovers, a call ending in `RuleBreach` raises `RuleBreach` with its partial spend, and one ending in silence raises `SilentStop`; a clean call raises `LeftoverSurvived`. In `test_sandbox_remote.py`: after either, `start` raises and `sandbox_leftovers` was logged.
- Item 6, unmarked: `box.run(["git", "add", "-A"])` with a required filter in the fake VM's `~/.local/bin` returns 0 (stays green on the baseline); the planted `git` earlier on `PATH` still leaves no marker.
- After a stop, the `double fork`, `env -i` and `renamed comm` leavers are "stays green"; after a clean exit and an error they are red on the baseline. Label them so.

## Verification

From `.claude/skills/sssf`, with the repo's test runner and `-m 'not pushes and not host_only'`: `tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_agent_cc.py tests/test_agent_pi.py tests/test_verify_fresh_vm.py tests/test_sandbox.py`. All pass.

- The report quotes each unmarked red test's failing assert line on `da0bea6`'s modules.
- The report lists the new `host_only` tests and says they did not run under agentsh; verify's host suite and the bypass-reviewer run them.
- No test leaves a file in `/tmp` or a process on the host.
- The image tag test passes; `sssf_refuse.py` is the baseline's bytes.

## For the engineer

- `docs/open.md`: as v5, plus rows for the fast fork-and-exit loop and the same-named-tool difference.
- Run the item 1 and item 3 `host_only` tests on the host against `da0bea6` and `385cd11`; the bypass-reviewer's 5-of-5 and 9-of-11 counts are the measure.
- A proof run on real OpenShell is still owed.
