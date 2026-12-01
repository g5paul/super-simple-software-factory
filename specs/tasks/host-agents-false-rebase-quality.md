# Under host_agents: false, refuse `just rebase`, and `just quality` on a run's code

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The code is in `.claude/skills/sssf/templates/adws/`: `adw_quality.py`, `adw_worktree.py`, and `adw_modules/session.py` (`host_agents`, `ensure`) and `adw_modules/worktree.py` (`rebase`, `_rebase`). None of these is a guard module, but the change decides what agent-written code may run on the host, so it goes through the guard chain.

The engineer decided this on 2026-11-30, from two P2 rows in `docs/open.md`: "Under `host_agents: false`, `just rebase` runs agent-written code on the host" and "Under `host_agents: false`, `just quality` run on a run's branch or worktree runs agent-written code".

## What's wrong

`host_agents: false` in repo.yaml keeps every agent in a VM. Two recipes still run an agent's code on the host:

1. **`just rebase <adw_id>`** moves a run's branch onto its launch branch, then runs repo.yaml's `worktree_setup` and the repo's quality checks in the worktree, on this machine. That code is the agent's. The recipes run with whatever the justfile loads, `.env` included under `set dotenv-load`.
2. **`just quality`** run in a run's worktree, or in a checkout on a run's branch, runs the repo's checks on the agent's code on the host. `adw_quality.py` calls `session.ensure(..., agentless=True)`, which skips the `host_agents` check because no agent runs. The code it checks is still the agent's.

Neither one involves an agent, but both run agent-written code on the host. The run's own verify already runs in a VM.

## The change

1. **`just rebase` is refused under `host_agents: false`.** Refuse before any git change, any `worktree_setup` and any check. Say why, and what to do instead: review the run's diff, then merge with `just merge`, or discard and rerun from the moved launch branch. Name `host_agents: true` in repo.yaml as the engineer's call, in the words `session.host_agents` already uses. No project with `host_agents: false` has rebased a run (checked 2026-11-30), so this costs little.
2. **`just quality` is refused on a run's code under `host_agents: false`.** Refuse it when its folder is a run's worktree (any recorded worktree, or a folder under SSSF's worktree root), when HEAD is on a run's branch (`sssf/<adw_id>`), or when `--adw-id` names a worktree run. Refuse it before any check runs. `just quality` in the main checkout on the engineer's own branch still runs. Decide in the spec how "a run's branch" is recognised, and whether a detached HEAD at a run's commit counts. Say why.
3. **The quality step inside a chain is unchanged.** A chain's own quality phase runs in its VM, or on the host only where `host_agents: true` allows it. Make sure the new check can't refuse that path.
4. **Docs.** `references/config.md`'s `host_agents` entry names both refusals. Drop the sentence that says `just rebase` runs agent code on the host under `host_agents: false`, if one is there.

## The bar

- **Red on `main`, green after:** under `host_agents: false`, `just rebase <adw_id>` on a recorded worktree run refuses, and its branch, worktree and launch branch are byte for byte as before. A stand-in `worktree_setup` command that writes a marker file never runs.
- **Red on `main`, green after:** under `host_agents: false`, `adw_quality.py` refuses in a run's worktree, on a run's branch, and with `--adw-id` naming a worktree run. A stand-in check that writes a marker never runs.
- **Under `host_agents: false`, `adw_quality.py` in the main checkout on a non-run branch** runs as on `main`.
- **Under `host_agents: true`**, both run exactly as on `main`.
- **A chain's quality phase** under `host_agents: false` with `--sandbox openshell` runs as on `main`. Show it with the existing tests, or a new one that doesn't need a real VM.
- **Every existing test passes.**

## Running the tests

Run only the test files for `adw_worktree`, `adw_quality` and `session` that the change touches (start with `tests/test_worktree.py` and `tests/test_session_files.py`), from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- Running quality or rebase in a VM. That is a new mechanism; if the engineer wants it later, it's a separate request.
- `just merge`, which runs no checks.
- `just export`'s hooks, and the files uv reads from a run's commit. The guard brief `specs/tasks/agent-commits-python-config.md` covers them.
