# `just merge` and `just rebase` wait for a recheck, and a recheck is decided under the launch lock

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The code is in `.claude/skills/sssf/templates/adws/`: `adw_modules/session.py` (`ensure`, `_refuse_live_recheck`), `adw_modules/worktree.py` (`merge`, `rebase`, `live_runs`), `adw_modules/tracer.py`, and `adw_quality.py`. Tests: `tests/test_quality_recheck.py` and the files the change touches. It decides which runs `just merge` accepts, so it goes through the guard chain.

## What's wrong

Spec d0a3fe05 made a `just quality --adw-id <id>` recheck leave the run's status alone. The bypass-reviewer on it found three things:

1. **Merge and rebase during a recheck.** On base, a recheck set the run to `running`, so `just merge` and `just rebase` refused while it ran. Now the status stays `success`, and both check only the status. `just merge` during a recheck lands the run and removes the worktree the recheck is using; the recheck then fails, and nothing comes back from its VM. `just rebase` (under `host_agents: true`) moves the branch under the recheck, so its result covers mixed code.
2. **The recheck test runs before the launch lock.** `ensure` decides `recheck` (an agentless launch naming a run with a `sessions` row) before it takes the launch lock, and doesn't decide it again under the lock. A `just quality --adw-id X` that starts before chain X has written its row counts as an ordinary run. If chain X then fails, the quality run's ordinary finish sets the status to `success`, and `just merge` lands it. Its finish also ends the chain's process rows, so `live_runs` drops the chain while it is still running. Base has the same race.
3. **A live run with no worktree isn't refused.** `live_runs` counts only worktree runs, so a recheck of a live plain run goes ahead. Its status is left alone, but `config.md` promised the refusal.

## The change

1. **`just merge` and `just rebase` refuse while a recheck of the run is live,** before any git change, with a message naming the run and saying to wait for the recheck or stop it. Decide in the spec how a live recheck is recognised (its process row, a live pid, an open `quality_recheck` event), and make a dead recheck's leftovers not block a merge forever. `just kill <id>` must be able to clear them.
2. **The recheck decision is made again under the launch lock,** from the trace as it is then. An agentless launch whose `--adw-id` names a run that exists, or comes to exist before the lock is taken, is a recheck: it never writes the run's status or ends its process rows. An agentless `--adw-id` naming no run in the trace either starts a new run of that id, as on `main`, or is refused. Choose one, say why in the spec, and make sure a chain that starts later with the same id can't have its status written by the quality run.
3. **A recheck of any live run is refused,** worktree or not, using the same test as the chain's own liveness.
4. **Docs.** `references/config.md` drops the "For now ..." sentence after "a recheck of a worktree run that is still going is refused: wait for it or `just kill` it." and says merge and rebase wait for a recheck. The P2 row in `docs/open.md` that starts "A `just quality --adw-id` recheck no longer marks the run `running`" goes.

## The bar

- **Red on `main`, green after:** a successful worktree run; a recheck of it is running (live process row); `worktree.merge` refuses and the worktree and branch are unchanged. The same for `worktree.rebase` under `host_agents: true`. After the recheck ends, merge works.
- **Red on `main`, green after:** a recheck that died leaving its row open doesn't block merge after `just kill <id>`, or doesn't block it at all. Pin whichever the spec chooses.
- **Red on `main`, green after:** the race. `adw_quality --adw-id X` passes its first check while no row for X exists; chain X then writes its row and records `fail` before the quality run finishes; X's status ends `fail`, and `just merge X` refuses. Drive the ordering with the test rig (a hook or a held lock), not with sleeps.
- **Red on `main`, green after:** a recheck of a live run with no worktree is refused, and the run's status and process rows are unchanged.
- **Unchanged:** everything `tests/test_quality_recheck.py` pins, a chain's own status, `just merge` on a run with no recheck, and `just quality` with no `--adw-id`.
- **Every existing test passes.**

## Running the tests

Run only `tests/test_quality_recheck.py`, `tests/test_host_code.py`, `tests/test_host_agents.py` and the tests of the files the change touches (start with `tests/test_worktree.py`), from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- A recheck on another machine sharing the trace, and the VM sweep deleting a recheck's VM.
- A finished run whose recorded pid now belongs to an unrelated live process (the recheck fails closed).
- uv's `[tool.uv]` and a builder's `justfile` in a subfolder. `docs/open.md` has both.
