# Plan (v8, fifth try): no sweep raises while a call is ending, and the sweep stops only for what the agent left

Source brief: `specs/tasks/vm-leftovers-and-path.md`, section "Fifth try". Builder: `guard_builder`.

**This spec is `specs/0cd7b8a3_vm-leftovers-system-path_v7.md` plus the changes below.** Keep the branch's code (tip `468d023`). Change only what "Changes" lists. Where v7 or v5 differs from this file, this file wins.

What the planner read on the branch: `stop_tree`, `_sweep`, the `leftovers` lines in `wait()` and `Remote.start`, `_check_bins`' `node` lines, `agents.py`'s `send` down to its `except` blocks, and where `finish_wait` is defined and called. Not read: `Remote.sweep` and `_sweep_now`, the current `_INFO`/`_PROCS`/`_SWEEP` text, the end of `send`, and the tests. Read those before editing.

## Baseline

`main` at `952b520`. Every finding is judged against that commit. `git diff --stat 0d0b1cc 952b520 -- .claude/skills/sssf` is empty, so the skill there is what earlier specs described.

On the baseline: a call that ends in `RuleBreach`, `CallBudgetStop`, pi's `UsageLimitStop`, `SilentStop`, `RateLimitStop` or `SystemExit` leaves as that, with its trace event and spend; a clean call's cost reaches the run's total and `agent_end`; `stop_tree`'s `pkill` is the only kill; `agent_cc.py` and `agent_pi.py` call `process.wait()` directly; `_check_bins` owner-checks `node` only when an agent's `#!` needs it.

On the branch at `468d023`, which this try corrects: `stop_tree`'s sweep can raise inside the runners' `except` blocks; `wait()` raises `LeftoverSurvived`; `sandbox.finish_wait` lets four named stops through and nothing else; a child of a process that ran before the agent is a leftover; the `pkill` runs outside the sweep lock; a `node` that isn't root's fails `open` whoever needs it.

## Threat model

As v7. Added by the bypass review:

- A leftover can kill the sweep's shell, or only commands that hold the sweep's text, to make the sweep fail at the moment the call is ending in a stop.
- A leftover can survive a sweep while the call ends in a budget stop, a usage-limit stop, a clean result or `just kill`.
- An agent can ask a service that ran before it (one `worktree_setup` left) to start a process for it.

What this guard can't stop at its level:

- A process started by a pre-call service on the agent's behalf. It is kept, as on the baseline. The docs say so.
- A process the VM won't signal, a fork-and-exit loop that outruns the sweep, a leftover that kills every new process, `sudo`, a forged `/proc`: as v7.
- The gate's `git ls-files` running an agent's `core.fsmonitor`; a deleted handoff folder that hides a `RuleBreach`; the agent-writable sid file. Each has its own row.

## Bar

v7's Bar stands, read against `952b520`, except its item 16 (the four named stops) and its rule that `wait()` raises. Replaced and added:

