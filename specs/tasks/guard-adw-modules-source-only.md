# Load `adw_modules` from source only: no bytecode cache, no sourceless `.pyc`, no extension module

Run it with `--worktree` and `--base main`, on the hub's own config. The ADW scripts' path header decides which code runs as `permissions.py` and the other guard modules in the ADW process, so this goes through the chain. It is finding B in the `docs/open.md` P1 row that starts "A new file can still stand in for a guard module", plus two routes of the same kind found since. The engineer chose the design on 2026-12-09; the planner settles the details and says why, and doesn't reopen the choice.

## What's wrong

Run 6109a862 made every shipped `adws/adw_*.py` load the `adw_modules` package by its path, so `adws/` is never on `sys.path`. Python still loads three kinds of file from `adws/adw_modules/` that git ignores, and the after-call rollback never sees a gitignored file:

1. **A forged cache file.** `adws/adw_modules/__pycache__/permissions.<cache tag>.pyc`, compiled from a modified `permissions.py` with the real source's mtime and size in its header, loads in place of `permissions.py`. The header itself loads `__init__.py` with the standard source loader, which reads `__pycache__/__init__.<cache tag>.pyc` the same way. `install.py` gitignores `__pycache__/` and `*.pyc` in every project.
2. **A sourceless package.** `adws/adw_modules/permissions/__init__.pyc`, with no `__init__.py` beside it. Python's file finder tries a package folder before a module file, so `import adw_modules.permissions` loads it instead of `permissions.py`. Found by run 6109a862's chain review on base and head, 6 ways of starting a script: `permissions.enforce` did nothing and a protected `justfile` edit was not rolled back.
3. **An extension module.** `adws/adw_modules/permissions.<EXTENSION_SUFFIXES[0]>` (on this machine `permissions.cpython-312-x86_64-linux-gnu.so`). The file finder tries extension modules before `.py`. The hub's `.gitignore` has `*.so`, as many projects' do. Found by the hub on 2026-12-09, not yet probed.

Any of the 40 modules can be replaced this way, not only `permissions.py`, and a module imported lazily mid-run (`sandbox._provider` imports `.sandbox_<name>` by name) is read when it's first imported, which may be after an agent's call.

What the hub measured on 2026-12-09: `adw_simple_sdlc.py --help` starts in 0.2–0.4 s with caches and about 0.8 s with every cache off, the standard library's included.

## The change

1. **`adw_modules` loads from `.py` source only.** A new tracked file, `adws/adw_modules/_source_only.py` (shipped from `templates/adws/adw_modules/`), sets up the package: it registers `adw_modules` with a finder for the package's own folder that knows only `<name>.py` regular files, and a loader that compiles each from its source on every load. That loader never reads or writes a bytecode cache, never takes a sourceless `.pyc`, an extension module or a package folder, and so never reads `__pycache__`. `__init__.py` loads the same way. Every import of a submodule goes through it, the lazy ones mid-run included.
2. **The header runs that file by path.** It reads `_source_only.py`, `compile()`s it and runs it, so no cache is involved there either; the header grows by a line or two. The header's other parts stay as run 6109a862 left them: the folder off the front of `sys.path`, `PYTHONSAFEPATH` removed, `adws/` never on `sys.path`. A missing or unreadable `_source_only.py` stops the script with a message, never falls back to the old load.
3. **No trusted cache anywhere else.** SSSF writes no bytecode cache for `adw_modules`. Old `__pycache__` folders stay on disk, unread.
4. **Every script gets the new header:** the 18 shipped `templates/adws/adw_*.py`, every script `scripts/make_adw.py` writes, and the hub-only `adws/adw_guard_change.py` (an engineer step: `adws/` is outside the builder's writes). `tests/test_script_path.py`'s checks follow the new header.
5. **The new file is guard code.** It goes on every list the other guard modules are on: the hub's `protected_files` and `guard_builder`'s writes in `adws/adw_sssf_config/sssf.config.yaml`, the guard list in `CLAUDE.md`, and anything else the planner finds. What the builder can't write goes under "For the engineer".
6. **Docs:** `references/config.md` says what loads and what doesn't; `cookbooks/install.md` and `cookbooks/create_adw.md` show the new header; the P1 row in `docs/open.md` is updated. If the change adds an error an engineer can see (a missing `_source_only.py`), `docs/guide/troubleshooting.md` gets an entry.

## The bar

Each probe runs through all five ways a script starts, as `tests/test_script_path.py` does now: the launcher, the shebang, `uv run`, `python -P` and plain `python`. Each `.pyc` must be compiled by the interpreter the script runs under, or Python refuses it for its magic number and the test passes for the wrong reason.

- **Red on `main`, green after:** a forged `adws/adw_modules/__pycache__/permissions.<tag>.pyc` with the real source's mtime and size never loads. `permissions.enforce` is the real one, and the probe's protected-file edit is rolled back.
- **Red on `main`, green after:** the same for a forged `__pycache__/__init__.<tag>.pyc`.
- **Red on `main`, green after:** a sourceless `adws/adw_modules/permissions/__init__.pyc` package never loads, and `permissions.enforce` is the real one.
- **Red on `main`, green after:** an extension `adws/adw_modules/permissions<EXTENSION_SUFFIXES[0]>`, built with `cc` from a few lines of C, never loads. Skip, with the reason, when there's no C compiler.
- **Red on `main`, green after:** a forged cache file for a module the run imports lazily (`sandbox_e2b`, through `sandbox._provider`), planted after the script has started, never loads.
- **Green after:** an ADW start writes nothing under `adws/adw_modules/__pycache__/`.
- **Stays green:** every plant from run 6109a862 (`nt.py`, `nt.pyc`, `_winapi.py`, `msvcrt.py`, the `dist-info` entry point, the provider SDK stand-ins, `json.py`, `shlex.py`); nothing the ADW starts inherits `PYTHONSAFEPATH`; tests that import scripts as modules; every refuse-rule, secret-file, agentsh guard, VM launcher, install and update test; the chain's own tests (`pytest adws/tests`).

## Running the tests

From `.claude/skills/sssf`, run `tests/test_script_path.py`, the `make_adw`, sandbox, `test_rules.py`, `test_agent_cc.py` and install tests, with `-m 'not pushes and not host_only'`, and `pytest adws/tests` from the repo root. Leave the whole suite to verify.

## Out of scope

- The skill's own scripts that import `adw_modules` (`agentsh_install.py`, `openshell_image.py`, `e2b_template.py`, `make_adw.py`). The engineer runs them; no agent starts them.
- The ADW process's interpreter, standard library and uv's cached environment, which are user-owned, so a `.pth` or an edited module there still runs.
- Edits to the unlisted modules the guard imports (`utils`, `sandbox`, `data_types`, `agents.py`).
- The refuse shell (`sssf_refuse.py` runs as a script under `/usr/bin/python3 -IS` and imports only the standard library) and the VM launcher.
- Scripts in `adws/` not named `adw_*.py`, a `PYTHONPATH` naming `adws/`, a script imported as a module, and a project's own script with an older header.
