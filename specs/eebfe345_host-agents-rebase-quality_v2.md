# Under `host_agents: false`, refuse `just rebase`, and `just quality` on a run's code

Second version. The spec review of the first (`specs/eebfe345_host-agents-rebase-quality.md`) asked for one change: no shared message constants, and `session.host_agents` left byte for byte. This version drops the constants, the edit to `host_agents()` and the test that covered them. Everything else is as reviewed.

## Request

`host_agents: false` in repo.yaml keeps every agent in a VM. Two engineer recipes still run an agent's code on the host:

1. `just rebase <adw_id>` moves the run's branch, then runs repo.yaml's `worktree_setup` and `adw_quality.py` in the run's worktree, on this machine.
2. `just quality` in a run's worktree, on a run's branch, or with `--adw-id` naming a worktree run, runs the repo's checks on the agent's code on this machine. `adw_quality.py` passes `agentless=True`, so `session.host_agents` is skipped.

The engineer decided on 2026-11-30 to refuse both under `host_agents: false`. Under `host_agents: true` nothing changes.

## Baseline

`main` at `ecf7e62` ("Merge guard run 832439d7: refuse an agent's commit of uv host files, and run export's git with hooks off"). Every finding is judged against that commit.

What `ecf7e62` does, read from the code:

- `.claude/skills/sssf/templates/adws/adw_modules/worktree.py`: `rebase()` takes the land lock and calls `_rebase()`, which runs `git rebase`, then `run_setup(...)` on `sandbox.LOCAL`, then `_recheck()`, which is `uv run <main checkout>/adws/adw_quality.py ... --adw-id <new id>` with the worktree as its folder. It never reads `host_agents`.
- `.claude/skills/sssf/templates/adws/adw_quality.py`: `session.ensure(cfg, adw_id, agentless=True)`, then `plan_checks.verify(run, None)`.
- `.claude/skills/sssf/templates/adws/adw_modules/session.py`: `ensure` calls `host_agents(...)` only `if not agentless`. Nothing else is checked for an agentless launch.
- A chain's own quality phase (`adw_simple_sdlc.py`, `adw_build_test.py`, `adw_plan_build_test.py`, `adw_plan_build_test_quality.py`, `adw_tickets.py`) calls `plan_checks.verify(run, ...)` in its own process. No chain starts `adw_quality.py`, and no chain passes `agentless=True` (`tests/test_host_agents.py::test_only_quality_is_agentless` holds that). The only callers of `adw_quality.py` are the `quality` recipe and `worktree._recheck`.
- One thing the request doesn't name: at the baseline, `adw_quality.py --adw-id <a VM run>` resumes that run, opens a new VM and runs the checks there, not on the host. See decision 4.

## Threat model

The agent is a VM run's builder (or a host run's builder from before the setting was turned on, or from a time it was `true`). It controls every file its commits hold outside the protected paths: the repo's test files, `quality.py`'s targets (package scripts, `conftest.py`, build scripts), lockfiles, and anything `worktree_setup`'s commands read. Those commits sit on `sssf/<adw_id>` and in the run's worktree on this machine. The agent does nothing more: the engineer then runs `just rebase` or `just quality`, and the agent's code runs as the engineer's user, with whatever the justfile loaded (`.env` under `set dotenv-load`).

What this guard can't stop at its level:

- It is a check in SSSF's own Python, run by the engineer's recipe. It stops the two recipes. It doesn't stop the engineer running `pytest`, `bun test` or `git rebase` by hand in a run's worktree.
- It recognises a run's code by where it is and what it is called (the worktree root, the trace's records, the `sssf/` branch prefix, a detached commit only run branches hold). Code moved out from under those names is not recognised: a branch the engineer makes from a run's branch (`git switch -c mine sssf/<id>`), a copy of the files into another checkout, a cherry-pick, or a merged run. The request says the engineer's own branch still runs.
- The script that makes the check is the copy `just` runs. In a run's worktree that is the worktree's own `adws/` and justfile. An agent's commit can't change them (they are protected paths), but a host agent running as the engineer's user could have, with a program of its own. `host_agents: false` is what keeps such an agent off the host, and the main checkout's copy is the one `just rebase` runs.
- `uv run` starts in the folder the recipe ran in, before the refusal, so it reads the files uv reads there. An agent's commit of one is refused since `ecf7e62`; one left uncommitted in the worktree is config.md's known limit.
- The setting is read from the main checkout's `repo.yaml`, as `session.host_agents` reads it. Whoever can write that file on the host can turn the check off; no commit check sees that.

