"""Under `host_agents: false`, `just rebase` is refused, and `just quality` on a run's code
(a VM run named by `--adw-id` is rechecked in its VM, not refused).

Reuses the rig of test_host_agents.py (the shipped sssf.config.yaml, real chains, a faked
agent and VM).

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_host_code.py
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import sys
from pathlib import Path

import pytest

from test_host_agents import OFF, REPO_YAML, Rig, git, host_run, rig, set_repo_yaml    # noqa: F401
from test_host_agents import ADWS, agents, quality, session, worktree    # noqa: F401
from test_host_agents import sandbox_mod
from adw_modules import guard_run

import adw_worktree

from test_adw_commit_messages import suite

REAL_RUN_QUALITY = quality.run_quality     # the rig's fixture stubs it later


class Box:
    """A VM double that records every command, by the box's name."""

    vm = "fake"

    def __init__(self, log: list, name: str):
        self.log, self.name = log, name

    def run(self, command, *, cwd=None, env=None, timeout=None, shell=False, text=True):
        self.log.append((self.name, command))
        return subprocess.CompletedProcess(command, 0, "", "")

    def open_verify(self):
        return Box(self.log, "verify")

    def mark_green(self, *a, **k):
        pass

    def close(self, stop=False):
        pass


def use_vm_box(rig: Rig, monkeypatch) -> tuple[list, list]:
    """Call after the test's runs are made: the next launch opens a recording VM and runs the
    real checks through it. Returns (every command by box name, every command through Local)."""
    log: list = []            # what the real checks ran, by box name
    local: list = []          # what the real checks ran through Local
    everything: list = []     # every command of either kind, SSSF's own git reads included
    through_local: list = []
    monkeypatch.setattr(guard_run, "_current",sandbox_mod.LOCAL)

    def open_box(run, place, provider, asked):
        rig.vms.append((provider, asked))
        sandbox_mod.use(Box(everything, "run"))

    def run_quality(run):
        before, before_local = len(everything), len(through_local)
        try:
            return REAL_RUN_QUALITY(run)
        finally:
            log.extend(everything[before:])
            local.extend(through_local[before_local:])

    monkeypatch.setattr(session, "_open_sandbox", open_box)
    monkeypatch.setattr(quality, "run_quality", run_quality)
    real_local_run = sandbox_mod.Local.run

    def local_run(self, command, **k):
        through_local.append(command)
        return real_local_run(self, command, **k)

    monkeypatch.setattr(sandbox_mod.Local, "run", local_run)
    return log, local


@pytest.fixture
def checks(monkeypatch):
    """Every call of the repo's checks, recorded."""
    calls: list[int] = []
    stand_in = suite(*[True] * 30)

    def run_quality(*a, **k):
        calls.append(1)
        return stand_in(*a, **k)

    monkeypatch.setattr(quality, "run_quality", run_quality)
    return calls


def vm_run(rig: Rig, adw_id: str) -> str:
    assert rig.launch("adw_simple_sdlc", "add it", adw_id=adw_id, worktree=True, sandbox_name="openshell") == 0
    return adw_id


def make(rig: Rig, kind: str, adw_id: str) -> str:
    return host_run(rig, adw_id) if kind == "host" else vm_run(rig, adw_id)


def state(root: Path, tree: Path) -> tuple:
    digest = hashlib.sha256()
    for p in sorted(tree.rglob("*")):
        if p.is_file() and ".git" not in p.relative_to(tree).parts[:1]:
            digest.update(str(p.relative_to(tree)).encode() + p.read_bytes())
    branch = next(iter(git("for-each-ref", "--format=%(refname:short)", "refs/heads/sssf", cwd=root).split()), "main")
    return (git("for-each-ref", cwd=root), git("worktree", "list", "--porcelain", cwd=root),
            git("reflog", "show", branch, cwd=root), git("reflog", "show", "main", cwd=root),
            git("status", "--porcelain", cwd=root), digest.hexdigest())


def moved_main(rig: Rig) -> None:
    os.chdir(rig.root)
    (rig.root / "later.txt").write_text("later\n")
    git("add", "later.txt", cwd=rig.root)
    git("commit", "-qm", "main moved", cwd=rig.root)


