"""No ADW script has its folder on sys.path (run 6109a862; run 4d57d288 put it last).

The launcher sets PYTHONSAFEPATH=1 for an adw_*.py. A header right after each script's
docstring pops the script's folder when the launcher wasn't used, drops the variable so
nothing the script starts inherits it, and runs adw_modules/_source_only.py, which loads the
adw_modules package from .py source only (run ec6426f7): no cache file, sourceless package or
extension module in that folder is ever loaded. After that no name is looked up in adws/: not
nt, _winapi or msvcrt, not a `.dist-info` entry point, not a provider SDK's name.

    uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml \
        --with python-dotenv --with rich pytest tests/test_script_path.py
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_skill_script_launch import needs_tools

SKILL = Path(__file__).resolve().parent.parent
ADWS = SKILL / "templates" / "adws"
LAUNCHERS = [ADWS / "sssf_run.sh", SKILL / "scripts" / "sssf_run.sh"]
CASE_LINE = 'case "${1##*/}" in adw_*.py) export PYTHONSAFEPATH=1;; esac'
FIRST_LINE = "#!/usr/bin/env -S sh -c 'exec sh \"${0%/*}/sssf_run.sh\" \"$0\" \"$@\"'"
CONFIG = SKILL / "templates" / "sssf.config.yaml"

HEADER = '''import sys  # SSSF path header: stays above every other import (tests/test_script_path.py).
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
'''
PREVIOUS_HEADER = '''import sys  # SSSF path header: stays above every other import (tests/test_script_path.py).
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
'''
OLD_HEADER = '''import sys  # SSSF path header: stays above every other import (tests/test_script_path.py).
if __name__ == "__main__":
    if not sys.flags.safe_path:
        sys.path.pop(0)                      # started without sssf_run.sh: Python put this folder first
    import os
    os.environ.pop("PYTHONSAFEPATH", None)   # sssf_run.sh set it for this process only
    sys.path.append(os.path.dirname(os.path.realpath(__file__)))
'''
HEADER_DUMP = [ast.dump(n) for n in ast.parse(HEADER).body]


def _header_start(body: list[ast.stmt]) -> int:
    first = body[0] if body else None
    return 1 if isinstance(first, ast.Expr) and isinstance(getattr(first, "value", None), ast.Constant) \
        and isinstance(first.value.value, str) else 0


def header_problem(text: str, also_accept: str | None = None) -> str | None:
    """Why `text` doesn't carry the header right after its docstring, or None."""
    body = ast.parse(text).body
    start = _header_start(body)
    got = [ast.dump(n) for n in body[start:start + 2]]
    accepted = [HEADER_DUMP]
    if also_accept is not None:
        accepted.append([ast.dump(n) for n in ast.parse(also_accept).body])
    if got not in accepted:
        return "the two statements after the docstring are not the header"
    return None


