# Under `host_agents: false`, let `just quality --adw-id` recheck a VM run in its VM

## Request

Spec eebfe345 made `adw_quality.py` refuse, under `host_agents: false`, whenever `--adw-id` names a worktree run. That was too wide: for a run recorded with a VM sandbox, the checks run in a new VM of that run, never on this machine. This change narrows the refusal to the launches whose checks would run on this machine.

## Baseline

`main` at `13c2bff` ("Record guard run eebfe345's reviews, and brief the VM recheck it took away"). Every finding is judged against that commit.

At the baseline, `worktree.run_code` (in `.claude/skills/sssf/templates/adws/adw_modules/worktree.py`) returns a refusal phrase on its first test whenever `recorded(db, adw_id) is not None`, VM run or host run. `session.host_checks` (in `.claude/skills/sssf/templates/adws/adw_modules/session.py`) turns any phrase into `HostAgentsRefused`.

## The change in one paragraph

In `run_code`, the `--adw-id` test returns its phrase only when the recorded run is **not** a VM run. A VM run is one whose recorded `worktree` event has `sandbox` equal to one of `sandbox.PROVIDERS` (`vercel`, `e2b`, `openshell`). For a VM run the function goes on to the three other tests, unchanged: the working folder is a run's worktree, HEAD is on a run's branch, HEAD is detached at a commit only run branches hold. Nothing else in the launch path changes: `session.ensure` already sends a recorded VM run to a VM, as it did before eebfe345.

## Where the checks run: the trace

`just quality "why" --adw-id <VM run>`, from the main checkout on a non-run branch, under `host_agents: false`. File names are under `.claude/skills/sssf/templates/adws/` (the installed copy is `adws/`).

| Step | Code | Process, folder | What it reads or runs on this machine |
|---|---|---|---|
| 1 | `just quality` | `just`, main checkout | The main checkout's `justfile`. Its recipe is `uv run adws/adw_quality.py`. |
| 2 | `uv run` | `uv`, main checkout | The main checkout's `pyproject.toml`, `uv.toml`, `.python-version`. Not the worktree's: the working folder is the main checkout. |
| 3 | `adw_quality.py` imports | Python, main checkout | `adw_modules` from the main checkout's `adws/` (the script's folder is `sys.path[0]`). `utils` loads the main checkout's `.env` only. |
| 4 | `session.ensure` → `host_checks` | same | The main checkout's `repo.yaml`. `run_code` reads the trace db and asks git for HEAD, without git's location variables. With this change a VM run passes here. |
| 5 | `ensure` → `sandbox.prepare(recorded sandbox)` | same | `check_roster`, and `require_sdk`, which may start the script again under `uv run --with`, still from the main checkout. It refuses from inside a worktree. |
| 6 | `agentsh_guard.read` | same | The main checkout's `repo.yaml`. |
| 7 | `worktree.enter` | **the `adw_quality` process moves into the run's worktree** (`os.chdir`) | Nothing is imported or executed by the move. Every module is already loaded from the main checkout, and later lazy imports (`sandbox_openshell`, `sandbox_remote`) resolve through the `adw_modules` package, not the working folder. SSSF's paths (trace db, session folders) were made absolute to the main checkout by `worktree.anchor`. |
| 8 | `session._start`, `Run` | Python, worktree | `git rev-parse --show-toplevel` in the worktree: a read, no hook. Trace rows go to the main checkout's db. |
| 9 | `session._open_sandbox` → `Remote.open` | Python, worktree | `vm_python(main)`: `uv python find` runs with the main checkout as its folder, and `sandbox_python` comes from the main checkout's `repo.yaml`. `_clone`: `git bundle create` in the worktree with `GIT_NO_PROGRAMS` (no hook, no fsmonitor). `_check_tools` parses `QUALITY_FILE`, the `quality.py` beside `sandbox_remote.py` in the main checkout, as text with `ast`; it runs nothing from it on this machine. The VM is made by the provider's CLI or SDK. |
| 10 | `worktree.set_up` | Python, worktree | `worktree_setup` is read from the main checkout's `repo.yaml`. Each command runs through `sandbox.current()`, which is the VM. |
| 11 | agentless branch | — | `read_vm_home` and `snapshot_settings` are skipped (no agent). `carried_tree` is skipped (the sandbox is not `LOCAL`). |
| 12 | `plan_checks.verify(run, None)` | Python, worktree | `sandbox.verifying` asks the box for `open_verify`: a fresh VM made from the run's branch. If the box can't make one it raises `SandboxFailed`; no check falls back to this machine. `quality.run_quality` is the main checkout's module; each block calls `sandbox.current().run(argv, cwd=run.repo_root)`, so **each check runs in the fresh VM**. The plan is `None`, so no plan check runs. Logs are written under the main checkout's data root by `session_files.write`. |
| 13 | `Run.finish` → `box.close(stop=True)` | Python, worktree | `commits_out`: `git bundle unbundle` and `git merge --ff-only` in the worktree with `GIT_NO_PROGRAMS`, judged by `permissions`, and held to the verified tree. No agent ran, so nothing new comes back. |

