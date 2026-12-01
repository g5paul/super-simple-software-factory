# A `just quality --adw-id` recheck leaves the run's status alone, and refuses a live run

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The code is `.claude/skills/sssf/templates/adws/adw_quality.py`, `adw_modules/session.py` (`ensure`), `adw_modules/runner.py` (`Run.finish`), `adw_modules/tracer.py` (`session_start`, `session_finish`, `processes_end_all`) and `adw_modules/worktree.py` (`merge`, `live_runs`). It decides which runs `just merge` accepts, so it goes through the guard chain.

## What's wrong

`adw_quality.py --adw-id <id>` joins the named run's session (`session.ensure(cfg, adw_id, agentless=True)`) and ends with `run.finish()`, which writes `session_finish(adw_id, ok=...)` for that run and closes all its process rows. The bypass-reviewer on spec ecc36f8a showed two harms:

1. **A failed run becomes mergeable.** A VM run with status `fail` is refused by `just merge` ("only a successful run merges"). After a passing `just quality --adw-id <id>`, its status is `success` and `just merge` lands it. A run its reviewer, a gate or the bypass review failed can merge after a green quality run. This holds under `host_agents: true` on any run, and since ecc36f8a under `false` for a VM run.
2. **A live run looks finished.** A recheck while the run's chain is still going ends the run's process rows (`processes_end_all`) and writes its status. `live_runs` stops listing it, `max_worktree_runs` undercounts, and another launch's VM sweep may delete the live run's VM. `just kill` may not find it.

## The change

1. **A recheck never changes the run's status.** After `just quality --adw-id <id>`, the run's status in the trace (`_status`, which `just merge` reads) is what it was before, whether the checks pass or fail. The recheck's result is still recorded and shown: in the trace under the run (as its own phase or event, not the session's finish), and in the console, with exit code 0 on pass and non-zero on fail. Decide in the spec how the recheck's events sit under the run and why that can't be read as the run's finish by `_status`, `live_runs`, the dashboard or `just merge`.
2. **A recheck never ends the run's process rows** or anything else `live_runs` reads.
3. **A recheck of a live run is refused,** before any VM opens or check runs, with a message naming the run and saying to wait for it or `just kill` it. "Live" means what `live_runs` already means.
4. **`just quality` without `--adw-id`** runs as on `main`.
5. **Docs.** `references/config.md` drops the "for now" sentence after "opens a new VM and runs every check there." and says a recheck reports its own result without changing the run's. The P2 row in `docs/open.md` that starts "`just quality --adw-id <id>` joins the run's session" goes.

## The bar

- **Red on `main`, green after:** a run recorded with status `fail`; `adw_quality.py --adw-id <it>` with passing checks; the status is still `fail` and `worktree.merge` still refuses. Show it for a VM run under `host_agents: false` and for a host run under `host_agents: true`.
- **Red on `main`, green after:** a run recorded with status `success`; a recheck whose checks fail leaves it `success`, and the recheck exits non-zero.
- **Red on `main`, green after:** a live run (`live_runs` lists it); the recheck is refused, nothing opens or runs, and `live_runs` still lists it with its process rows untouched.
- **The recheck's result is visible:** a test reads it from the trace for the run.
- **A chain's own quality phase** and a chain's finish set the run's status as on `main`.
- **Every existing test passes,** including `test_host_code.py` and `test_host_agents.py`.

## Running the tests

Run only `tests/test_host_code.py`, `tests/test_host_agents.py` and the tests of the files the change touches (start with `tests/test_worktree.py` and `tests/test_session_files.py`), from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- uv reading a worktree's `pyproject.toml` `[tool.uv]`, and a builder's `justfile` in a subfolder. `docs/open.md` has both.
- `setup` in a recheck's VM committing, and `close()` bringing that commit back to the run's branch. If the planner finds that it happens, the spec says so for an `open.md` row and stops there.