def cfg_here(rig: Rig):
    os.chdir(rig.root)
    return agents.load_config()


# ---- rebase ----

@pytest.mark.parametrize("kind", ["host", "vm"])
def test_rebase_refuses_and_changes_nothing(rig, monkeypatch, tmp_path, kind):
    adw = make(rig, kind, "bbbb0001")
    moved_main(rig)
    marker = tmp_path / "setup.marker"
    set_repo_yaml(rig.root, OFF + f"worktree_setup:\n  - touch {marker}\n")
    rechecked: list = []
    monkeypatch.setattr(worktree, "_recheck", lambda *a, **k: rechecked.append(a) or True)
    cfg = cfg_here(rig)
    tree = rig.root / "adws/adw_data/worktrees" / adw
    before, counts = state(rig.root, tree), rig.trace_counts()
    with pytest.raises(worktree.WorktreeError) as stop:
        worktree.rebase(cfg, adw)
    for word in ("host_agents: false", REPO_YAML, "host_agents: true", "engineer's call", "merge", "discard"):
        assert word in str(stop.value)
    assert state(rig.root, tree) == before and rig.trace_counts() == counts
    assert not marker.exists() and not rechecked
    assert "worktree_rebased" not in (rig.root / "adws/adw_data/sssf.db").read_bytes().decode("latin-1")


def test_the_rebase_recipe_exits_1(rig, capsys):
    adw = host_run(rig, "bbbb0002")
    moved_main(rig)
    set_repo_yaml(rig.root, OFF)
    cfg_here(rig)
    assert adw_worktree.main("rebase", adw, "x") == 1
    err = capsys.readouterr().err
    assert "host_agents: false" in err and REPO_YAML in err


def test_rebase_refuses_whatever_the_run(rig):
    adw = host_run(rig, "bbbb0003")        # already on top of main
    set_repo_yaml(rig.root, OFF)
    cfg = cfg_here(rig)
    for given in ("nosuchid", adw):
        with pytest.raises(worktree.WorktreeError, match="host_agents: false"):
            worktree.rebase(cfg, given)


@pytest.mark.parametrize("yaml", ["sandbox: openshell\nhost_agents: true\n", "sandbox: openshell\n"])
def test_rebase_runs_when_host_agents_is_on(rig, monkeypatch, tmp_path, yaml):
    adw = host_run(rig, "bbbb0004")
    moved_main(rig)
    marker = tmp_path / "setup.marker"
    set_repo_yaml(rig.root, yaml + f"worktree_setup:\n  - touch {marker}\n")
    git("commit", "-aqm", "settings", cwd=rig.root)
    rechecked: list = []
    monkeypatch.setattr(worktree, "_recheck", lambda *a, **k: rechecked.append(a) or True)
    assert "checks passed" in worktree.rebase(cfg_here(rig), adw)
    assert marker.exists() and len(rechecked) == 1


def test_rebase_with_a_repo_yaml_that_does_not_load_changes_nothing(rig):
    adw = host_run(rig, "bbbb0005")
    moved_main(rig)
    set_repo_yaml(rig.root, "[]\n")
    cfg = cfg_here(rig)
    tree = rig.root / "adws/adw_data/worktrees" / adw
    before = state(rig.root, tree)
    with pytest.raises(worktree.WorktreeError, match="nothing was rebased"):
        worktree.rebase(cfg, adw)
    assert state(rig.root, tree) == before


# ---- quality ----

def refuse(rig, checks, *args, mentions="", **kw):
    n = len(checks)
    message = rig.refused("adw_quality", "check", *args, mentions=mentions, **kw)
    assert len(checks) == n
    return message


@pytest.mark.parametrize("kind", ["host", "vm"])
def test_quality_refuses_in_a_runs_worktree(rig, checks, kind):
    adw = make(rig, kind, "cccc0001")
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    tree = rig.root / "adws/adw_data/worktrees" / adw
    (tree / "sub").mkdir()
    for folder in (tree, tree / "sub"):
        message = refuse(rig, checks, cwd=folder)
        assert "host_agents: true" in message and "engineer's call" in message


