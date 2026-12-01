"""`just quality --adw-id <id>` on an existing run leaves the run's status alone, records its own
result as a `quality_recheck` event, ends only its own process row, and is refused while the run is going.

Reuses the rig of test_host_agents.py (the shipped sssf.config.yaml, real chains, a faked agent and VM).

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_quality_recheck.py
"""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
import subprocess
import sys

import pytest

from test_host_agents import OFF, Rig, git, host_run, quality, rig, session, set_repo_yaml, worktree   # noqa: F401
from test_host_code import cfg_here, checks, moved_main, vm_run   # noqa: F401

from adw_modules import kill
from adw_modules.data_types import QualityResult
from adw_modules.tracer import Tracer

ON = "sandbox: openshell\nhost_agents: true\n"
KINDS = [("vm", OFF), ("host", ON)]


def db_of(rig: Rig) -> str:
    return str(rig.root / "adws/adw_data/sssf.db")


def query(db: str, sql: str, *params) -> list[tuple]:
    with sqlite3.connect(db) as conn:
        return conn.execute(sql, params).fetchall()


def row(db: str, adw_id: str) -> tuple:
    return query(db, "select * from sessions where adw_id=?", adw_id)[0]


def open_rows(db: str, adw_id: str) -> list[tuple]:
    return query(db, "select id, pid from processes where adw_id=? and ended_at is null", adw_id)


def recheck_events(db: str, adw_id: str) -> list[dict]:
    return [json.loads(p) for (p,) in query(
        db, "select payload_json from events where adw_id=? and name='quality_recheck' "
            "order by started_at, rowid", adw_id)]


def mark(db: str, adw_id: str, ok: bool) -> None:
    """Record a status the way a chain's finish does."""
    Tracer(db, os.devnull).session_finish(adw_id, ok=ok)


def failing(_run) -> QualityResult:
    return QualityResult(passed=False, failures=["1 check failed"])


def make(rig: Rig, kind: str, adw_id: str) -> str:
    return host_run(rig, adw_id) if kind == "host" else vm_run(rig, adw_id)


@pytest.mark.parametrize("kind, setting", KINDS)
def test_a_failed_run_stays_failed_and_unmergeable(rig, checks, kind, setting):
    adw = make(rig, kind, "ffff0001")
    db = db_of(rig)
    mark(db, adw, ok=False)
    set_repo_yaml(rig.root, setting)
    before = row(db, adw)
    checks.clear()
    assert rig.launch("adw_quality", "check", cwd=rig.root, adw_id=adw) == 0
    assert checks
    assert row(db, adw) == before
    assert worktree._status(db, adw) == "fail"
    with pytest.raises(worktree.WorktreeError, match="only a successful run"):
        worktree.merge(cfg_here(rig), adw)


@pytest.mark.parametrize("kind, setting", KINDS)
def test_a_successful_run_stays_successful_when_the_recheck_fails(rig, monkeypatch, kind, setting):
    adw = make(rig, kind, "ffff0002")
    db = db_of(rig)
    set_repo_yaml(rig.root, setting)
    assert worktree._status(db, adw) == "success"
    before = row(db, adw)
    monkeypatch.setattr(quality, "run_quality", failing)
    with pytest.raises(RuntimeError, match="quality failed"):
        rig.launch("adw_quality", "check", cwd=rig.root, adw_id=adw)
    assert row(db, adw) == before
    assert worktree._status(db, adw) == "success"


@pytest.mark.parametrize("kind, setting", KINDS)
def test_a_live_run_is_refused(rig, checks, kind, setting):
    adw = make(rig, kind, "ffff0003")
    db = db_of(rig)
    set_repo_yaml(rig.root, setting)
    Tracer(db, os.devnull).process_start(adw, "adw", "", os.getpid(), "adw_simple_sdlc.py")
    assert adw in worktree.live_runs(db)
    checks.clear()
    counts, vms, opened, before = rig.trace_counts(), len(rig.vms), open_rows(db, adw), row(db, adw)
    with pytest.raises(session.RecheckRefused) as stop:
        rig.launch("adw_quality", "check", cwd=rig.root, adw_id=adw)
    assert adw in str(stop.value) and "kill" in str(stop.value)
    assert rig.trace_counts() == counts and len(rig.vms) == vms
    assert open_rows(db, adw) == opened and row(db, adw) == before
    assert not checks
    assert adw in worktree.live_runs(db)


@pytest.mark.parametrize("passes", [True, False])
def test_the_result_is_in_the_trace(rig, monkeypatch, passes):
    adw = vm_run(rig, "ffff0004")
    db = db_of(rig)
    mark(db, adw, ok=False)
    set_repo_yaml(rig.root, OFF)
    if not passes:
        monkeypatch.setattr(quality, "run_quality", failing)
        with pytest.raises(RuntimeError, match="quality failed"):
            rig.launch("adw_quality", "check", cwd=rig.root, adw_id=adw)
    else:
        assert rig.launch("adw_quality", "check", cwd=rig.root, adw_id=adw) == 0
    assert recheck_events(db, adw)[-1] == {"passed": passes}
    phases = query(db, "select name, status from phases where adw_id=? and name='quality' order by seq", adw)
    assert phases and phases[-1][1] == ("success" if passes else "fail")


