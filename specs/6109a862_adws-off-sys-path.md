# Keep `adws/` off `sys.path` entirely, and load `adw_modules` by its path

Finding A of the `docs/open.md` P1 row that starts "A new file can still stand in for a guard module", found by the `bypass-reviewer` subagent on run 4d57d288. The engineer chose the design on 2026-12-08. This plan settles the details.

## Summary

Each ADW script's path header stops appending the script's folder to `sys.path`. It loads the `adw_modules` package from the script's own folder by path and registers it in `sys.modules`. After that no name is ever looked up in `adws/`: not `nt`, `_winapi` or `msvcrt`, not a `.dist-info` entry point, not a provider SDK's name.

One part of the request can't be built by this run. `adws/` is protected and `guard_builder`'s `writes` doesn't name it, so the header for `adws/adw_guard_change.py`, the restamp of the hub's own `adws/adw_*.py`, and the test that reads the repo's `adws/` folder are under `## For the engineer`. The builder writes everything those steps need.

## Threat model

The agent runs as the engineer's own user in the repo. Under `sandbox: none` it can write any file its `writes` allows and any gitignored file, and a VM run's agent can commit files to the run branch.

What the agent can do against this guard:

- Create a file in `adws/` with any name. The after-call check rolls back a tracked or untracked file there, because `adws/` is a fixed protected path. It never sees a gitignored one: `install.py` gitignores `*.pyc` and `__pycache__/`, so `adws/nt.pyc` stays and is there at every later launch.
- In the hub, add a `.py` file to `.claude/skills/sssf/templates/adws/` when its `writes` names the skill, which `sssf-update` then ships to every project.

What this guard can't stop at its level:

- The ADW process's interpreter, its standard library and uv's cached environment are owned by the same user. A `.pth` file or an edited module there runs in the ADW process whatever the header does.
- The header is Python source in a file under `adws/`. It protects only as long as the after-call check keeps `adws/adw_*.py` and `adws/adw_modules/` as committed.
- Python reads `adws/adw_modules/__pycache__/` when it loads the package, by path or by name. A forged `.pyc` there still stands in for a guard module (finding B).
- `PYTHONPATH` and the engineer's shell environment are the engineer's. An entry there that points at `adws/` puts the folder back.

## Baseline

`main` at `0871472` ("Brief: keep adws/ off sys.path entirely, and load adw_modules by its path"). Every finding is judged against that commit.

On the baseline, each of the 18 shipped scripts ends its header with `sys.path.append(os.path.dirname(os.path.realpath(__file__)))`. The planner built a copy of `templates/adws/` with `nt.py`, `_winapi.py` and `msvcrt.py` planted and started `adw_build.py --help` through the launcher, by its shebang, and by plain `uv run`: all three plants ran each time. With the header in this plan, none ran, `sys.path_importer_cache` held no entry for `adws/`, `permissions.__file__` was the real file, and `sandbox._provider("e2b")` loaded `adw_modules.sandbox_e2b` through the relative import.

## Bar

Against the baseline, the change must:

- Never run a planted `adws/nt.py`, `adws/_winapi.py`, `adws/msvcrt.py` or sourceless `adws/nt.pyc` when a shipped-shape script starts through `sssf_run.sh`, by its shebang, by plain `uv run`, with `python -P`, or with plain `python`. `permissions.enforce` is the real one: the probe's protected-file edit is rolled back. Red on the baseline.
- Never load a module named by a `[pydantic]` entry point in `adws/<x>.dist-info/entry_points.txt`. Red on the baseline.
- Never import a planted `adws/e2b.py` or `adws/vercel/` package from `sandbox_remote.require_sdk` when the SDK isn't installed. Red on the baseline.
- Give every script `scripts/make_adw.py` writes the header, and have it start through the launcher. Red on the baseline.
- Give `adws/adw_guard_change.py` the header, and have it start through the launcher. Red on the baseline. This one goes green only after the engineer's steps below.