def test_quality_refuses_in_a_folder_under_the_worktree_root_with_no_record(rig, checks):
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    git("worktree", "add", "-q", "adws/adw_data/worktrees/mine", "-b", "mine", cwd=rig.root)
    refuse(rig, checks, cwd=rig.root / "adws/adw_data/worktrees/mine")


def test_quality_refuses_on_a_runs_branch(rig, checks):
    adw = host_run(rig, "cccc0002")
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    git("worktree", "remove", "--force", f"adws/adw_data/worktrees/{adw}", cwd=rig.root)
    git("switch", "-q", f"sssf/{adw}", cwd=rig.root)
    assert f"sssf/{adw}" in refuse(rig, checks)
    git("switch", "-q", "-c", "sssf/by-hand", cwd=rig.root)
    refuse(rig, checks)


def test_quality_refuses_with_adw_id_naming_a_host_worktree_run(rig, checks):
    host_run(rig, "cccc0003")
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    assert "cccc0003" in refuse(rig, checks, cwd=rig.root, adw_id="cccc0003")


def test_quality_rechecks_a_vm_run_in_its_vm(rig, monkeypatch):
    vm_run(rig, "cccc0020")
    set_repo_yaml(rig.root, OFF)
    log, local = use_vm_box(rig, monkeypatch)
    for branch in (None, "feature/x"):
        if branch:
            git("switch", "-q", "-c", branch, cwd=rig.root)
        opened, seen = len(rig.vms), len(log)
        assert rig.launch("adw_quality", "check", cwd=rig.root, adw_id="cccc0020") == 0
        assert rig.vms[opened:] == [("openshell", None)]
        ran = log[seen:]
        assert ran and all(name == "verify" for name, _ in ran)
        assert local == []


def test_quality_refuses_adw_id_of_a_vm_run_from_a_runs_worktree(rig, checks):
    host_run(rig, "cccc0021")
    vm_run(rig, "cccc0022")
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    for adw in ("cccc0021", "cccc0022"):
        refuse(rig, checks, cwd=rig.root / "adws/adw_data/worktrees" / adw, adw_id="cccc0022")


@pytest.mark.parametrize("switch", [("sssf/cccc0023",), ("--detach", "sssf/cccc0023")])
def test_quality_refuses_adw_id_of_a_vm_run_on_a_runs_branch(rig, checks, switch):
    host_run(rig, "cccc0023")
    vm_run(rig, "cccc0024")
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    git("worktree", "remove", "--force", "adws/adw_data/worktrees/cccc0023", cwd=rig.root)
    git("switch", "-q", *switch, cwd=rig.root)
    message = refuse(rig, checks, cwd=rig.root, adw_id="cccc0024")
    assert "sssf/cccc0023" in message


def test_quality_refuses_an_unrecorded_adw_id_from_a_runs_worktree(rig, checks):
    adw = host_run(rig, "cccc0025")
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    refuse(rig, checks, cwd=rig.root / "adws/adw_data/worktrees" / adw, adw_id="eeee0002")


def test_a_worktrees_repo_yaml_cannot_make_a_host_run_a_vm_run(rig, checks):
    adw = host_run(rig, "cccc0026")
    tree = rig.root / "adws/adw_data/worktrees" / adw
    (tree / REPO_YAML).write_text("sandbox: openshell\n# the run's own say-so\n")
    git("commit", "-aqm", "say vm", cwd=tree)
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    assert adw in refuse(rig, checks, cwd=rig.root, adw_id=adw)


def test_run_code_refuses_a_record_with_an_unknown_sandbox(rig, monkeypatch):
    cfg = cfg_here(rig)
    for record in ({"sandbox": "docker"}, {"sandbox": ""}, {}):
        monkeypatch.setattr(worktree, "recorded", lambda db, adw_id, r=record: r)
        assert "cccc0027" in worktree.run_code(rig.root, cfg, cfg.observability.db, "cccc0027")
    monkeypatch.setattr(worktree, "recorded", lambda db, adw_id: {"sandbox": "openshell"})
    assert worktree.run_code(rig.root, cfg, cfg.observability.db, "cccc0027") == ""


