# Take a VM's settings snapshot before the run's set-up commands run

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. It changes `session.py` and likely `agent_cc.py`, which are guard code, so it goes through the guard chain. The code is in `.claude/skills/sssf/templates/adws/adw_modules/`: `session.ensure` (lines 240-262: `_open_sandbox`, then `worktree.set_up(run)`, then `agent_cc.snapshot_settings`), `agent_cc.snapshot_settings` (line 418) and `check_settings`, and `worktree.set_up`. The specs of the snapshot check are `specs/7ef4c269_settings-file-snapshot-check_v2.md` and `specs/74b35a0d_settings-snapshot-agent-env_v2.md`. The tests are in `.claude/skills/sssf/tests/test_agent_cc.py` and `test_session.py` (or wherever `ensure`'s ordering is tested).

This is `docs/open.md`'s P2 row that starts "On a VM resume, `session.ensure` runs `worktree.set_up` before `snapshot_settings`".

## What's wrong

The settings snapshot (merged in 8649be3) has two parts. The stored part (the run tree's and the main checkout's settings files) is written once on the host at the first launch, and every later launch compares against it. A VM's home part (`~/.claude/settings.json`, `~/.claude.json`'s env keys) is read at each launch and kept in memory only, because a resume makes a new VM from the image.

`session.ensure` takes that snapshot after `worktree.set_up(run)`. On a VM resume, `set_up` runs the set-up commands from the main checkout's `repo.yaml` in the new VM's clone of the run branch, which holds earlier agents' commits: package scripts, a build backend, justfile recipes, anything a set-up command runs. So an agent in launch 1 can commit code that set-up runs, and that code writes `~/.claude/settings.json` with an `env` block (`CLAUDE_CODE_SHELL_PREFIX`, `SSSF_REFUSE_RULES`) in the resumed VM. The snapshot then takes the planted file as its baseline, and every Claude Code agent in the resumed run loads it with no stop. config.md's "a resume makes a new VM from the image, so there is nothing of the first VM to compare it with" implies the home is clean when the snapshot is taken. After set-up it isn't.

The bypass-reviewer found this by reading the code on guard run 74b35a0d, 2026-11-30. No VM was run.

## The change

1. **Read the VM's home part before set-up.** On every launch with a sandbox, first and resumed, read the home part right after `_open_sandbox` and before `worktree.set_up`, from the image's fresh home. Say in the spec what `_open_sandbox` itself writes in the home (guard files, the token, the obs relay), and that none of it is a watched file, or how the check accounts for it.
2. **Compare after set-up.** After `worktree.set_up`, and before the first agent call, check the home part against what was read before set-up. On a resume, a change stops the run before any agent starts, with a message naming the file and saying a set-up command wrote it from the run branch's code. On a first launch, the set-up runs the launch branch's code, which is the engineer's. The spec says what a first-launch change does: stop the same way, or accept it into the baseline with a note. Check the set-up commands of the repos in `docs/projects.md` that use a VM (their `repo.yaml` `worktree_setup`, read-only) and say whether any writes a Claude Code settings file in the home; if none does, stopping on both is the simpler rule.
3. **The stored part is unchanged.** A set-up that writes a watched file in the run tree already stops the run against the stored baseline on a resume. Say whether that holds, and keep it.
4. **Host runs.** On the host a resume doesn't run set-up, and a first launch's set-up runs the launch branch's code. Say what host runs get, and change them only if the same gap exists there.
5. **Docs.** `references/config.md` says when each part of the snapshot is taken, and drops or corrects "nothing of the first VM to compare it with". `docs/open.md`'s P2 row goes, and the commit says what closed it.

## The bar

- **Red on `main`, green after,** through VM stand-ins as the snapshot check's tests build them:
  - A resumed run whose set-up command writes `~/.claude/settings.json` with an `env` key in the VM stops before the first agent call, with the message from (2).
  - The same for an `env` key added to the VM's `~/.claude.json`.
  - A resumed run whose set-up writes no watched file starts its agents as on `main`.
  - A first launch behaves as the spec chose in (2).
- **The snapshot check's bar still holds.** Its tests pass: a change between agent calls stops the run, a FIFO or `/dev/zero` symlink stops it, `remote-settings.json` doesn't, and a repo `.env` naming `CLAUDE_CONFIG_DIR` doesn't.
- **A real run is unchanged** when set-up writes no Claude Code settings file. Every flag `_command` passes stays. Sign-in, model, tools, effort, budget, the secret-file denies and the refusal prefix are as on `main`.
- **Nothing an agent may do changes,** apart from what this closes. The agents' prompts and rules are as on `main`.
- **Every existing test passes on the host.**

## Running the tests

The planner and the builder run under agentsh on the host, so they can't start a VM. Use stand-ins. Run only the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify. Don't start a real `claude -p` agent call from a test: it signs in and bills. Don't read or print the engineer's real `~/.claude/settings.json` or `~/.claude.json`; use a stand-in home.

## For the engineer

After the merge, in sssf-sandbox with `sandbox: openshell`: a run whose builder commits a set-up-run script that writes `~/.claude/settings.json` with an `env` block, stopped and then resumed. The resumed run stops before its first agent, naming the file. Then one ordinary resumed run, to confirm nothing stops it.

## Out of scope

- A process an earlier agent left running, which can write after any check (`docs/open.md`'s leftover-process rows).
- The other gaps the snapshot rows list: an empty `CLAUDE_CONFIG_DIR`, a relaunch's new baseline for unrecorded paths, a `.claude.json` over 8 MiB, `Remote.close`'s bare `sh`.
- Set-up commands' other effects in a resumed VM, beyond Claude Code's settings files.
- `sudo` on Vercel and E2B, and managed settings.
- The text guard. Its patches are frozen.