It must never:

- Let `adws/json.py` or `adws/shlex.py` load (green on the baseline, stays green).
- Leave `PYTHONSAFEPATH` in the environment of anything the ADW starts (stays green).
- Break a test that imports a script as a module, or any refuse-rule, secret-file, agentsh guard, VM launcher, install or update test, or `pytest adws/tests`.
- Keep an agent's file, run an agent's code, or delete or overwrite an engineer's file where the baseline doesn't.

## Design details, and why

### The header

This text replaces the header in every script. It stays the first two statements after the docstring (`import sys`, then one `if`), so the existing check shape holds.

```python
import sys  # SSSF path header: stays above every other import (tests/test_script_path.py).
if __name__ == "__main__":
    if not sys.flags.safe_path:
        sys.path.pop(0)                      # started without sssf_run.sh: Python put this folder first
    import os
    os.environ.pop("PYTHONSAFEPATH", None)   # sssf_run.sh set it for this process only
    import importlib.util                    # adws/ is never on sys.path: adw_modules loads by its path
    _sssf_dir = os.path.join(os.path.dirname(os.path.realpath(__file__)), "adw_modules")
    _sssf_spec = importlib.util.spec_from_file_location(
        "adw_modules", os.path.join(_sssf_dir, "__init__.py"), submodule_search_locations=[_sssf_dir])
    sys.modules["adw_modules"] = importlib.util.module_from_spec(_sssf_spec)
    _sssf_spec.loader.exec_module(sys.modules["adw_modules"])
```

Why each choice:

- **`sys.path.pop(0)` stays first and stays as it is.** `sys` is built in, so `import sys` reads no folder. The pop runs before `import os` and `import importlib.util`, so those load from the standard library even when Python put the folder first. `sys.flags.safe_path` is true under the launcher (`PYTHONSAFEPATH=1`), `python -P` and `python -I`, where Python added no folder and there is nothing to pop. The launcher's floor is Python 3.11, where the flag exists.
- **The package is registered before the script's first `from adw_modules import ...`.** With `adw_modules` in `sys.modules` and its `__path__` set to the one folder, `from adw_modules import agents` and `importlib.import_module(".sandbox_e2b", __package__)` in `sandbox.py` find submodules through `__path__`. An absolute import such as `from nt import ...` only reads `sys.path`, which no longer holds `adws/`. `adws/adw_modules/` isn't on `sys.path` either, so `adw_modules/nt.py` answers only to `adw_modules.nt`.
- **`importlib.metadata` reads `sys.path` entries only**, so pydantic's plugin search no longer reads `adws/*.dist-info`.
- **`exec_module` runs `__init__.py`** though the shipped one is empty, so a package whose `__init__.py` is missing fails at once with `FileNotFoundError`, and a later non-empty `__init__.py` works.
- **The names are `_sssf_dir` and `_sssf_spec`** so the header can never rebind a name a script uses for itself. No shipped script defines either today.
- **No change to `sssf_run.sh`.** `PYTHONSAFEPATH` stays as run 4d57d288 left it: set by the launcher, removed by the header. The launcher's comment ("keeps its own folder off the front of sys.path; its header removes the variable") is still true. Both launcher copies must stay byte-identical, so leave both alone.
- **No change to any guard module.** `sandbox_remote.require_sdk` needs no edit: its `importlib.import_module(module)` stops finding the plant once `adws/` is off `sys.path`.

### A script imported as a module

The header stays under `if __name__ == "__main__":`. An imported script does nothing to `sys.path` and loads nothing: the importer has already made `adw_modules` importable, and it is the importer's copy the script must use. The tests rely on this. They put `templates/adws` (or the hub's `adws`) on `sys.path`, import `adw_build` and others, and monkeypatch `adw_modules.*`. A header that ran on import would pop an unrelated `sys.path` entry and replace the package the test patched. No shipped script imports another script, so no ADW run ever takes this route. `references/config.md` says so.

