# Load `adw_modules` from `.py` source only

## Summary

Every shipped ADW script's path header loads the `adw_modules` package with Python's standard source loader and file finder. Those read three kinds of gitignored file from `adws/adw_modules/` that the after-call rollback never sees: a forged `__pycache__/*.pyc`, a sourceless `<name>/__init__.pyc` package, and an extension module `<name>.<suffix>.so`. Any of them replaces a guard module in the ADW process.

This change adds one tracked file, `adw_modules/_source_only.py`, and has the header read it, `compile()` it and run it. That file puts one finder first on `sys.meta_path`. The finder answers for `adw_modules` and every `adw_modules.<name>`, serves each only from a regular `.py` file compiled from its bytes on every load, and refuses every other `adw_modules...` name itself, so Python's own path finder is never asked about the folder. Nothing reads or writes a bytecode cache.

The engineer chose this design on 2026-12-09. This plan settles the details.

The builder for this run is `guard_builder`. Three parts can't be built by this run, because `adws/`, `CLAUDE.md` and the hub's config are protected and `guard_builder`'s `writes` doesn't name them: the hub's own stamped `adws/` (scripts and `_source_only.py`), the header of `adws/adw_guard_change.py`, and the lists that make the new file guard code in the hub. They are under `## For the engineer`.

## Threat model

The agent runs as the engineer's own user in the repo. Under `sandbox: none` it can write any file its `writes` allows and any gitignored file. A VM run's agent can commit files to the run branch.

What the agent can do against this guard:

- Write a gitignored file anywhere under `adws/adw_modules/`. `adws/` is a fixed protected path, so the after-call check rolls back a tracked or untracked file there. It never sees a gitignored one. `install.py` gitignores `__pycache__/` and `*.pyc` in every project, and many projects gitignore `*.so` (the hub does).
- Write such a file at any time, including mid-run, between the ADW's start and a module's first import. `sandbox._provider` imports `.sandbox_<name>` by name when a run first needs it.
- Compile a `.pyc` with the same interpreter the ADW runs under, and copy the real source's mtime and size into its header, so Python's cache check accepts it.

What this guard can't stop at its level:

- The ADW process's interpreter, its standard library and uv's cached environment belong to the same user. A `.pth` file or an edited module there runs in the ADW process whatever the header does, and can put its own finder ahead of this one.
- The header and `_source_only.py` are source files under `adws/`. They protect only while the after-call check keeps `adws/adw_*.py` and `adws/adw_modules/` as committed.
- A change to a `.py` file in `adws/adw_modules/` is loaded if the import happens before the after-call check rolls it back. The check sees that change; this plan is about the files it never sees.
- The header runs only when the script is started. A script imported as a module uses whatever `adw_modules` its importer has.
- `PYTHONPATH` and the shell environment are the engineer's.

## Baseline

`main` at `fac277a` ("Brief: load adw_modules from source only, with no bytecode cache"). Every finding is judged against that commit.

On the baseline each shipped script's header ends with six lines that build a spec with `importlib.util.spec_from_file_location("adw_modules", .../__init__.py, submodule_search_locations=[...])` and run its loader. That is the standard `SourceFileLoader` for `__init__.py`, and the standard `FileFinder` for every submodule.

The planner measured the baseline on 2026-12-09, on CPython 3.12, with a copy of `templates/adws/`, a probe script carrying the shipped header, and plain `python`:

| Plant | Baseline header | Header and `_source_only.py` from this plan |
|---|---|---|
| none | starts, writes 30+ files to `adw_modules/__pycache__/` | starts, no `__pycache__/` folder is made |
| forged `__pycache__/permissions.cpython-312.pyc` (real mtime and size) | planted code ran, `permissions.enforce` was the planted one | not loaded, `enforce` is the real one |
| forged `__pycache__/__init__.cpython-312.pyc` | planted code ran | not loaded |
| sourceless `permissions/__init__.pyc` | loaded in place of `permissions.py` | not loaded |
| `permissions.cpython-312-x86_64-linux-gnu.so` (a constructor that writes a marker) | the library was opened, its code ran | not opened |
| forged `__pycache__/sandbox_e2b.cpython-312.pyc`, planted after start, before `sandbox._provider("e2b")` | planted code ran | not loaded |
| `_source_only.py` deleted | (not used) | exit 1 with the `SSSF: can't read ...` message |