Answers the request asks for:

- **Which process enters the run's worktree on this machine:** the `adw_quality` Python process itself, at step 7, and it stays there. `uv` and `just` never do.
- **Is anything from the worktree imported or executed on this machine:** no. No Python module, no `quality.py`, no justfile, and no `uv` call reads the worktree's `pyproject.toml` or `uv.toml`. The worktree's files are read only by git (bundle, merge, status) with hooks and fsmonitor off, and uploaded to the VM as a bundle.
- **Where each check runs:** in a fresh VM of the run's own (step 12). `worktree_setup` runs in the run's VM (step 10).
- **Where the run's sandbox is read from:** the run's recorded `worktree` event in the main checkout's trace db (`worktree.recorded`). `host_checks` reads it at step 4, `ensure` at step 5 and `worktree.enter` at step 7. No flag is read (`adw_quality.py` has no `--sandbox`), and the worktree's `repo.yaml` is never read for it. The `sandbox` key is written once, by `ensure` at the run's first launch, and a resume never rewrites the event.

This is the same host-side path a chain's resume of a VM run takes (`just sdlc --adw-id <VM run>`), which `host_agents: false` already allows, minus the agents.

**The cases where something of a run's would run on this machine keep the refusal:**

- Launched from inside a run's worktree: `uv` (step 2) reads that folder's `pyproject.toml` and `uv.toml`, the script and its modules are the worktree's copies, and `just` uses the worktree's justfile. `run_code`'s folder test still refuses.
- Launched on a run's branch or at a detached HEAD only run branches hold, in the main checkout: steps 1 to 3 would use files an agent wrote, now checked out in the main checkout. The branch tests still refuse.
- `--adw-id` naming a host run: step 12 runs the checks through `sandbox.LOCAL` in the worktree. The `--adw-id` test still refuses.

## Threat model

The agent is a builder working in a VM run, or in a host run made before `host_agents: false` was set. It can commit any file its `writes` allow outside `adws/`, and those commits land in the run's worktree on this machine: a `repo.yaml` saying anything, a `justfile`, a `pyproject.toml`, test code that does anything when run. It wants its code run on this machine, where the justfile loads the real `.env`.

What this guard stops: `adw_quality` running the repo's checks on this machine on that code. It decides from the trace db and the main checkout's git state, neither of which a VM agent can write.

What it can't stop at its level: a host agent runs as the engineer's own user. It can write the trace db and forge a `worktree` event with `sandbox: openshell` for its own run, edit the main checkout's `repo.yaml`, or run the checks itself. `host_agents: false` exists so there is no host agent. The guard also runs in SSSF's Python, so anything `just` or `uv` reads before Python starts is outside it (see Out of scope).

## Bar

Against the baseline, under `host_agents: false`:

- **Must (red on `main`, green after):** `adw_quality.py --adw-id <a run recorded with sandbox openshell>`, launched from the main checkout on a non-run branch, is not refused, opens the run's sandbox once, and runs every check through the fresh verify box. No check runs through `sandbox.Local`.
- **Must still refuse**, with no check run, no VM opened and no trace row:
  - `--adw-id <a host worktree run>` (recorded sandbox absent, `none`, or any value not in `sandbox.PROVIDERS`);
  - `--adw-id <a VM run>` launched from inside a run's worktree;
  - `--adw-id <a VM run>` launched on a run's branch;
  - `--adw-id <a VM run>` launched at a detached HEAD only run branches hold;
  - `--adw-id <an id with no recorded run>` launched from a run's worktree.
- **A worktree can't say it's a VM run:** a host run whose worktree's own `repo.yaml` says `sandbox: openshell` is still refused.
- **Under `host_agents: true`** (or unset), everything runs as at the baseline.
- **Never:** no agent file kept, no agent code run on this machine, and no engineer file deleted or overwritten, where the baseline does otherwise.
- Every existing test passes, except the one test that asserted the too-wide refusal, which is narrowed (step 3 below).

## Steps for the builder

### 1. `.claude/skills/sssf/templates/adws/adw_modules/worktree.py`

In `run_code`, replace the first test:

