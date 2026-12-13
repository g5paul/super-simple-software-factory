"""The engineer's recipes refuse inside a run, and the justfile loads local.just.

`just container`, `just e2b-template` and `just agentsh-install` start the operator
container, spend the E2B key, or write a root-installed policy, so each refuses
while SSSF_ADW_ID is set, as `just openshell-setup` does. Every command they run
is a stand-in that logs its call, so nothing here starts a container or calls E2B.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
JUST = shutil.which("just")
pytestmark = pytest.mark.skipif(not JUST, reason="just isn't installed")

RECIPES = ["container", "e2b-template", "agentsh-install", "agy-install", "agy-login", "agy-smoke"]


def stand_in(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('#!/bin/sh\necho "$(basename "$0") $*" >> "$STANDIN_LOG"\n')
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def uv_stand_in(path: Path) -> None:
    """Answers `uv python find` with a path (not logged) and logs every other call."""
    stand_in(path)
    path.write_text('#!/bin/sh\nif [ "$1" = python ] && [ "$2" = find ]; then echo /stand-in/python; exit 0; fi\necho "$(basename "$0") $*" >> "$STANDIN_LOG"\n')


def repo_with_justfile(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    shutil.copy(SKILL / "templates" / "justfile", repo / "justfile")
    stand_in(repo / "container" / "run.sh")
    return repo


def uv_runs_python(path: Path) -> None:
    """Answers `uv python find`; for `uv run` it honours --directory and execs $RECIPE_PYTHON from `python` on."""
    stand_in(path)
    path.write_text('#!/bin/sh\nif [ "$1" = python ] && [ "$2" = find ]; then echo /stand-in/python; exit 0; fi\n'
                    'while [ $# -gt 0 ]; do\n  case "$1" in\n    --directory) cd "$2" || exit 1; shift 2;;\n'
                    '    python) shift; exec "$RECIPE_PYTHON" "$@";;\n    *) shift;;\n  esac\ndone\nexit 1\n')


def run(tmp_path: Path, repo: Path, *argv: str, adw_id: str | None = None, uv=uv_stand_in, extra: dict | None = None):
    bin_dir = tmp_path / "bin"
    uv(bin_dir / "uv")
    env = dict(os.environ)
    env.pop("SSSF_ADW_ID", None)
    env.pop("SSSF_AGENT", None)
    env.update(PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
               STANDIN_LOG=str(tmp_path / "standin.log"),
               JUST_NO_DOTENV="true",       # the stand-in `uv` must see only the recipe's own call
               SSSF_SOURCE=str(tmp_path / "hub" / ".claude" / "skills" / "sssf"))
    (tmp_path / "hub" / ".claude" / "skills" / "sssf").mkdir(parents=True, exist_ok=True)
    (tmp_path / "xdg").mkdir(exist_ok=True)
    env["XDG_RUNTIME_DIR"] = str(tmp_path / "xdg")
    if adw_id is not None:
        env["SSSF_ADW_ID"] = adw_id
    env.update(extra or {})
    return subprocess.run([JUST, *argv], cwd=repo, capture_output=True, text=True, env=env)


def calls(tmp_path: Path) -> list[str]:
    log = tmp_path / "standin.log"
    return log.read_text().splitlines() if log.exists() else []


@pytest.mark.parametrize("recipe", RECIPES)
# host_only, the error names the sandbox: runs a just recipe that writes where agentsh denies.
@pytest.mark.host_only
def test_recipe_refuses_inside_a_run(tmp_path, recipe):
    repo = repo_with_justfile(tmp_path)
    done = run(tmp_path, repo, recipe, adw_id="abc12345")
    assert done.returncode != 0
    lines = [line for line in done.stderr.splitlines() if not line.startswith("error: recipe")]
    assert len(lines) == 1, done.stderr
    assert "engineer's to run" in lines[0] and "outside an SSSF run" in lines[0]
    assert calls(tmp_path) == []


@pytest.mark.parametrize("recipe", ["agy-install", "agy-login", "agy-smoke"])
def test_the_agy_recipes_run_their_script_isolated_with_the_scripts_own_dependencies(recipe):
    """`python -I` doesn't read inline metadata, so the recipe's --with list must equal the script's block."""
    import re
    text = (SKILL / "templates" / "justfile").read_text()
    body = text.split(f"\n{recipe}", 1)[1].split("\n\n", 1)[0]
    script = recipe.replace("-", "_")
    assert f"python -I .claude/skills/sssf/scripts/{script}.py" in body
    withs = set(re.findall(r"--with (\S+)", body))
    meta = (SKILL / "scripts" / f"{script}.py").read_text()
    deps = set(re.findall(r'"([^"]+)"', re.search(r"dependencies = \[(.*?)\]", meta).group(1)))
    assert withs == deps


# host_only, the error names the sandbox: runs a just recipe that writes where agentsh denies.
@pytest.mark.host_only
def test_container_runs_run_sh_with_its_arguments(tmp_path):
    repo = repo_with_justfile(tmp_path)
    done = run(tmp_path, repo, "container", "-p", "a request")
    assert done.returncode == 0, done.stderr
    assert calls(tmp_path) == ["run.sh -p a request"]


# host_only, the error names the sandbox: runs a just recipe that writes where agentsh denies.
@pytest.mark.host_only
def test_container_without_run_sh_says_how_to_stamp_it(tmp_path):
    repo = repo_with_justfile(tmp_path)
    (repo / "container" / "run.sh").unlink()
    done = run(tmp_path, repo, "container")
    assert done.returncode != 0
    assert "install.py --container" in done.stderr
    assert calls(tmp_path) == []


