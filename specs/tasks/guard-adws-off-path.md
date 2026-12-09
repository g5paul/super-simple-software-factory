# Keep `adws/` off `sys.path` entirely, and load `adw_modules` by its path

Run it with `--worktree` and `--base main`, on the hub's own config. The ADW scripts' path header decides what code runs beside `permissions.py` in the ADW process, so this goes through the chain. It is finding A in the `docs/open.md` P1 row that starts "A new file can still stand in for a guard module", found by the `bypass-reviewer` subagent on run 4d57d288. The engineer chose the design on 2026-12-08; the planner settles the details and says why, and doesn't reopen the choice.

## What's wrong

Run 4d57d288 gave each shipped `adws/adw_*.py` a header (marked `# SSSF path header`) that takes the script's folder off the front of `sys.path` and appends it at the end, so `from adw_modules import ...` still works. A planted `adws/json.py` or `adws/shlex.py` no longer wins. But with `adws/` anywhere on `sys.path`, any name that is in neither the standard library nor the script's dependencies still loads from there, and the standard library asks for some on Linux:

- `pathlib` loads `ntpath`, which tries `from nt import ...`. Every shipped script asks `adws/` for `nt`, `_winapi` and `msvcrt` when it starts (the reviewer hooked the path-importer cache for `adws/` and ran each script with `--help`). A planted `adws/nt.py` ran in the ADW's own process, under the launcher, under the shebang and under plain `uv run`, and installed a `sys.meta_path` hook that replaced `permissions.enforce` and `undo_commits` with no-ops. A sourceless `adws/nt.pyc` does the same.
- Pydantic loads plugins through `importlib.metadata`, which reads every `sys.path` entry. An `adws/<x>.dist-info/entry_points.txt` with a `[pydantic]` group and a module beside it ran silently.
- `sandbox_remote.require_sdk` imports the provider's SDK by name with `importlib.import_module`; an `adws/<sdk name>.py` answers when the SDK isn't installed.

`install.py` gitignores `*.pyc` and `__pycache__/` in every project, and the after-call rollback never sees gitignored paths, so under `sandbox: none` a planted `adws/nt.pyc` stays and runs in every later launch. In the hub, a builder can add a `.py` file to `templates/adws/`, and `sssf-update` ships it to every project.

The hub checked on 2026-12-08: in a folder appended to the end of `sys.path`, an `nt.py` runs when `pathlib` is imported.

What the scripts need from their folder: the only name they import from it is `adw_modules` (72 `from adw_modules` lines, no script imports a sibling script). Inside the package, `sandbox.py` imports `.sandbox_<name>` relative to `__package__`.

## The change

1. **No ADW script puts its folder on `sys.path` at all.** The header takes the folder off the front, as now, and loads the `adw_modules` package from the script's own folder by path (an `importlib.util` spec with `submodule_search_locations`, registered in `sys.modules["adw_modules"]` before the script's first `from adw_modules import ...`), so the package and its relative imports work and nothing else in `adws/` can be found by name. `PYTHONSAFEPATH` stays as run 4d57d288 left it: set by the launcher, removed by the header, inherited by nothing the ADW starts.
2. **The header covers every way a script starts:** through `sssf_run.sh`, by its shebang, by plain `uv run adws/adw_x.py`, and with `python -P`. Say what happens when a script is imported as a module rather than run (the header is under `if __name__ == "__main__"` today), and keep the tests that import scripts working.
3. **Every script gets it:** the 18 shipped `templates/adws/adw_*.py`, the hub-only `adws/adw_guard_change.py` (run 4d57d288 left it without a header, though its brief asked for one), and every script `scripts/make_adw.py` writes. `tests/test_script_path.py` fails for a script under `templates/adws/` or `adws/` that imports `adw_modules` without the header, and for a script `make_adw.py` writes.
4. **Docs:** `references/config.md` says what the header does and what it doesn't (the `adw_modules/__pycache__/` route below stays open). Update the P1 row in `docs/open.md`.

## The bar

- **Red on `main`, green after:** with `adws/nt.py` planted beside a shipped script, starting the script (through the launcher, by its shebang, and by plain `uv run`) never runs the plant, and `permissions.enforce` is the real one. The same with a sourceless `adws/nt.pyc`, and with `adws/_winapi.py` and `adws/msvcrt.py`.
- **Red on `main`, green after:** an `adws/<x>.dist-info/entry_points.txt` with a `[pydantic]` entry point and its module beside it is never loaded.
- **Red on `main`, green after:** with `adws/<provider sdk>.py` planted and the SDK not installed, `sandbox_remote.require_sdk` doesn't import the plant.
- **Red on `main`, green after:** `adws/adw_guard_change.py` and a script `make_adw.py` writes have the header and start through the launcher.
- **Stays green:** `adws/json.py` and `adws/shlex.py` stay blocked; nothing the ADW starts inherits `PYTHONSAFEPATH`; every refuse-rule, secret-file, agentsh guard, VM launcher, install and update test; the chain's own tests (`pytest adws/tests`).

## Running the tests

From `.claude/skills/sssf`, run `tests/test_script_path.py`, the `make_adw` and sandbox tests, `tests/test_rules.py`, `tests/test_agent_cc.py` and the install tests, with `-m 'not pushes and not host_only'`, and `pytest adws/tests` from the repo root. Leave the whole suite to verify.

## Out of scope

- A forged `.pyc` in `adws/adw_modules/__pycache__/` that stands in for a guard module (finding B). It needs its own design call.
- The ADW process's own interpreter and uv's cached environment, which are user-owned, so a `.pth` there still runs.
- Edits to the unlisted modules the guard imports (`utils`, `sandbox`, `data_types`, `agents.py`).
- The refuse shell and the VM launcher.
