"""Chains launch through `adws/sssf_run.sh`, and every template ADW script is executable.

Covers the modes of the template scripts, a new install's modes in git, a script run by
its own path, `make_adw.py`'s output, the launcher's argument pass-through, and the docs
(no bare `uv run adws/` launch left; the skill's own scripts are in `test_skill_script_launch.py`).

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_launch_modes.py
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
TEMPLATES = SKILL / "templates" / "adws"
FIRST_LINE = (TEMPLATES / "adw_prompt.py").read_text().splitlines()[0] + "\n"
BARE = "uv run adws/"
LAUNCHER = "sh adws/sssf_run.sh adws/"

needs_uv = pytest.mark.skipif(not shutil.which("uv"), reason="uv isn't installed")


def run(cmd, cwd, timeout=300):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)


def install_into(root: Path) -> None:
    run(["git", "init", "-q"], root)
    out = run([sys.executable, str(SKILL / "scripts" / "install.py"), "--coding-agent", "claude_code"], root)
    assert out.returncode == 0, out.stdout + out.stderr


def test_every_template_script_is_executable():
    scripts = sorted(TEMPLATES.glob("adw_*.py"))
    assert len(scripts) >= 18
    assert [s.name for s in scripts if s.stat().st_mode & 0o111 != 0o111] == []


def test_a_new_install_leaves_every_script_executable_and_git_records_it(tmp_path):
    install_into(tmp_path)
    run(["git", "-c", "core.fileMode=true", "add", "-A"], tmp_path)
    out = run(["git", "ls-files", "-s", "--", "adws/adw_*.py"], tmp_path)
    lines = [l for l in out.stdout.splitlines() if l.count("/") == 1]  # not adw_modules/
    assert len(lines) >= 18
    assert [l for l in lines if not l.startswith("100755")] == []


@needs_uv
def test_an_installed_script_runs_by_its_path(tmp_path):
    install_into(tmp_path)
    out = run(["./adws/adw_prompt.py", "--help"], tmp_path)
    assert out.returncode == 0, out.stderr
    assert "usage" in out.stdout.lower()


def test_make_adw_writes_an_executable_script(tmp_path):
    install_into(tmp_path)
    out = run([sys.executable, str(SKILL / "scripts" / "make_adw.py"), "--name", "probe", "--agents", "scout"],
              tmp_path)
    assert out.returncode == 0, out.stdout + out.stderr
    assert (tmp_path / "adws" / "adw_probe.py").stat().st_mode & 0o111 == 0o111
    assert "sh adws/sssf_run.sh adws/adw_probe.py" in out.stdout


@pytest.fixture
def adws(tmp_path):
    d = tmp_path / "adws"
    d.mkdir()
    shutil.copyfile(TEMPLATES / "sssf_run.sh", d / "sssf_run.sh")
    (d / "sssf_run.sh").chmod(0o644)
    script = d / "adw_echo.py"
    script.write_text(FIRST_LINE + "# /// script\n# dependencies = []\n# ///\n"
                      "import json, sys\nprint(json.dumps(sys.argv[1:]))\n")
    script.chmod(0o755)
    return d


ARGS = ["two words", "it's", 'say "hi"', "", "--config", "path/to/other config.yaml",
        "a$b", "*", "back\\slash", "-x", "--", "last"]


@needs_uv
@pytest.mark.parametrize("args", [ARGS, []], ids=["args", "none"])
@pytest.mark.parametrize("form", ["launcher", "direct", "absolute"])
def test_arguments_pass_through_unchanged(adws, tmp_path, args, form):
    cwd = tmp_path
    if form == "launcher":
        cmd = ["sh", "adws/sssf_run.sh", "adws/adw_echo.py", *args]
    elif form == "direct":
        cmd = ["./adws/adw_echo.py", *args]
    else:
        cwd = tmp_path / "elsewhere"
        cwd.mkdir()
        cmd = ["sh", str(adws / "sssf_run.sh"), str(adws / "adw_echo.py"), *args]
    out = run(cmd, cwd, timeout=120)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == args


@needs_uv
def test_a_script_without_the_exec_bit_still_launches_through_the_launcher(adws, tmp_path):
    (adws / "adw_echo.py").chmod(0o644)
    out = run(["sh", "adws/sssf_run.sh", "adws/adw_echo.py", *ARGS], tmp_path, timeout=120)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ARGS


SKIP_DIRS = {"tests", "node_modules", "dist", ".venv", ".git", "__pycache__", ".pytest_cache",
             ".mypy_cache", ".ruff_cache"}
BINARY = {".png", ".jpg", ".ico", ".woff2"}


def test_the_docs_launch_through_the_launcher():
    hits = []
    for path in SKILL.rglob("*"):
        rel = path.relative_to(SKILL)
        if not path.is_file() or SKIP_DIRS & set(rel.parts):
            continue
        if path.name.endswith(".test.ts") or path.suffix in BINARY or path.stat().st_size > 2_000_000:
            continue
        for n, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
            if BARE in line:
                hits.append((rel, n, line))
    assert [(r, n) for r, n, _ in hits] == [(Path("references/config.md"), hits[0][1])] if hits else False
    assert LAUNCHER in hits[0][2]


def update_in(root: Path) -> subprocess.CompletedProcess:
    out = run([sys.executable, str(SKILL / "scripts" / "install.py"), "--update"], root)
    assert out.returncode == 0, out.stdout + out.stderr
    return out


def test_update_makes_a_current_script_executable_again(tmp_path):
    """A copy installed at 100644 whose bytes equal the template: the update's
    'up to date' branch never copies it, so only the installer's own chmod fixes it."""
    install_into(tmp_path)
    scripts = sorted((tmp_path / "adws").glob("adw_*.py"))
    for script in scripts:
        script.chmod(0o644)
    update_in(tmp_path)
    run(["git", "-c", "core.fileMode=true", "add", "-A"], tmp_path)
    lines = [line for line in run(["git", "ls-files", "-s", "--", "adws/"], tmp_path).stdout.splitlines()
             if line.split("\t")[1].count("/") == 1 and line.split("\t")[1].startswith("adws/adw_")
             and line.endswith(".py")]
    assert len(lines) >= 18 and all(line.startswith("100755") for line in lines)


def test_update_makes_a_script_the_repo_changed_executable(tmp_path):
    """A customized script is kept, bytes and all, and still gets the bit."""
    install_into(tmp_path)
    script = tmp_path / "adws" / "adw_scout.py"
    script.write_text(script.read_text() + "\n# ours\n")
    script.chmod(0o644)
    update_in(tmp_path)
    assert script.stat().st_mode & 0o111 == 0o111
    assert script.read_text().endswith("# ours\n")