## Bar

Against `ecf7e62`, unless said otherwise: no agent file kept, no agent code run, and no engineer file deleted or overwritten, where the baseline does otherwise.

Must do:

1. Red on the baseline, green after: under `host_agents: false`, `just rebase <adw_id>` on a recorded worktree run refuses. The run's branch, its worktree's files, the launch branch, every ref and the trace are as before. A stand-in `worktree_setup` command that writes a marker never runs, and `_recheck` is never called.
2. Red on the baseline, green after: under `host_agents: false`, `adw_quality.py` refuses (a) with a run's worktree as its folder, (b) with HEAD on a run's branch, (c) with `--adw-id` naming a worktree run. A stand-in check that records its calls never runs, and no session, process, phase or event row is written.
3. Under `host_agents: false`, `adw_quality.py` in the main checkout on a non-run branch runs as on the baseline.
4. Under `host_agents: true`, and with no `host_agents` key, both run exactly as on the baseline.
5. A chain's quality phase under `host_agents: false` with `--sandbox openshell` runs as on the baseline.
6. Every existing test passes, unchanged.

Must never do:

- Refuse or change anything under `host_agents: true`.
- Refuse a chain's own quality or test phase, or `worktree.set_up`.
- Change a ref, a worktree file, a lock holder's state or a trace row when it refuses.
- Change `session.host_agents()` at all: no line of that function is edited, so every refusal it raises today is byte for byte the same.

## Decisions

1. **Where the rebase check sits.** In `worktree.rebase()`, before the land lock. Under `host_agents: false` every `just rebase` refuses, whatever the adw_id: an unknown id, a failed run, a dirty worktree and a branch already on top of its launch branch all get the same refusal. One rule is easier to hold than "refused unless there was nothing to do", and the request says the recipe is refused under the setting.
2. **How a run's branch is recognised: by name.** HEAD's branch is a run's branch when its name starts with `sssf/` (`worktree.BRANCH_PREFIX`). Every run's branch is `sssf/<adw_id>` (`worktree.branch_for`), so the prefix covers every recorded branch. The trace is not asked: it is a gitignored file that can be deleted, and a second clone that fetched `sssf/` branches has none. The cost is that an engineer's own branch named `sssf/anything` is refused too. That namespace is SSSF's, and the message says how to go on.
3. **A detached HEAD at a run's commit counts.** `git switch --detach sssf/<id>` or `git checkout <sha>` is the usual way to look at a run's work without its worktree, and the code is the same code. The rule: HEAD is detached, at least one local branch under `sssf/` contains HEAD's commit, and no other local branch does. A detached HEAD at a commit of `main` (which every run's branch also contains) runs. A detached HEAD at a commit no local branch holds runs: there is nothing to say whose it is. A merged run's commits are on the launch branch, so they run: the engineer took them.
4. **`--adw-id` naming any worktree run refuses, a VM run included.** The request says "when `--adw-id` names a worktree run", and the bar repeats it, so the plan follows it. The cost: at the baseline `adw_quality.py --adw-id <a VM run>` runs the checks in a new VM, and that now refuses under `host_agents: false`. The request lists "running quality in a VM" as a later, separate request, so this path is closed with the rest and named under `## Out of scope` and `## For the engineer`.
5. **Where the quality check sits.** In `session.ensure`, on the `agentless` branch: `if not agentless: host_agents(...) else: host_checks(...)`. An agentless launch is exactly the launch `host_agents` skips, so it gets the other check, at the same point: before a VM check, a worktree or a run row. A chain can't reach it, because no chain passes `agentless=True`.
6. **A `repo.yaml` that doesn't load refuses.** Quality: `SystemExit("adws/adw_sssf_config/repo.yaml is invalid: ...")`, the words `session.host_agents` uses. Rebase: a `WorktreeError` holding "doesn't load, so nothing was rebased", the words `_rebase` already uses. Neither can tell whether the setting is off, so neither runs. On the baseline `_rebase` gave that refusal only after its other checks; now it comes first.
7. **The refusal's words are written out in each new refusal.** Both open with "host_agents: false in adws/adw_sssf_config/repo.yaml keeps every agent in a VM, and " and close with " Or set host_agents: true in adws/adw_sssf_config/repo.yaml in a commit; that is the engineer's call.", the words `session.host_agents` builds today, with the path from `repo_settings.PATH`. They are typed into `host_checks` and `_rebase_on_host` as f-strings. No shared constant is added and `session.host_agents` is not touched: the bar freezes its messages, and three short copies cost less than an edit to a function the change doesn't need to open.