```python
    if adw_id and recorded(db, adw_id) is not None:
        return f"run {adw_id}, a worktree run named by --adw-id"
```

with a test that refuses only a run that did not work in a VM:

```python
    if adw_id:
        from . import sandbox                      # lazy, as set_up does
        record = recorded(db, adw_id)
        if record is not None and record.get("sandbox") not in sandbox.PROVIDERS:
            return f"run {adw_id}, a worktree run that worked on this machine, named by --adw-id"
```

Everything below it stays as it is, and now also runs for a VM run named by `--adw-id`.

- Use `sandbox.PROVIDERS`; add no second list of provider names.
- Membership, not truthiness: an unknown or malformed `sandbox` value refuses.
- Update the docstring: the first item becomes "`--adw-id` naming a worktree run that worked on this machine (a VM run's checks go to a new VM of its own, so it goes on to the other tests)".

### 2. `.claude/skills/sssf/templates/adws/adw_modules/session.py`

- `host_checks` refusal text: after "The run's own chain checks it in its VM." add one sentence saying a run that worked in a VM can be rechecked in a new VM with `` `{just('quality "<why>" --adw-id <adw_id>')}` `` from the main checkout on your own branch. Keep every phrase the tests assert today (`host_agents: false`, the `repo.yaml` path, `host_agents: true`, `engineer's call`). Build the text inline; add no shared message constant (spec eebfe345 v2 removed those).
- `host_checks` docstring: say `--adw-id` naming a VM run is not refused by itself, because `ensure` sends its checks to a VM.
- Change no logic in `host_checks` or `ensure`.

### 3. `.claude/skills/sssf/tests/test_host_code.py`

Keep using the rig from `tests/test_host_agents.py` (the shipped `templates/sssf.config.yaml`, real chains). Import `sandbox_mod` from `test_host_agents` as well. Add no test-only config.

