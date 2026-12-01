"""`adw_export` runs no git hook, even one the replayed tree supplies.

Baseline (`d316b49`): export's git ran with the repo's hooks on, so under a relative
`core.hooksPath` an agent's committed `hooks/pre-commit` ran on the host. No remote and no
push is needed, so this file has no `pushes` marker and runs under agentsh.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

import adw_export  # noqa: E402


def git(cwd, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.mark.parametrize("hook", ["pre-commit", "commit-msg", "post-commit",
                                  "reference-transaction"])
def test_export_runs_no_hook_from_a_relative_hooks_path(tmp_path, monkeypatch, hook):
    root = tmp_path / "repo"
    root.mkdir()
    marker = tmp_path / "ran"
    git(root, "init", "-q", "-b", "main")
    git(root, "config", "user.name", "t")
    git(root, "config", "user.email", "t@t")
    (root / "a.py").write_text("a = 1\n")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "init")
    git(root, "branch", "base")
    git(root, "config", "core.hooksPath", "hooks")
    git(root, "checkout", "-q", "-b", "feat")
    (root / "hooks").mkdir()
    script = root / "hooks" / hook
    script.write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    script.chmod(0o755)
    (root / "a.py").write_text("a = 2\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "--no-verify", "-m", "feat")
    # post-commit and reference-transaction ran for the fixture's own commit above
    marker.unlink(missing_ok=True)
    monkeypatch.chdir(root)
    assert adw_export.main(["feat", "--base", "main", "--onto", "base",
                            "--config", "none.yaml"]) == 0
    assert not marker.exists()
    assert git(root, "ls-tree", "-r", "--name-only", "export/feat").split() == \
        ["a.py", f"hooks/{hook}"]
    assert git(root, "show", "export/feat:a.py") == "a = 2"