Start time for the probe (imports ten modules): 0.5–0.7 s on the baseline, 0.5–0.6 s with this plan. Compiling the package's own source on each start costs less than the measurement noise.

## Bar

Each probe runs through all five ways a script starts: the launcher, the shebang, `uv run`, `python -P` and plain `python`. Each `.pyc` is compiled by the interpreter the script runs under. Each plant test also proves its plant is live: the same interpreter, importing the package the standard way, runs the planted code.

Against the baseline, the change must:

- Never load a forged `adws/adw_modules/__pycache__/permissions.<tag>.pyc` that carries the real source's mtime and size. `permissions.enforce` is the real one and the probe's protected-file edit is rolled back. Red on the baseline.
- Never load a forged `adws/adw_modules/__pycache__/__init__.<tag>.pyc`. Red on the baseline.
- Never load a sourceless `adws/adw_modules/permissions/__init__.pyc` package. `permissions.enforce` is the real one. Red on the baseline.
- Never open an extension `adws/adw_modules/permissions<EXTENSION_SUFFIXES[0]>`. Red on the baseline. Skipped, with the reason, when there is no C compiler.
- Never load a forged cache file for `sandbox_e2b`, planted after the script has started and before `sandbox._provider("e2b")` first imports it. Red on the baseline.
- Write nothing under `adws/adw_modules/__pycache__/` when an ADW starts. Red on the baseline.
- Stop with a message, exit status not 0, when `adws/adw_modules/_source_only.py` is missing or unreadable. It never falls back to the old load.
- Give every script `scripts/make_adw.py` writes the new header.

It must never:

- Run any plant from run 6109a862: `nt.py`, `nt.pyc`, `_winapi.py`, `msvcrt.py`, the `dist-info` entry point, the provider SDK stand-ins, `json.py`, `shlex.py` (stays green).
- Put `adws/` on `sys.path` or in `sys.path_importer_cache`, or leave `PYTHONSAFEPATH` in the environment of anything the ADW starts (stays green).
- Break a test that imports a script as a module, or any refuse-rule, secret-file, agentsh guard, VM launcher, install or update test, or `pytest adws/tests`.
- Keep an agent's file, run an agent's code, or delete or overwrite an engineer's file where the baseline doesn't. Old `__pycache__/` folders stay on disk, unread; nothing deletes them.

## Out of scope

A reviewer files these as old holes:

- The skill's own scripts that import `adw_modules` the standard way (`agentsh_install.py`, `openshell_image.py`, `e2b_template.py`, `make_adw.py`), and the skill's tests. The engineer runs them; no agent starts them. They still read and write `__pycache__/`.
- The ADW process's interpreter, standard library and uv's cached environment. A `.pth` file or an edited module there still runs, and can replace `sys.meta_path`.
- Edits to the unlisted modules the guard imports (`utils`, `sandbox`, `data_types`, `agents.py`).
- The refuse shell (`sssf_refuse.py` runs as a script under `/usr/bin/python3 -IS` and imports only the standard library) and the VM launcher.
- Scripts in `adws/` not named `adw_*.py`, a `PYTHONPATH` naming `adws/`, a script imported as a module, and a project's own script with an older header. A script with run 6109a862's header still runs and still reads the cache until its header is replaced.
- A `.py` file in `adws/adw_modules/` changed or added by an agent. The after-call check sees it and rolls it back; a module imported between the write and the rollback loads the changed source, as on the baseline.
- The time between the hub's merge and each project's next update. Until then a project's scripts carry the old header.

## Design

### Why a meta path finder

The package's submodules are imported by name (`from adw_modules import agents`, `from . import sandbox`, `importlib.import_module(".sandbox_e2b", __package__)`). Python asks each finder on `sys.meta_path` in order. One finder put first, that answers for the whole `adw_modules` namespace, sees every one of those imports, the lazy ones included.

The finder must also refuse what it doesn't serve. If it returned `None` for a name with no `.py` file, Python would go on to its own `PathFinder`, which searches the package's `__path__` and would find a package folder, an extension module or a sourceless `.pyc` there. So for any name `adw_modules` or `adw_modules.<anything>` the finder either returns its own spec or raises `ModuleNotFoundError`.