def test_only_its_own_process_row_ends(rig, checks):
    adw = vm_run(rig, "ffff0005")
    db = db_of(rig)
    set_repo_yaml(rig.root, OFF)
    earlier = query(db, "select id, ended_at from processes where adw_id=?", adw)
    assert earlier and all(ended for _, ended in earlier)
    assert rig.launch("adw_quality", "check", cwd=rig.root, adw_id=adw) == 0
    assert open_rows(db, adw) == []
    assert set(earlier) <= set(query(db, "select id, ended_at from processes where adw_id=?", adw))

    dead = subprocess.Popen(["true"])
    dead.wait()
    Tracer(db, os.devnull).process_start(adw, "adw", "", dead.pid, "stale")
    stale = open_rows(db, adw)
    assert stale and adw not in worktree.live_runs(db)
    assert rig.launch("adw_quality", "check", cwd=rig.root, adw_id=adw) == 0
    assert open_rows(db, adw) == stale


def test_a_kill_mid_recheck_leaves_the_status_alone(rig, tmp_path):
    adw = vm_run(rig, "ffff0006")
    db = db_of(rig)
    before = row(db, adw)
    tracer = Tracer(db, tmp_path / "events.jsonl", data_root=tmp_path, recheck=True)
    tracer.process_start(adw, "adw", "", os.getpid(), "mine")
    tracer.process_start(adw, "adw", "", 999999, "other")
    tracer.session_finish(adw, ok=False)
    tracer.session_finish(adw, ok=False)
    assert row(db, adw) == before
    assert recheck_events(db, adw)[-1] == {"passed": False}
    assert [pid for _, pid in open_rows(db, adw)] == [999999]


def test_not_a_recheck_is_as_before(rig, monkeypatch):
    set_repo_yaml(rig.root, "sandbox: openshell\n")
    db = db_of(rig)
    assert rig.launch("adw_quality", "check") == 0
    assert worktree._status(db, query(db, "select adw_id from sessions")[0][0]) == "success"
    assert rig.launch("adw_quality", "check", adw_id="ffff0007") == 0
    assert worktree._status(db, "ffff0007") == "success"
    assert recheck_events(db, "ffff0007") == []
    monkeypatch.setattr(quality, "run_quality", failing)
    with pytest.raises(RuntimeError, match="quality failed"):
        rig.launch("adw_quality", "check", adw_id="ffff0008")
    assert worktree._status(db, "ffff0008") == "fail"


def test_a_chain_still_sets_the_status(rig, checks, monkeypatch):
    set_repo_yaml(rig.root, OFF)
    assert rig.launch("adw_plan_build_test_quality", "add it", adw_id="ffff0009", worktree=True,
                      sandbox_name="openshell") == 0
    db = db_of(rig)
    mark(db, "ffff0009", ok=False)
    assert worktree._status(db, "ffff0009") == "fail"
    assert rig.launch("adw_plan_build_test_quality", "again", adw_id="ffff0009") == 0
    assert worktree._status(db, "ffff0009") == "success"
    assert recheck_events(db, "ffff0009") == []
    monkeypatch.setattr(quality, "run_quality", failing)
    assert rig.launch("adw_plan_build_test_quality", "once more", adw_id="ffff0009") != 0
    assert worktree._status(db, "ffff0009") == "fail"


# ---- merge and rebase wait for a recheck; the decision is made under the launch lock ----

def live_recheck(db: str, adw_id: str) -> None:
    Tracer(db, os.devnull).process_start(adw_id, "adw", worktree.AGENTLESS, os.getpid(),
                                         "adw_quality.py check")


def end_recheck(db: str, adw_id: str) -> None:
    Tracer(db, os.devnull).process_end(adw_id, os.getpid())


@pytest.mark.parametrize("kind, setting", KINDS)
def test_merge_waits_for_a_live_recheck(rig, kind, setting):
    adw = make(rig, kind, "ffff0010")
    db = db_of(rig)
    set_repo_yaml(rig.root, setting)
    git("commit", "-aqm", "settings", cwd=rig.root)
    live_recheck(db, adw)
    cfg = cfg_here(rig)
    tree = rig.root / "adws/adw_data/worktrees" / adw
    tips = (git("rev-parse", f"sssf/{adw}", cwd=rig.root), git("rev-parse", "main", cwd=rig.root))
    counts = rig.trace_counts()
    with pytest.raises(worktree.WorktreeError, match="recheck") as stop:
        worktree.merge(cfg, adw)
    assert adw in str(stop.value) and "kill" in str(stop.value)
    assert rig.trace_counts() == counts and tree.is_dir()
    assert tips == (git("rev-parse", f"sssf/{adw}", cwd=rig.root), git("rev-parse", "main", cwd=rig.root))
    end_recheck(db, adw)
    worktree.merge(cfg, adw)
    assert not tree.exists()