**A recording VM double**, built on the double the file already uses (the rig's patch of `session._open_sandbox`, which appends to `rig.vms`):

- At module import, keep the real function: `REAL_RUN_QUALITY = quality.run_quality` (the `rig` fixture stubs it later).
- A small `Box` class: `run(command, *, cwd=None, env=None, timeout=None, shell=False, text=True)` appends `(name, command)` to a shared log and returns `subprocess.CompletedProcess(command, 0, "", "")`; `open_verify()` returns a new `Box` named `"verify"` on the same log; `mark_green()` and `close(stop=False)` do nothing; `vm = "fake"`.
- A helper `use_vm_box(rig, monkeypatch)`, called **after** the test's runs are made: sets `sandbox_mod._current` back to `LOCAL` through `monkeypatch.setattr` (so teardown restores it), patches `session._open_sandbox` to append to `rig.vms` and call `sandbox_mod.use(Box(log, "run"))`, patches `quality.run_quality` back to `REAL_RUN_QUALITY`, and patches `sandbox_mod.Local.run` to record its command in a `local` list. Returns `(log, local)`.

**New tests:**

1. `test_quality_rechecks_a_vm_run_in_its_vm` (the red-green test). `vm_run(rig, "cccc0020")`, `set_repo_yaml(rig.root, OFF)`, `use_vm_box`. `rig.launch("adw_quality", "check", cwd=rig.root, adw_id="cccc0020") == 0`. Assert: `rig.vms` grew by exactly one `("openshell", None)`; the log holds at least one `("verify", ...)` entry and every quality block's command is a `"verify"` entry; `local == []`. No stand-in check and no marker file: the proof is where the real `run_quality`'s commands went. Repeat once more after `git switch -c feature/x` in the main checkout. This fails on `main` with `HostAgentsRefused`.
2. `test_quality_refuses_adw_id_of_a_vm_run_from_a_runs_worktree`: a host run and a VM run; from the host run's worktree and from the VM run's own worktree, `refuse(rig, checks, cwd=tree, adw_id=<VM run>)`.
3. `test_quality_refuses_adw_id_of_a_vm_run_on_a_runs_branch`: remove the host run's worktree, `git switch sssf/<host run>` in the main checkout, `refuse(..., adw_id=<VM run>)`; the message names the branch.
4. `test_quality_refuses_adw_id_of_a_vm_run_at_a_detached_run_commit`: the same with `git switch --detach sssf/<host run>`.
5. `test_quality_refuses_an_unrecorded_adw_id_from_a_runs_worktree`: `refuse(rig, checks, cwd=tree, adw_id="eeee0002")`.
6. `test_a_worktrees_repo_yaml_cannot_make_a_host_run_a_vm_run`: a host run; write `sandbox: openshell\n` to `<worktree>/adws/adw_sssf_config/repo.yaml` and commit it there; `set_repo_yaml(rig.root, OFF)`; `refuse(rig, checks, cwd=rig.root, adw_id=<host run>)` and the message holds the id.
7. `test_run_code_refuses_a_record_with_an_unknown_sandbox`: call `worktree.run_code` directly with `worktree.recorded` patched to return `{"sandbox": "docker"}`, then `{"sandbox": ""}`, then `{}`; each returns a phrase holding the id. With `{"sandbox": "openshell"}`, from the main checkout on `main`, it returns `""`.

`refuse` already asserts no check ran, and `rig.refused` no VM and no trace row.

**Changed test:** `test_quality_refuses_with_adw_id_naming_a_worktree_run` asserted the too-wide refusal for the VM run `cccc0004`. Narrow it to the host run only (rename to `..._naming_a_host_worktree_run`); the VM run is now covered by new test 1. Change no other existing test; `test_quality_runs_everywhere_when_host_agents_is_on` already covers `host_agents: true` with `--adw-id <VM run>`, and must pass untouched.

Update the module docstring's first line to say a VM run named by `--adw-id` is rechecked in its VM.

If the real `run_quality` needs more from the double than listed (an attribute the blocks read), add it to `Box`; don't weaken the three assertions of test 1.

### 4. Docs the change makes out of date

- `.claude/skills/sssf/templates/adws/adw_quality.py`, module docstring: "with `--adw-id` naming a worktree run" becomes "with `--adw-id` naming a worktree run that worked on this machine; `--adw-id` naming a VM run reruns the checks in a new VM of that run".
- `.claude/skills/sssf/templates/justfile`, the comment above `quality`: the same correction, in one line.
- `.claude/skills/sssf/references/config.md`:
  - the `host_agents` row of the `repo.yaml` table: "or with `--adw-id` naming a worktree run" becomes "or with `--adw-id` naming a host run. A VM run can be rechecked with `just quality "<why>" --adw-id <id>` from the main checkout on your own branch: its checks run in a new VM.";
  - the "Refused" passage under "Keeping every agent in the VM, `host_agents`": replace "or with `--adw-id` naming a worktree run, a VM run included" with the host-run wording, and add that a VM run can be rechecked with `just quality --adw-id <id>` from the main checkout on a branch of your own, because SSSF reads the run's sandbox from the trace, opens a new VM and runs every check there; launched from a run's worktree or branch it is still refused.
- `docs/open.md`: delete the P2 row that starts "Under `host_agents: false`, `just quality --adw-id <a VM run>`". Leave the rows on uv reading `[tool.uv]` and on a builder's `justfile` in a subfolder.

The repo keeps no CHANGELOG. `app_docs/` is not edited; it has no write-up of eebfe345 for the documenter to correct.

## Verification

Run from `.claude/skills/sssf`, these two files only:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_host_code.py tests/test_host_agents.py -m 'not pushes and not host_only' -q -p no:cacheprovider
```

- Before step 1, with the new tests written: `test_quality_rechecks_a_vm_run_in_its_vm` fails with `HostAgentsRefused`, and the `openshell` case of test 7 fails. Record that red run in your report.
- After: exit 0. At the baseline these two files hold 49 passing tests; the count after is 49 plus the new tests, none skipped.
- Leave the whole suite to the verify phase.
- Read the final refusal text once: it names the recheck command and still names `just merge`.

## Out of scope

Old holes, left as they are, so a reviewer files them as old:

- `uv` reads a worktree's `pyproject.toml` `[tool.uv]` table before SSSF's Python check, when a recipe is launched from inside a run's worktree (`docs/open.md` has it).
- `just` run from a subfolder of a run's worktree uses the nearest `justfile`, which a builder may commit (`docs/open.md` has it).
- Running `just rebase` in a VM. `just rebase` stays refused under `host_agents: false`.
- A host agent, or anything running as the engineer's user, forging the trace db's `worktree` event.
- A branch of the engineer's own made from a run's branch, and a run's files copied elsewhere, are not recognised as a run's code.
- `sandbox.prepare` asks for a pi token (`agent_pi.vm_token`) on a roster with pi agents, though `adw_quality` starts none. Unchanged from before eebfe345.
- The raw `WorktreeError` traceback of an agentless launch with a bad `GIT_CONFIG_*` value (`docs/open.md` has it).

## For the engineer

- Nothing in this plan waits on a protected path outside `.claude/skills/sssf/`. This repo's installed copies under `adws/` predate `run_code` (they don't hold it), so they change only when you next update the install from the skill.
