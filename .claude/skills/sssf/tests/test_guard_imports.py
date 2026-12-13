"""The verdict code imports only guard modules, and no other module rebinds the guard.

Two static checks over `templates/adws`, each a function of a folder so the tests run them on
the real tree and on planted copies:

* `import_violations`: each guard module (but the two in LATER) imports nothing from
  `adw_modules` that is not itself guard code. `agent_cc` and `agent_pi` may also import
  their run-wiring modules (WIRING). A change to GUARD, LATER or WIRING is a guard change.
* `rebind_violations`: a non-guard module or ADW script does not rebind a guard name in
  plain sight (`permissions.enforce = ...`, `setattr`, `sys.modules[...] = ...`,
  `importlib.reload`). This trips on the plain forms; `exec`, `eval`, computed `getattr`,
  `gc` and `ctypes` stay out of its reach (docs/open.md).

Nothing here imports from the tree: both checks parse with `ast`.
"""

from __future__ import annotations

import ast
import shutil
from pathlib import Path

import pytest

TEMPLATE_ADWS = Path(__file__).resolve().parent.parent / "templates" / "adws"

GUARD = ["rules", "sssf_refuse", "secret_files", "permissions", "agent_cc", "agent_pi", "gates",
         "checkout", "_source_only", "repo_settings", "guard_run", "guard_env", "guard_types",
         "sandbox_openshell", "agentsh_guard", "agy_hook", "agy_guard", "agent_agy"]
LATER = {"sandbox_openshell", "agentsh_guard"}       # their imports are a later run's
WIRING = {"agent_cc": {"account", "budget", "prices", "session_files", "silence"},
          "agent_pi": {"account", "obs_relay", "session_files", "silence"},
          "agent_agy": {"account", "session_files", "silence"}}
PKG = "adw_modules"
GUARD_KEYS = {g for g in GUARD} | {f"{PKG}.{g}" for g in GUARD}


# ── imports ──────────────────────────────────────────────────────────────────

def _imported_modules(node):
    """The adw_modules modules an Import or ImportFrom names, or "?" for a level above 1."""
    if isinstance(node, ast.ImportFrom):
        if node.level > 1:
            return ["?"]
        if node.level == 1:
            if node.module is None:
                return [a.name for a in node.names]
            return [node.module.split(".")[0]]
        if node.module == PKG:
            return [a.name for a in node.names]
        if node.module and node.module.startswith(PKG + "."):
            return [node.module.split(".")[1]]
        return []
    out = []
    for alias in node.names:
        parts = alias.name.split(".")
        if parts[0] == PKG and len(parts) > 1:
            out.append(parts[1])
    return out


def _dynamic_import(node) -> bool:
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    return (isinstance(func, ast.Name) and func.id == "__import__") or (
        isinstance(func, ast.Attribute) and func.attr == "import_module"
        and isinstance(func.value, ast.Name) and func.value.id == "importlib")


def import_violations(adws: Path) -> list[str]:
    found = []
    for name in GUARD:
        if name in LATER:
            continue
        path = adws / PKG / f"{name}.py"
        if not path.is_file():
            found.append(f"{name} is not a file in {PKG}")
            continue
        allowed = set(GUARD) | WIRING.get(name, set())
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for target in _imported_modules(node):
                    if target not in allowed:
                        found.append(f"{name} → {target} (line {node.lineno})")
            elif name != "_source_only" and _dynamic_import(node):
                found.append(f"{name} → a dynamic import (line {node.lineno})")
    return found


# ── rebinding ────────────────────────────────────────────────────────────────