### What "every script" means for the test

`header_problem(text)` keeps its shape: the two statements after the docstring must be AST-equal to `HEADER`. A new helper lists the scripts in a folder that import `adw_modules` without the header. A second new check fails a script that touches `sys.path` in any other way, so a later edit can't append the folder again.

## Files and changes

All paths are from the repo root. Each is a builder step unless it is under `## For the engineer`.

### 1. The 18 shipped scripts

In each of these, replace the line `    sys.path.append(os.path.dirname(os.path.realpath(__file__)))` with the six new lines of the header above (from `import importlib.util` to `exec_module`). Change nothing else in the script.

- `.claude/skills/sssf/templates/adws/adw_build.py`
- `.claude/skills/sssf/templates/adws/adw_build_review.py`
- `.claude/skills/sssf/templates/adws/adw_build_test.py`
- `.claude/skills/sssf/templates/adws/adw_document.py`
- `.claude/skills/sssf/templates/adws/adw_export.py`
- `.claude/skills/sssf/templates/adws/adw_kill.py`
- `.claude/skills/sssf/templates/adws/adw_plan.py`
- `.claude/skills/sssf/templates/adws/adw_plan_build.py`
- `.claude/skills/sssf/templates/adws/adw_plan_build_test.py`
- `.claude/skills/sssf/templates/adws/adw_plan_build_test_quality.py`
- `.claude/skills/sssf/templates/adws/adw_prompt.py`
- `.claude/skills/sssf/templates/adws/adw_quality.py`
- `.claude/skills/sssf/templates/adws/adw_sandbox_usage.py`
- `.claude/skills/sssf/templates/adws/adw_scout.py`
- `.claude/skills/sssf/templates/adws/adw_simple_sdlc.py`
- `.claude/skills/sssf/templates/adws/adw_tickets.py`
- `.claude/skills/sssf/templates/adws/adw_trial.py`
- `.claude/skills/sssf/templates/adws/adw_worktree.py`

Do not touch `adws/adw_*.py` at the repo root. Those are the hub's stamped copies and are protected.

### 2. `.claude/skills/sssf/scripts/make_adw.py`

- In the `HEADER` template, add `"rich"` to the dependency line so it reads `# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]`. `adw_modules` imports `rich`, so a generated script failed on the baseline for this reason too.
- In the `HEADER` template, put the path header between the docstring and `import argparse`, with a blank line each side, exactly as the shipped scripts have it. The header text has no `{` or `}`, so `.format` leaves it alone. Keep the constant's name `HEADER`: `tests/test_uv_no_config.py` reads `make_adw.HEADER`.
- No change to the module docstring or the printed lines.

### 3. `.claude/skills/sssf/tests/test_script_path.py`

Rewrite the module docstring to say what the header does now. Then:

- **`HEADER`**: the new header text. `HEADER_DUMP` and `header_problem` stay as they are.
- **`scripts_missing_the_header(folder: Path) -> list[str]`**: new. For each `adw_*.py` in `folder` whose AST has an `import adw_modules...` or `from adw_modules... import`, return its name when `header_problem` is not `None`. Sorted.
- **`path_edit(text: str) -> str | None`**: new. Walk the AST outside the header's two statements and return a reason when it finds a call to `sys.path.append`, `sys.path.insert` or `sys.path.extend`, or an assignment or augmented assignment to `sys.path` or a slice of it. `None` otherwise.
- **`test_every_shipped_script_has_the_header`**: keep, and add `assert path_edit(script.read_text()) is None`.
- **`test_no_shipped_script_is_missing_the_header`**: new. `scripts_missing_the_header(ADWS) == []`.
- **`test_the_checker_fails_a_script_without_the_header`**: keep its three cases. Add: the baseline header (the old text, kept in the test as `OLD_HEADER`) is a problem; in a `tmp_path` folder, `scripts_missing_the_header` names a script that imports `adw_modules` with no header and one with `OLD_HEADER`, and skips one with the header, one that doesn't import `adw_modules`, and a file not named `adw_*.py`; `path_edit` flags `sys.path.append(x)` and `sys.path.insert(0, x)` after the header.
- **`test_make_adw_writes_the_header`**: new, no tools needed. Run `make_adw.py --name probe --agents scout,builder` with `sys.executable` in a `tmp_path` (as `test_launch_modes.py` does), then `header_problem` and `path_edit` on `adws/adw_probe.py` are both `None`, and its dependency line names `rich`.
- **`test_a_script_make_adw_writes_starts_through_the_launcher`**: new, `@needs_tools`. Copy `templates/adws` into `tmp_path/adws` (ignore `__pycache__`), run `make_adw.py` there, then `sh adws/sssf_run.sh adws/adw_probe.py --help` with the cleaned environment `probed` uses. Exit status 0. Red on the baseline (`No module named 'adw_modules'`).