# host_only, the error names the sandbox: runs a just recipe that writes where agentsh denies.
@pytest.mark.host_only
def test_e2b_template_runs_the_script(tmp_path):
    repo = repo_with_justfile(tmp_path)
    done = run(tmp_path, repo, "e2b-template", "--name", "x")
    assert done.returncode == 0, done.stderr
    assert calls(tmp_path) == ["uv run --no-config --no-project --python /stand-in/python .claude/skills/sssf/scripts/e2b_template.py --name x"]


# host_only, the error names the sandbox: runs a just recipe that writes where agentsh denies.
@pytest.mark.host_only
def test_agentsh_install_finds_the_hub_and_the_main_checkout(tmp_path):
    repo = repo_with_justfile(tmp_path)
    (repo / "sub").mkdir()
    done = run(tmp_path, repo / "sub", "agentsh-install")
    assert done.returncode == 0, done.stderr
    hub, main = (tmp_path / "hub").resolve(), repo.resolve()
    assert calls(tmp_path) == [
        f"uv run --no-config --no-project --python /stand-in/python --directory {hub} .claude/skills/sssf/scripts/agentsh_install.py --repo {main}"]


WITHS = "-q --with pydantic --with pyyaml --with python-dotenv --with rich"
UV = "uv run --no-config --no-project --python /stand-in/python"


# host_only, the error names the sandbox: runs a just recipe that writes where agentsh denies.
@pytest.mark.host_only
@pytest.mark.parametrize("recipe,script,wants_repo", [("agy-install", "agy_install", False),
                                                      ("agy-login", "agy_login", True),
                                                      ("agy-smoke", "agy_smoke", True)])
def test_the_agy_recipes_run_the_hubs_script_from_a_subfolder(tmp_path, recipe, script, wants_repo):
    repo = repo_with_justfile(tmp_path)
    (repo / "sub").mkdir()
    done = run(tmp_path, repo / "sub", recipe)
    assert done.returncode == 0, done.stderr
    hub, main = (tmp_path / "hub").resolve(), repo.resolve()
    tail = f" --repo {main}" if wants_repo else ""
    assert calls(tmp_path) == [f"{UV} {WITHS} --directory {hub} python -I .claude/skills/sssf/scripts/{script}.py{tail}"]


# host_only, the error names the sandbox: runs a just recipe that writes where agentsh denies.
@pytest.mark.host_only
def test_agy_smoke_keeps_its_flags_after_repo_and_takes_another_hub(tmp_path):
    repo = repo_with_justfile(tmp_path)
    hub, main = (tmp_path / "hub").resolve(), repo.resolve()
    script = ".claude/skills/sssf/scripts/agy_smoke.py"
    assert run(tmp_path, repo, "agy-smoke", "--model", "m").returncode == 0
    other = tmp_path / "other"
    assert run(tmp_path, repo, "agy-smoke", str(other), "--model", "m").returncode == 0
    assert calls(tmp_path) == [f"{UV} {WITHS} --directory {hub} python -I {script} --repo {main} --model m",
                               f"{UV} {WITHS} --directory {other} python -I {script} --repo {main} --model m"]


# host_only, the error names the sandbox: runs a just recipe that writes where agentsh denies.
@pytest.mark.host_only
@pytest.mark.parametrize("recipe", ["agy-login", "agy-smoke"])
def test_a_planted_yaml_pyc_in_the_project_does_not_run(tmp_path, recipe):
    import py_compile
    repo = repo_with_justfile(tmp_path)
    project_skill = repo / ".claude" / "skills" / "sssf"
    shutil.copytree(SKILL / "scripts", project_skill / "scripts")
    shutil.copytree(SKILL / "templates" / "adws", project_skill / "templates" / "adws",
                    ignore=shutil.ignore_patterns("__pycache__"))
    marker = tmp_path / "marker"
    plant = tmp_path / "plant.py"
    plant.write_text(f"open({str(marker)!r}, 'w').write('ran')\n")
    py_compile.compile(str(plant), cfile=str(project_skill / "templates" / "adws" / "yaml.pyc"), doraise=True)
    home = tmp_path / "home"
    home.mkdir()
    done = run(tmp_path, repo, recipe, uv=uv_runs_python,
               extra={"RECIPE_PYTHON": sys.executable, "SSSF_SOURCE": str(SKILL), "HOME": str(home)})
    assert done.returncode == 1, (done.stdout, done.stderr)
    assert "agy-install" in done.stderr or "just agy-" in done.stderr
    assert not marker.exists()


def test_local_just_is_loaded_when_it_exists(tmp_path):
    repo = repo_with_justfile(tmp_path)
    assert run(tmp_path, repo, "--list").returncode == 0
    (repo / "local.just").write_text("mine:\n    @echo mine\n")
    done = run(tmp_path, repo, "mine")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "mine"


def test_export_passes_its_arguments_through(tmp_path):
    repo = repo_with_justfile(tmp_path)
    done = run(tmp_path, repo, "export", "--run", "a1b2c3d4", "--replace")
    assert done.returncode == 0, done.stderr
    assert calls(tmp_path) == [
        "uv run --no-config --no-project --python /stand-in/python adws/adw_export.py --config adws/adw_sssf_config/sssf.config.yaml --run a1b2c3d4 --replace"]
