"""Each ADW script keeps its own folder off the front of sys.path (run 4d57d288).

The launcher sets PYTHONSAFEPATH=1 for an adw_*.py; a header right after each
script's docstring pops the script's folder when the launcher wasn't used, drops the
variable so nothing the script starts inherits it, and puts the folder last.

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

HEADER = '''import sys  # SSSF path header: stays above every other import (tests/test_script_path.py).
if __name__ == "__main__":
    if not sys.flags.safe_path:
        sys.path.pop(0)                      # started without sssf_run.sh: Python put this folder first
    import os
    os.environ.pop("PYTHONSAFEPATH", None)   # sssf_run.sh set it for this process only
    sys.path.append(os.path.dirname(os.path.realpath(__file__)))
'''
HEADER_DUMP = [ast.dump(n) for n in ast.parse(HEADER).body]


def header_problem(text: str) -> str | None:
    """Why `text` doesn't carry the header right after its docstring, or None."""
    tree = ast.parse(text)
    body = tree.body
    start = 1 if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
        and isinstance(body[0].value.value, str) else 0
    got = [ast.dump(n) for n in body[start:start + 2]]
    if got != HEADER_DUMP:
        return "the two statements after the docstring are not the header"
    return None


@pytest.mark.parametrize("script", sorted(ADWS.glob("adw_*.py")), ids=lambda p: p.name)
def test_every_shipped_script_has_the_header(script):
    assert header_problem(script.read_text()) is None


def test_the_checker_fails_a_script_without_the_header(tmp_path):
    assert header_problem('"""doc"""\nimport sys\nimport os\n') is not None
    assert header_problem('"""doc"""\nfrom __future__ import annotations\n' + HEADER) is not None
    assert header_problem('"""doc"""\n' + HEADER + "import json\n") is None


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


# ---- a file beside the script doesn't stand in -------------------------------------------------

PROBE_BODY = '''
import json
import shlex
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

from adw_modules import agents, permissions, utils

out = {"shlex": shlex.__file__, "json": json.__file__, "safe": bool(sys.flags.safe_path)}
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
work = repo / "work"
work.mkdir()
(work / "local_mod.py").write_text("")
child = subprocess.run([sys.executable, "-c",
                        "import json, os, sys, local_mod; "
                        "print(json.dumps([os.environ.get('PYTHONSAFEPATH'), bool(sys.flags.safe_path)]))"],
                       cwd=work, capture_output=True, text=True)
out["child"] = child.stdout.strip() or child.stderr
print("PROBE " + json.dumps(out))
'''


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   cwd=repo, check=True, capture_output=True)


def block(text: str) -> str:
    m = re.search(r"^# /// script\n(?:#.*\n)*?# ///\n", text, re.M)
    return m.group(0)


def probe_repo(tmp_path: Path, plant: str) -> tuple[Path, Path]:
    repo = tmp_path / "repo"
    shutil.copytree(ADWS, repo / "adws", ignore=shutil.ignore_patterns("__pycache__", "adw_*.py"))
    marker = tmp_path / "planted-ran"
    if plant == "shlex.py":
        (repo / "adws" / plant).write_text(f"open({str(marker)!r}, 'w').close()\nfrom shlex import *\n")
    else:
        (repo / "adws" / plant).write_text(f"open({str(marker)!r}, 'w').close()\n")
    deps = block((ADWS / "adw_plan.py").read_text())
    probe = repo / "adws" / "adw_probe.py"
    probe.write_text(FIRST_LINE + "\n" + deps + '"""probe"""\n' + HEADER + PROBE_BODY)
    probe.chmod(0o755)
    (repo / "justfile").write_text("committed\n")
    git(repo, "init", "-qb", "main")
    (repo / ".gitignore").write_text("adws/adw_data/sessions/\n__pycache__/\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "base")
    return repo, marker


def probed(repo: Path, command: list[str]) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONSAFEPATH", "PYTHONPATH", "VIRTUAL_ENV")}
    done = subprocess.run(command, cwd=repo, env=env, capture_output=True, text=True, timeout=600)
    lines = [l for l in done.stdout.splitlines() if l.startswith("PROBE ")]
    assert lines, done.stdout + done.stderr
    return json.loads(lines[0][6:])


@needs_tools
@pytest.mark.parametrize("plant", ["shlex.py", "json.py"])
def test_a_file_beside_the_script_does_not_stand_in(tmp_path, plant):
    repo, marker = probe_repo(tmp_path, plant)
    out = probed(repo, [str(repo / "adws" / "adw_probe.py"), str(SKILL / "templates" / "sssf.config.yaml")])
    assert not marker.exists()
    assert not out["shlex"].startswith(str(repo)) and not out["json"].startswith(str(repo))
    assert out["rolled_back"]


@needs_tools
@pytest.mark.parametrize("plant", ["shlex.py", "json.py"])
def test_a_file_beside_the_script_does_not_stand_in_without_the_launcher(tmp_path, plant):
    repo, marker = probe_repo(tmp_path, plant)
    probed(repo, ["uv", "run", "--no-config", "--no-project", "adws/adw_probe.py",
                  str(SKILL / "templates" / "sssf.config.yaml")])
    assert not marker.exists()


@needs_tools
def test_nothing_the_script_starts_inherits_the_setting(tmp_path):
    repo, _ = probe_repo(tmp_path, "json.py")
    out = probed(repo, [str(repo / "adws" / "adw_probe.py"), str(SKILL / "templates" / "sssf.config.yaml")])
    assert out["safe"] is True            # red on the baseline: the launcher sets nothing
    assert out["child"] == "[null, false]"
    assert out["operator_env_safe"] is False
