"""`just sssf-update` refreshes a repo's skill copy and runs --update in one step.

Every update used to be the same hand-typed steps: rsync from the skill's
source, clear __pycache__, run --update, run it again to confirm. Typing them
went wrong twice: a wrong list of expected files, and an rsync that deleted a
running visualizer's page. The recipe reads the source from SSSF_SOURCE in
.env, and refuses to start while the tree has uncommitted changes or a chain is
running, so the update always gets its own commit.

The copy comes from the source's last commit (git archive), not its folder on
disk: a file git ignores or nobody committed is in no commit and no `git
status`, and would ship to every project all the same.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import stat
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(
    not all(shutil.which(tool) for tool in ("just", "rsync", "git", "tar", "uv")),
    reason="needs just, rsync, git, tar, and uv")


def run(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    """SSSF_SOURCE comes from each repo's .env only. In an installed copy,
    importing adw_modules loads that repo's own .env into os.environ, and an
    inherited value would override the test repo's."""
    env = {k: v for k, v in os.environ.items() if k != "SSSF_SOURCE"}
    return subprocess.run(list(args), cwd=cwd, env=env, capture_output=True, text=True, check=False)


def git(cwd: Path, *args: str) -> None:
    result = run(cwd, "git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args)
    assert result.returncode == 0, result.stderr


def run_env(cwd: Path, env: dict, *args: str) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if k != "SSSF_SOURCE"}
    return subprocess.run(list(args), cwd=cwd, env={**base, **env}, capture_output=True, text=True, check=False)


@pytest.fixture
def source(tmp_path):
    """The skill's source, as its own repo on main, so the tests do not depend
    on which branch the real skill repo has checked out."""
    root = tmp_path / "factory"
    skill = root / ".claude/skills/sssf"
    shutil.copytree(SKILL, skill,
                    ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", ".pytest_cache"))
    git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "skill")
    return skill