def test_rebase_waits_for_a_live_recheck(rig, monkeypatch):
    adw = host_run(rig, "ffff0011")
    db = db_of(rig)
    moved_main(rig)
    rechecked: list = []
    monkeypatch.setattr(worktree, "_recheck", lambda *a, **k: rechecked.append(a) or True)
    live_recheck(db, adw)
    cfg = cfg_here(rig)
    tip = git("rev-parse", f"sssf/{adw}", cwd=rig.root)
    with pytest.raises(worktree.WorktreeError, match="recheck"):
        worktree.rebase(cfg, adw)
    assert git("rev-parse", f"sssf/{adw}", cwd=rig.root) == tip and not rechecked
    end_recheck(db, adw)
    worktree.rebase(cfg, adw)
    assert len(rechecked) == 1


@pytest.mark.parametrize("cleared_by_kill", [False, True])
def test_a_dead_rechecks_row_does_not_block_and_kill_clears_it(rig, cleared_by_kill):
    db = db_of(rig)
    adw = make(rig, "vm", "ffff0012")
    set_repo_yaml(rig.root, OFF)
    git("commit", "-aqm", "settings", cwd=rig.root)
    dead = subprocess.Popen(["true"])
    dead.wait()
    Tracer(db, os.devnull).process_start(adw, "adw", worktree.AGENTLESS, dead.pid,
                                         "adw_quality.py check")
    cfg = cfg_here(rig)
    assert open_rows(db, adw)
    if cleared_by_kill:
        before = row(db, adw)
        lines = kill.kill(db, adw)
        assert len(lines) == 1 and lines[0].endswith("already gone")
        assert open_rows(db, adw) == [] and row(db, adw) == before
    worktree.merge(cfg, adw)


def test_a_run_that_starts_before_the_lock_is_not_overwritten(rig, checks, monkeypatch):
    set_repo_yaml(rig.root, OFF)
    db = db_of(rig)
    real = worktree.launching
    seen: dict = {}
    first = [True]

    @contextlib.contextmanager
    def racing():
        if first[0]:
            first[0] = False
            vm_run(rig, "ffff0014")
            mark(db, "ffff0014", ok=False)
            os.chdir(rig.root)
            sys.argv = ["adws/adw_quality.py"]
            checks.clear()
            seen["row"] = row(db, "ffff0014")
        with real():
            yield

    monkeypatch.setattr(worktree, "launching", racing)
    with pytest.raises(session.RecheckRefused):
        rig.launch("adw_quality", "check", cwd=rig.root, adw_id="ffff0014")
    assert not checks
    assert row(db, "ffff0014") == seen["row"]
    assert worktree._status(db, "ffff0014") == "fail"
    assert recheck_events(db, "ffff0014") == []
    with pytest.raises(worktree.WorktreeError, match="only a successful run"):
        worktree.merge(cfg_here(rig), "ffff0014")


def test_a_chain_cannot_join_a_live_quality_run(rig, checks, monkeypatch):
    set_repo_yaml(rig.root, OFF)
    db = db_of(rig)
    inner = quality.run_quality
    outcome: dict = {}

    def during(*a, **k):
        counts = rig.trace_counts()
        try:
            rig.launch("adw_simple_sdlc", "add it", adw_id="ffff0015", worktree=True,
                       sandbox_name="openshell")
        except session.LiveRunRefused:
            outcome["refused"] = rig.trace_counts() == counts
        os.chdir(rig.root)
        sys.argv = ["adws/adw_quality.py"]
        return inner(*a, **k)

    monkeypatch.setattr(quality, "run_quality", during)
    assert rig.launch("adw_quality", "check", cwd=rig.root, adw_id="ffff0015") == 0
    assert outcome == {"refused": True}
    assert worktree._status(db, "ffff0015") == "success"
    assert query(db, "select adw_name from sessions where adw_id=?", "ffff0015") == [("adw_quality",)]
    assert worktree.recorded(db, "ffff0015") is None


def test_a_live_plain_run_is_refused(rig, checks):
    set_repo_yaml(rig.root, "sandbox: openshell\n")
    db = db_of(rig)
    assert rig.launch("adw_quality", "check", adw_id="ffff0016") == 0
    Tracer(db, os.devnull).process_start("ffff0016", "adw", "", os.getpid(), "adw_simple_sdlc.py")
    assert "ffff0016" not in worktree.live_runs(db)
    checks.clear()
    counts, opened, before = rig.trace_counts(), open_rows(db, "ffff0016"), row(db, "ffff0016")
    with pytest.raises(session.RecheckRefused):
        rig.launch("adw_quality", "check", cwd=rig.root, adw_id="ffff0016")
    assert rig.trace_counts() == counts and open_rows(db, "ffff0016") == opened
    assert row(db, "ffff0016") == before and not checks


def test_process_row_names(rig, checks):
    set_repo_yaml(rig.root, OFF)
    db = db_of(rig)
    vm_run(rig, "ffff0017")
    assert rig.launch("adw_quality", "check", cwd=rig.root, adw_id="ffff0018") == 0
    names = lambda adw: {n for (n,) in query(db, "select name from processes where adw_id=? and kind='adw'", adw)}
    assert names("ffff0017") == {""} and names("ffff0018") == {worktree.AGENTLESS}
