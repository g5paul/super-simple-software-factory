"""script_python: the three scripts refuse a Python below their own `requires-python`,
naming the pin file that caused it. An old interpreter is simulated by patching
sys.version_info in-process; there is no test-only switch in the scripts.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import ast
import re
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import script_python  # noqa: E402
from test_host_python import host  # noqa: E402

NAMES = ["openshell_image.py", "openshell_gateway.py", "e2b_template.py"]
OLD = (3, 10, 0, "final", 0)


def argv_for(name: str, repo: Path, flag: str = "--print") -> list[str]:
    if name == "openshell_image.py":
        return [name, flag, "--repo", str(repo)]
    if name == "openshell_gateway.py":
        return [name, "size", "--config", str(repo / "gateway.toml")]
    return [name]


def refused_once(name: str, repo: Path, monkeypatch, capsys, flag: str) -> tuple[object, str]:
    monkeypatch.chdir(repo)
    monkeypatch.setattr(sys, "version_info", OLD)
    monkeypatch.setattr(sys, "argv", argv_for(name, repo, flag))
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(SCRIPTS / name), run_name="__main__")
    assert stop.value.code not in (0, None)
    seen = capsys.readouterr()
    assert seen.out == ""
    return stop.value.code, seen.err


def refused(name: str, repo: Path, monkeypatch, capsys, flag: str = "--print") -> str:
    """Run the script as __main__ under a pretend 3.10 from `repo`; its stderr, having refused.
    openshell_image.py is run again with --tag, which must refuse with the same code and message."""
    code, err = refused_once(name, repo, monkeypatch, capsys, flag)
    if name == "openshell_image.py" and flag == "--print":
        assert refused_once(name, repo, monkeypatch, capsys, "--tag") == (code, err)
    return err


@pytest.mark.parametrize("name", NAMES)
def test_a_pinned_low_python_is_refused_with_the_file_named(tmp_path, monkeypatch, capsys, name):
    h = host(tmp_path, monkeypatch)
    (h.repo / ".python-version").write_text("3.10\n")
    err = refused(name, h.repo, monkeypatch, capsys)
    for want in (str(h.repo / ".python-version"), "3.10", "3.11", "sandbox_python"):
        assert want in err


def test_tag_is_refused_like_print(tmp_path, monkeypatch, capsys):
    """`refused` runs --tag beside --print for openshell_image.py; check it on its own too."""
    h = host(tmp_path, monkeypatch)
    (h.repo / ".python-version").write_text("3.10\n")
    assert refused("openshell_image.py", h.repo, monkeypatch, capsys, "--tag") == \
        refused("openshell_image.py", h.repo, monkeypatch, capsys)


@pytest.mark.parametrize("name", NAMES)
def test_python_versions_names_that_file(tmp_path, monkeypatch, capsys, name):
    h = host(tmp_path, monkeypatch)
    (h.repo / ".python-versions").write_text("3.10\n3.13\n")
    assert str(h.repo / ".python-versions") in refused(name, h.repo, monkeypatch, capsys)


def test_no_pin_file_names_none(tmp_path):
    folder = tmp_path / "a" / "b"
    folder.mkdir(parents=True)
    assert script_python.pin_file(folder, (3, 10)) is None
    (folder / ".python-version").write_text("3.13\n")        # a pin for another Python
    assert script_python.pin_file(folder, (3, 10)) is None


@pytest.mark.parametrize("name", NAMES)
def test_no_pin_file_says_where_else_it_comes_from(tmp_path, monkeypatch, capsys, name):
    h = host(tmp_path, monkeypatch)
    err = refused(name, h.repo, monkeypatch, capsys)
    assert "uv python find --system" in err and "uv python install 3.11" in err


def test_a_linked_worktree_names_its_own_file_and_a_parent_is_found(tmp_path, monkeypatch, capsys):
    h = host(tmp_path, monkeypatch)
    tree = tmp_path / "wt"
    subprocess.run(["git", "worktree", "add", "-q", "-b", "sssf/wt", str(tree)], cwd=h.repo, check=True)
    (tree / ".python-version").write_text("3.10\n")
    err = refused("openshell_image.py", tree, monkeypatch, capsys)
    assert str(tree / ".python-version") in err and str(h.repo / ".python-version") not in err
    sub = tree / "x" / "y"
    sub.mkdir(parents=True)
    assert script_python.pin_file(sub, (3, 10)) == tree / ".python-version"


def test_a_pin_files_text_is_never_printed(tmp_path, monkeypatch, capsys):
    h = host(tmp_path, monkeypatch)
    (h.repo / ".python-version").write_text("3.10\n\x1b[2J" + "SECRETTEXT" * 1000)
    err = refused("openshell_image.py", h.repo, monkeypatch, capsys)
    assert str(h.repo / ".python-version") in err
    assert "SECRETTEXT" not in err and "\x1b" not in err and len(err) < 1000


def test_at_the_real_interpreter_nothing_is_read(tmp_path, monkeypatch):
    (tmp_path / ".python-version").mkdir()                  # opening it would raise
    monkeypatch.chdir(tmp_path)
    for name in NAMES:
        script_python.check(SCRIPTS / name)


@pytest.mark.parametrize("name", NAMES)
def test_the_floor_is_read_from_the_script(name):
    assert script_python.floor_of(SCRIPTS / name) == (3, 11)


def test_the_helper_parses_on_3_8_and_starts_nothing():
    text = (SCRIPTS / "script_python.py").read_text()
    ast.parse(text, feature_version=(3, 8))
    assert "subprocess" not in text


def test_the_setup_recipe_checks_before_it_writes():
    text = (SKILL / "templates" / "justfile").read_text()
    body = text[text.index("\nopenshell-setup:"):]
    body = body[:body.index("\n\n")] if "\n\n" in body else body
    line = "openshell_image.py --repo . --print >/dev/null"
    assert line in body and body.index(line) < body.index("generate-certs")
