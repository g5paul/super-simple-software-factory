# A VM's leftover agent processes end with the call, and SSSF finds its own programs under the system folders

Run it with `just guard-change specs/tasks/vm-leftovers-and-path.md --worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. It takes two P1 rows of `docs/open.md`: the one that starts "An agent's processes can outlive its call in a VM" and the one that starts "In a VM, `bash` is found through `PATH`". The code is `templates/adws/adw_modules/sandbox_remote.py`, `sandbox_openshell.py`, `agent_cc.py`, `agent_pi.py`, `plan_checks.py` and `obs_relay.py`. Several are guard code, so the change goes through the guard chain.

## Fifth try: start from the branch

Run 0cd7b8a3's fourth try passed the chain, and its commits are on the branch. The `bypass-reviewer` then found one bypass and several ways to stop a good run. **Keep the branch's code and change only what this section lists.** The spec is the branch's v7 spec plus these changes. This section wins over the rest of the brief, the fourth try's section included.

1. **Bypass: a failed sweep replaces what the call was ending with.** A leftover that kills the sweep's shell makes `stop_tree` raise inside the runners' `except` blocks. The agent's `RuleBreach` is then lost, with its event and its spend, 6 times of 6 on each runner; `main` kept it 6 of 6. A survivor does the same to a `CallBudgetStop`, pi's `UsageLimitStop`, a clean result and its cost, and the `SystemExit` of `just kill`. Passing exceptions through one by one is what failed, so take that out:
   - **No sweep raises while a call is ending.** `stop_tree` ignores a sweep that fails; its `pkill` behaves as on `main`. `wait()`'s sweep decides. When it can't run, can't be read or finds a survivor, `wait()` sets `box.leftovers`, logs `sandbox_leftovers`, and goes on to return the exit code as if the sweep had passed. It sets `box.leftovers` before the write check and the handoff, so a failure in either can't skip it.
   - **`agents.py` stops the run.** `send` raises `LeftoverSurvived` when the box has leftovers, right after it has recorded the result: after `run.add_usage`, `spent.merge`, `warn_unlisted` and `latest = result`. A call that ends in any exception keeps that exception, which stops the run already. `interface.run` in `send` is the only place an agent starts.
   - **`box.start` still refuses** while `box.leftovers` is set.
   - **Remove `finish_wait`** and its calls. `agent_cc.py` and `agent_pi.py` call `process.wait()` as on `main`, and their diff against `main` holds nothing for leftovers.
2. **False stop: a service that starts short-lived processes.** With `while :; do date > hb.txt; sleep 0.5; done` left running by `worktree_setup`, every agent call ended in `LeftoverSurvived`, 5 of 5. A process below one that ran before the agent isn't a leftover. Pid 1 and the sweep's own ancestors don't count as "above", because an orphan the agent left hangs from them too. An agent that gets such a service to start something for it keeps that process, as on `main`; say so in the docs.
3. **False stop: kernel threads.** One that starts during a call, on a VM that shows them, would be a leftover nobody can kill. Skip a pid whose `stat` flags hold `PF_KTHREAD` (2097152). A user process can't set that flag. This machine shows no kernel threads, so test it with a `stat` line handed to the parser.
4. **False stop: a late stop.** `stop_tree`'s `pkill` runs outside the sweep lock, so `wait()`'s last look can report the `pkill`'s own shell as a survivor: 6 calls of 150, and 0 of 150 on `main`. Run the `pkill` under the lock.
5. **False stop: `node`.** `_check_bins` refuses a VM whose `node` isn't root's even when no tool in the roster starts with `node`. Then leave `self.node` empty, so only the obs relay goes without, with the warning it gives now for a missing `node`.
6. **The sweep's rules for items 2 and 3.** This form was tested on 2026-12-03 under `dash` and `bash` in a PID namespace. It left the service's children alone, and found an orphan of a double fork and a process whose main thread had exited. `base` and `anc` are the sweep's own variables:

   ```sh
   info() { s=; { while IFS= read -r l || [ -n "$l" ]; do s="$s $l"; done < "/proc/$1/stat"; } 2>/dev/null
            [ -n "$s" ] || return 1; r=${s##*) }; set -- "$1" $r; st=$2; pp=$3; fl=$8; start=${21}; }
   kernel() { [ $((fl & 2097152)) -ne 0 ]; }
   kept() { k=$1; while :; do info "$k" || return 1
            case $anc in *" $k "*) return 1;; esac; [ "$k" = 1 ] && return 1
            case $base in *" $k:$start "*) return 0;; esac; k=$pp; [ "${k:-0}" = 0 ] && return 1; done; }
   ```
   `kept` overwrites what `info` read, so call `dead` and `kernel` first.
7. **The tests the fourth try skipped.**
   - The `renamed comm` leaver is unchanged: make the writer itself the renamed process, and keep its files out of `/tmp/zz`.
   - Add a test for a process whose main thread has exited, after a stop and after a clean exit.
   - The `error` variants repeat the `clean` ones: make each end its call in an error.
8. **New tests.** Those that need a namespace are `host_only`.
   - On each runner, a leftover that kills only commands holding the sweep's text, then a forbidden command. The call ends in `RuleBreach` with its spend, the trace has `rule_breach`, and no further agent starts. It's green on `main` apart from the last part, and red on the branch's 468d023.
   - With a survivor, a clean call's cost is in the run's total and in `agent_end`, then the run stops with `LeftoverSurvived`. A `CallBudgetStop` and a `UsageLimitStop` each leave the call as themselves.
   - With a survivor and a handoff that fails, the next `box.start` refuses.
   - One test for each of items 2 to 5. The race in item 4 is tested by order: a `stop_tree` that comes during the last look runs its `pkill` after it.
9. **The docs.** `config.md`'s "Still open" list names the programs `permissions.head` and `permissions.snapshot` still find through the VM's `PATH` (`env`, `git`, `python3`, `rm`). The comment in `plan_checks.py` says `open` checked who owns `/bin/bash`; the verify VM never runs that check, so correct it.

Out of scope, each with its own `docs/open.md` row: the gate's `git ls-files` running an agent's `core.fsmonitor`, a deleted handoff folder that hides a `RuleBreach`, and the sid file an agent can write.

## Fourth try: done, on the branch

This section is the record of what the fourth try was asked for. The fifth try replaces item 5.

Run 0cd7b8a3's third try passed the chain, and its three commits are on the branch. The `bypass-reviewer` then found two bypasses in it and some smaller faults, so it wasn't merged. **Keep the branch's design and code. This try changes only what this section lists,** and the spec is the branch's v5 spec plus these changes. Where the rest of this brief differs from this section, this section wins.

1. **Bypass: a process whose main thread has exited.** Linux gives it state `Z` while its other threads run on. The sweep skips state `Z`, both when it kills and when it looks for what's left. `main`'s `pkill -KILL -s` ended such a process on a stop 5 times of 5, and the branch left it alive 5 of 5. Two changes close it:
   - `RemoteProcess.stop_tree` runs `main`'s session `pkill` first, then the sweep. The brief told the third try to replace the `pkill`, and that was the mistake: whatever the sweep misses has to end as it does on `main`.
   - The baseline list and the sweep count a process as dead only when its state is `Z` and `/proc/<pid>/task` holds one entry.
2. **Bypass: a process that forks and exits every 2 ms.** On a stop it outlived `main` 2 times of 11 and the branch 9 of 11. Two things close the gap: the `pkill` that item 1 keeps, and a sweep that starts no program for each pid it reads. No sweep can promise to catch such a process, and the docs say so. Add no freezer, cgroup or other mechanism for it.
3. **A leftover can blind the sweep by killing its `cat`.** The sweep then skips the pid it was reading and calls the VM clean. Read `/proc/<pid>/stat` with shell builtins only. A pid that still has a folder in `/proc` but can't be read counts as left alive, so the run stops. It isn't killed, because the sweep can't tell whether it was there before the call. This form was tested on 2026-12-03 under `dash` and `bash`, on a thread-only process, a true zombie, and a `comm` holding a newline, `)` and `\xff`:

   ```sh
   info() { s=; { while IFS= read -r l || [ -n "$l" ]; do s="$s $l"; done < "/proc/$1/stat"; } 2>/dev/null
            [ -n "$s" ] || return 1; r=${s##*) }; set -- "$1" $r; st=$2; pp=$3; start=${21}; }
   dead() { [ "$st" = Z ] || return 1; set -- /proc/$1/task/[0-9]*; [ $# -le 1 ]; }
   ```
4. **Two sweeps can kill each other.** The runners call `wait()` while the watchdog is still running, so the watchdog's `stop_tree` and `wait()`'s sweep can overlap. A good call then ended in `LeftoverSurvived: the sweep exited -9`, 2 times of 39. A late `stop_tree` could also kill the handoff's `tar`. Only one sweep runs at a time, and once `wait()` has started its end-of-call work, a `stop_tree` runs the `pkill` and no sweep.
5. **`LeftoverSurvived` can hide why the call ended.** `wait()` raises it in the runners' `finally`, where it replaces a `RuleBreach`, and it comes before the `SilentStop` that is raised after `wait()`. The trace then has no `rule_breach` or `agent_silent` event, and the run loses that call's partial spend. When the call was ending in one of the stops `agents.py` records (`RuleBreach`, `SilentStop`, `RateLimitStop`, `BudgetStop`), that stop is what leaves the call, with its event and spend as on `main`. The `sandbox_leftovers` event is still logged. In every case no further agent starts in that VM.
6. **A required git filter outside the system folders fails.** `box.run(["git", "add", "-A"])` with a filter in `~/.local/bin` returned 0 on `main` and 128 on the branch. A caller's bare `git` gets `SYSTEM_PATH` first and the VM's own `PATH` after it, through the branch's `OWN_THEN`.
7. **The tests.**
   - `no_real_sweep_outside_a_namespace` runs a real sweep on the host and fails the test afterwards. It must raise before the command runs. Show it with a test that hands it a harmless command holding the sweep's text, and checks that the command never ran.
   - The `renamed comm` leaver doesn't rename the process that writes, and it leaves `/tmp/zz` on the host. Make the writer itself the renamed process, and keep its files in the test's own folder.
   - Add a test for each of items 1 to 6, except the 2 ms forker, which is a race. The ones that need a namespace are `host_only`. A test for item 1 passes on `main` for a stop and fails on the branch's 385cd11, so it's a "stays green" test. For a clean exit it's red on `main`.
   - After a stop, `main` already ends the `double fork`, `env -i` and `renamed comm` leavers, so those three stay green there. They're red on `main` after a clean exit and after an error.
8. **The docs.** `config.md`'s settings paragraph still says that in a VM "nothing is stopped after a clean end"; correct it. Also say there that an agent's `PATH` starts with the system folders, so a tool `worktree_setup` installs under the same name as a system one is found by a check but not by a bare name in the agent's command. That difference is accepted, and it's not a false positive to fix here.

## What's wrong

1. **An agent's processes can outlive its call.** In a VM, SSSF stops an agent with `pkill -KILL -s <session>`, and three things get past it.
   - A child that calls `setsid` leaves the session, so the pkill misses it.
   - After a call ends cleanly, nothing stops what it left. `agent_cc.run` and `agent_pi.run` call `stop_tree` only on an error or a stop.
   - OpenShell refuses every signal, `kill -9` included, to a process whose `comm` isn't valid UTF-8. On 2026-11-21 a script named `\xff` couldn't be killed by `os.kill` or `kill`, while `ok.sh`, `café` and `a\x01b` could.

   This happened in sssf-sandbox run 297a69b2 on 2026-11-30. A builder's `setsid nohup` writer kept appending to an untracked file in the worktree through verify and review. It died only when SSSF deleted the build VM. The per-call write check caught the writes but charged them to the reviewer, so the run failed with a `PermissionBreach` naming the wrong agent. The build's work went only to `sandbox-uncommitted.patch`. A leftover can also write a Claude Code settings file between the settings check and `claude`'s read. That's the "write after the compare" in the settings-check row of `docs/open.md`.

2. **Some programs SSSF runs in a VM are found through the VM's `PATH`.**
   - Spec fe7d1dba made `claude`, `pi`, `node`, `setsid` and the agent-start `sh` start by an absolute path under `SYSTEM_PATH`, which `_check_bins` checks is root's all the way up. Spec ac9dc59b did the same for every `sh` SSSF starts.
   - Still found through `PATH`:
     - the `bash` that `sssf_refuse.py` execs (`os.execvp("bash", ...)`)
     - the obs relay's `setsid` and `node` (`_open_relay`, `RELAY_SHELL`)
     - the programs SSSF's own VM scripts name: `git`, `tar`, `base64`, `cat`, `pkill`, `awk`, `mkdir`, `chown`, `test`, `sed`, `cut`, `stat`, `readlink`, `dirname`, `head`
     - a `CLAUDE_CODE_PATH` or `PI_PATH` whose file name isn't `claude` or `pi`
   - I checked the OpenShell image on 2026-12-03 with `podman image inspect`. Its `PATH` is `/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin`, all under the policy's read-only `/usr` and `/bin`. So on OpenShell this holds as long as `openshell sandbox exec` keeps the image's `PATH`, which nothing in SSSF checks. On Vercel and E2B the folders on `PATH` may be ones the VM's user can write, and Vercel's default image keeps tools there (`Remote.bins_fix`). Remote VMs are the next planned step.

## The change

1. **Every agent call ends with a sweep of the VM.** After each Claude Code or pi call in a VM, whether it ended cleanly, by an error or by a stop, SSSF ends every process the call left running. A process counts as left by the call when it started after the agent did and is still alive once the agent has exited. That holds whatever its session, process group, parent or `comm`, and whatever it did to its environment.
   - The sweep runs after the obs relay's stop and before the call's per-call write check. So whatever a leftover wrote before it died is charged to the agent whose call started it, and the next agent's check doesn't see it.
   - A process that was running before the call started survives the sweep. That covers anything `worktree_setup` started. Say in the code what else in the VM SSSF keeps running across calls, and why the sweep leaves each one alone.
   - After the kill, SSSF checks again. If any leftover is still alive, as one OpenShell won't signal is, the run stops before the next agent starts, the way a guard stop does. The message names each survivor's pid and its `comm`, escaped so it prints. The VM is deleted at the run's close, as now. Ending the VM is the only way out for such a process. Don't add another one.
   - On an error or a stop, `RemoteProcess.stop_tree` runs the session-id `pkill` as `main` does, then the sweep. Under `sandbox: none` nothing changes: local mode's process limits are out of scope.
2. **Every program SSSF itself starts in a VM is found under `SYSTEM_PATH`.**
   - Each of SSSF's own VM scripts in `sandbox_remote.py`, `sandbox_openshell.py`, `agent_cc.py` (`_VM_SCRIPT` already sets `PATH=/usr/bin:/bin`) and `obs_relay.py` runs with `PATH` set to `SYSTEM_PATH`, or names its programs by absolute path. It never takes the `PATH` that `openshell sandbox exec` or the provider hands it.
   - The relay's `setsid` is `VM_SETSID`, and its `node` is the path `_check_bins` resolved.
   - An agent starts with `SYSTEM_PATH`'s folders first in its `PATH`, ahead of whatever followed them before. So the refusal script's `bash`, and every bare name the agent's commands use, resolve to the system folders first.
   - `_check_bins` adds `bash` to the programs it resolves under `SYSTEM_PATH` and checks root owns, along with every folder above it. A VM without a root-owned `bash` there fails at `open`, as a missing `claude` does now, with `bins_fix`.
   - Leave `sssf_refuse.py` and the launcher unchanged. A change to either changes the OpenShell image tag, which means a `just openshell-setup` in every project. If the fix can't be made without that, stop and say why.
   - Plan checks' `bash -c` in `plan_checks.py`, which runs in the fresh verify VM, uses `/bin/bash`, or `PATH` set as above.
3. **The docs.** In `references/config.md` and the module docstrings of `sandbox_remote.py` and `sandbox_openshell.py`, say that an agent call ends with the sweep, and what stops a run when a leftover survives. Say which programs are now found under `SYSTEM_PATH`. Merge this into the sentences that cover stops and `PATH` now; don't add a section. Leave `docs/open.md` to the engineer.

## The bar

Each test runs on the host with no network, using the fakes `tests/test_sandbox_remote.py` and `tests/test_sandbox_openshell.py` use now.

**No test may signal a process outside its own.** The fakes run VM commands as the engineer's own user, so a sweep that lists that user's processes would kill the engineer's sessions. Run each sweep test's fake VM inside its own PID namespace, or scope the sweep some other way a test can confine. On this machine, `unshare --user --map-root-user --pid --fork --mount-proc` works without root. Then show that a process the test starts outside the fake VM survives a sweep.

**What counts as red on `main`.** A test is red on `main` only when it fails at its own behavioural assert: the child is still alive, a marker was written, or `open` didn't raise with `bins_fix`. A failure on a name `main` lacks (`AttributeError`, `ImportError`, a missing fixture) doesn't count. So the tests and their fakes reach every name the change adds in a way `main`'s modules also load, such as `getattr(sandbox_remote, "_SWEEP", None)` or `pytest.raises(getattr(sandbox_remote, "LeftoverSurvived", sandbox_remote.SandboxFailed))`. To run the new tests against `main`, copy `main`'s `templates/adws/adw_modules` into a temp folder and put it first on the import path, ahead of the one `tests/conftest.py` inserts (for example with a `conftest.py` beside the copied test file, or `PYTHONPATH` plus a guard in `conftest.py` that keeps an earlier entry). Show it once for the tests that run under agentsh, quoting each failing assert line. The `host_only` ones are left to the bypass-reviewer, which runs base and head on the host.

- **Red on `main`, green after:** a fake agent call that leaves a `setsid nohup` child appending to an untracked worktree file, then exits 0. The child is gone before the call's write check. The write check charges the writes to that call's agent, and the next agent's call sees none. This is run 297a69b2 in small.
- **Red on `main`, green after:** the same, for each of these:
  - a double-forked child with its parent gone
  - a child in a new process group
  - a child started with `env -i`
  - a child that renamed its `comm`

  Each is gone after a clean exit, after an error, and after a stop. The fourth try's item 7 says which are red on `main` after a stop.
- **Red on `main`, green after:** a leftover the sweep can't end stops the run before the next agent starts, and the message names its pid and `comm`. A fake that leaves one process alive after the kill stands in for OpenShell's refusal.
- **Stays green:** a process started before the agent call, such as one `worktree_setup` leaves, is still alive after the sweep. The obs relay's stop reports up and down as it does now.
- **Red on `main`, green after:** with a planted `setsid`, `node`, `git`, `tar`, `pkill` and `bash` earlier on the VM's `PATH`, each marking when it runs, a fake run's VM commands, the relay's start and an agent start run none of them. `tests/test_sandbox_remote.py`'s `planted` fixture already does this for the agent start; widen it.
- **Red on `main`, green after:** a fake VM whose only `bash` under `SYSTEM_PATH` isn't root's fails at `open` with `bins_fix`, and nothing runs in it.
- **Stays green:** an agent's command still finds a tool that `worktree_setup` put outside the system folders on the `PATH` it was given, such as `~/.local/bin`.
- **Stays green:** the OpenShell image tag and the Containerfile are byte for byte what `main` gives.
- **Every existing test passes.**

## Running the tests

Run `tests/test_sandbox_remote.py`, `tests/test_sandbox_openshell.py`, `tests/test_agent_cc.py`, `tests/test_agent_pi.py`, `tests/test_verify_fresh_vm.py` and `tests/test_sandbox.py`, and the tests of any file the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

The builder runs under agentsh, which blocks `unshare`, so the PID-namespace tests are `host_only` and only verify's host suite runs them. Every other part of each such test has to run under agentsh too. Put the namespace in a fixture, and keep the test's own setup, its fake VM's file copies and its asserts runnable outside it, so a mistake in them fails where the builder can see it. Inside the namespace, `--map-root-user` maps only root, so a file copy that keeps owners (`tar` without `--no-same-owner`, `cp -p`, `rsync -o`) fails there. Run 0cd7b8a3's first try stopped at three suite runs on exactly that, with tests the builder never saw run. The branch's sweep tests now pass on the host, so copy how their fixture does it.

## Out of scope

- Local mode (`sandbox: none`): a local agent's leftovers and `PATH` are local-mode limits (decision 14).
- Processes a repo's own commands start: quality checks, plan checks and `worktree_setup`. These are not agent calls. The verify VM is fresh and deleted after.
- E2B's SDK shell reading each command line, and a `CLAUDE_CODE_PATH` or `PI_PATH` whose file name isn't `claude` or `pi`. The first needs an E2B run to settle. The second is the engineer's own setting.
- The rest of the settings-check row, apart from the write after the compare that the sweep closes for leftovers.
- `sudo` on Vercel and E2B rewriting the root-owned files. That's its own row.
- Code an agent injects into the obs relay's `node`, and a leftover that kills every new process, the sweep's shell included. Both are old holes with their own rows.
