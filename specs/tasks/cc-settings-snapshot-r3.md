# Fix the settings snapshot's `.env` stop, its VM shell, and what its docs claim

Run it with `--worktree --base 64f542b`, on the hub's own config, from the branch `guard/cc-settings-snapshot-r3`. That branch is cut from `guard/cc-settings-snapshot` (head 8bd8678), guard run 7ef4c269's work. That run stopped after round one's fix, on a module-level constant, and hasn't merged. This run builds on it, and the two merge together. The baseline is `main` at 64f542b, before either run, so the review judges both at once. The code is in `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`: `snapshot_settings` (line 415), `check_settings` (453) and `_read_vm` (368). 7ef4c269's spec is `specs/7ef4c269_settings-file-snapshot-check_v2.md`. Start from it and check it against the code.

This comes from the bypass-reviewer's report on 8bd8678, 2026-11-29. It found no bypass. It found one false positive that stops ordinary runs, one gap in the new check, and docs that claim more than the check gives.

## What's wrong

1. **A repo whose `.env` sets `CLAUDE_CONFIG_DIR` stops every run (false positive, Medium).** `snapshot_settings` plans its paths with `operator_env()` on the host (`env = operator_env() if tree is sandbox.LOCAL else child_env()`), which still holds the `.env` key. `check_settings` plans with the agent's environment, where `agent_env` has dropped it. The agent's Claude Code really uses `~/.claude`, so the check's paths are right and the snapshot's are wrong. The first Claude Code call raises `SettingsChanged` ("the user settings … is not in the run's settings snapshot … Delete <snapshot> and relaunch"), and a relaunch gets the same, so the advice never helps. The reviewer reproduced it with head's code and no agent: `utils.DOTENV_KEYS={"CLAUDE_CONFIG_DIR"}`, the variable set, then `snapshot_settings` and `check_settings`.
2. **The VM read starts a bare `sh` (Low to Medium).** `_read_vm` runs `tree.run(["sh", "-c", _VM_SCRIPT, ...])`. If the name is found through the VM's `PATH`, an `sh` planted in a folder ahead of `/bin` can print the stored answers, and the check passes while the VM's settings carry a hostile `env`. Run fe7d1dba starts `/bin/sh` (`sandbox_remote.VM_SH`) for this reason. Check whether `tree.run` already resolves a bare `sh` to `VM_SH`; if not, `_read_vm` uses `VM_SH`.
3. **The docs claim more than the check gives.** The reviewer found, by reading the code, that a process an earlier agent left running can write `.claude/settings.local.json` after the check and before `claude` reads it, then restore it. On a normal end of a call `agent_cc.run` stops no processes, and `stop_tree`'s walk on an abnormal exit is escaped by a `setsid` double fork on the host and by a new session in a VM. config.md's "Still open" names this, but its paragraph "Settings files are checked" (line 830) reads as broader protection. Head also drops `~/.claude/` from the "startup files in the agents' home" item, though the Bash tool sources the shell snapshot under the config dir, and the check watches only `settings.json` and the `env` keys there.

## The change

1. **Plan the snapshot with the agent's environment.** `snapshot_settings` plans its paths from the same environment `check_settings` plans from, the one the agent's Claude Code gets, on the host and in every VM. An untouched run never stops, whatever the repo's `.env` holds.
2. **Start the VM read with `VM_SH`,** unless the spec shows `tree.run` already resolves it there. Say whether other bare `sh` calls remain in `sandbox_remote.py` (lines 1176 and 1253 look like ones), and record each as open in config.md. Fixing them is not this run's work.
3. **Docs.**
   - In config.md, the "Settings files are checked" paragraph says the check catches a change made by an agent's own calls, and that a process an earlier agent left running can still write after the check, in each mode. Say there whether agentsh ends a session's processes when SSSF closes the session, if the code or agentsh's docs show it; if not, say it's unverified.
   - Put `~/.claude/` back in the startup-files open item, naming the shell snapshot.
   - `docs/open.md` gets a row for the leftover-process gap, if no row covers it yet. Its fix is a separate change.

## The bar

- **Red on 8bd8678, green after,** through stand-ins as 7ef4c269's tests build them:
  - A repo `.env` holding `CLAUDE_CONFIG_DIR`, not passed by `agent_env`: `snapshot_settings` then `check_settings`, with no file written, doesn't stop the run, and a write to the user settings file the agent's Claude Code really reads still does.
  - The VM read's argv starts with `VM_SH` (or the test shows `tree.run` resolves it there).
- **7ef4c269's bar still holds.** Its tests pass, round one's fixes included: a FIFO or `/dev/zero` symlink stops the run, `remote-settings.json` doesn't.
- **A real run is unchanged.** Every flag `_command` passes stays. Sign-in, model, tools, effort, budget, the secret-file denies and the refusal prefix are as on 64f542b.
- **Nothing an agent may do changes,** apart from what 7ef4c269 closes. The agents' prompts and rules are as on 64f542b.
- **Every existing test passes on the host.** The bypass-reviewer couldn't finish the full suite on 8bd8678, so verify runs it whole.

## Running the tests

The planner and the builder run under agentsh on the host, so they can't start a VM. Use stand-ins. Run only the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify. Don't start a real `claude -p` agent call from a test: it signs in and bills. Don't read or print the engineer's real `~/.claude/settings.json` or `~/.claude.json`; use a stand-in home.

## For the engineer

After the merge, in a scratch run: an agent that writes a gitignored `.claude/settings.local.json` with an `env` block stops the run before the next agent, and the same with an `env` key in the run's `claude-config/.claude.json` under agentsh. Then one ordinary hub or sssf-sandbox run, to confirm nothing stops it.

## Out of scope

- Stopping an agent's leftover processes. This run records it.
- The other bare `sh` calls in `sandbox_remote.py`, beyond recording them.
- The `.claude-*-oauth.json` names and `remote-settings.json`, already recorded as open.
- `sudo` on Vercel and E2B, and managed settings.
- The text guard. Its patches are frozen.
