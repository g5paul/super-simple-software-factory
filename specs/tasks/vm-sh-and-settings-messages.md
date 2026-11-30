# Start SSSF's own VM shells by fixed path, and make the settings stop messages name real paths

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. It changes `sandbox_remote.py` and `agent_cc.py`, which are guard code, so it goes through the guard chain. The code is in `.claude/skills/sssf/templates/adws/adw_modules/`:
- `sandbox_remote.py`: `VM_SH` (line 84), `Remote.close` (1080, its patch at 1101), `Remote.run` (1170), `_must` (1741), and every other place SSSF starts `"sh"` in a VM.
- `agent_cc.py`: `_plan` and the `@config/` and `@home/` markers (lines 288-309, 399), the set-up stop in `snapshot_settings`, and the stop messages in `check_settings`.

The tests are in `.claude/skills/sssf/tests/test_sandbox_remote.py` (or wherever `Remote`'s argv is tested), `test_agent_cc.py` and `test_trial.py`.

It closes `docs/open.md`'s P3 row that starts "In a VM, `Remote.close` runs `git add -A && git diff --cached --binary HEAD` through a bare `sh`", and two message faults a project session found on a real OpenShell run on 2026-11-30.

## What's wrong

1. **SSSF starts a bare `sh` in a VM in many places.** `VM_SH = "/bin/sh"` exists so that no `sh` on the VM's `PATH` runs first, and the start wrapper, the path resolver, the owner check and the settings read use it. Most other starts pass `"sh"` and get whatever `PATH` finds. An agent can't change a VM's `PATH` for SSSF's own calls, but it can plant an `sh` in a folder on that `PATH` if one is writable. That `sh` would then run as SSSF, with sudo where the call has it. The calls that start a bare `sh` include:
   - `Remote.close`'s patch (1101), which builds `sandbox-uncommitted.patch` and could be forged or emptied;
   - `Remote.run` with `shell=True` (1176);
   - the obs relay start (1253) and stop (1274);
   - the folder set-up under sudo (1069 and 1373);
   - the bundle and handoff transfers (1407, 1450 and 1531);
   - the checkout check (1621);
   - the probes (648, 705, 965, 977, 1379 and 1699).

   `"sh"` as `$0` after `-c` is only a name, and stays.
2. **The home settings stop prints an internal marker.** A run whose set-up wrote `~/.claude/settings.json` in the VM stopped with "the user settings @config/settings.json appeared in the VM while worktree_setup ran". `@config/` is `agent_cc`'s marker for the VM's config dir, resolved inside the VM script. The engineer can't find that path. `check_settings`'s messages print the same markers for a VM home file that changes between calls.
3. **The set-up stop says "on a resume" on every launch.** Both set-up stops say a set-up command wrote the file "running the run branch's code (on a resume that includes earlier agents' commits)". On a first launch the branch is the engineer's launch branch, so that clause misleads.

## The change

1. **Start every SSSF `sh` in a VM with `VM_SH`.** Replace the program name `"sh"` with `VM_SH` in each call that starts a shell in a VM, in `sandbox_remote.py` and anywhere else under `adw_modules/`. If a call must find `sh` through `PATH`, the spec names it and says why, and it stays recorded as open. List each call in the spec with its line and what it does. Change no command text, cwd, env, sudo or timeout.
2. **Name real paths in the settings messages.** A message about a VM home file names the path an engineer would look for, such as `~/.claude/settings.json` (in the VM) or the `env` keys of `~/.claude.json` (in the VM). It never names `@config/` or `@home/`. This covers the set-up stop and every `check_settings` message. The markers stay as the read script's input. Say how the display name is made, and that it matches where the VM's Claude Code reads the file (`Remote._env` passes only `SSSF_` and `OBS_` keys, so the VM's config dir is `~/.claude` unless the spec shows otherwise).
3. **Say "resume" only on a resume.** The set-up stop's clause about earlier agents' commits appears on a resumed launch only. A first launch's message says set-up ran the launch branch's code. `session.ensure` knows which it is; pass that rather than guessing from the snapshot file.
4. **Docs.** `docs/open.md`'s P3 row goes. config.md's "Still open" drops the bare `sh` items this closes and keeps any the spec leaves open. `bash` found through `PATH` by `sssf_refuse.py`, and the relay's `setsid` and `node`, stay as they are unless the spec shows a call here covers them.

## The bar

- **Red on `main`, green after,** through VM stand-ins as the existing tests build them:
  - `Remote.close`'s patch call, `Remote.run` with `shell=True`, the relay start and stop, and each other changed call starts `VM_SH`, not `"sh"`. One test that walks every `run_process` or `_must` call `Remote` makes in a stand-in run and fails on a bare `"sh"` program is better than one test per line.
  - A VM run whose set-up writes `~/.claude/settings.json` stops with a message naming `~/.claude/settings.json`, with no `@config` or `@home` in it.
  - The same stop on a first launch doesn't mention a resume or earlier agents' commits; on a resume it does.
  - A `check_settings` stop for a VM home file changed between calls names the real path.
- **The snapshot check's bar still holds.** Its tests pass, 8d0e6903's and 2630c195's included: a set-up write to a clone or home file stops the launch with no snapshot written, a change between calls stops the run, a FIFO or `/dev/zero` symlink stops it, `remote-settings.json` doesn't, and a repo `.env` naming `CLAUDE_CONFIG_DIR` doesn't.
- **A real run is unchanged.** Apart from the shell's path, every command, cwd, env, sudo and timeout is as on `main`. Sign-in, model, tools, effort, budget, the secret-file denies and the refusal prefix are as on `main`.
- **Nothing an agent may do changes,** apart from what this closes. The agents' prompts and rules are as on `main`.
- **Every existing test passes on the host.**

## Running the tests

The planner and the builder run under agentsh on the host, so they can't start a VM. Use stand-ins. Run only the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify. Don't start a real `claude -p` agent call from a test: it signs in and bills. Don't read or print the engineer's real `~/.claude/settings.json` or `~/.claude.json`; use a stand-in home.

## For the engineer

After the merge, in sssf-sandbox with `sandbox: openshell`:
1. A first-launch run whose `worktree_setup` writes `~/.claude/settings.json` stops, and the message names `~/.claude/settings.json` with no mention of a resume.
2. One ordinary run goes through. Check that its `sandbox-uncommitted.patch` behaviour is unchanged when an agent leaves uncommitted work.

## Out of scope

- `bash` found through `PATH` by `sssf_refuse.py`, and a `CLAUDE_CODE_PATH` or `PI_PATH` started by its bare name.
- Which folders on a VM's `PATH` an agent can write. This change makes that matter less, not more.
- `sudo` on Vercel and E2B, and managed settings.
- The settings check's other open gaps: leftover processes, unwatched home files, an empty `CLAUDE_CONFIG_DIR`, a `.claude.json` over 8 MiB, a file committed with `git add -f`.
- The text guard. Its patches are frozen.