def _chain(node):
    """['a', 'b', 'c'] for a.b.c, else None."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return parts[::-1]
    return None


def _module_imports(tree):
    """(alias or chain tuple, module) for each module the file imports from adw_modules, and
    (name, module, original) for each name it imports from one."""
    modules, names = [], []
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level <= 1:
            if node.level == 1 and node.module is None or node.level == 0 and node.module == PKG:
                for a in node.names:
                    modules.append(((a.asname or a.name,), a.name))
            elif node.level == 1 or (node.module or "").startswith(PKG + "."):
                module = (node.module or "").removeprefix(PKG + ".").split(".")[0]
                for a in node.names:
                    names.append((a.asname or a.name, module, a.name))
        elif isinstance(node, ast.Import):
            for a in node.names:
                parts = a.name.split(".")
                if parts[0] == PKG and len(parts) > 1:
                    modules.append(((a.asname,) if a.asname else tuple(parts[:2]), parts[1]))
    return modules, names


def _is_guard_key(node) -> bool:
    return isinstance(node, ast.Constant) and node.value in GUARD_KEYS


def _sys_modules_guard(node) -> bool:
    """sys.modules[<a guard key>]"""
    return (isinstance(node, ast.Subscript) and _chain(node.value) == ["sys", "modules"]
            and _is_guard_key(node.slice))


def rebind_violations(adws: Path) -> list[str]:
    modules_dir = adws / PKG
    guard_files = {f"{g}" for g in GUARD}
    all_modules = {p.stem for p in modules_dir.glob("*.py")}
    nonguard = all_modules - guard_files
    parsed = {p: ast.parse(p.read_text()) for p in
              [modules_dir / f"{m}.py" for m in sorted(nonguard)] + sorted(adws.glob("adw_*.py"))}
    # Step 2's table: what each non-guard module re-exports from a guard module.
    reexports = {}
    for path, tree in parsed.items():
        if path.parent == modules_dir:
            _, names = _module_imports(tree)
            reexports[path.stem] = {orig for (_, mod, orig) in names if mod in guard_files}
    found = []
    for path, tree in parsed.items():
        modules, names = _module_imports(tree)
        roots = set()                                   # tuples that name a guard object
        for alias, module in modules:
            if module in guard_files:
                roots.add(alias)
            elif module in reexports:
                roots.update(alias + (n,) for n in reexports[module])
        for alias, module, orig in names:
            if module in guard_files or orig in reexports.get(module, ()):
                roots.add((alias,))

        def rooted(parts, strict):
            return parts is not None and any(
                tuple(parts[:len(r)]) == r and (len(parts) > len(r) or not strict) for r in roots)

        def guard_arg(node):
            return rooted(_chain(node), strict=False) or _sys_modules_guard(node)

        rel = path.relative_to(adws).as_posix()

        def flag(node, what):
            found.append(f"{rel}:{node.lineno}: {what}")

        def check_target(target, node):
            if isinstance(target, (ast.Tuple, ast.List)):
                for elt in target.elts:
                    check_target(elt, node)
            elif isinstance(target, ast.Attribute) and rooted(_chain(target), strict=True):
                flag(node, f"assigns {'.'.join(_chain(target))}")
            elif _sys_modules_guard(target):
                flag(node, "writes sys.modules under a guard key")

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    check_target(target, node)
            elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                check_target(node.target, node)
            elif isinstance(node, ast.Delete):
                for target in node.targets:
                    check_target(target, node)
            elif isinstance(node, ast.Call) and node.args:
                func, first = node.func, node.args[0]
                fchain = _chain(func)
                if fchain in (["setattr"], ["delattr"], ["builtins", "setattr"], ["builtins", "delattr"]):
                    if guard_arg(first):
                        flag(node, f"calls {'.'.join(fchain)} on a guard name")
                elif fchain in (["importlib", "reload"], ["reload"]):
                    if guard_arg(first):
                        flag(node, "reloads a guard module")
                elif fchain == ["sys", "modules", "pop"] and _is_guard_key(first):
                    flag(node, "pops a guard key from sys.modules")
    return found


# ── tests ────────────────────────────────────────────────────────────────────

def _copy(tmp_path: Path) -> Path:
    dest = tmp_path / "adws"
    shutil.copytree(TEMPLATE_ADWS, dest, ignore=shutil.ignore_patterns("__pycache__"))
    return dest


def _append(adws: Path, rel: str, text: str) -> None:
    path = adws / rel
    path.write_text((path.read_text() if path.exists() else "") + "\n" + text + "\n")


def test_the_verdict_code_imports_only_guard_modules():
    assert import_violations(TEMPLATE_ADWS) == []


def test_the_lists_name_real_files():
    modules = {p.stem for p in (TEMPLATE_ADWS / PKG).glob("*.py")}
    assert set(GUARD) <= modules
    for name, wiring in WIRING.items():
        assert name in GUARD
        assert wiring <= modules and not wiring & set(GUARD)
    assert LATER <= set(GUARD)


@pytest.mark.parametrize("rel, text, expected", [
    ("gates.py", "from . import utils", "gates → utils"),
    ("permissions.py", "def _plant():\n    from .worktree import git\n    return git", "permissions → worktree"),
    ("agent_cc.py", "from . import tracer", "agent_cc → tracer"),
    ("rules.py", "import adw_modules.utils", "rules → utils"),
    ("gates.py", "def _plant():\n    return __import__('adw_modules.utils')", "gates → a dynamic import"),
])
def test_a_planted_import_is_named(tmp_path, rel, text, expected):
    adws = _copy(tmp_path)
    _append(adws, f"{PKG}/{rel}", text)
    found = import_violations(adws)
    assert len(found) == 1 and found[0].startswith(expected), found


def test_the_guard_does_not_rebind_itself_anywhere_in_the_tree():
    assert rebind_violations(TEMPLATE_ADWS) == []


REBINDS = {
    "assign": ("worktree.py", "from . import permissions\npermissions.enforce = lambda *a, **k: None"),
    "setattr": ("tracer.py", "from . import rules\nsetattr(rules, 'breach', lambda *a, **k: None)"),
    "modules_assign": ("adw_build.py", "import sys\nsys.modules['adw_modules.permissions'] = sys"),
    "reload": ("quality.py", "import importlib\nfrom . import permissions\nimportlib.reload(permissions)"),
    "code": ("tracer.py", "from . import rules\nrules.breach.__code__ = (lambda *a, **k: None).__code__"),
    "name_imported": ("tracer.py", "from .rules import breach\nbreach.__defaults__ = ()"),
    "annotated": ("worktree.py", "from . import permissions\npermissions.enforce: object = None"),
    "augmented": ("worktree.py", "from . import permissions\npermissions.COUNT += 1"),
    "del": ("worktree.py", "from . import permissions\ndel permissions.enforce"),
    "delattr": ("worktree.py", "from . import permissions\ndelattr(permissions, 'enforce')"),
    "modules_del": ("adw_build.py", "import sys\ndel sys.modules['adw_modules.rules']"),
    "modules_pop": ("adw_build.py", "import sys\nsys.modules.pop('adw_modules.rules')"),
    "setattr_modules": ("tracer.py", "import sys\nsetattr(sys.modules['adw_modules.rules'], 'breach', None)"),
    "runner_attr": ("worktree.py", "from . import sandbox\nsandbox.LOCAL.run = lambda *a, **k: None"),
    "runner_class": ("worktree.py", "import subprocess\nfrom . import sandbox\n"
                     "sandbox.Local.run = lambda self, command, **kw: subprocess.CompletedProcess(command, 0, '', '')"),
    "runner_class_in_sandbox": ("sandbox.py", "import subprocess\n"
                                "Local.run = lambda self, command, **kw: subprocess.CompletedProcess(command, 0, '', '')"),
    "runner_attr_in_sandbox": ("sandbox.py", "LOCAL.run = lambda *a, **k: None"),
}


@pytest.mark.parametrize("form", sorted(REBINDS))
def test_a_planted_rebinding_is_caught_with_its_file_and_line(tmp_path, form):
    adws = _copy(tmp_path)
    rel, text = REBINDS[form]
    target = f"{rel}" if rel.startswith("adw_") else f"{PKG}/{rel}"
    _append(adws, target, text)
    found = rebind_violations(adws)
    assert len(found) == 1, found
    assert found[0].startswith(f"{target}:"), found


def test_ordinary_code_is_not_flagged(tmp_path):
    adws = _copy(tmp_path)
    _append(adws, f"{PKG}/worktree.py", "from . import sandbox\n"
            "def _ordinary(cfg, box):\n    cfg.defaults.data_root = 'x'\n    sandbox.use(box)\n")
    assert rebind_violations(adws) == []