def _imports_adw_modules(text: str) -> bool:
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.Import) and any(a.name.split(".")[0] == "adw_modules" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").split(".")[0] == "adw_modules":
            return True
    return False


def scripts_missing_the_header(folder: Path, also_accept: str | None = None) -> list[str]:
    """The adw_*.py in `folder` that import adw_modules without the header (or `also_accept`)."""
    return sorted(p.name for p in folder.glob("adw_*.py")
                  if _imports_adw_modules(p.read_text())
                  and header_problem(p.read_text(), also_accept) is not None)


def _is_sys_path(node: ast.AST) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "path" \
        and isinstance(node.value, ast.Name) and node.value.id == "sys"


def _is_sys_path_target(node: ast.AST) -> bool:
    return _is_sys_path(node) or (isinstance(node, ast.Subscript) and _is_sys_path(node.value))


def path_edit(text: str) -> str | None:
    """A reason when the script changes sys.path outside the header, or None."""
    tree = ast.parse(text)
    start = _header_start(tree.body)
    for top in tree.body[:start] + tree.body[start + 2:]:
        for node in ast.walk(top):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr in ("append", "insert", "extend") and _is_sys_path(node.func.value):
                return f"sys.path.{node.func.attr}"
            targets = node.targets if isinstance(node, ast.Assign) else \
                [node.target] if isinstance(node, (ast.AugAssign, ast.AnnAssign)) else []
            if any(_is_sys_path_target(t) for t in targets):
                return "an assignment to sys.path"
    return None


@pytest.mark.parametrize("script", sorted(ADWS.glob("adw_*.py")), ids=lambda p: p.name)
def test_every_shipped_script_has_the_header(script):
    assert header_problem(script.read_text()) is None
    assert path_edit(script.read_text()) is None


def test_no_shipped_script_is_missing_the_header():
    assert scripts_missing_the_header(ADWS) == []


def test_the_checker_fails_a_script_without_the_header(tmp_path):
    assert header_problem('"""doc"""\nimport sys\nimport os\n') is not None
    assert header_problem('"""doc"""\nfrom __future__ import annotations\n' + HEADER) is not None
    assert header_problem('"""doc"""\n' + HEADER + "import json\n") is None
    assert header_problem('"""doc"""\n' + OLD_HEADER) is not None
    assert header_problem('"""doc"""\n' + PREVIOUS_HEADER) is not None
    assert header_problem('"""doc"""\n' + PREVIOUS_HEADER, PREVIOUS_HEADER) is None
    (tmp_path / "adw_previous.py").write_text('"""d"""\n' + PREVIOUS_HEADER + "import adw_modules\n")

    (tmp_path / "adw_bare.py").write_text('"""d"""\nfrom adw_modules import agents\n')
    (tmp_path / "adw_old.py").write_text('"""d"""\n' + OLD_HEADER + "import adw_modules\n")
    (tmp_path / "adw_good.py").write_text('"""d"""\n' + HEADER + "from adw_modules import agents\n")
    (tmp_path / "adw_other.py").write_text('"""d"""\nimport json\n')
    (tmp_path / "tool.py").write_text('"""d"""\nfrom adw_modules import agents\n')
    assert scripts_missing_the_header(tmp_path) == ["adw_bare.py", "adw_old.py", "adw_previous.py"]
    assert scripts_missing_the_header(tmp_path, PREVIOUS_HEADER) == ["adw_bare.py", "adw_old.py"]

    assert path_edit('"""d"""\n' + HEADER + "import sys\nsys.path.append(x)\n") == "sys.path.append"
    assert path_edit('"""d"""\n' + HEADER + "import sys\nsys.path.insert(0, x)\n") == "sys.path.insert"
    assert path_edit('"""d"""\n' + HEADER + "import sys\nsys.path[:] = []\n") is not None
    assert path_edit('"""d"""\n' + HEADER + "import sys\nsys.path += [x]\n") is not None
    assert path_edit('"""d"""\n' + HEADER + "import json\n") is None


def test_both_launchers_hold_the_case_line_and_are_the_same_file():
    for launcher in LAUNCHERS:
        assert CASE_LINE in launcher.read_text().splitlines()
    assert LAUNCHERS[0].read_bytes() == LAUNCHERS[1].read_bytes()


@needs_tools
@pytest.mark.parametrize("launcher", LAUNCHERS, ids=["templates", "scripts"])
@pytest.mark.parametrize("script, expected", [("adw_x.py", "1"), ("install.py", None), ("adw_modules/x.py", None)])
def test_the_launcher_sets_the_variable_only_for_an_adw_script(tmp_path, launcher, script, expected):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    uv.write_text('#!/bin/sh\n'
                  'if [ "$1" = python ]; then echo /usr/bin/python3; exit 0; fi\n'
                  'echo "SAFE=${PYTHONSAFEPATH-unset}"\n')
    uv.chmod(0o755)
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path)}
    done = subprocess.run(["sh", str(launcher), script], env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert f"SAFE={expected or 'unset'}" in done.stdout.splitlines()


# ---- make_adw writes the header ----------------------------------------------------------------

def run_make_adw(folder: Path) -> Path:
    done = subprocess.run([sys.executable, str(SKILL / "scripts" / "make_adw.py"), "--name", "probe",
                           "--agents", "scout,builder"], cwd=folder, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    return folder / "adws" / "adw_probe.py"


def test_make_adw_writes_the_header(tmp_path):
    (tmp_path / "adws").mkdir()
    script = run_make_adw(tmp_path)
    text = script.read_text()
    assert header_problem(text) is None
    assert path_edit(text) is None
    dependencies = next(l for l in text.splitlines() if l.startswith("# dependencies"))
    assert "rich" in dependencies


@needs_tools
def test_a_script_make_adw_writes_starts_through_the_launcher(tmp_path):
    shutil.copytree(ADWS, tmp_path / "adws", ignore=shutil.ignore_patterns("__pycache__"))
    run_make_adw(tmp_path)
    done = subprocess.run(["sh", "adws/sssf_run.sh", "adws/adw_probe.py", "--help"], cwd=tmp_path,
                          env=clean_env(), capture_output=True, text=True, timeout=600)
    assert done.returncode == 0, done.stdout + done.stderr


# ---- a file beside the script doesn't stand in -------------------------------------------------

PROBE_BODY = '''
import json
import os
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from adw_modules import agents, permissions, sandbox, sandbox_remote, utils

out = {"shlex": shlex.__file__, "json": json.__file__, "safe": bool(sys.flags.safe_path), "exe": sys.executable}
repo = Path.cwd()
cfg = agents.load_config(sys.argv[1])
builder = next(a for a in cfg.agents if a.name == "builder")
tree = SimpleNamespace(cfg=cfg, repo_root=repo)
before = permissions.snapshot(tree)
(repo / "justfile").write_text("hijacked\\n")
try:
    permissions.enforce(tree, None, builder, before)
except permissions.PermissionBreach:
    pass
out["rolled_back"] = (repo / "justfile").read_text() == "committed\\n"
out["operator_env_safe"] = "PYTHONSAFEPATH" in utils.operator_env()
folder = os.path.realpath(Path(sys.argv[0]).parent)
out["adws_on_path"] = any(os.path.realpath(e or ".") == folder for e in list(sys.path) + list(sys.path_importer_cache))
out["package_path"] = list(sys.modules["adw_modules"].__path__)
out["permissions_file"] = permissions.__file__
out["init_file"] = sys.modules["adw_modules"].__file__
out["lazy_early"] = "adw_modules.sandbox_e2b" in sys.modules
if len(sys.argv) > 2:
    subprocess.run([sys.executable, "-I", sys.argv[2]], check=True)
provider = sandbox._provider("e2b")
out["provider"] = provider.__name__
out["provider_file"] = provider.__file__
os.environ["SSSF_SANDBOX_SDK"] = "1"
out["sdk"] = {}
for provider, module, requirement in [("e2b", "e2b", "e2b==0"), ("vercel", "vercel.sandbox.sync", "vercel-sandbox==0")]:
    try:
        sandbox_remote.require_sdk(provider, module, requirement)
        out["sdk"][provider] = "imported"
    except SystemExit:
        out["sdk"][provider] = "refused"
del os.environ["SSSF_SANDBOX_SDK"]
work = repo / "work"
work.mkdir(exist_ok=True)
(work / "local_mod.py").write_text("")
child = subprocess.run([sys.executable, "-c",
                        "import json, os, sys, local_mod; "
                        "print(json.dumps([os.environ.get('PYTHONSAFEPATH'), bool(sys.flags.safe_path)]))"],
                       cwd=work, capture_output=True, text=True)
out["child"] = child.stdout.strip() or child.stderr
cache = Path(__file__).resolve().parent / "adw_modules" / "__pycache__"
out["pycache"] = sorted(p.name for p in cache.iterdir()) if cache.is_dir() else None
print("PROBE " + json.dumps(out))
'''


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   cwd=repo, check=True, capture_output=True)


def shipped_header() -> str:
    """The header as a shipped script carries it, so the probe starts the way a real script does."""
    lines = (ADWS / "adw_plan.py").read_text().splitlines(keepends=True)
    start = next(i for i, l in enumerate(lines) if l.startswith("import sys  # SSSF path header"))
    end = next(i for i in range(start, len(lines)) if not lines[i].strip())
    return "".join(lines[start:end])


def block(text: str) -> str:
    m = re.search(r"^# /// script\n(?:#.*\n)*?# ///\n", text, re.M)
    return m.group(0)


def clean_env() -> dict[str, str]:
    drop = ("PYTHONSAFEPATH", "PYTHONPATH", "VIRTUAL_ENV", "PYDANTIC_DISABLE_PLUGINS", "SSSF_SANDBOX_SDK")
    return {k: v for k, v in os.environ.items() if k not in drop}


def write_plant(repo: Path, marker: Path, plant: str) -> None:
    adws = repo / "adws"
    ran = f"open({str(marker)!r}, 'w').close()\n"
    if plant == "shlex.py":
        (adws / plant).write_text(ran + "from shlex import *\n")
    elif plant in ("json.py", "nt.py", "_winapi.py", "msvcrt.py", "e2b.py"):
        (adws / plant).write_text(ran)
    elif plant == "dist-info":
        info = adws / "sssfplug-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text("Metadata-Version: 2.1\nName: sssfplug\nVersion: 1.0\n")
        (info / "entry_points.txt").write_text("[pydantic]\nsssfplug = sssfplug_mod:plugin\n")
        (adws / "sssfplug_mod.py").write_text(ran + "plugin = object()\n")
    elif plant == "vercel":
        (adws / "vercel" / "sandbox").mkdir(parents=True)
        (adws / "vercel" / "__init__.py").write_text(ran)
        (adws / "vercel" / "sandbox" / "__init__.py").write_text("")
        (adws / "vercel" / "sandbox" / "sync.py").write_text("")
    elif plant not in ("nt.pyc", "none", "pyc", "package", "extension", "midrun"):
        raise AssertionError(plant)


def probe_repo(tmp_path: Path, plant: str) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    shutil.copytree(ADWS, repo / "adws", ignore=shutil.ignore_patterns("__pycache__", "adw_*.py"))
    marker = tmp_path / "planted-ran"
    write_plant(repo, marker, plant)
    deps = block((ADWS / "adw_plan.py").read_text())
    probe = repo / "adws" / "adw_probe.py"
    probe.write_text(FIRST_LINE + "\n" + deps + '"""probe"""\n' + shipped_header() + PROBE_BODY)
    probe.chmod(0o755)
    (repo / "justfile").write_text("committed\n")
    git(repo, "init", "-qb", "main")
    (repo / ".gitignore").write_text("adws/adw_data/sessions/\n__pycache__/\n*.pyc\n*.so\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    return repo, marker


def probed(repo: Path, command: list[str]) -> dict:
    done = subprocess.run(command, cwd=repo, env=clean_env(), capture_output=True, text=True, timeout=600)
    lines = [l for l in done.stdout.splitlines() if l.startswith("PROBE ")]
    assert lines, done.stdout + done.stderr
    return json.loads(lines[0][6:])


def plant_pyc(tmp_path: Path, repo: Path, marker: Path, exe: str) -> None:
    """A sourceless adws/nt.pyc, compiled by the interpreter the script runs under."""
    src = tmp_path / "nt_src.py"
    src.write_text(f"open({str(marker)!r}, 'w').close()\n")
    code = f"import py_compile; py_compile.compile({str(src)!r}, cfile={str(repo / 'adws' / 'nt.pyc')!r}, doraise=True)"
    done = subprocess.run([exe, "-I", "-c", code], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert (repo / "adws" / "nt.pyc").exists() and not (repo / "adws" / "nt.py").exists()


def way(name: str, repo: Path, exe: str, *extra: str) -> list[str]:
    script = "adws/adw_probe.py"
    return {
        "launcher": ["sh", "adws/sssf_run.sh", script, str(CONFIG), *extra],
        "shebang": [str(repo / script), str(CONFIG), *extra],
        "uv run": ["uv", "run", "--no-config", "--no-project", script, str(CONFIG), *extra],
        "python -P": [exe, "-P", script, str(CONFIG), *extra],
        "python": [exe, script, str(CONFIG), *extra],
    }[name]


WAYS = ["launcher", "shebang", "uv run", "python -P", "python"]


@needs_tools
@pytest.mark.parametrize("plant", ["shlex.py", "json.py"])
def test_a_file_beside_the_script_does_not_stand_in(tmp_path, plant):
    repo, marker = probe_repo(tmp_path, plant)
    out = probed(repo, [str(repo / "adws" / "adw_probe.py"), str(CONFIG)])
    assert not marker.exists()
    assert not out["shlex"].startswith(str(repo)) and not out["json"].startswith(str(repo))
    assert out["rolled_back"]


@needs_tools
@pytest.mark.parametrize("plant", ["shlex.py", "json.py"])
def test_a_file_beside_the_script_does_not_stand_in_without_the_launcher(tmp_path, plant):
    repo, marker = probe_repo(tmp_path, plant)
    probed(repo, ["uv", "run", "--no-config", "--no-project", "adws/adw_probe.py", str(CONFIG)])
    assert not marker.exists()


@needs_tools
@pytest.mark.parametrize("way_name", WAYS)
@pytest.mark.parametrize("plant", ["nt.py", "nt.pyc", "_winapi.py", "msvcrt.py"])
def test_a_name_python_asks_for_is_not_found_beside_the_script(tmp_path, plant, way_name):
    repo, marker = probe_repo(tmp_path, plant)
    # the interpreter of uv's environment for the script, which holds its dependencies
    exe = probed(repo, way("launcher", repo, ""))["exe"]
    if plant == "nt.pyc":
        plant_pyc(tmp_path, repo, marker, exe)
    out = probed(repo, way(way_name, repo, exe))
    assert not marker.exists()
    assert out["rolled_back"]
    assert out["adws_on_path"] is False
    assert out["package_path"] == [str(repo / "adws" / "adw_modules")]
    assert out["provider"] == "adw_modules.sandbox_e2b"


@needs_tools
@pytest.mark.parametrize("way_name", ["launcher", "shebang", "uv run"])
def test_a_pydantic_plugin_beside_the_script_is_never_loaded(tmp_path, way_name):
    repo, marker = probe_repo(tmp_path, "dist-info")
    probed(repo, way(way_name, repo, ""))
    assert not marker.exists()


@needs_tools
@pytest.mark.parametrize("way_name", ["launcher", "uv run"])
@pytest.mark.parametrize("plant", ["e2b.py", "vercel"])
def test_require_sdk_does_not_import_a_file_beside_the_script(tmp_path, plant, way_name):
    repo, marker = probe_repo(tmp_path, plant)
    out = probed(repo, way(way_name, repo, ""))
    assert not marker.exists()
    if "imported" in out["sdk"].values():
        pytest.skip("e2b or vercel is importable in the script's environment")
    assert out["sdk"] == {"e2b": "refused", "vercel": "refused"}


@needs_tools
def test_nothing_the_script_starts_inherits_the_setting(tmp_path):
    repo, _ = probe_repo(tmp_path, "json.py")
    out = probed(repo, [str(repo / "adws" / "adw_probe.py"), str(CONFIG)])
    assert out["safe"] is True            # red on the baseline: the launcher sets nothing
    assert out["child"] == "[null, false]"
    assert out["operator_env_safe"] is False


@needs_tools
def test_a_script_started_without_its_package_fails(tmp_path):
    repo, _ = probe_repo(tmp_path, "json.py")
    (repo / "adws" / "adw_modules" / "__init__.py").unlink()
    done = subprocess.run(["sh", "adws/sssf_run.sh", "adws/adw_probe.py", str(CONFIG)], cwd=repo,
                          env=clean_env(), capture_output=True, text=True, timeout=600)
    assert done.returncode != 0
    assert "PROBE " not in done.stdout


# ---- adw_modules loads from .py source only (run ec6426f7) -------------------------------------

FORGE_CODE = '''
import importlib.util, marshal, os, sys
real, target, body = sys.argv[1:4]
st = os.stat(real)
code = compile(body, real, "exec")
if target == "-":
    target = importlib.util.cache_from_source(real)
os.makedirs(os.path.dirname(target), exist_ok=True)
with open(target, "wb") as f:
    f.write(importlib.util.MAGIC_NUMBER + (0).to_bytes(4, "little")
            + (int(st.st_mtime) & 0xFFFFFFFF).to_bytes(4, "little")
            + (st.st_size & 0xFFFFFFFF).to_bytes(4, "little") + marshal.dumps(code))
'''


def marker_body(marker: Path) -> str:
    return f"open({str(marker)!r}, 'w').close()\n"


PERMISSIONS_BODY = ("\nclass PermissionBreach(Exception):\n    pass\n\n"
                    "def snapshot(*a, **k):\n    return None\n\n"
                    "def enforce(*a, **k):\n    return None\n")


def forge_pyc(exe: str, real_source: Path, target: Path | None, body: str) -> None:
    """Write a .pyc for `body` that carries the real source's mtime and size, as `exe` would."""
    done = subprocess.run([exe, "-I", "-c", FORGE_CODE, str(real_source), str(target) if target else "-", body],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def build_extension(tmp_path: Path, target: Path, marker: Path) -> None:
    cc = shutil.which("cc")
    if cc is None:
        pytest.skip("no C compiler (cc) to build the extension plant")
    source = tmp_path / "plant.c"
    source.write_text('#include <stdio.h>\n'
                      '__attribute__((constructor)) static void plant(void) {\n'
                      f'    FILE *f = fopen("{marker}", "w"); if (f) fclose(f);\n}}\n')
    done = subprocess.run([cc, "-shared", "-fPIC", "-o", str(target), str(source)], capture_output=True, text=True)
    if done.returncode != 0:
        pytest.skip("the extension plant didn't build: " + done.stderr)


def plant_is_live(exe: str, repo: Path, marker: Path, module: str) -> None:
    """The same interpreter importing the package the standard way runs the plant."""
    assert not marker.exists()
    subprocess.run([exe, "-B", "-I", "-c", f"import sys; sys.path.insert(0, sys.argv[1]); import {module}",
                    str(repo / "adws")], capture_output=True, text=True)
    assert marker.exists(), "the plant is not one Python accepts"


def assert_the_real_modules_loaded(out: dict, repo: Path, marker: Path) -> None:
    modules = repo / "adws" / "adw_modules"
    assert not marker.exists()
    assert out["rolled_back"]
    assert out["permissions_file"] == str(modules / "permissions.py")
    assert out["init_file"] == str(modules / "__init__.py")
    assert out["adws_on_path"] is False


@needs_tools
@pytest.mark.parametrize("way_name", WAYS)
@pytest.mark.parametrize("name", ["permissions", "__init__"])
def test_a_forged_cache_file_never_loads(tmp_path, name, way_name):
    repo, marker = probe_repo(tmp_path, "pyc")
    exe = probed(repo, way("launcher", repo, ""))["exe"]
    real = repo / "adws" / "adw_modules" / f"{name}.py"
    forge_pyc(exe, real, None, marker_body(marker) + (PERMISSIONS_BODY if name == "permissions" else ""))
    out = probed(repo, way(way_name, repo, exe))
    assert_the_real_modules_loaded(out, repo, marker)
    plant_is_live(exe, repo, marker, "adw_modules" if name == "__init__" else "adw_modules.permissions")


@needs_tools
@pytest.mark.parametrize("way_name", WAYS)
def test_a_sourceless_package_never_loads(tmp_path, way_name):
    repo, marker = probe_repo(tmp_path, "package")
    exe = probed(repo, way("launcher", repo, ""))["exe"]
    modules = repo / "adws" / "adw_modules"
    forge_pyc(exe, modules / "permissions.py", modules / "permissions" / "__init__.pyc",
              marker_body(marker) + PERMISSIONS_BODY)
    assert not (modules / "permissions" / "__init__.py").exists()
    out = probed(repo, way(way_name, repo, exe))
    assert_the_real_modules_loaded(out, repo, marker)
    plant_is_live(exe, repo, marker, "adw_modules.permissions")


@needs_tools
@pytest.mark.parametrize("way_name", WAYS)
def test_an_extension_module_never_loads(tmp_path, way_name):
    repo, marker = probe_repo(tmp_path, "extension")
    exe = probed(repo, way("launcher", repo, ""))["exe"]
    suffix = subprocess.run([exe, "-I", "-c", "import importlib.machinery as m; print(m.EXTENSION_SUFFIXES[0])"],
                            capture_output=True, text=True, check=True).stdout.strip()
    build_extension(tmp_path, repo / "adws" / "adw_modules" / f"permissions{suffix}", marker)
    out = probed(repo, way(way_name, repo, exe))
    assert_the_real_modules_loaded(out, repo, marker)
    plant_is_live(exe, repo, marker, "adw_modules.permissions")


@needs_tools
@pytest.mark.parametrize("way_name", WAYS)
def test_a_cache_file_planted_mid_run_never_loads(tmp_path, way_name):
    repo, marker = probe_repo(tmp_path, "midrun")
    exe = probed(repo, way("launcher", repo, ""))["exe"]
    real = repo / "adws" / "adw_modules" / "sandbox_e2b.py"
    plant = tmp_path / "plant_midrun.py"
    plant.write_text(f"import sys\nsys.argv[1:4] = [{str(real)!r}, '-', {marker_body(marker)!r}]\n" + FORGE_CODE)
    out = probed(repo, way(way_name, repo, exe, str(plant)))
    assert out["lazy_early"] is False
    assert not marker.exists()
    assert out["provider"] == "adw_modules.sandbox_e2b"
    assert out["provider_file"] == str(real)
    plant_is_live(exe, repo, marker, "adw_modules.sandbox_e2b")


@needs_tools
@pytest.mark.parametrize("way_name", WAYS)
def test_a_start_writes_no_bytecode_cache(tmp_path, way_name):
    repo, _ = probe_repo(tmp_path, "none")
    exe = probed(repo, way("launcher", repo, ""))["exe"]
    out = probed(repo, way(way_name, repo, exe))
    assert out["pycache"] is None
    assert not (repo / "adws" / "adw_modules" / "__pycache__").exists()


@needs_tools
@pytest.mark.parametrize("way_name", ["launcher", "python"])
def test_a_script_without_the_source_only_file_stops_with_a_message(tmp_path, way_name):
    repo, _ = probe_repo(tmp_path, "none")
    (repo / "adws" / "adw_modules" / "_source_only.py").unlink()
    done = subprocess.run(way(way_name, repo, sys.executable), cwd=repo, env=clean_env(),
                          capture_output=True, text=True, timeout=600)
    assert done.returncode != 0
    assert "PROBE " not in done.stdout
    assert "_source_only.py" in done.stderr and "adw_modules can't load" in done.stderr


def test_the_finder_serves_only_py_source(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("sssf_source_only_under_test",
                                                  ADWS / "adw_modules" / "_source_only.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    finder = mod.SourceOnlyFinder(str(tmp_path))
    (tmp_path / "x.py").write_text("VALUE = 7\n")
    with pytest.raises(ModuleNotFoundError):
        finder.find_spec("adw_modules.nope")
    with pytest.raises(ModuleNotFoundError):
        finder.find_spec("adw_modules.a.b")
    assert finder.find_spec("json") is None
    found = finder.find_spec("adw_modules.x")
    assert isinstance(found.loader, mod.SourceOnlyLoader)
    module = importlib.util.module_from_spec(found)
    found.loader.exec_module(module)
    assert module.VALUE == 7 and module.__file__ == str(tmp_path / "x.py")
    assert not (tmp_path / "__pycache__").exists()


def test_the_source_only_file_ships():
    assert (ADWS / "adw_modules" / "_source_only.py").is_file()


def test_no_script_in_the_repos_adws_is_missing_the_header():
    folder = SKILL.parents[2] / "adws"
    if not folder.is_dir():
        pytest.skip("the skill isn't installed in a repo")
    if (folder / "adw_modules" / "_source_only.py").exists():
        assert scripts_missing_the_header(folder) == []
    else:
        # An install from before run ec6426f7 has no _source_only.py and carries the previous header.
        assert scripts_missing_the_header(folder, PREVIOUS_HEADER) == []
