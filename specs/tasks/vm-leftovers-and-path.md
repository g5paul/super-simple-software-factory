# A VM's leftover agent processes end with the call, and SSSF finds its own programs under the system folders

Run it with `just guard-change specs/tasks/vm-leftovers-and-path.md --worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. It takes two P1 rows of `docs/open.md`: the one that starts "An agent's processes can outlive its call in a VM" and the one that starts "In a VM, `bash` is found through `PATH`". The code is `templates/adws/adw_modules/sandbox_remote.py`, `sandbox_openshell.py`, `agent_cc.py`, `agent_pi.py`, `plan_checks.py` and `obs_relay.py`. Several are guard code, so the change goes through the guard chain.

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
   - The sweep replaces the session-id `pkill` in `RemoteProcess.stop_tree` for agent calls, rather than adding a second kill path beside it. Under `sandbox: none` nothing changes: local mode's process limits are out of scope.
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

**What counts as red on `main`.** A test is red on `main` only when it fails at its own behavioural assert: the child is still alive, a marker was written, `open` didn't raise with `bins_fix`, or the argv still holds `pkill -s`. A failure on a name `main` lacks (`AttributeError`, `ImportError`, a missing fixture) doesn't count. So the tests and their fakes reach every name the change adds in a way `main`'s modules also load, such as `getattr(sandbox_remote, "_SWEEP", None)` or `pytest.raises(getattr(sandbox_remote, "LeftoverSurvived", sandbox_remote.SandboxFailed))`. To run the new tests against `main`, copy `main`'s `templates/adws/adw_modules` into a temp folder and put it first on the import path, ahead of the one `tests/conftest.py` inserts (for example with a `conftest.py` beside the copied test file, or `PYTHONPATH` plus a guard in `conftest.py` that keeps an earlier entry). Show it once for the tests that run under agentsh, quoting each failing assert line. The `host_only` ones are left to the bypass-reviewer, which runs base and head on the host.

- **Red on `main`, green after:** a fake agent call that leaves a `setsid nohup` child appending to an untracked worktree file, then exits 0. The child is gone before the call's write check. The write check charges the writes to that call's agent, and the next agent's call sees none. This is run 297a69b2 in small.
- **Red on `main`, green after:** the same, for each of these:
  - a double-forked child with its parent gone
  - a child in a new process group
  - a child started with `env -i`
  - a child that renamed its `comm`

  Each is gone after a clean exit, after an error, and after a stop.
- **Red on `main`, green after:** a leftover the sweep can't end stops the run before the next agent starts, and the message names its pid and `comm`. A fake that leaves one process alive after the kill stands in for OpenShell's refusal.
- **Stays green:** a process started before the agent call, such as one `worktree_setup` leaves, is still alive after the sweep. The obs relay's stop reports up and down as it does now.
- **Red on `main`, green after:** with a planted `setsid`, `node`, `git`, `tar`, `pkill` and `bash` earlier on the VM's `PATH`, each marking when it runs, a fake run's VM commands, the relay's start and an agent start run none of them. `tests/test_sandbox_remote.py`'s `planted` fixture already does this for the agent start; widen it.
- **Red on `main`, green after:** a fake VM whose only `bash` under `SYSTEM_PATH` isn't root's fails at `open` with `bins_fix`, and nothing runs in it.
- **Stays green:** an agent's command still finds a tool that `worktree_setup` put outside the system folders on the `PATH` it was given, such as `~/.local/bin`.
- **Stays green:** the OpenShell image tag and the Containerfile are byte for byte what `main` gives.
- **Every existing test passes.**

## Running the tests

Run `tests/test_sandbox_remote.py`, `tests/test_sandbox_openshell.py`, `tests/test_agent_cc.py`, `tests/test_agent_pi.py`, `tests/test_verify_fresh_vm.py` and `tests/test_sandbox.py`, and the tests of any file the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

The builder runs under agentsh, which blocks `unshare`, so the PID-namespace tests are `host_only` and only verify's host suite runs them. Every other part of each such test has to run under agentsh too. Put the namespace in a fixture, and keep the test's own setup, its fake VM's file copies and its asserts runnable outside it, so a mistake in them fails where the builder can see it. Inside the namespace, `--map-root-user` maps only root, so a file copy that keeps owners (`tar` without `--no-same-owner`, `cp -p`, `rsync -o`) fails there. Run 0cd7b8a3's first try stopped at three suite runs on exactly that, with tests the builder never saw run. Its worktree holds that code, and the sweep tests pass on the host with its last fix. Start from there.

## Out of scope

- Local mode (`sandbox: none`): a local agent's leftovers and `PATH` are local-mode limits (decision 14).
- Processes a repo's own commands start: quality checks, plan checks and `worktree_setup`. These are not agent calls. The verify VM is fresh and deleted after.
- E2B's SDK shell reading each command line, and a `CLAUDE_CODE_PATH` or `PI_PATH` whose file name isn't `claude` or `pi`. The first needs an E2B run to settle. The second is the engineer's own setting.
- The rest of the settings-check row, apart from the write after the compare that the sweep closes for leftovers.
- `sudo` on Vercel and E2B rewriting the root-owned files. That's its own row.
