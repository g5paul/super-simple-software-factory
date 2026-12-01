# Under host_agents: false, let `just quality --adw-id` recheck a VM run in its VM

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The code is `worktree.run_code` and `session.host_checks`, in `.claude/skills/sssf/templates/adws/adw_modules/`, and the tests are in `.claude/skills/sssf/tests/test_host_code.py`. It narrows a refusal that spec eebfe345 added, so it goes through the guard chain.

## What's wrong

Spec eebfe345 made `adw_quality.py` refuse, under `host_agents: false`, whenever `--adw-id` names a worktree run (`run_code`'s first test: `recorded(db, adw_id) is not None`). The hub's brief asked for that, and it was too wide. Before eebfe345, `just quality --adw-id <id>` for a run recorded with a VM sandbox reran the checks in a new VM for that run. The bypass-reviewer showed it: its rig recorded a second VM opening and one check run. That path never ran the run's code on this machine. Now it is refused, and nothing replaces it.

## The change

1. **`--adw-id` naming a VM run no longer refuses by itself.** When the named run's recorded sandbox is a VM (`openshell`, `vercel` or `e2b`), `run_code` doesn't return on the `--adw-id` test. It goes on to the other tests. The launch is refused only if one of them matches: the current folder is a run's worktree, HEAD is on a run's branch, or HEAD is detached at a commit only run branches hold.
2. **A host run is still refused.** `--adw-id` naming a worktree run recorded with no sandbox (`none`, or no sandbox recorded) refuses as now.
3. **Show where the checks run.** In the spec, trace `adw_quality.py --adw-id <VM run>` from the main checkout. Say which process enters the run's worktree on this machine, whether anything from the worktree is imported or executed on this machine (Python modules, `quality.py`, a justfile, uv reading the worktree's `pyproject.toml` or `uv.toml`), and where each check runs. If anything from the worktree runs on this machine, the spec says so and keeps the refusal for that case. Read the run's sandbox from the recorded run in the trace, not from a flag or from the worktree's `repo.yaml`.
4. **The refusal text and `config.md`.** The `host_agents` entry and the "Refused" passage say a VM run can be rechecked with `just quality --adw-id <id>`. The P2 row in `docs/open.md` that starts "Under `host_agents: false`, `just quality --adw-id <a VM run>`" goes.

## The bar

- **Red on `main`, green after:** under `host_agents: false`, `adw_quality.py --adw-id <a run recorded with sandbox openshell>`, launched from the main checkout on a non-run branch, isn't refused, and its checks go to the run's sandbox. Use the test double `test_host_code.py` already uses for the VM. Nothing on this machine runs a stand-in check that writes a marker.
- **Still refused:**
  - `--adw-id <a host worktree run>`;
  - `--adw-id <a VM run>` launched from inside a run's worktree;
  - `--adw-id <a VM run>` launched on a run's branch;
  - `--adw-id <a VM run>` launched at a detached HEAD only run branches hold;
  - `--adw-id <an id with no recorded run>` from a run's worktree.
- **A worktree can't say it's a VM run.** A worktree's own `repo.yaml` saying `sandbox: openshell` doesn't change the answer for a host run.
- **Under `host_agents: true`**, everything runs as on `main`.
- **Every existing test passes.**

## Running the tests

Run only `tests/test_host_code.py` and `tests/test_host_agents.py`, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- uv reading a worktree's `pyproject.toml` `[tool.uv]` before SSSF's check, and a builder's `justfile` in a subfolder. `docs/open.md` has both.
- Running `just rebase` in a VM.