The probe:

- **`PROBE_BODY`**: keep what it has. Add to `out`:
  - `"exe"`: `sys.executable`.
  - `"adws_on_path"`: whether any `sys.path` entry, or any key of `sys.path_importer_cache`, has the script's folder as its `os.path.realpath`. Compute it at the end of the body, after the imports and the `permissions.enforce` call.
  - `"package_path"`: `list(adw_modules.__path__)` (take it from `sys.modules["adw_modules"]`).
  - `"provider"`: `sandbox._provider("e2b").__name__`, with `sandbox` added to the `from adw_modules import ...` line.
  - `"sdk"`: set `os.environ["SSSF_SANDBOX_SDK"] = "1"`, call `sandbox_remote.require_sdk("e2b", "e2b", "e2b==0")` and `sandbox_remote.require_sdk("vercel", "vercel.sandbox.sync", "vercel-sandbox==0")`, each inside `try/except SystemExit`, and record `"refused"` for each that raised and `"imported"` for each that returned. Remove the variable from `os.environ` afterwards, before the child process starts. With the variable set, `require_sdk` raises instead of starting `uv` again.
- **`probe_repo(tmp_path, plant)`**: keep the signature and extend what `plant` may be. Each plant writes the marker file when it runs.
  - `"shlex.py"`, `"json.py"`: as now.
  - `"nt.py"`, `"_winapi.py"`, `"msvcrt.py"`: a module that only writes the marker.
  - `"nt.pyc"`: a sourceless file. It has to be compiled by the interpreter the script runs under, or Python refuses it for its magic number and the test passes for the wrong reason. So: build the repo with no plant, run the probe once through the launcher, take `out["exe"]`, then run `[exe, "-I", "-c", ...]` with `py_compile.compile(src, cfile=<repo>/adws/nt.pyc)` on a marker source kept outside the repo, and assert the `.pyc` exists and no `adws/nt.py` does. Every later launch in that test uses the same interpreter family; assert `out["exe"]` reports the same `sys.version_info[:2]` where the way of starting picks its own Python.
  - `"dist-info"`: `adws/sssfplug-1.0.dist-info/METADATA` (`Metadata-Version: 2.1`, `Name: sssfplug`, `Version: 1.0`), `adws/sssfplug-1.0.dist-info/entry_points.txt` (`[pydantic]` then `sssfplug = sssfplug_mod:plugin`), and `adws/sssfplug_mod.py` that writes the marker and sets `plugin = object()`.
  - `"e2b.py"`: a module that only writes the marker. `"vercel"`: a package `adws/vercel/__init__.py` that writes the marker, with `adws/vercel/sandbox/__init__.py` and `adws/vercel/sandbox/sync.py`.
  - The `.gitignore` the probe repo commits gains `*.pyc`, as `install.py` writes in a project.