def test_quality_refuses_a_detached_head_at_a_runs_commit(rig, checks):
    adw = host_run(rig, "cccc0005")
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    git("switch", "-q", "--detach", f"sssf/{adw}", cwd=rig.root)
    refuse(rig, checks)
    git("switch", "-q", "--detach", "main", cwd=rig.root)
    assert rig.launch("adw_quality", "check") == 0 and len(checks) == 1


def test_quality_is_not_moved_by_git_dir(rig, checks, monkeypatch, tmp_path):
    adw = host_run(rig, "cccc0006")
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    git("worktree", "remove", "--force", f"adws/adw_data/worktrees/{adw}", cwd=rig.root)
    git("switch", "-q", f"sssf/{adw}", cwd=rig.root)
    other = tmp_path / "other"
    other.mkdir()
    git("init", "-q", cwd=other)
    with monkeypatch.context() as m:
        m.setenv("GIT_DIR", str(other / ".git"))
        refuse(rig, checks)


def test_quality_runs_in_the_main_checkout_on_the_engineers_branch(rig, checks):
    host_run(rig, "cccc0007")
    vm_run(rig, "cccc0008")
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    os.chdir(rig.root)
    assert rig.launch("adw_quality", "check") == 0
    assert rig.launch("adw_quality", "check", adw_id="eeee0001") == 0
    git("switch", "-q", "-c", "feature/x", cwd=rig.root)
    assert rig.launch("adw_quality", "check") == 0
    assert len(checks) == 3


def test_quality_runs_in_the_engineers_own_linked_worktree(rig, checks, tmp_path):
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    git("worktree", "add", "-q", str(tmp_path / "mine"), "-b", "mine", cwd=rig.root)
    assert rig.launch("adw_quality", "check", cwd=tmp_path / "mine") == 0
    assert len(checks) == 1


@pytest.mark.parametrize("yaml", ["sandbox: openshell\nhost_agents: true\n", "sandbox: openshell\n"])
def test_quality_runs_everywhere_when_host_agents_is_on(rig, checks, yaml):
    host_run(rig, "cccc0009")
    vm_run(rig, "cccc0010")
    set_repo_yaml(rig.root, yaml)
    checks.clear()
    tree = rig.root / "adws/adw_data/worktrees/cccc0009"
    assert rig.launch("adw_quality", "check", cwd=tree) == 0
    assert rig.launch("adw_quality", "check", cwd=rig.root, adw_id="cccc0010") == 0
    git("worktree", "remove", "--force", str(tree), cwd=rig.root)
    git("switch", "-q", "sssf/cccc0009", cwd=rig.root)
    assert rig.launch("adw_quality", "check", cwd=rig.root) == 0
    assert len(checks) == 3


def test_quality_with_a_repo_yaml_that_does_not_load_stops(rig, checks):
    adw = host_run(rig, "cccc0011")
    git("worktree", "remove", "--force", f"adws/adw_data/worktrees/{adw}", cwd=rig.root)
    git("switch", "-q", f"sssf/{adw}", cwd=rig.root)
    set_repo_yaml(rig.root, "[]\n")
    checks.clear()
    with pytest.raises(SystemExit, match="is invalid"):
        rig.launch("adw_quality", "check", cwd=rig.root)
    assert not checks


# ---- chains ----

def test_a_chains_quality_phase_still_runs_in_its_vm(rig, checks):
    set_repo_yaml(rig.root, OFF)
    checks.clear()
    assert rig.launch("adw_plan_build_test_quality", "add it", adw_id="dddd0003", worktree=True,
                      sandbox_name="openshell") == 0
    assert checks and rig.vms
    assert rig.launch("adw_plan_build_test_quality", "again", adw_id="dddd0003") == 0


def test_only_an_agentless_launch_is_checked(rig, monkeypatch):
    def boom(*a, **k):
        raise AssertionError("host_checks reached")

    monkeypatch.setattr(session, "host_checks", boom)
    set_repo_yaml(rig.root, OFF)
    assert rig.launch("adw_simple_sdlc", "add it", adw_id="dddd0004", worktree=True,
                      sandbox_name="openshell") == 0
