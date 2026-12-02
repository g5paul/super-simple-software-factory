"""SSSF's launcher builds no project, and `review_commands()` never raises.

Baseline (`e22cb46`): `sssf_run.sh`, the justfile's `uv_run` and `utils.own_uv_run()` passed
`--no-config` and an absolute `--python` but not `--no-project`, so a script with no
`# /// script` block (`check_prices.py` was one) made uv sync and build the folder's
`pyproject.toml`: `.venv`, `uv.lock` and its build backend, run on the host. And
`review_commands()` raised on an `sssf.just` it couldn't decode.

Groups:
  A. launch paths (launcher, `{{uv_run}}` recipe, `own_uv_run()`) build no project, and a
     script with a block still gets its declared dependency. Red on the baseline: A.1, A.2.
  B. every script the docs or a hint launch through the launcher has a PEP 723 block.
  C. `review_commands()` prints the launcher form for a recipe file it can't read. Red on the
     baseline: C.9.
  D. `install.py --update` and `--force` act on an undecodable `justfile` as the baseline
     does: nothing about those reads became lenient. Green on the baseline too.

No test reaches the network (UV_OFFLINE=1, a cache of its own).

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_launcher_no_project.py
"""

from __future__ import annotations

import importlib.util
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from test_skill_script_launch import (BINARY, FORM_A, SKILL, SKIP_DIRS, STAMP, copy_skill, env, flag,  # noqa: F401
                                      make_repo, needs_tools, printed, sh)
from test_uv_no_config import fake_wheel, utils

MODULE_JUSTFILE = "mod sssf 'sssf.just'\n\nmine:\n    echo mine\n"
BLOCK_OPEN, BLOCK_CLOSE = re.compile(r"^# /// script$"), re.compile(r"^# ///$")


def plant_backend(repo: Path, marker: Path) -> None:
    (repo / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "0"\n[build-system]\nrequires = []\n'
        'build-backend = "planted"\nbackend-path = ["."]\n')
    (repo / "planted.py").write_text(f'open("{marker}", "a").write("hit\\n")\n')


def clean(repo: Path, marker: Path) -> None:
    assert not marker.exists(), "the planted build backend ran"
    assert not (repo / ".venv").exists() and not (repo / "uv.lock").exists()


@pytest.fixture
def planted(tmp_path, env):
    repo = make_repo(tmp_path, env)
    marker = tmp_path / "marker"
    plant_backend(repo, marker)
    return repo, marker, env


# ---- A. launch paths ---------------------------------------------------------------------

@needs_tools
def test_check_prices_builds_no_project(planted):
    repo, marker, env = planted
    done = sh("sh adws/sssf_run.sh .claude/skills/sssf/scripts/check_prices.py --help", repo, env)
    assert done.returncode == 0, done.stdout + done.stderr
    clean(repo, marker)


def launch(path: str, repo: Path, env: dict):
    """A function that runs `script` through one of the three launch paths, `extra` before it."""
    def go(script: str, extra: list[str]) -> subprocess.CompletedProcess:
        if path == "launcher":
            return sh(" ".join(["sh adws/sssf_run.sh", *extra, script]), repo, env)
        if path == "recipe":
            (repo / "local.just").write_text("standin:\n    " + " ".join(["{{uv_run}}", *extra, script]) + "\n")
            return sh("just standin", repo, env)
        return subprocess.run(utils.own_uv_run(*extra, str(repo / script)), cwd=repo, env=env,
                              capture_output=True, text=True, timeout=300)
    return go


PATHS = ["launcher", "recipe", "own_uv_run"]


@needs_tools
@pytest.mark.parametrize("path", PATHS)
def test_a_script_with_no_block_builds_no_project(planted, path):
    repo, marker, env = planted
    (repo / "plain.py").write_text(f'open("{repo / "ran"}", "a").write("hit\\n")\n')
    done = launch(path, repo, env)("plain.py", [])
    assert done.returncode == 0, done.stdout + done.stderr
    assert (repo / "ran").exists()
    clean(repo, marker)


@needs_tools
def test_a_scripts_own_first_line_builds_no_project(planted):
    repo, marker, env = planted
    sh("./adws/adw_prompt.py --help", repo, env)
    clean(repo, marker)


