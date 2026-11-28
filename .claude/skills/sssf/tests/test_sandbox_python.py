"""repo.yaml's `sandbox_python`: the OpenShell image's Python and a VM run's UV_PYTHON,
read from the main checkout only, validated before use, failing closed. Stand-ins for
uv, the interpreter, openshell and podman run first on PATH; no VM and no podman.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from adw_modules import permissions, repo_settings, sandbox_openshell as osh, sandbox_remote  # noqa: E402
from adw_modules.sandbox import SandboxFailed  # noqa: E402
from pydantic import ValidationError  # noqa: E402
from test_host_python import host  # noqa: E402
from test_sandbox_remote import _make_box  # noqa: E402

CONFIG = SKILL / "templates" / "sssf.config.yaml"
BAD = ["3.10; rm -rf /", "3.10\nRUN x", "3", "3.10.4", " 3.10", 3.1, ""]


def set_python(tree: Path, value) -> None:
    """repo.yaml in `tree` with sandbox_python as given (yaml.safe_dump keeps the type)."""
    path = tree / repo_settings.PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump({"sandbox_python": value}))


def uv_log(h) -> list[str]:
    log = h.tmp / "uv.log"
    return log.read_text().splitlines() if log.exists() else []


def opened(tmp_path, monkeypatch, text: str | None = None, standin: bool = True):
    """A stand-in VM box in a repo whose repo.yaml is `text`. With `standin`, uv answers 3.13
    first on PATH; without it the fake VM's tool check sees the real uv, so open() can pass."""
    h = host(tmp_path, monkeypatch) if standin else None
    box = _make_box("vercel", tmp_path, monkeypatch)
    config = box.host_tree / osh.CONFIG
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text(CONFIG.read_text())
    if text is not None:
        path = box.host_tree / repo_settings.PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return h, box


def test_the_setting_sets_the_image_and_the_tag(tmp_path, monkeypatch):
    h = host(tmp_path, monkeypatch)
    set_python(h.repo, "3.10")
    folder = osh.folder_for(h.repo)
    assert osh.image_python(h.repo) == "3.10"
    text = osh.containerfile(folder)
    assert "uv python install 3.10" in text and "uv python find 3.10" in text and "3.13" not in text
    assert osh.image_tag(folder) != osh.image_tag(folder, "3.13")
    assert uv_log(h) == []


def test_a_vm_run_gets_the_setting_as_uv_python(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(sandbox_remote, "_host_python", lambda tree, problems=None: asked.append(tree) or "3.13")
    _, box = opened(tmp_path, monkeypatch, yaml.safe_dump({"sandbox_python": "3.10"}), standin=False)
    box.open()
    assert box._env(None)["UV_PYTHON"] == "3.10"
    assert "UV_PYTHON=3.10" in box.run(["sh", "-c", "env"]).stdout
    assert [p for name, p in box.events if name == "sandbox"][0]["python"] == "3.10"
    assert asked == []


def test_the_worktree_never_decides(tmp_path, monkeypatch):
    h = host(tmp_path, monkeypatch)
    tree = tmp_path / "wt"
    subprocess.run(["git", "worktree", "add", "-q", "-b", "sssf/wt", str(tree)], cwd=h.repo, check=True)
    set_python(tree, "3.10")                                  # (a) only the worktree says so
    assert osh.image_python(tree) == "3.13"
    monkeypatch.chdir(tree)
    from adw_modules import worktree
    assert Path(worktree.main_checkout()).resolve() == h.repo.resolve()
    assert sandbox_remote.vm_python(worktree.main_checkout()) == "3.13"
    set_python(h.repo, "3.10")                                # (b) main says 3.10, the worktree 3.9
    set_python(tree, "3.9")
    assert osh.image_python(tree) == "3.10"
    assert sandbox_remote.vm_python(worktree.main_checkout()) == "3.10"


@pytest.mark.parametrize("value", BAD, ids=repr)
def test_a_value_that_is_not_major_minor_fails_the_load(tmp_path, monkeypatch, value):
    h, box = opened(tmp_path, monkeypatch)
    set_python(h.repo, value)
    with pytest.raises(ValidationError):
        repo_settings.load(h.repo)
    with pytest.raises(ValueError):
        osh.image_python(h.repo)
    with pytest.raises(ValueError):
        osh.containerfile(osh.folder_for(h.repo))
    set_python(box.host_tree, value)
    with pytest.raises(SandboxFailed):
        box.open()
    assert h.calls() == ""


def test_a_value_below_the_floor_names_the_floor(tmp_path):
    for value in ("3.7", "2.7"):
        (tmp_path / repo_settings.PATH).parent.mkdir(parents=True, exist_ok=True)
        set_python(tmp_path, value)
        with pytest.raises(ValidationError, match=re.escape(repo_settings.SANDBOX_PYTHON_FLOOR)):
            repo_settings.load(tmp_path)
    set_python(tmp_path, repo_settings.SANDBOX_PYTHON_FLOOR)
    assert repo_settings.load(tmp_path).sandbox_python == repo_settings.SANDBOX_PYTHON_FLOOR


@pytest.mark.parametrize("text", [None, "max_worktree_runs: 3\n"], ids=["no file", "other keys"])
def test_unset_is_the_baseline(tmp_path, monkeypatch, text):
    h, box = opened(tmp_path, monkeypatch, text)
    folder = osh.folder_for(h.repo)
    box_python = []
    if text is not None:
        (h.repo / repo_settings.PATH).parent.mkdir(parents=True, exist_ok=True)
        (h.repo / repo_settings.PATH).write_text(text)
    assert osh.image_python(h.repo) == "3.13"
    assert len(uv_log(h)) == 1 and uv_log(h)[0].startswith(str(h.repo))     # asked once, in the main checkout
    assert osh.image_tag(folder) == osh.image_tag(folder, "3.13")
    monkeypatch.setattr(sandbox_remote, "_host_python", lambda tree, problems=None: box_python.append(tree) or "3.13")
    monkeypatch.setattr(box, "_check_tools", lambda: None)
    box.open()
    assert box_python == [box.host_tree] and box._env(None)["UV_PYTHON"] == "3.13"


def test_an_unreadable_repo_yaml_fails_closed(tmp_path, monkeypatch):
    h, box = opened(tmp_path, monkeypatch, "[")
    (h.repo / repo_settings.PATH).parent.mkdir(parents=True, exist_ok=True)
    (h.repo / repo_settings.PATH).write_text("[")
    with pytest.raises(ValueError):
        osh.image_python(h.repo)
    with pytest.raises(SandboxFailed):
        box.open()
    assert uv_log(h) == []


def test_the_pattern_is_host_pythons():
    mine, theirs = repo_settings.PYTHON_MAJOR_MINOR, sandbox_remote.MAJOR_MINOR
    assert (mine.pattern, mine.flags) == (theirs.pattern, theirs.flags)


def test_vm_programs_parse_at_the_floor():
    floor = tuple(int(n) for n in repo_settings.SANDBOX_PYTHON_FLOOR.split("."))
    modules = SKILL / "templates" / "adws" / "adw_modules"
    for text in ((modules / "sssf_refuse.py").read_text(), permissions._DIGEST, permissions._INDEX):
        ast.parse(text, feature_version=floor)