The package's `__path__` stays `[<the adw_modules folder>]`, as on the baseline. An existing test asserts it, and `__path__` is what makes `adw_modules` a package.

### Why the file is opened once, without following a link

The loader opens `<name>.py` with `O_NOFOLLOW`, checks the open file is a regular file with `fstat`, and compiles the bytes it read from that same descriptor. A symlink, a folder or a FIFO named `<name>.py` is refused. `O_NONBLOCK` keeps an open of a FIFO from hanging before the check. There is no gap between the check and the read.

### `_source_only.py`

The planner ran this code against the baseline's plants (the table above). Use it as written unless a test shows a fault.

```python
"""Load the adw_modules package from .py source only.

An ADW script's path header reads this file, compiles it and runs it, before any import of
adw_modules. It puts one finder first on sys.meta_path. That finder answers for `adw_modules`
and every `adw_modules.<name>`, and for nothing else:

- `adw_modules` is `__init__.py` in this folder; `adw_modules.<name>` is `<name>.py` in it.
- Each is opened without following a link, must be a regular file, and is compiled from the
  bytes read, on every load.
- Any other `adw_modules...` name is refused here with ModuleNotFoundError, so Python's own
  path finder is never asked about this folder.

So nothing else in the folder is ever loaded: no `__pycache__/*.pyc`, no sourceless `.pyc`,
no extension module, no package folder. Nothing is written either. tests/test_script_path.py
pins it.
"""
import importlib.abc
import importlib.machinery
import importlib.util
import os
import stat
import sys

PACKAGE = "adw_modules"


class SourceOnlyLoader(importlib.abc.InspectLoader):
    """Compiles one .py file from its source. Reads and writes no bytecode cache."""

    def __init__(self, fullname, path):
        self.fullname = fullname
        self.path = path

    def _read(self):
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(self.path, flags)
        except OSError as error:
            raise ModuleNotFoundError(
                f"No module named {self.fullname!r}: SSSF loads {PACKAGE} only from .py source files, "
                f"and {self.path} can't be opened as one ({error.strerror})", name=self.fullname) from None
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise ModuleNotFoundError(
                    f"No module named {self.fullname!r}: SSSF loads {PACKAGE} only from .py source files, "
                    f"and {self.path} is not a regular file", name=self.fullname)
            return handle.read()

    def get_filename(self, fullname=None):
        return self.path

    def is_package(self, fullname):
        return fullname == PACKAGE

    def get_source(self, fullname):
        return importlib.util.decode_source(self._read())

    def get_code(self, fullname):
        return compile(self._read(), self.path, "exec", dont_inherit=True)

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        module.__dict__.pop("__cached__", None)   # there is no cache file for this module
        exec(self.get_code(module.__name__), module.__dict__)


class SourceOnlyFinder(importlib.abc.MetaPathFinder):
    """Answers for adw_modules and adw_modules.<name>, from `folder`'s .py files only."""

    def __init__(self, folder):
        self.folder = folder

    def find_spec(self, fullname, path=None, target=None):
        if fullname != PACKAGE and not fullname.startswith(PACKAGE + "."):
            return None
        if fullname == PACKAGE:
            leaf = "__init__"
        else:
            leaf = fullname[len(PACKAGE) + 1:]
            if not leaf.isidentifier():      # a dotted name, or one that isn't a file name
                raise ModuleNotFoundError(f"No module named {fullname!r}", name=fullname)
        file = os.path.join(self.folder, leaf + ".py")
        loader = SourceOnlyLoader(fullname, file)
        loader._read()                       # refuse here, so no other finder is asked
        spec = importlib.machinery.ModuleSpec(fullname, loader, origin=file, is_package=fullname == PACKAGE)
        spec.has_location = True             # modules get __file__
        if fullname == PACKAGE:
            spec.submodule_search_locations = [self.folder]
        return spec


def install(folder):
    """Put the finder for `folder` first on sys.meta_path, once."""
    if PACKAGE in sys.modules:
        raise ImportError(f"{PACKAGE} was imported before SSSF's source-only loader was set up")
    sys.meta_path[:] = [f for f in sys.meta_path if not isinstance(f, SourceOnlyFinder)]
    sys.meta_path.insert(0, SourceOnlyFinder(folder))


if __name__ == "__sssf_source_only__":
    install(os.path.dirname(os.path.abspath(__file__)))
```

Notes on it:

- It imports only the standard library, so nothing from `adws/` is needed to run it.
- The last two lines run only when the header runs the file, which passes `__name__` as `__sssf_source_only__`. A test that imports it as `adw_modules._source_only` installs nothing.
- `install` refuses when `adw_modules` is already in `sys.modules`: the finder can't help a package that's already loaded, so the script stops.
- The package itself is not imported eagerly. The script's first `from adw_modules import ...` asks the finder for `adw_modules`, which loads `__init__.py` from source. With `__init__.py` missing the finder raises `ModuleNotFoundError`, so `test_a_script_started_without_its_package_fails` stays green.
- `find_spec` reads the file once to refuse early and `get_code` reads it again to compile. Each read is its own open-check-read, so neither depends on the other.

### The header

The first six lines are unchanged from the baseline. The six lines from `import importlib.util` to `exec_module(...)` are replaced by these seven:

```python
import sys  # SSSF path header: stays above every other import (tests/test_script_path.py).
if __name__ == "__main__":
    if not sys.flags.safe_path:
        sys.path.pop(0)                      # started without sssf_run.sh: Python put this folder first
    import os
    os.environ.pop("PYTHONSAFEPATH", None)   # sssf_run.sh set it for this process only
    _sssf_file = os.path.join(os.path.dirname(os.path.realpath(__file__)), "adw_modules", "_source_only.py")
    try:                                     # adws/ is never on sys.path: adw_modules loads from .py source only
        with open(_sssf_file, "rb") as _sssf_source:
            _sssf_code = compile(_sssf_source.read(), _sssf_file, "exec")
    except OSError as _sssf_error:
        sys.exit(f"SSSF: can't read {_sssf_file} ({_sssf_error.strerror}), so adw_modules can't load. Restore it with git, or run `just sssf-update`.")
    exec(_sssf_code, {"__name__": "__sssf_source_only__", "__file__": _sssf_file})
```

It is still two top-level statements, so `header_problem` in the test keeps comparing two. `compile()` from bytes read by the header means no cache is involved in loading `_source_only.py` either. `sys.exit` with a string prints it to stderr and exits 1.

## Changes

All paths are from the repo root. Each is a builder step unless it is under `## For the engineer`.

### 1. New file `.claude/skills/sssf/templates/adws/adw_modules/_source_only.py`

Create it with the code in "Design". It isn't in `protected_files` yet, so `guard_builder`'s `**` and `.claude/skills/sssf/` cover it. `install.py` stamps every file under `templates/adws/adw_modules/`, so it ships with no change to `install.py`. Don't edit `.claude/skills/sssf/scripts/install.py`.

### 2. The 18 shipped scripts

In each, replace the six lines from `    import importlib.util` through `    _sssf_spec.loader.exec_module(sys.modules["adw_modules"])` with the seven new lines of the header (from `    _sssf_file = ...` to `    exec(_sssf_code, ...)`). Change nothing else in the script.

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

Do not touch `adws/adw_*.py` or `adws/adw_modules/` at the repo root. Those are the hub's stamped copies and are protected.

### 3. `.claude/skills/sssf/scripts/make_adw.py`

Replace the same six lines in its script template (lines 41–46 on the baseline) with the seven new ones. The template is filled with placeholders such as `{imports}`, and the new header holds braces (an f-string and a dict). Escape them the way the template's fill needs, so the written script's header is the header above, character for character in its code. `test_make_adw_writes_the_header` proves it.

### 4. `.claude/skills/sssf/tests/test_script_path.py`

This file isn't protected. Change it as follows.

**Header constants.** `HEADER` becomes the new header. Keep `OLD_HEADER` (run 4d57d288's, ending in `sys.path.append`). Add `PREVIOUS_HEADER`, the baseline's header (run 6109a862's, ending in `exec_module`). In `test_the_checker_fails_a_script_without_the_header`, add that `header_problem('"""doc"""\n' + PREVIOUS_HEADER)` is not `None`, and an `adw_previous.py` with `PREVIOUS_HEADER` that `scripts_missing_the_header` reports. Update the module docstring: the header runs `_source_only.py`, which loads the package from source only.

**The repo's own `adws/`.** `test_no_script_in_the_repos_adws_is_missing_the_header` reads the hub's stamped `adws/`, which keeps the baseline header until the engineer's update. Make the test follow the install it finds, with no later edit:

- When `adws/adw_modules/_source_only.py` exists in the repo, every `adw_*.py` there that imports `adw_modules` must carry the new header (today's check).
- When it doesn't exist, the install predates this change: each such script must carry the new header or `PREVIOUS_HEADER`. Say so in a comment, naming this run.

Give `scripts_missing_the_header` an optional second argument for the extra accepted header rather than a second checker. The shipped-template tests keep passing only the new header.

**Probe body.** In `PROBE_BODY`:

- Add `out["permissions_file"] = permissions.__file__` and `out["init_file"] = sys.modules["adw_modules"].__file__`.
- Just before the line that sets `out["provider"]`, add `out["lazy_early"] = "adw_modules.sandbox_e2b" in sys.modules`, then, when `sys.argv` has a third item, run it: `subprocess.run([sys.executable, "-I", sys.argv[2]], check=True)`. That is the mid-run plant.
- After the provider line, add `out["provider_file"]` (the provider module's `__file__`).
- At the end, add `out["pycache"]`: the sorted names in `adw_modules/__pycache__/`, or `None` when the folder doesn't exist.

`way()` takes optional extra arguments and appends them after the config path, for all five ways.

`probe_repo` adds `*.so` to the probe repo's `.gitignore`, and accepts the new plant names (they are written after the interpreter is known, like `nt.pyc`).

**Plant helpers.** Each is run by the interpreter the script runs under (`exe`, read from a launcher probe as the `nt.pyc` test does), with `-I`:

- `forge_pyc(exe, real_source, target, body)`: compile `body` with `compile(body, str(real_source), "exec")` and write `importlib.util.MAGIC_NUMBER`, four zero bytes, the real source's `int(st_mtime) & 0xFFFFFFFF` and `st_size & 0xFFFFFFFF` as 4-byte little-endian, then `marshal.dumps(code)`. `target` defaults to `importlib.util.cache_from_source(real_source)` as that interpreter computes it. Use only these public names.
- The planted bodies are small and stand alone, so they import without the real module's siblings:
  - for `permissions` (cache file and sourceless package): write the marker, then define `class PermissionBreach(Exception)`, and `snapshot` and `enforce` that take any arguments and return `None`;
  - for `__init__` and `sandbox_e2b`: write the marker.
- `build_extension(tmp_path, target, marker)`: a C file with `#include <stdio.h>` and a `__attribute__((constructor))` function that creates the marker, built with `cc -shared -fPIC -o <target>`. No `Python.h` is needed: Python opens the library before it looks for the init function, and the constructor runs at open. `pytest.skip` with the reason when `shutil.which("cc")` is `None`, and when the build fails (print the compiler's stderr in the reason).
- `plant_is_live(exe, repo, marker, module)`: run `[exe, "-B", "-I", "-c", "import sys; sys.path.insert(0, sys.argv[1]); import <module>", str(repo / "adws")]`, ignore its exit status, and assert the marker now exists. Call it at the end of each plant test, after the assertions on the probe, with the marker removed first if needed. It proves the plant is one Python accepts, so the test can't pass for the wrong reason (a bad magic number, a wrong mtime).

**New tests.** Each is `@needs_tools` and parametrized over `WAYS` (all five):

1. `test_a_forged_cache_file_never_loads`, parametrized over `permissions` and `__init__`: plant `__pycache__/<name>.<tag>.pyc` before the probe. Assert the marker doesn't exist, `out["rolled_back"]`, `out["permissions_file"]` is `adws/adw_modules/permissions.py` in the repo, `out["init_file"]` is `__init__.py` there, `out["adws_on_path"] is False`. Then `plant_is_live`.
2. `test_a_sourceless_package_never_loads`: plant `adws/adw_modules/permissions/__init__.pyc`, assert no `__init__.py` is beside it. Same assertions. Then `plant_is_live(..., "adw_modules.permissions")`.
3. `test_an_extension_module_never_loads`: plant `adws/adw_modules/permissions` + `importlib.machinery.EXTENSION_SUFFIXES[0]` as that interpreter reports it. Same assertions. Then `plant_is_live`.
4. `test_a_cache_file_planted_mid_run_never_loads`: write a small script that forges `__pycache__/sandbox_e2b.<tag>.pyc`, and pass its path as the probe's extra argument. Assert `out["lazy_early"] is False`, the marker doesn't exist, `out["provider"] == "adw_modules.sandbox_e2b"`, `out["provider_file"]` is the real `sandbox_e2b.py`. Then `plant_is_live(..., "adw_modules.sandbox_e2b")`.
5. `test_a_start_writes_no_bytecode_cache`: no plant. Assert `out["pycache"] is None` and that `adws/adw_modules/__pycache__` doesn't exist after the run. The launcher probe that reads `exe` must not leave one either, so check after both.
6. `test_a_script_without_the_source_only_file_stops_with_a_message` (one way through the launcher is enough, plus plain `python`): delete `adws/adw_modules/_source_only.py` from the probe repo. Assert the exit status is not 0, no `PROBE ` line, and stderr holds `_source_only.py` and `adw_modules can't load`.
7. `test_a_name_that_is_not_a_regular_py_file_is_refused` (no subprocess needed beyond one interpreter run, or in-process with the module loaded from its path under another name): with a `SourceOnlyFinder` over a temp folder, `find_spec("adw_modules.x")` raises `ModuleNotFoundError` when `x.py` is absent, is a folder, or is a symlink to a real `.py`; `find_spec("adw_modules.a.b")` raises; `find_spec("json")` returns `None`; a real `x.py` gives a spec whose loader is a `SourceOnlyLoader` and whose `cached`-derived file is never written. Load `_source_only.py` for this test with `importlib.util.spec_from_file_location` under a name other than `adw_modules._source_only`, so the test doesn't depend on how the suite imports the package.
8. `test_install_stamps_the_source_only_file`: only if an existing helper makes it a few lines (see `install()` in `tests/test_update.py`); otherwise assert the file exists under `templates/adws/adw_modules/` and leave stamping to the existing install tests.

Existing tests stay as they are, apart from the constants. `test_a_name_python_asks_for_is_not_found_beside_the_script` keeps asserting `out["package_path"] == [str(repo / "adws" / "adw_modules")]`.

On the baseline, tests 1–5 are red: 1, 2 and 4 by the marker, 3 by the marker (the probe also dies with `ImportError`), 5 by the folder.

### 5. Docs

- `.claude/skills/sssf/references/config.md`, the protected-files section (lines 593–608 on the baseline). Replace "and loads the `adw_modules` package from the script's own folder by its path" with what loads now: the header runs `adw_modules/_source_only.py`, and the package loads only from the folder's regular `.py` files, compiled from source at each start. Say what doesn't load: a `.pyc` in `__pycache__/`, a sourceless `.pyc`, an extension module, a package folder, a link named `<name>.py`. Say a start writes no `__pycache__/` there and that an old one stays on disk, unread. Delete the sentence that begins "What it doesn't do: a forged `.pyc` ..." up to its first semicolon, and keep the rest of that list. Add to the list: the skill's own scripts and tests import the package the standard way; a project's own script with the older header still reads the cache. In the paragraph "The check never sees gitignored files" (line 621), add that the shipped ADW scripts don't read `adw_modules/__pycache__/`.
- `.claude/skills/sssf/cookbooks/install.md`, the header block (lines 160–175): show the new header. Extend the sentence on older headers: a script with the header that ends in `exec_module(...)` still runs but loads `adw_modules` through Python's cache; replace it with this one.
- `.claude/skills/sssf/cookbooks/create_adw.md`, the header block (lines 64–75): show the new header.
- `.claude/skills/sssf/cookbooks/update_modules.md`: add a row for `_source_only.py` to the module table ("loads `adw_modules` from `.py` source only; run by each script's path header"), and add `_source_only.py` to the guard-code sentence (line 49).
- `docs/guide/troubleshooting.md`, under "Stops": an entry for **A script stops with "SSSF: can't read .../adw_modules/_source_only.py"**. Cause: the file is missing or unreadable, or the script's header is newer than the install. Fix: `git checkout -- adws/adw_modules/_source_only.py`, or `just sssf-update`.
- `docs/open.md`, the P1 row that starts "A new file can still stand in for a guard module": move the three routes (forged `.pyc`, sourceless package, extension module) from "What's left" to closed by this run, with the date 2026-12-09 and the run id `ec6426f7`. Say the skill ships it, and that the hub's own `adws/` and each project get it with their next update. Keep every "Also left" item, and add: the skill's own scripts and tests still load the package the standard way.
- No CHANGELOG exists. `SKILL.md` and `README.md` don't describe the header.

For the documenter: the `app_docs/` write-up of run 6109a862 says the header loads `adw_modules` by its path with `spec_from_file_location`. After this change the header runs `_source_only.py` instead. Note it in the new write-up; don't edit the old one.

## Verification

Run from `.claude/skills/sssf`, as the repo's own test command does, with `-m 'not pushes and not host_only'`:

```
uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_script_path.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

Then, the same way, the `make_adw` tests (in `tests/test_script_path.py` and `tests/test_launch_modes.py`), `tests/test_sandbox.py`, `tests/test_sandbox_remote.py`, `tests/test_rules.py`, `tests/test_agent_cc.py`, `tests/test_install_hook.py`, `tests/test_install_caches.py`, `tests/test_update.py` and `tests/test_sssf_update.py`. From the repo root:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider
```

Leave the whole suite to verify. Judge each command by its exit status.

What must hold:

- Every new test in step 4 passes, through all five ways. The extension test passes or skips with its reason.
- To show red on the baseline, run the new tests once against the baseline's scripts: `git stash` is not to be used; instead check the table under "Baseline", which the planner measured, and report in the envelope which new tests were seen red before the header change (build the tests first, run them, then change the header).
- `pytest adws/tests` passes with the hub's `adws/` untouched: 83 listed entries, 10 Python guards.
- No file under `adws/`, `CLAUDE.md` or `specs/` is changed.

## For the engineer

These paths are protected and `guard_builder`'s `writes` doesn't name them. Do them after the run's branch is merged, in this order.

1. **Update the hub's own install.** Run `just sssf-update`. It stamps `adws/adw_modules/_source_only.py` and the 18 scripts with the new header. Commit it. From then on `test_no_script_in_the_repos_adws_is_missing_the_header` demands the new header in every `adws/adw_*.py`, so do step 2 in the same sitting.
2. **`adws/adw_guard_change.py`.** Replace its header's six lines from `import importlib.util` to `exec_module(...)` (lines 42–47) with the seven new lines under "The header". Add `"_source_only.py"` to `GUARD_MODULES` (line 70), so the chain's guard diff shows a change to it.
3. **`adws/adw_sssf_config/sssf.config.yaml`.** Add to `defaults.protected_files`, right after the `checkout.py` entry, and at the same place in `guard_builder`'s `writes`:
   - `.claude/skills/sssf/templates/adws/adw_modules/_source_only.py`

   And after the `checkout.*` stand-in entry in both lists:
   - `.claude/skills/sssf/templates/adws/adw_modules/_source_only`
   - `.claude/skills/sssf/templates/adws/adw_modules/_source_only/`
   - `.claude/skills/sssf/templates/adws/adw_modules/_source_only.*`

   An ADW script reads `_source_only.py` by its full path, so no stand-in replaces it there. The stand-in entries are for the skill's tests and scripts, which import the package the standard way, and they keep the list uniform for `adws/tests/test_guard_paths.py`.
4. **`adws/tests/test_guard_paths.py`.** Add `MODULES + "_source_only.py"` to `LISTED` after `MODULES + "checkout.py"`. The stand-ins derive from it. The counts become 11 Python guards and 87 entries; rename the test that carries "83".
5. **`CLAUDE.md`.** Add `_source_only.py` to the guard-code list under "Guard changes".
6. **`docs/sssf.md`** (line 92): add `_source_only.py` to the shipped guard code the hub's `protected_files` list. It is true only after step 3, so it is here and not a builder step.
7. **The bypass reviewer's brief**, `.claude/agents/bypass-reviewer.md` and `adws/adw_data/prompt_engineering/bypass_reviewer/system.md`: add a line that `_source_only.py` decides which files load as `adw_modules` in an ADW process.
8. **`docs/open.md`**: once steps 1–2 are in, change the P1 row's "the hub's own `adws/` gets it with its next update" to done.
9. Optional: delete the old `adws/adw_modules/__pycache__/` folders. Nothing reads them from an ADW script now. The skill's tests still write one under `templates/`.

Until step 3, any builder may edit `templates/adws/adw_modules/_source_only.py`. Do step 3 before the next feature run.