@pytest.fixture
def repo(tmp_path, source):
    root = tmp_path / "shop"
    root.mkdir()
    git(root, "init", "-q")
    shutil.copytree(SKILL, root / ".claude/skills/sssf",
                    ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", ".pytest_cache"))
    result = run(root, sys.executable, ".claude/skills/sssf/scripts/install.py",
                 "--coding-agent", "claude_code")
    assert result.returncode == 0, result.stderr
    (root / ".env").write_text(f"SSSF_SOURCE={source}\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "install")
    return root


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_refreshes_and_confirms(repo):
    stale = repo / ".claude/skills/sssf/cookbooks/install.md"
    stale.write_text("an older skill copy\n")
    git(repo, "commit", "-qam", "older copy")
    result = run(repo, "just", "sssf-update")
    assert result.returncode == 0, result.stdout + result.stderr
    assert stale.read_text() == (SKILL / "cookbooks/install.md").read_text()
    assert "sssf updated in" in result.stdout
    assert "second pass" in result.stdout and "updated: 0" in result.stdout
    assert "git add -A && git commit" in result.stdout


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_with_nothing_new_says_so(repo):
    # The install ran from the repo's own copy, which has no skill commit to
    # record. The first update records it, so it is the second that is a no-op.
    assert run(repo, "just", "sssf-update").returncode == 0
    git(repo, "commit", "-qam", "record the skill commit")
    result = run(repo, "just", "sssf-update")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "nothing to commit" in result.stdout
    assert "git commit" not in result.stdout


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_needs_the_source(repo):
    (repo / ".env").write_text("")
    result = run(repo, "just", "sssf-update")
    assert result.returncode != 0
    assert "SSSF_SOURCE" in result.stderr


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_refuses_a_dirty_tree(repo):
    (repo / "README.md").write_text("work in progress\n")
    result = run(repo, "just", "sssf-update")
    assert result.returncode != 0
    assert "commit or stash" in result.stderr


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_refuses_while_a_chain_runs(repo):
    db = repo / "adws/adw_data/sssf.db"
    db.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db) as conn:
        conn.execute("create table processes (pid integer, ended_at text)")
        conn.execute("insert into processes values (?, null)", (subprocess.os.getpid(),))
    result = run(repo, "just", "sssf-update")
    assert result.returncode != 0
    assert "still running" in result.stderr


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_refuses_a_source_off_main(repo, source):
    factory = source.parent.parent.parent
    git(factory, "switch", "-qc", "fix/unmerged")
    (source / "cookbooks/install.md").write_text("not merged yet\n")
    git(factory, "commit", "-qam", "unmerged")
    result = run(repo, "just", "sssf-update")
    assert result.returncode != 0
    assert "fix/unmerged" in result.stderr and "SSSF_ALLOW_UNMERGED" in result.stderr

    result = run_env(repo, {"SSSF_ALLOW_UNMERGED": "1"}, "just", "sssf-update")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (repo / ".claude/skills/sssf/cookbooks/install.md").read_text() == "not merged yet\n"


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_does_not_ship_an_ignored_file(repo, source):
    factory = source.parent.parent.parent
    (factory / ".gitignore").write_text("*.pyc\n")
    git(factory, "add", ".gitignore")
    git(factory, "commit", "-qm", "ignore pyc")
    standin = source / "templates/adws/adw_modules/rules"
    standin.mkdir()
    (standin / "__init__.pyc").write_bytes(b"\0\0")
    assert run(factory, "git", "status", "--porcelain").stdout == ""
    result = run(repo, "just", "sssf-update")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (repo / ".claude/skills/sssf/templates/adws/adw_modules/rules").exists()
    assert not (repo / "adws/adw_modules/rules").exists()
    assert "left out" not in result.stdout


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_does_not_ship_a_folder_that_ignores_itself(repo, source):
    standin = source / "templates/adws/adw_modules/standin"
    standin.mkdir()
    (standin / ".gitignore").write_text("*\n")
    (standin / "__init__.py").write_text("")
    result = run(repo, "just", "sssf-update")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not (repo / ".claude/skills/sssf/templates/adws/adw_modules/standin").exists()
    assert not (repo / "adws/adw_modules/standin").exists()


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_leaves_out_uncommitted_and_untracked_changes(repo, source):
    factory = source.parent.parent.parent
    committed = (source / "cookbooks/install.md").read_text()
    (source / "cookbooks/install.md").write_text("uncommitted edit\n")
    (source / "cookbooks/new.md").write_text("untracked\n")
    rev = run(factory, "git", "log", "-1", "--format=%h", "--", ".claude/skills/sssf").stdout.strip()
    result = run(repo, "just", "sssf-update")
    assert result.returncode == 0, result.stdout + result.stderr
    dest = repo / ".claude/skills/sssf"
    assert dest.joinpath("cookbooks/install.md").read_text() == committed
    assert not (dest / "cookbooks/new.md").exists()
    assert f"shipped commit {rev}" in result.stdout and "left out" in result.stdout
    assert "+uncommitted" not in result.stdout
    assert (source / "cookbooks/install.md").read_text() == "uncommitted edit\n"


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_refuses_a_source_that_is_not_a_git_checkout(repo, tmp_path):
    plain = tmp_path / "plain"
    shutil.copytree(SKILL, plain,
                    ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", ".pytest_cache"))
    (plain / "cookbooks/install.md").write_text("different\n")
    (repo / ".env").write_text(f"SSSF_SOURCE={plain}\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "point at a plain folder")
    result = run_env(repo, {"GIT_CEILING_DIRECTORIES": str(tmp_path)}, "just", "sssf-update")
    assert result.returncode != 0
    assert "SSSF_SOURCE" in result.stderr and "git checkout" in result.stderr
    assert run(repo, "git", "status", "--porcelain").stdout == ""
    assert (repo / ".claude/skills/sssf/cookbooks/install.md").read_text() != "different\n"


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_refuses_a_source_whose_skill_is_not_committed(repo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "README.md").write_text("x\n")
    git(other, "init", "-q", "-b", "main")
    git(other, "add", "README.md")
    git(other, "commit", "-qm", "one file")
    skill = other / ".claude/skills/sssf"
    shutil.copytree(SKILL, skill,
                    ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", ".pytest_cache"))
    (repo / ".env").write_text(f"SSSF_SOURCE={skill}\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "point at an uncommitted skill")
    result = run(repo, "just", "sssf-update")
    assert result.returncode != 0
    assert "SSSF_SOURCE" in result.stderr and "committed" in result.stderr
    assert run(repo, "git", "status", "--porcelain").stdout == ""


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_ships_what_a_commit_holds_as_git_holds_it(repo, source):
    factory = source.parent.parent.parent
    dest = repo / ".claude/skills/sssf"
    (source / "cookbooks/install.md").write_text("a committed change\n")
    git(factory, "rm", "-q", ".claude/skills/sssf/cookbooks/tickets.md")
    os.symlink("install.md", source / "cookbooks/link.md")
    git(factory, "add", "-A")
    git(factory, "commit", "-qm", "change, delete, link")
    mode = stat.S_IMODE(dest.stat().st_mode)
    result = run(repo, "just", "sssf-update")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (dest / "cookbooks/install.md").read_text() == "a committed change\n"
    assert not (dest / "cookbooks/tickets.md").exists()
    assert (dest / "cookbooks/link.md").is_symlink()
    assert os.readlink(dest / "cookbooks/link.md") == "install.md"
    assert os.access(dest / "templates/adws/adw_build.py", os.X_OK)
    assert stat.S_IMODE(dest.stat().st_mode) == mode


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_keeps_the_visualizers_packages_and_page(repo):
    dest = repo / ".claude/skills/sssf/apps/visualizer"
    (dest / "node_modules/x").mkdir(parents=True)
    (dest / "node_modules/x/index.js").write_text("x\n")
    (dest / "dist").mkdir()
    (dest / "dist/index.html").write_text("<html>\n")
    assert run(repo, "git", "status", "--porcelain").stdout == ""
    result = run(repo, "just", "sssf-update")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (dest / "node_modules/x/index.js").exists()
    assert (dest / "dist/index.html").exists()


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_update_removes_its_temporary_folder(repo, tmp_path):
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    result = run_env(repo, {"TMPDIR": str(scratch)}, "just", "sssf-update")
    assert result.returncode == 0, result.stdout + result.stderr
    assert not [p for p in scratch.iterdir() if (p / "skill").exists()]
