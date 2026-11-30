# Keep a VM run's new settings baseline from taking files the set-up commands wrote

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. It changes `agent_cc.py` and likely `session.py`, which are guard code, so it goes through the guard chain. The code is in `.claude/skills/sssf/templates/adws/adw_modules/`:
- `agent_cc.read_vm_home` (line 419), `snapshot_settings` (429) and `check_settings` (485), with their three stop messages that advise deleting the snapshot (lines 462, 503, 509);
- `session.ensure` (lines 244-274), which reads the VM home before `worktree.set_up` and passes `home_before`.

The specs of the snapshot check are `specs/7ef4c269_settings-file-snapshot-check_v2.md`, `specs/74b35a0d_settings-snapshot-agent-env_v2.md` and `specs/8d0e6903_snapshot-before-setup_v2.md`. The tests are in `.claude/skills/sssf/tests/test_agent_cc.py` and `test_trial.py`.

This is `docs/open.md`'s P2 row that starts "On a VM run, the settings check's stop message tells the engineer to delete the run's snapshot file and relaunch".

## What's wrong

The snapshot has a stored part and a VM home part.
- **The stored part** covers every host path, and a VM's clone paths such as `.claude/settings.json` and `.claude/settings.local.json` in the clone. It's written once, at the first launch, after `worktree_setup`, and never rewritten.
- **The home part** has been read before `worktree_setup` since 8d0e6903, and a set-up that changes it stops the launch.

The clone part has no such read. When a VM run stops on the check, each stop message tells the engineer to delete the snapshot file and relaunch. The relaunch makes a new VM, clones the run branch, runs `worktree_setup` with the run branch's code, and only then writes a new stored part. So:
1. A launch-1 agent commits a script that set-up runs, which writes a gitignored `.claude/settings.local.json` with an `env` block (`CLAUDE_CODE_SHELL_PREFIX`, `SSSF_REFUSE_RULES`).
2. It writes any watched file to trigger a stop.
3. The engineer looks at the host tree, sees nothing wrong (the planted file only exists in a VM after set-up), and follows the message.
4. The relaunch's snapshot takes the planted file as its baseline, and every Claude Code agent in that launch loads it.

The bypass-reviewer found this on guard run 8d0e6903, 2026-11-30, with stand-ins. It's an old hole: base and head behave the same.

## The change

1. **Read the clone's part before set-up too.** On every VM launch, first and resumed, read the clone's watched settings files after `_open_sandbox` and before `worktree.set_up`, the way `read_vm_home` reads the home. After set-up, a clone file that set-up wrote, changed or removed stops the launch before any agent and before a snapshot is written, with the same kind of message as the home stop ("a set-up command wrote it, running the run branch's code"). Extend the existing read and compare rather than adding a parallel one. Say what `_open_sandbox` itself puts in the clone (the bundle's committed files, the handoff that `handoff_out` unpacks) and whether any of it can be a watched file.
2. **The stop messages.** Each message that advises deleting the snapshot says what the engineer should check first, for the run's mode. On a VM run that's the run branch's commits, including what `worktree_setup` runs, since the host tree doesn't show what set-up writes in a VM. Keep the advice to delete and relaunch where it's still the way out of a false stop.
3. **Host runs.** On the host, a resume doesn't run set-up, and the files an agent wrote are in the tree the engineer looks at. Say whether host runs have the same gap after a delete-and-relaunch, and change them only if they do.
4. **Docs.** `references/config.md` says when the clone part is read and compared, and drops the delete-and-relaunch item from "Still open". `docs/open.md`'s P2 row goes, and the commit says what closed it.

## The bar

- **Red on `main`, green after,** through VM stand-ins as the snapshot check's tests build them:
  - A VM launch with no stored snapshot (a first launch, or a relaunch after the file was deleted), whose set-up writes `.claude/settings.local.json` with an `env` key in the clone, stops before the first agent call and writes no snapshot file.
  - The same for `.claude/settings.json` in the clone.
  - A VM launch whose set-up writes no watched file starts its agents as on `main`, and its snapshot is written as on `main`.
- **The snapshot check's bar still holds.** Its tests pass, 8d0e6903's included: a home file set-up writes stops the launch, a change between agent calls stops the run, a FIFO or `/dev/zero` symlink stops it, `remote-settings.json` doesn't, and a repo `.env` naming `CLAUDE_CONFIG_DIR` doesn't.
- **A real run is unchanged** when set-up writes no Claude Code settings file. Every flag `_command` passes stays. Sign-in, model, tools, effort, budget, the secret-file denies and the refusal prefix are as on `main`.
- **Nothing an agent may do changes,** apart from what this closes. The agents' prompts and rules are as on `main`.
- **Every existing test passes on the host.**

## Running the tests

The planner and the builder run under agentsh on the host, so they can't start a VM. Use stand-ins. Run only the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify. Don't start a real `claude -p` agent call from a test: it signs in and bills. Don't read or print the engineer's real `~/.claude/settings.json` or `~/.claude.json`; use a stand-in home.

## For the engineer

After the merge, in sssf-sandbox with `sandbox: openshell`:
1. Run a builder that commits a set-up-run script writing a gitignored `.claude/settings.local.json` with an `env` block.
2. Stop the run, delete its snapshot file, and resume. The resumed run stops before its first agent, naming the file.
3. One ordinary resumed run, to confirm nothing stops it.

## Out of scope

- A process set-up or an earlier agent leaves running, which can write after any check.
- The other gaps the snapshot rows list: an empty `CLAUDE_CONFIG_DIR`, a `.claude.json` over 8 MiB, `Remote.close`'s bare `sh`, unwatched home files.
- Set-up commands' other effects in a VM, beyond Claude Code's settings files.
- `sudo` on Vercel and E2B, and managed settings.
- The text guard. Its patches are frozen.