@needs_tools
@pytest.mark.parametrize("path", PATHS)
def test_a_declared_dependency_still_arrives(tmp_path, planted, path):
    repo, marker, env = planted
    got, empty = tmp_path / "got", tmp_path / "empty-index"
    empty.mkdir()
    fake_wheel(tmp_path / "wheels", got)
    (repo / "stub.py").write_text('# /// script\n# dependencies = ["rich"]\n# ///\nimport rich\n')
    extra = ["--find-links", str(tmp_path / "wheels"), "--default-index", f"file://{empty}"]
    done = launch(path, repo, env)("stub.py", extra)
    assert done.returncode == 0, done.stdout + done.stderr
    assert got.exists()
    clean(repo, marker)


def test_the_recipes_pass_no_project_once():
    lines = (SKILL / "templates" / "justfile").read_text().splitlines()
    uv_run = [l for l in lines if l.startswith("uv_run :=")]
    assert len(uv_run) == 1 and re.search(r"uv run [^;]*--no-project", uv_run[0])
    assert [l for l in lines if "{{uv_run}} --no-project" in l] == []


def test_the_two_launchers_are_identical():
    assert (SKILL / "templates" / "adws" / "sssf_run.sh").read_bytes() == (SKILL / "scripts" / "sssf_run.sh").read_bytes()


# ---- B. metadata -------------------------------------------------------------------------

LAUNCHED = re.compile(r"(?:sssf_run\.sh|\{\{uv_run\}\})\s+(.*)")


def launched(skill: Path) -> set[str]:
    found = set()
    for path in skill.rglob("*"):
        rel = path.relative_to(skill)
        if not path.is_file() or SKIP_DIRS & set(rel.parts):
            continue
        if path.name.endswith(".test.ts") or path.suffix in BINARY or path.stat().st_size > 2_000_000:
            continue
        for line in path.read_text(errors="ignore").splitlines():
            for hit in LAUNCHED.finditer(line):
                for token in hit.group(1).split():
                    token = token.strip("`'\"")
                    if not token.endswith(".py"):
                        continue
                    name = token.rsplit("/", 1)[-1]
                    if token.startswith("adws/"):
                        mapped = f"templates/adws/{name}"
                    elif "/scripts/" in token:
                        mapped = f"scripts/{name}"
                    else:
                        break
                    if (skill / mapped).is_file():
                        found.add(mapped)
                    break
    return found


def has_block(path: Path) -> bool:
    lines = path.read_text().splitlines()
    opens = [i for i, l in enumerate(lines) if BLOCK_OPEN.match(l)]
    return bool(opens) and any(BLOCK_CLOSE.match(l) for l in lines[opens[0] + 1:])


def without_block(skill: Path) -> list[str]:
    return sorted(p for p in launched(skill) if not has_block(skill / p))


def test_every_launched_script_has_a_block():
    assert without_block(SKILL) == []
    assert {"scripts/check_prices.py", "scripts/install.py"} <= launched(SKILL)