21. No sweep raises while a call is ending. `stop_tree` ignores a sweep that fails. Its `pkill` behaves as on the baseline. `wait()` never raises for leftovers and returns the exit code as if the sweep had passed.
22. A call that ends in any exception leaves as that exception, with its event and spend as on the baseline: `RuleBreach`, `CallBudgetStop`, `UsageLimitStop`, `SilentStop`, `RateLimitStop`, `SystemExit` and every other.
23. When `wait()`'s sweep can't run, can't be read or finds a survivor, it sets `box.leftovers` and logs `sandbox_leftovers` before the handoff and before anything else that can fail, so no later failure skips it.
24. A clean call on a box with leftovers has its result recorded (cost in the run's total and in `agent_end`), then `send` raises `LeftoverSurvived`. `box.start` refuses while `box.leftovers` is set. So in every case no further agent starts in that VM.
25. `agent_cc.py` and `agent_pi.py` hold nothing for leftovers: their diff against `952b520` shows no such line, and `finish_wait` is gone.
26. A process below one that ran before the agent is not a leftover. Pid 1 and the sweep's own ancestors do not count as "above".
27. A pid whose `stat` flags hold `PF_KTHREAD` (2097152) is never a leftover.
28. `stop_tree`'s `pkill` runs under the sweep lock, so `wait()`'s last look never reports the `pkill`'s shell.
29. A `node` that isn't root's fails `open` only when a tool in the roster starts with `node`. Otherwise `self.node` is empty and only the obs relay goes without, with its existing warning.

It must never: signal a process outside a test's own PID namespace; leave a test file outside the test's folder; change `sssf_refuse.py`, the launcher, `containerfile()`'s output or the image tag; change anything under `sandbox: none`; keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline does not.

## Out of scope

v7's list stands. Added, as old holes or accepted limits:

- A process a pre-call service starts for the agent is kept.
- The gate's `git ls-files` running an agent's `core.fsmonitor`.
- A deleted handoff folder that hides a `RuleBreach`.
- The sid file an agent can write.
- `env`, `git`, `python3` and `rm` in `permissions.head` and `permissions.snapshot`, found through the VM's `PATH`.

## Changes

Module paths are under `.claude/skills/sssf/templates/adws/adw_modules/`.

1. **`sandbox_remote.py`, the sweep's shell text.** Replace `info` with the brief's form (it adds `fl=$8`), and add `kernel` and `kept`, copied exactly:

   ```sh
   info() { s=; { while IFS= read -r l || [ -n "$l" ]; do s="$s $l"; done < "/proc/$1/stat"; } 2>/dev/null
            [ -n "$s" ] || return 1; r=${s##*) }; set -- "$1" $r; st=$2; pp=$3; fl=$8; start=${21}; }
   kernel() { [ $((fl & 2097152)) -ne 0 ]; }
   kept() { k=$1; while :; do info "$k" || return 1
            case $anc in *" $k "*) return 1;; esac; [ "$k" = 1 ] && return 1
            case $base in *" $k:$start "*) return 0;; esac; k=$pp; [ "${k:-0}" = 0 ] && return 1; done; }
   ```

   In `_SWEEP`'s `targets`, for each pid not an ancestor: `info`; then `dead` and `kernel` (skip on either); then `kept "$p"` (skip when it returns 0). `kept` overwrites what `info` read, so it comes last, and nothing after it uses `st`, `pp`, `fl` or `start` for that pid. `kept` covers the pid itself being in the baseline, so the separate baseline `case` can go. `_PROCS` skips `dead` and `kernel` pids. The unreadable-pid rule is unchanged. Update the comment above the scripts.
2. **`sandbox_remote.py`, `stop_tree`.** Take the sweep lock first. Under it: run the `pkill` as now (it may raise, as on the baseline); then, unless `_ending`, run the kill sweep inside `try/except Exception: pass`.
3. **`sandbox_remote.py`, `wait()`.** Where it now logs, sets `box.leftovers` and raises: set `self._box.leftovers` and log `sandbox_leftovers` immediately after `_sweep()` returns a failure, before `_call_end` and `handoff_out`; raise nothing for it; return the code. Do the same on the branch where `process.wait` itself raised (record, then re-raise that error). `Remote.start`'s refusal stays; reword its comment.
4. **`sandbox.py`.** Delete `finish_wait`. Keep `LeftoverSurvived`.
5. **`agent_cc.py`, `agent_pi.py`.** Restore `result.returncode = process.wait()` exactly as on `952b520`, and remove anything else added for leftovers. Check with `git diff 952b520 -- <file>`.
6. **`agents.py`, `send`.** After the result is recorded (after `run.add_usage`, `spent.merge`, `warn_unlisted` and `latest = result`), read `getattr(sandbox.current(), "leftovers", "")`; when set, raise `sandbox.LeftoverSurvived` naming the VM and the reason, and saying the VM's deletion at the run's close ends them. Add nothing to the `except` blocks: a call that ends in an exception keeps it. `Local` has no `leftovers`, so local mode is unchanged.
7. **`sandbox_remote.py`, `_check_bins`.** Owner-check `node` with the rest only when `needs_node`. Otherwise check it in a call of its own (`OWNERS` on that one path); if it is missing or `judge_owners` reports a problem, set `self.node = ""` and add no problem.
8. **`plan_checks.py`.** The comment near line 43 says `open` owner-checked `/bin/bash`. The verify VM never runs that check. Say only that the path is fixed, so no `bash` on the VM's `PATH` runs first.
9. **`.claude/skills/sssf/references/config.md`.** Merged into the existing sentences, no new section:
   - a call that ends in a stop or an error leaves as that; a leftover or a failed sweep is logged as `sandbox_leftovers`, a clean call's result is recorded, and then the run stops with `LeftoverSurvived`; no further agent starts in that VM;
   - a process below one that ran before the agent is left alone, so an agent that gets such a service to start something for it keeps that process, as before this change;
   - kernel threads are skipped;
   - a `node` that isn't root's turns the obs relay off unless a roster tool needs `node`;
   - in "Still open": `env`, `git`, `python3` and `rm` in `permissions.head` and `permissions.snapshot` are found through the VM's `PATH`.
   Update the `sandbox_remote.py` module docstring and the docstrings of `stop_tree`, `wait`, `_sweep`, `Remote.start`, `_check_bins` and `LeftoverSurvived` (now raised by `agents.send` and `Remote.start`).

## Steps

1. Changes 1 to 8, then the tests, then change 9.
2. Show the unmarked red tests red on `952b520`'s modules, as v5's "Red on the baseline" says (modules copied to a temp folder, first on the import path; no checkout, stash or reset).
3. Run the listed test files under agentsh.

## Tests

v5's and v7's rules stand: new names by `getattr`; only namespace tests are `host_only`; every helper they call is also called by an unmarked test; file copies in the namespace keep no owners; nothing written outside `tmp_path`; a guard test builds its config from `.claude/skills/sssf/templates/sssf.config.yaml`. Replace the fourth try's `finish_wait` tests with the ones below.

In `.claude/skills/sssf/tests/test_sandbox_remote.py`:

- **Skipped last time.** The `renamed comm` leaver: the writer itself is the renamed process, files under `tmp_path`, nothing in `/tmp/zz`. A process whose main thread has exited, `host_only`, after a stop (stays green on the baseline) and after a clean exit (red on the baseline). Each `error` variant ends its call in an error, not a clean exit.
- **Item 1, unmarked.** A fake whose every sweep command fails: `stop_tree` returns without raising after its `pkill`; `wait()` returns the exit code, `box.leftovers` is set and `sandbox_leftovers` is logged. A fake with a survivor and a failing handoff: `wait()` raises the handoff's error, `box.leftovers` is set, and the next `box.start` raises (red on the baseline: `DID NOT RAISE`).
- **Item 2.** `host_only`: a loop started before the agent that spawns `date` and `sleep` every 0.5 s; five agent calls end with no leftovers, and the loop is alive. An orphan of a double fork made by the agent is still ended. Unmarked: `_SWEEP` holds `kept`.
- **Item 3, unmarked.** Hand the parser a `stat` line whose flags hold 2097152: run the script's `info` and `kernel` functions in `sh` against a file in `tmp_path` (the builder may give `info` a root folder variable for this, defaulting to `/proc`, only if the text can't be tested otherwise); `kernel` is true for it and false for a user process's line.
- **Item 4, unmarked, by order.** Hold `wait()`'s last look open in the fake; a `stop_tree` from a second thread runs its `pkill` only after the look returns, and runs no sweep.
- **Item 5, unmarked.** A VM whose `node` isn't a `ROOT_UIDS` uid's: with a roster that needs no `node`, `open` passes, `box.node` is empty and a relay request gives the existing warning; with a `pi` whose `#!` is `env node`, `open` fails with `bins_fix`.