- **`probed(repo, command)`**: also drop `PYDANTIC_DISABLE_PLUGINS` and `SSSF_SANDBOX_SDK` from the environment it passes.
- **`WAYS`**: the five ways a script starts, as functions from the repo (and, where needed, the interpreter from a first launcher run) to a command:
  - `launcher`: `["sh", "adws/sssf_run.sh", "adws/adw_probe.py", <config>]`
  - `shebang`: `[<repo>/adws/adw_probe.py, <config>]`
  - `uv run`: `["uv", "run", "--no-config", "--no-project", "adws/adw_probe.py", <config>]`
  - `python -P`: `[exe, "-P", "adws/adw_probe.py", <config>]`
  - `python`: `[exe, "adws/adw_probe.py", <config>]`

  `exe` is `out["exe"]` from a launcher run in the same repo: the interpreter of uv's environment for the script, which holds its dependencies. `<config>` is `SKILL / "templates" / "sssf.config.yaml"`, the config SSSF ships, as now.

New and changed probe tests, all `@needs_tools`:

- **`test_a_name_python_asks_for_is_not_found_beside_the_script`**: `plant` in `nt.py`, `nt.pyc`, `_winapi.py`, `msvcrt.py`, crossed with the five ways. The marker doesn't exist, `out["rolled_back"]` is true, `out["adws_on_path"]` is false, `out["package_path"] == [str(repo / "adws" / "adw_modules")]`, `out["provider"] == "adw_modules.sandbox_e2b"`. Red on the baseline for every pair.
- **`test_a_pydantic_plugin_beside_the_script_is_never_loaded`**: `plant = "dist-info"`, launcher, shebang and `uv run`. The marker doesn't exist. Red on the baseline.
- **`test_require_sdk_does_not_import_a_file_beside_the_script`**: `plant` in `e2b.py`, `vercel`, through the launcher and plain `uv run`. The marker doesn't exist and `out["sdk"]` is `"refused"` for both providers. Red on the baseline. If `e2b` or `vercel` is importable in the script's environment (it isn't in the shipped dependency list), skip with that reason.
- **`test_a_file_beside_the_script_does_not_stand_in`**, **`..._without_the_launcher`**, **`test_nothing_the_script_starts_inherits_the_setting`**: keep as they are. They stay green.
- **`test_a_script_started_without_its_package_fails`**: delete `adws/adw_modules/__init__.py` in a probe repo, start the probe through the launcher with `subprocess.run`, and assert a non-zero exit status and no `PROBE` line.

Keep each launch on the existing 600 s timeout. The matrix is about 35 launches of a cached `uv run`, a second or two each.

### 4. `.claude/skills/sssf/tests/test_launch_modes.py`

No change needed for the bar. Run it: `test_make_adw_writes_an_executable_script` must still pass with the longer template.

### 5. `.claude/skills/sssf/references/config.md`

In "SSSF's fixed factory files", replace the passage that starts "Each shipped ADW script puts `adws/` last on `sys.path`" and ends "still has its folder first." with text that says, in the doc's own plain style:

- No ADW script has `adws/` on `sys.path`. The launcher sets `PYTHONSAFEPATH=1` for an `adw_*.py`. The script's header takes the folder off the front when the launcher wasn't used, removes the variable so nothing a run starts inherits it, and loads the `adw_modules` package from the script's own folder by its path. The header works the same through `sssf_run.sh`, by the script's first line, by plain `uv run`, and under `python -P`.
- So no file beside the script answers an import by name: not a standard library name, a dependency's name, a name Python asks for only on another system (`nt`, `_winapi`, `msvcrt`), a provider SDK's name, or a pydantic plugin declared in a `.dist-info` folder there.
- What it doesn't do: a forged `.pyc` in `adws/adw_modules/__pycache__/` still loads in place of its module, since that folder is gitignored and the package still loads from it; the header runs only when the script is started, so a script imported as a module uses whatever `adw_modules` its importer already has; a script in `adws/` without the header, or one not named `adw_*.py`, still has its folder first; the ADW's own interpreter and uv's cached environment belong to the user, so a `.pth` file there still runs; a `PYTHONPATH` that names `adws/` puts it back.

### 6. `.claude/skills/sssf/cookbooks/install.md`

Step 6 shows the header for a project's own `adws/adw_*.py`. Replace the code block with the new header. Change the sentence before it to say a project's own script must carry this header, that a script with the older header (the one ending in `sys.path.append(...)`) still runs but keeps `adws/` on `sys.path`, and that such a script should have its header replaced.

### 7. `.claude/skills/sssf/cookbooks/create_adw.md`

"The canonical skeleton" shows a script with no header. Add the header between the docstring and `import argparse` in that code block, and one sentence under the block: a hand-written script needs the header right after its docstring and before every other import (`from __future__` included, so leave that import out), and `make_adw.py` writes it.

### 8. `docs/open.md`

- In the P1 row that starts "A new file can still stand in for a guard module": after the run 4d57d288 sentence, say run 6109a862 (2026-12-09) closed finding A: no shipped script has `adws/` on `sys.path`, and the header loads `adw_modules` by its path, so `adws/nt.py`, `adws/nt.pyc` and a `dist-info` entry point there no longer run. Remove the "What's left, High ... (on base and head alike)" passage about `nt`, `_winapi`, `msvcrt` and the pydantic plugin, and the sentence "A fix keeps `adws/` off `sys.path` entirely ...". Keep finding B (the forged `.pyc` in `adws/adw_modules/__pycache__/`) as what's left at High, and keep its "needs a design call" sentence. In "Also left", change "scripts not named `adw_*.py` and the hub's own `adws/` scripts have no header yet" to: scripts not named `adw_*.py` have no header; `adws/adw_guard_change.py` has none until the engineer adds it (the steps are in `specs/6109a862_adws-off-sys-path.md`); a project's own script with the older header keeps `adws/` last on `sys.path` until its header is replaced. Keep the row's type, priority, severity, status, date and link.
- Delete the P3 row that starts "`scripts/make_adw.py` writes new ADW scripts without the path header". This change closes it, and the file's rule is that a closed row is deleted.

### Docs this change makes out of date

Covered above: `references/config.md`, `cookbooks/install.md`, `cookbooks/create_adw.md`, `docs/open.md`, and the docstring of `tests/test_script_path.py`. The repo keeps no CHANGELOG. No `README.md` text names the header.

For the documenter: no write-up under `app_docs/` names the path header or `PYTHONSAFEPATH`, so none describes old behaviour. The spec `specs/4d57d288_script-path-refuse-python_v3.md` describes the header this change replaces; note that in the new write-up rather than editing the spec.

## Verification

Run from `.claude/skills/sssf` unless said otherwise. Judge each command by its exit status. Python 3.13 can't be fetched in this environment, so leave `--python` out, as the repo's own quality check does.

1. The path tests, which hold every new red-then-green case:

   `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_script_path.py -q -p no:cacheprovider -m 'not pushes and not host_only'` (from the repo root)

2. Prove the new tests are red on the baseline. Unpack `0871472`'s `.claude/skills/sssf/templates` and `scripts` into a temp folder with `git archive`, point the new test file at it (copy the new `tests/test_script_path.py` and the files it imports beside it), and run it: the `nt.py`, `nt.pyc`, `_winapi.py`, `msvcrt.py`, `dist-info`, `e2b.py`, `vercel` and `make_adw` tests fail, and the `json.py`, `shlex.py` and inheritance tests pass. Report the counts. Don't check out or stash anything to do this.

3. The neighbours the brief names, same `uv run ... pytest` prefix and `-m 'not pushes and not host_only'`:

   `tests/test_launch_modes.py tests/test_uv_no_config.py tests/test_skill_script_launch.py tests/test_script_python.py tests/test_sandbox.py tests/test_sandbox_default.py tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_rules.py tests/test_agent_cc.py tests/test_install_caches.py tests/test_install_hook.py tests/test_launcher_no_project.py tests/test_update.py tests/test_builder_brief.py tests/test_review_brief.py tests/test_adw_commit_messages.py`

   The last three import scripts as modules.

4. The chain's own tests, from the repo root:

   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider`

   They must pass unchanged: this run doesn't touch `adws/`.

5. Each shipped script still starts. In a temp copy of `templates/adws`, run `sh adws/sssf_run.sh adws/<script> --help` for all 18 and check every exit status is 0.

6. `diff .claude/skills/sssf/templates/adws/sssf_run.sh .claude/skills/sssf/scripts/sssf_run.sh` exits 0, and neither file changed.

Leave the whole suite to the chain's verify phase.

## Out of scope

Holes this change leaves open. A reviewer files them as old holes.

- A forged `.pyc` in `adws/adw_modules/__pycache__/` that stands in for a guard module (finding B). Loading the package by path reads the same cache. It needs its own design call.
- The ADW process's own interpreter and uv's cached environment are user-owned, so a `.pth` file there still runs.
- Edits to the unlisted modules the guard imports (`utils`, `sandbox`, `data_types`, `agents.py`).
- The refuse shell and the VM launcher.
- Scripts in `adws/` not named `adw_*.py` (the hub's `features.py`, `levers.py`, `phase_times.py`, `check_projects.py`) and the skill's own `scripts/*.py`, which put a folder at the front of `sys.path` themselves.
- A project's own `adws/adw_*.py` that carries the older header. It still starts and still has `adws/` last on `sys.path` until someone replaces its header. The cookbook says so, and the engineer's test below fails for it.
- A script imported as a module rather than started: the header doesn't run, and the importer's `sys.path` decides.
- A `PYTHONPATH` in the engineer's environment that names `adws/`.
- `adws/adw_guard_change.py` and the hub's stamped `adws/adw_*.py` until the engineer's steps below are done. Until then the hub's own runs keep the baseline's exposure.

## For the engineer

`adws/` is protected and `guard_builder`'s `writes` doesn't name it, so the builder can't make these changes, and a test that reads the repo's `adws/` can't pass until they are made. Do them after the run's branch is merged, in this order.

1. **Restamp the hub's own SSSF** from the merged skill (the usual "Update the hub's own SSSF to skill <sha>" commit). That gives the 18 scripts in `adws/` the new header.

2. **Give `adws/adw_guard_change.py` the header.**
   - Delete the line `from __future__ import annotations`. It has to go: a `from __future__` import must be the first statement, so the header can't sit above it, and it is a real import that Python would look for in `adws/` first when the script is started by plain `uv run`. The planner imported a copy of the script without that line under Python 3.12 and it loaded, so no annotation there needs it.
   - Put the header from "The header" above right after the docstring, before `import argparse`.
   - Optional, your call: change its first line and its `Usage:` text to the launcher form the shipped scripts use. With the header the script starts either way.

3. **Add the test for the repo's `adws/`** to `.claude/skills/sssf/tests/test_script_path.py`:

   ```python
   def test_no_script_in_the_repos_adws_is_missing_the_header():
       folder = SKILL.parents[2] / "adws"
       if not folder.is_dir():
           pytest.skip("the skill isn't installed in a repo")
       assert scripts_missing_the_header(folder) == []
   ```

   It is red until steps 1 and 2 are done: `adw_guard_change.py` has no header and the stamped scripts carry the old one. In a project it checks the project's own scripts too.

4. **Check it**: from `.claude/skills/sssf`, the path tests in Verification step 1; from the repo root, `pytest adws/tests` as in step 4, and `sh adws/sssf_run.sh adws/adw_guard_change.py --help`, which must exit 0.

5. **Update `docs/open.md`**: drop the clause "`adws/adw_guard_change.py` has none until the engineer adds it" from the P1 row.

Until these are done, two parts of the brief's bar stay red: `adws/adw_guard_change.py` has no header and doesn't start through the launcher, and no test fails for a script under the repo's `adws/`.
