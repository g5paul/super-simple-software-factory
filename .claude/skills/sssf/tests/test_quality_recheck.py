"""`just quality --adw-id <id>` on an existing run leaves the run's status alone, records its own
result as a `quality_recheck` event, ends only its own process row, and is refused while the run is going.

Reuses the rig of test_host_agents.py (the shipped sssf.config.yaml, real chains, a faked agent and VM).

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_quality_recheck.py
"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess

import pytest

from test_host_agents import OFF, Rig, git, host_run, quality, rig, session, set_repo_yaml, worktree   # noqa: F401
from test_host_code import cfg_here, checks, vm_run   # noqa: F401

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