## Files to change

### 1. `.claude/skills/sssf/templates/adws/adw_modules/repo_settings.py`

Comment only: the comment above the `host_agents` field (near line 136) also says the setting refuses `just rebase`, and `just quality` on a run's code. No code change, no new name.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/worktree.py`

**a. `rebase()`** refuses first, before `locked(...)`:

```python
def rebase(cfg: SSSFConfig, adw_id: str) -> str:
    """...existing text... Under `host_agents: false` it refuses before the lock, any git
    change, any worktree_setup and any check: all three would run the run's code here."""
    _rebase_on_host(adw_id)
    with locked("land", f"the rebase of {adw_id}"):
        return _rebase(cfg, adw_id)
```

`_rebase_on_host(adw_id)`:

- `root = main_checkout()`.
- `repo_settings.load(root)` inside `try`; on any `Exception` raise `WorktreeError(f"{root / repo_settings.PATH} doesn't load, so nothing was rebased: {failed}\nFix the file and run `{just(f'rebase {adw_id}')}` again.")`.
- If `host_agents` is true, return.
- Otherwise raise `WorktreeError` with this text (one f-string; `repo_settings.PATH` for the path, `just(...)` for each recipe name, as the module does elsewhere):

  > host_agents: false in `{PATH}` keeps every agent in a VM, and a rebase runs worktree_setup and the repo's checks on this machine, on run `{adw_id}`'s code, which an agent wrote. Nothing was changed. Review the run's diff, then `just merge {adw_id}`; or `just discard {adw_id}` and run the request again from the launch branch as it is now. In a `merge: ff_only` repo whose launch branch has moved, only the second lands it through SSSF. Or set host_agents: true in `{PATH}` in a commit; that is the engineer's call.

`_rebase()` itself is not changed. Its own `repo_settings.load` stays where it is.

**b. `run_code(root, cfg, db, adw_id) -> str`**: a new function, pure reads. It returns "" when nothing here is a run's code, or a short phrase naming what is, for the refusal. `db` is an absolute path. The checks, in this order, first hit wins:

1. `adw_id` and `recorded(db, adw_id)` is not None: `f"run {adw_id}, a worktree run named by --adw-id"`.
2. The folder. `here = Path.cwd().resolve()`. It is a run's folder when `here` is, or is under, `(root / cfg.defaults.data_dir / "worktrees").resolve()`, or is, or is under, the resolved `worktree` path of any `worktree` event in the trace (`_query(db, "select payload_json from events where name='worktree'")`, each row's `worktree` key; skip a row without one). Phrase: `f"a run's worktree ({here})"`.
3. If `in_repo()` is false, return "" (no branch to ask about).
4. The branch. `git("symbolic-ref", "-q", "HEAD", check=False, env=git_location_env())`. Exit 0: strip `refs/heads/`; a name starting with `BRANCH_PREFIX` gives `f"{name}, a run's branch"`, any other name gives "". Exit 1 is a detached HEAD: go to 5. Any other exit: `"a checkout whose branch git can't name"` (it refuses: the check can't tell).
5. Detached. `git("for-each-ref", "--format=%(refname)", "--contains", "HEAD", "refs/heads", check=False, env=git_location_env())`. A non-zero exit (an unborn HEAD) gives "". Strip `refs/heads/` from each line. When at least one name starts with `BRANCH_PREFIX` and none doesn't: `f"a detached HEAD at a commit only {', '.join(names[:3])} hold{'s' if one else ''}"`. Otherwise "".

Every git call here passes `env=git_location_env()`, as `common_dir` and `in_run_worktree` do, so a `GIT_DIR` from the shell or a `.env` can't point the question at another repo.

**c.** Module docstring: one sentence that under `host_agents: false` a rebase is refused, and why.

### 3. `.claude/skills/sssf/templates/adws/adw_modules/session.py`

`host_agents()` is not edited.

**a. New `host_checks(cfg, adw_id)`**, beside `host_agents`:

```python
def host_checks(cfg: SSSFConfig, adw_id: str | None) -> None:
    """Refuse an agentless launch (adw_quality) that would run the repo's checks on this
    machine on a run's code, when repo.yaml says `host_agents: false`. No agent runs, but
    the code is an agent's. What counts as a run's code is worktree.run_code. Read from the
    main checkout's repo.yaml, as host_agents reads it. A chain's own quality phase calls
    plan_checks.verify in its own process and never comes here."""
```

- `root = budget._root()`; load `host_agents` with the same `try` and the same `SystemExit(f"{repo_settings.PATH} is invalid: {error}")` as `host_agents()`.
- If allowed, return, before any other read.
- `what = worktree.run_code(root, cfg, _db_path(cfg.observability.db), adw_id)`; if "", return.
- Raise `HostAgentsRefused` with this text (one f-string, the opening and closing typed out here, `repo_settings.PATH` for the path, `just("merge <adw_id>")` for the recipe name):

  > host_agents: false in `{PATH}` keeps every agent in a VM, and `{Path(sys.argv[0]).stem}` would run the repo's checks on this machine on `{what}`: code an agent wrote. No check ran. The run's own chain checks it in its VM. To check it here, review the run's diff, land it with `just merge <adw_id>`, then run the checks on your own branch. Or set host_agents: true in `{PATH}` in a commit; that is the engineer's call.

**b. `ensure()`**: the one changed line pair:

```python
        if not agentless:
            host_agents(cfg.observability.db, adw_id, sandbox_name)   # before a VM check, a worktree or a run row
        else:
            host_checks(cfg, adw_id)                                  # same point: no agent, but maybe an agent's code
```

The `host_agents(...)` line stays exactly as it is. The new branch sits inside the existing `try`, so a `WorktreeError` from the main-checkout lookup still becomes `SystemExit`. Update `ensure`'s docstring (the `agentless` sentence) and the module docstring's `host_agents` paragraph to name `host_checks`.

### 4. `.claude/skills/sssf/templates/adws/adw_quality.py`

Docstring only: add that under `host_agents: false` it refuses in a run's worktree, on a run's branch (`sssf/...`, or a detached HEAD at a commit only run branches hold) and with `--adw-id` naming a worktree run. No code change: `ensure(..., agentless=True)` now makes the check.

### 5. `.claude/skills/sssf/templates/adws/adw_worktree.py`

Docstring only: the `rebase:` paragraph gains "Refused under `host_agents: false` in repo.yaml: it would run the run's code on this machine." No code change: `main` already prints a `WorktreeError` and returns 1.

### 6. `.claude/skills/sssf/templates/justfile`

Comments only, above the `quality` and `rebase` recipes: one line each saying what `host_agents: false` refuses. No recipe line changes.

### 7. New test file `.claude/skills/sssf/tests/test_host_code.py`

Reuse the rig of `.claude/skills/sssf/tests/test_host_agents.py`: `from test_host_agents import OFF, REPO_YAML, Rig, git, host_run, rig, set_repo_yaml` (`rig` is a fixture; mark the import `# noqa: F401`). The rig builds its config from the shipped `templates/sssf.config.yaml`; don't write a test-only config. Don't edit `test_host_agents.py` or `test_worktree.py`.

Helpers in the new file:

- `checks(monkeypatch)`: replaces `quality.run_quality` with a wrapper that appends to a list and then calls the rig's `suite(...)` stand-in. The list is the marker: a refused launch must leave it as it was.
- `vm_run(rig, adw_id)`: `rig.launch("adw_simple_sdlc", "add it", adw_id=adw_id, worktree=True, sandbox_name="openshell")`, asserted 0.
- `state(root, tree)`: `git for-each-ref` output, `git worktree list --porcelain`, `git reflog show` of the run's branch and of `main`, `git status --porcelain` of both folders, and a sha256 over every file under `tree` outside `.git`.

Write each red test first and confirm it fails at `ecf7e62`'s code before making the change.

Rebase:

1. `test_rebase_refuses_and_changes_nothing` (parametrized over a host run and a VM run). Make the run, commit a change on `main` in the main checkout so the launch branch has moved, then write repo.yaml as `OFF` plus `worktree_setup:\n  - touch <tmp_path>/setup.marker`. Patch `worktree._recheck` to record its calls. `worktree.rebase(cfg, id)` raises `WorktreeError`; the message holds "host_agents: false", `REPO_YAML`, "host_agents: true", "engineer's call", "merge" and "discard". `state()` and `rig.trace_counts()` are equal before and after, the marker file doesn't exist, `_recheck` was not called, and no `worktree_rebased` event exists. Red on the baseline: the marker is written.
2. `test_the_rebase_recipe_exits_1`: `adw_worktree.main("rebase", id, "x")` returns 1 under `OFF` and prints the refusal to stderr (`capsys`).
3. `test_rebase_refuses_whatever_the_run`: under `OFF`, an unknown adw_id and a run already on top of its launch branch both get the `host_agents: false` refusal.
4. `test_rebase_runs_when_host_agents_is_on` (parametrized over `"sandbox: openshell\nhost_agents: true\n"` and `"sandbox: openshell\n"`, each plus the marker `worktree_setup`): with `_recheck` patched to return True, the rebase returns "checks passed", the marker exists, and `_recheck` was called once.
5. `test_rebase_with_a_repo_yaml_that_does_not_load_changes_nothing`: repo.yaml `[]`; `WorktreeError` matching "nothing was rebased"; `state()` unchanged.

Quality, all under `OFF` unless said, each refusal through `rig.refused("adw_quality", "check", ...)`, which also proves no trace row and that the message holds "host_agents: false" and `REPO_YAML`, plus an assertion that the `checks` list didn't grow:

6. `test_quality_refuses_in_a_runs_worktree`: `cwd=` the run's worktree, and again in a subfolder of it. Parametrized over a host run and a VM run. The message also holds "host_agents: true" and "engineer's call". Red on the baseline.
7. `test_quality_refuses_in_a_folder_under_the_worktree_root_with_no_record`: `git worktree add adws/adw_data/worktrees/mine -b mine` by hand, `cwd=` that folder. Refused by the folder alone.
8. `test_quality_refuses_on_a_runs_branch`: remove the run's worktree with `git worktree remove --force`, `git switch sssf/<id>` in the main checkout; refused, and the message names the branch. A second case: `git switch -c sssf/by-hand` with no run behind it; refused.
9. `test_quality_refuses_with_adw_id_naming_a_worktree_run`: from the main checkout on `main`, `adw_id=` a host worktree run, then a VM run. Both refused; the message names the id. Red on the baseline for the host run (the checks run in its worktree).
10. `test_quality_refuses_a_detached_head_at_a_runs_commit`: `git switch --detach sssf/<id>` in the main checkout; refused. Then `git switch --detach main`: runs, returns 0, the `checks` list grows by one.
11. `test_quality_is_not_moved_by_git_dir`: on a run's branch in the main checkout, with `GIT_DIR` set (inside `with monkeypatch.context()` around the launch only) to a second, empty repo's `.git` under `tmp_path`; still refused.
12. `test_quality_runs_in_the_main_checkout_on_the_engineers_branch`: on `main` with no id, with a new pinned id, and on a branch `feature/x`; each returns 0 and runs the checks once. A host run and a VM run exist in the repo while it runs.
13. `test_quality_runs_in_the_engineers_own_linked_worktree`: `git worktree add <tmp_path>/mine -b mine`, `cwd=` it; returns 0 and the checks ran. This is baseline behaviour the planner did not run: confirm on `ecf7e62`'s code first that it passes there. If the baseline refuses or fails it for its own reasons, keep the test only as far as the baseline goes and say so in the report.
14. `test_quality_runs_everywhere_when_host_agents_is_on` (parametrized over `host_agents: true` and no key): the cases of 6, 8 and 9 each return 0 and run the checks, as on the baseline.
15. `test_quality_with_a_repo_yaml_that_does_not_load_stops`: repo.yaml `[]` in the main checkout, on a run's branch; `SystemExit` whose text holds "is invalid"; the checks list didn't grow.

Chains:

16. `test_a_chains_quality_phase_still_runs_in_its_vm`: under `OFF`, `rig.launch("adw_plan_build_test_quality", "add it", adw_id="cccc0003", worktree=True, sandbox_name="openshell") == 0`, the `checks` list grew, and `rig.vms` holds the VM. The rig's fake VM leaves the process in the run's worktree on `sssf/cccc0003`, the very place `host_checks` refuses, so a pass shows the chain never reaches it. If `adw_plan_build_test_quality.main` takes other arguments than `adw_simple_sdlc.main`, pass what it takes. Then the same chain resumed by id with no flag returns 0. That resume of a finished run is baseline behaviour the planner did not run: confirm on `ecf7e62`'s code that it returns 0 there. If the baseline does otherwise, assert what the baseline does, or drop the resume half, and say so in the report; the first launch is the part the bar needs.
17. `test_only_an_agentless_launch_is_checked`: patch `session.host_checks` to raise; `rig.launch("adw_simple_sdlc", ..., sandbox_name="openshell")` under `OFF` still returns 0.

There is no test 18: the first version's test of shared constants went with the constants.

### 8. Docs

**`.claude/skills/sssf/references/config.md`**

- The `host_agents` row of the repo.yaml table (near line 768): after the list of refused launches, add that it also refuses `just rebase`, and `just quality` in a run's worktree, on a run's branch (`sssf/...`, or a detached HEAD at a commit only run branches hold) or with `--adw-id` naming a worktree run.
- "Keeping every agent in the VM, `host_agents`" (near line 751):
  - "Still working: `merge`, `discard`, `rebase`, `kill`, `quality`, `sessions` and `phases`." becomes: still working are `merge`, `discard`, `kill`, `sessions`, `phases`, and `quality` in the main checkout on your own branch.
  - Replace the three sentences from "The hole: `just quality` run on a run's branch or worktree runs code the builder wrote..." to "...before running the repo's checks here." with what is refused and how it is recognised: `just rebase` always, because it runs `worktree_setup` and the checks on the run's code; `just quality` in a run's worktree (a recorded one, or any folder under `adws/adw_data/worktrees/`), on a branch named `sssf/...`, at a detached HEAD only run branches hold, or with `--adw-id` naming a worktree run, a VM run included. Say what to do instead (review the diff, `just merge`, or discard and rerun), and what is not recognised: a branch of your own made from a run's branch, and a run's files copied elsewhere.
  - Drop the whole "**`just rebase`:** it runs `worktree_setup` and the repo's checks on this machine, on the agent's rebased code, so review the run's diff before rebasing, or rebase in a VM." item, and correct the count in "Three more holes." to match the items left.
  - "**An ADW that claims to start no agent:**": add that such a launch now gets the `just quality` check instead.
- The paragraph after it (near line 753), "Still open, the engineer's own steps: `just rebase` runs `worktree_setup` and the quality checks on this machine in the worktree, `just quality` run there does too, ...": say these two hold under `host_agents: true` only, and are refused under `false`. Leave `just export` and `just merge` as written.

**`.claude/skills/sssf/cookbooks/run_adw.md`**

- The `just rebase <adw_id>` line (near 94) and the `ff_only` bullet (near 106): under `host_agents: false` the rebase is refused, so the second run is discarded and run again.
- Step 2a (near 117): add `just rebase`, and `just quality` on a run's code, to what refuses.

**`.claude/skills/sssf/cookbooks/create_adw.md`** (near 116): a chain that passes `agentless=True` is checked by `session.host_checks` instead, and refuses on a run's code.

**`docs/open.md`**: delete the two rows this closes ("Under `host_agents: false`, `just rebase` runs agent-written code on the host" and "Under `host_agents: false`, `just quality` run on a run's branch or worktree runs agent-written code"); the file's own rule is that a closed row is deleted. In the row about uv host files (near line 34), where it lists `just rebase` as a step that still reads such a file, add "(refused under `host_agents: false`)". Add one row, Feature, P3, for decision 4: under `host_agents: false`, `just quality --adw-id <a VM run>` is refused though its checks would run in a VM; allowing it is part of "quality or rebase in a VM".

No CHANGELOG exists in this repo. No README names either recipe with `host_agents`.

**For the documenter, not the builder:** older write-ups under `app_docs/` that list `rebase` and `quality` as still working under `host_agents: false` describe the old behaviour. Note that in the new write-up; don't edit the old ones.

## Verification

Run from `.claude/skills/sssf`, the way the repo's own test block does:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_host_code.py tests/test_host_agents.py tests/test_worktree.py tests/test_session_files.py tests/test_trial.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

- `tests/test_host_code.py`: every test passes. Before the change, tests 1, 2, 3, 6, 7, 8, 9, 10 (its refusing half), 11 and 15 fail; 4, 12, 13, 14, 16 and 17 (apart from the attribute it patches) describe the baseline and must pass on both sides.
- `tests/test_host_agents.py`, `tests/test_worktree.py`, `tests/test_session_files.py`, `tests/test_trial.py`: pass with no edit. `test_only_quality_is_agentless`, `test_quality_and_the_trace_still_work`, `test_the_vm_path_is_as_before` and `test_a_rebase_with_a_repo_yaml_that_does_not_load_changes_nothing` are the ones this change could break.
- `session.host_agents` is untouched: the diff of `session.py` shows no changed line inside that function, and `repo_settings.py`'s diff is the one comment.
- Read the two new refusals once as printed text: each says what was refused, why, that nothing ran or changed, and what to do.
- Leave the whole suite to verify; the repo's test block runs all of `tests/`, the new file included.

## Out of scope

Holes this change leaves open, as old holes:

- The engineer running the repo's test command, or `git rebase`, by hand in a run's worktree. Only the two recipes are refused.
- A run's code under a name of the engineer's: `git switch -c mine sssf/<id>`, a cherry-pick, a copy of the files, a merged run. `just quality` runs there.
- A detached HEAD at a run's commit when no local `sssf/` branch holds it any more (the branch was deleted, or it is a remote-tracking `origin/sssf/...` commit never made a local branch).
- An engineer-written agentless ADW gets the same check as `adw_quality`, and no more: one that starts an agent after `agentless=True` still skips `host_agents`.
- `host_agents: true`: both recipes run the run's code on the host, as documented.
- Running quality or rebase in a VM (a later request). Until then `just quality --adw-id <a VM run>` is refused under `host_agents: false`, though the baseline ran it in a VM (decision 4).
- `just merge`, which runs no checks; `just export`'s checks; the files uv reads from a run's tree (`specs/tasks/agent-commits-python-config.md`), which the recipe's own `uv run` reads in the worktree before the refusal.
- Not a hole, a message: in a `merge: ff_only` repo, `_merge`'s refusal still points at `just rebase`, which under `host_agents: false` then refuses and names discard-and-rerun. The merge message is not changed here.
- `adw_quality.py` run inside a VM's clone would refuse too (the clone is on the run's branch and its repo.yaml says `false`). Nothing in SSSF runs it there.

## For the engineer

Nothing in this plan needs a protected path outside `.claude/skills/sssf/`. This repo's own installed copy under `adws/` gets the change at the next SSSF update, not from this run.

One call to confirm: decision 4. The request's words refuse `--adw-id` for every worktree run, so a VM run's `just quality --adw-id <id>`, which at `ecf7e62` runs in a new VM, now refuses under `host_agents: false`. If you want that path kept, it is a one-line change in `worktree.run_code` (refuse only a record with no `sandbox`), plus a review of what `ensure` does on the host for that resume.
