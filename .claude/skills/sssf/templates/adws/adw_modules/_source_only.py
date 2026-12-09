"""Load the adw_modules package from .py source only.

An ADW script's path header reads this file, compiles it and runs it, before any import of
adw_modules. It puts one finder first on sys.meta_path. That finder answers for `adw_modules`
and every `adw_modules.<name>`, and for nothing else:

- `adw_modules` is `__init__.py` in this folder; `adw_modules.<name>` is `<name>.py` in it.
- Each is compiled from its source on every load.
- Any other `adw_modules...` name is refused here with ModuleNotFoundError, so Python's own
  path finder is never asked about this folder.

So nothing else in the folder is ever loaded: no `__pycache__/*.pyc`, no sourceless `.pyc`,
no extension module, no package folder. Nothing is written either. tests/test_script_path.py
pins it.
"""
import importlib.abc
import importlib.machinery
import os
import sys

PACKAGE = "adw_modules"


class SourceOnlyLoader(importlib.abc.Loader):
    """Compiles one .py file from its source. Reads and writes no bytecode cache."""

    def __init__(self, path):
        self.path = path

    def exec_module(self, module):
        with open(self.path, "rb") as handle:
            code = compile(handle.read(), self.path, "exec", dont_inherit=True)
        exec(code, module.__dict__)


class SourceOnlyFinder(importlib.abc.MetaPathFinder):
    """Answers for adw_modules and adw_modules.<name>, from `folder`'s .py files only."""

    def __init__(self, folder):
        self.folder = folder

    def find_spec(self, fullname, path=None, target=None):
        if fullname != PACKAGE and not fullname.startswith(PACKAGE + "."):
            return None
        leaf = "__init__" if fullname == PACKAGE else fullname[len(PACKAGE) + 1:]
        file = os.path.join(self.folder, leaf + ".py")
        if not leaf.isidentifier() or not os.path.isfile(file):
            # Refused here, not passed on: Python's own finder would search this folder.
            raise ModuleNotFoundError(
                f"No module named {fullname!r}: SSSF loads {PACKAGE} only from .py source files", name=fullname)
        spec = importlib.machinery.ModuleSpec(fullname, SourceOnlyLoader(file), origin=file,
                                              is_package=fullname == PACKAGE)
        spec.has_location = True             # modules get __file__
        if fullname == PACKAGE:
            spec.submodule_search_locations = [self.folder]
        return spec


if __name__ == "__sssf_source_only__":
    sys.meta_path.insert(0, SourceOnlyFinder(os.path.dirname(os.path.abspath(__file__))))