In `.claude/skills/sssf/tests/test_agent_cc.py` and `.claude/skills/sssf/tests/test_agent_pi.py`, and for the `agents.send` cases in the file that already tests `send` (name it in the report):

- **The bypass, on each runner.** `host_only`: a leftover that kills only commands holding the sweep's text, then a forbidden command. The call ends in `RuleBreach` with its spend, the trace has `rule_breach`, and no further agent starts. Green on the baseline apart from the last part; red on `468d023`. Unmarked twin: the same with the plain fake failing every sweep command.
- **A survivor, unmarked.** A clean call: its cost is in the run's total and in `agent_end`, then `send` raises `LeftoverSurvived`. A `CallBudgetStop` leaves as itself. On pi, a `UsageLimitStop` leaves as itself. `SystemExit` leaves as itself.
- The runners' diff: a test, or the report, shows `git diff 952b520` for the two runner files has no leftovers line.

## Verification

From `.claude/skills/sssf`, with the repo's test runner and `-m 'not pushes and not host_only'`: `tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_agent_cc.py tests/test_agent_pi.py tests/test_verify_fresh_vm.py tests/test_sandbox.py`, plus the tests of any other file touched (`agents.py` and `sandbox.py` are). All pass.

- The report quotes each unmarked red test's failing assert line on `952b520`'s modules; none failed on a missing name.
- A grep for `finish_wait` under `.claude/skills/sssf` finds nothing.
- The report lists the new `host_only` tests and says they did not run under agentsh. Verify's host suite runs them; the bypass-reviewer runs base and head.
- Nothing of the tests' is left in `/tmp`, and no process of theirs is alive on the host.
- The image tag test passes; `sssf_refuse.py` and `sssf_rules.ts` are the baseline's bytes.

## For the engineer

- `docs/open.md`: rows for the gate's `core.fsmonitor`, the deleted handoff folder, the writable sid file, and a pre-call service that starts a process for an agent. Close the two P1 rows once this merges.
- On the host, repeat the bypass-reviewer's counts: the sweep-killer with a forbidden command (6 of 6 lost on `468d023`), the heartbeat service (5 of 5 false stops), the late stop (6 of 150).
- A proof run on real OpenShell is still owed. Check there that kernel threads are either hidden or skipped.
- No `just openshell-setup` is needed.