def test_the_metadata_test_sees_a_missing_block(tmp_path):
    copy = tmp_path / "skill"
    for part in ("scripts", "templates", "references", "cookbooks"):
        shutil.copytree(SKILL / part, copy / part, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    shutil.copy(SKILL / "SKILL.md", copy / "SKILL.md")
    target = copy / "scripts" / "check_prices.py"
    target.write_text(re.sub(r"^# /// script\n(#.*\n)*# ///\n", "", target.read_text(), count=1, flags=re.MULTILINE))
    assert without_block(copy) == ["scripts/check_prices.py"]


def test_the_scripts_without_a_block_are_the_known_three():
    bare = sorted(p.name for p in [*(SKILL / "scripts").glob("*.py"), *(SKILL / "templates" / "adws").glob("*.py")]
                  if not has_block(p))
    assert bare == ["agentsh_prune.py", "script_python.py", "statusline.py"]
    assert not {f"scripts/{n}" for n in bare} & launched(SKILL)


# ---- C. review_commands() ----------------------------------------------------------------

@needs_tools
def test_an_undecodable_sssf_just_prints_the_launcher_form(tmp_path, env):
    repo = make_repo(tmp_path, env, MODULE_JUSTFILE)
    flag(repo)
    control = sh(f"{FORM_A} --update", repo, env)
    assert control.returncode == 0, control.stdout + control.stderr
    def after(out):
        lines = out.stdout.splitlines()
        return lines[next(i for i, l in enumerate(lines) if "keep <path>" in l) + 1:]
    (repo / "sssf.just").write_bytes(b"\xff\xfe")
    done = sh(f"{FORM_A} --update", repo, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "Traceback" not in done.stderr
    _, take, keep = printed(done.stdout)
    assert take == f"{FORM_A} --update --take <path>" and keep == f"{FORM_A} --update --keep <path>"
    assert after(done) == after(control)


def test_review_commands_survives_a_file_it_cannot_read(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("install_under_test", SKILL / "scripts" / "install.py")
    install = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(install)
    (tmp_path / "justfile").write_text("mine:\n    echo mine\n")
    real = Path.read_text

    def read_text(self, *a, **kw):
        if self.name == "justfile" and self.parent == tmp_path and getattr(read_text, "armed", False):
            raise PermissionError(self)
        return real(self, *a, **kw)

    monkeypatch.setattr(install, "loads_module", lambda root: False)
    monkeypatch.setattr(install, "_in_repo", lambda root: True)
    monkeypatch.setattr(install, "own_launch", lambda root: "LAUNCH")
    monkeypatch.setattr(Path, "read_text", read_text)
    read_text.armed = True
    assert install.review_commands(tmp_path) == ("LAUNCH --update --take <path>", "LAUNCH --update --keep <path>")


# ---- D. the same as `main` ---------------------------------------------------------------

MOD = "mod sssf 'sssf.just'\n\nmine:\n    echo mine\n"
CASES = {
    # case: (justfile text of the repo, rc of each mode, stderr word)
    "plain-file": (None, "UnicodeDecodeError"), "plain-link": (None, "UnicodeDecodeError"),
    "plain-dir": (None, "UnicodeDecodeError"), "utf16": (MOD, ""), "ff": (MOD, ""), "a0": (MOD, ""),
    "e9": (MOD, ""), "cr-only": (MOD, ""),
}
CHANGED_BY_FORCE = {"adws/adw_sssf_config/sssf.config.yaml", "adws/adw_sssf_config/stamp.json"}


def snapshot(*roots: Path) -> dict:
    seen = {}
    for root in roots:
        for path in sorted(root.rglob("*")):
            parts = path.relative_to(root).parts
            if ".git" in parts or "__pycache__" in parts:
                continue
            key = f"{root.name}/{'/'.join(parts)}"
            if path.is_symlink():
                seen[key] = ("link", os.readlink(path))
            elif path.is_file():
                seen[key] = ("file", path.read_bytes())
    return seen


def arrange(case: str, tmp_path: Path, env: dict) -> Path:
    text = CASES[case][0]
    repo = make_repo(tmp_path, env, text)
    justfile = repo / "justfile"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "target.just").write_text("outside:\n    echo outside\n")
    if case.startswith("plain"):
        justfile.write_bytes(justfile.read_bytes() + b"\n# caf\xe9\n")
        own = repo / "sssf.just"
        if case == "plain-file":
            own.write_text("mine:\n    echo mine\n")
        elif case == "plain-link":
            own.symlink_to(outside / "target.just")
        else:
            own.mkdir()
            (own / "one.just").write_text("one:\n    echo one\n")
    elif case == "utf16":
        justfile.write_bytes(b"\xff\xfe" + text.encode("utf-16-le"))
    elif case == "ff":
        justfile.write_bytes(b"mod sssf\xff 'sssf.just'\n\nmine:\n    echo mine\n")
    elif case == "a0":
        justfile.write_bytes(b"mod\xa0sssf 'sssf.just'\n\nmine:\n    echo mine\n")
    elif case == "e9":
        justfile.write_bytes(b"mod sssf 'sssf.just'\xe9\n\nmine:\n    echo mine\n")
    else:
        justfile.write_bytes(b"mod sssf 'sssf.just'\r\rmine:\r    echo mine\r")
    return repo


@needs_tools
@pytest.mark.parametrize("mode", ["--update", "--force"])
@pytest.mark.parametrize("case", list(CASES))
def test_an_undecodable_justfile_ends_as_it_did_on_main(tmp_path, env, case, mode):
    repo = arrange(case, tmp_path, env)
    before = snapshot(repo, tmp_path / "outside")
    done = sh(f"{FORM_A} {mode}", repo, env)
    after = snapshot(repo, tmp_path / "outside")
    if case != "cr-only":
        assert done.returncode == 1, done.stdout + done.stderr
        assert CASES[case][1] in done.stderr
        assert after == before
    elif mode == "--update":
        assert done.returncode == 0, done.stdout + done.stderr
        assert after == before
    else:
        assert done.returncode == 0, done.stdout + done.stderr
        differ = {k.split("/", 1)[1] for k in before.keys() | after.keys() if before.get(k) != after.get(k)}
        assert differ == CHANGED_BY_FORCE
