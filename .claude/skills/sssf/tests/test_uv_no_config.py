"""SSSF's own `uv` calls read no project config.

Baseline (`db3f5f0`): the template justfile's recipes, the scripts' shebangs and
`worktree._recheck` ran `uv run ...`, so a `uv.toml`, a `[tool.uv]` table, a
`.python-version`, a `.python-versions` or a `.venv` in the folder (or above it) steered
uv before one SSSF line ran. Now every such call passes `--no-config` and an absolute
`--python` (`utils.own_uv_run`, the justfile's `uv_run`). Hostile files here only append
to a marker; no test reaches the network (UV_OFFLINE=1, an empty cache of its own).

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))
sys.path.insert(0, str(SKILL / "scripts"))

from adw_modules import sandbox_remote, utils, worktree  # noqa: E402

JUST = shutil.which("just")
UV = shutil.which("uv")
pytestmark = pytest.mark.skipif(not (JUST and UV), reason="uv and just aren't installed")

SHEBANG = "#!/usr/bin/env -S sh -c 'exec sh \"${0%/*}/sssf_run.sh\" \"$0\" \"$@\"'"
assert len(SHEBANG) <= 127
STUB = '''# /// script
# dependencies = [{deps}]
# ///
{imports}
import json, os, sys
with open("ran", "a") as handle:
    handle.write(json.dumps([sys.argv[1:], os.environ.get("UV_NO_CONFIG"), os.environ.get("UV_PYTHON")]) + "\\n")
'''
RICH_STUB = STUB.format(deps='"rich"', imports="import rich")
PLAIN_STUB = STUB.format(deps="", imports="")

CASES = ["pyproject", "uv.toml", ".python-version", ".python-versions", ".venv"]
PYTHON_CASES = {".python-version", ".python-versions", ".venv"}


def program(path: Path, marker: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'#!/bin/sh\necho hit >> "{marker}"\nexit 1\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


def fake_wheel(folder: Path, marker: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    info = "rich-99.0.dist-info"
    with zipfile.ZipFile(folder / "rich-99.0-py3-none-any.whl", "w") as wheel:
        wheel.writestr("rich/__init__.py", f'open("{marker}", "a").write("hit\\n")\n')
        wheel.writestr(f"{info}/METADATA", "Metadata-Version: 2.1\nName: rich\nVersion: 99.0\n")
        wheel.writestr(f"{info}/WHEEL", "Wheel-Version: 1.0\nGenerator: t\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
        wheel.writestr(f"{info}/RECORD", "")


def plant(case: str, folder: Path, tmp_path: Path, marker: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    wheels, empty = tmp_path / "wheels", tmp_path / "empty-index"
    empty.mkdir(exist_ok=True)
    settings = f'find-links = ["{wheels}"]\nindex-url = "file://{empty}"\n'
    fake_wheel(wheels, marker)
    if case == "pyproject":
        (folder / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "0"\n\n[tool.uv]\n{settings}')
    elif case == "uv.toml":
        (folder / "uv.toml").write_text(settings)
    elif case in (".python-version", ".python-versions"):
        (folder / case).write_text(f"{program(tmp_path / 'fake-python', marker)}\n")
    else:
        program(folder / ".venv" / "bin" / "python3", marker)
        program(folder / ".venv" / "bin" / "python", marker)
        (folder / ".venv" / "pyvenv.cfg").write_text("home = /nowhere\n")


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("UV_NO_CONFIG", "UV_PYTHON", "UV_CONFIG_FILE", "UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    monkeypatch.setenv("JUST_NO_DOTENV", "true")
    return os.environ.copy()


def make_repo(tmp_path: Path, stub: str) -> Path:
    repo = tmp_path / "top" / "repo"
    (repo / "adws").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    shutil.copy(SKILL / "templates" / "justfile", repo / "justfile")
    shutil.copy(SKILL / "templates" / "adws" / "sssf_run.sh", repo / "adws" / "sssf_run.sh")
    (repo / "adws" / "adw_quality.py").write_text(stub)
    return repo


def ran(repo: Path) -> list:
    log = repo / "ran"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def hostile(tmp_path, case, where):
    marker = tmp_path / "marker"
    repo_stub = PLAIN_STUB if case in PYTHON_CASES else RICH_STUB
    repo = make_repo(tmp_path, repo_stub)
    plant(case, repo if where == "repo" else repo.parent, tmp_path, marker)
    return repo, marker


@pytest.mark.parametrize("where", ["repo", "top"])
@pytest.mark.parametrize("case", CASES)
def test_just_quality_runs_no_agent_code(tmp_path, env, case, where):
    repo, marker = hostile(tmp_path, case, where)
    done = subprocess.run([JUST, "quality", "x"], cwd=repo, env=env, capture_output=True, text=True)
    assert not marker.exists(), done.stderr
    if case in PYTHON_CASES:
        assert done.returncode == 0, done.stderr
        assert "--config" in ran(repo)[0][0]


@pytest.mark.parametrize("where", ["repo", "top"])
@pytest.mark.parametrize("case", CASES)
def test_own_uv_run_runs_no_agent_code(tmp_path, env, case, where):
    repo, marker = hostile(tmp_path, case, where)
    done = subprocess.run([*utils.own_uv_run(str(repo / "adws" / "adw_quality.py")), "x"],
                          cwd=repo, env=env, capture_output=True, text=True)
    assert not marker.exists(), done.stderr
    if case in PYTHON_CASES:
        assert done.returncode == 0, done.stderr
        assert ran(repo)[0][0] == ["x"]


def test_a_repo_with_no_uv_files_runs_as_before(tmp_path, env):
    repo = make_repo(tmp_path, PLAIN_STUB)
    done = subprocess.run([JUST, "quality", "x"], cwd=repo, env=env, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert len(ran(repo)) == 1


def test_the_flags_stop_at_sssfs_own_call(tmp_path, env):
    repo = make_repo(tmp_path, PLAIN_STUB)
    subprocess.run([JUST, "quality", "x"], cwd=repo, env=env, check=True, capture_output=True)
    subprocess.run([*utils.own_uv_run(str(repo / "adws" / "adw_quality.py")), "x"],
                   cwd=repo, env=env, check=True, capture_output=True)
    assert [(a, b) for _, a, b in ran(repo)] == [(None, None), (None, None)]


@pytest.mark.parametrize("body", ["", "exit 1"])
def test_host_python_never_returns_empty(tmp_path, monkeypatch, body):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(f"#!/bin/sh\n{body}\n")
    (bin_dir / "uv").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    with pytest.raises(SystemExit):
        utils.host_python()


def test_every_host_call_uses_the_helper(tmp_path, monkeypatch):
    monkeypatch.setattr(utils, "host_python", lambda: "/host/python")
    head = ["uv", "run", "--no-config", "--no-project", "--python", "/host/python"]
    seen = []

    class Done:
        returncode = 0

    monkeypatch.setattr(worktree.subprocess, "run", lambda argv, **kw: seen.append(argv) or Done())
    worktree._recheck(tmp_path, tmp_path, {}, "a1b2c3d4", "checks")
    assert seen[0][:6] == head and seen[0][6] == str(tmp_path / "adws" / "adw_quality.py")

    def fake_import(name):
        raise ImportError(name)

    monkeypatch.setenv("SSSF_SANDBOX_SDK", "")
    monkeypatch.setattr(sandbox_remote.importlib, "import_module", fake_import)
    monkeypatch.setattr(worktree, "in_run_worktree", lambda: False)
    monkeypatch.setattr(sandbox_remote.os, "execvp", lambda file, argv: seen.append(argv))
    monkeypatch.setattr(sys, "argv", ["adws/adw_plan.py", "a prompt"])
    sandbox_remote.require_sdk("vercel", "vercel.sandbox.sync", "vercel-sandbox==0.10.0")
    assert seen[1][:6] == head and seen[1][6:8] == ["--quiet", "--with"]

    source = (SKILL / "templates" / "adws" / "adw_modules" / "trial.py").read_text()
    popen = source[source.index("subprocess.Popen("):][:200]
    assert "own_uv_run(" in popen


def test_no_bare_uv_run_in_the_templates():
    for line in (SKILL / "templates" / "justfile").read_text().splitlines():
        if "uv run" in line and not line.lstrip().startswith("#"):
            assert line.startswith("uv_run :="), line
    launcher = (SKILL / "templates" / "adws" / "sssf_run.sh").read_text().splitlines()
    assert [l for l in launcher if "uv run" in l and not l.lstrip().startswith("#")] == [
        'exec uv run --no-config --no-project --python "$py" "$@"']
    assert 'case "${1##*/}" in adw_*.py) export PYTHONSAFEPATH=1;; esac' in launcher
    import make_adw
    assert make_adw.HEADER.startswith(SHEBANG)
    for path in [*(SKILL / "templates" / "adws").glob("adw_*.py"), *(SKILL / "scripts").glob("*.py")]:
        first = path.read_text().splitlines()[0]
        if first.startswith("#!") and "uv" in first:
            assert first == SHEBANG, path


@pytest.mark.parametrize("case", [".python-version", ".venv"])
def test_the_shebang_runs_no_agent_code(tmp_path, env, case):
    repo, marker = hostile(tmp_path, case, "repo")
    script = repo / "adws" / "x.py"
    script.write_text(SHEBANG + "\n" + PLAIN_STUB)
    script.chmod(0o755)
    done = subprocess.run(["./adws/x.py", "a b", "c"], cwd=repo, env=env, capture_output=True, text=True)
    assert not marker.exists(), done.stderr
    assert done.returncode == 0, done.stderr
    assert ran(repo)[0][0] == ["a b", "c"]
