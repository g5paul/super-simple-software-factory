"""task_scope: each run moves into its own systemd scope, and says what happened.

The busctl call is a stand-in everywhere but the two host_only tests, which run a real one
from a child process. No test here moves pytest itself.
"""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import session, task_scope
from adw_modules.data_types import SSSFConfig
from adw_modules.tracer import Tracer


@pytest.fixture(autouse=True)
def scope_on(tmp_path, monkeypatch):
    monkeypatch.delenv("SSSF_TASK_SCOPE", raising=False)
    monkeypatch.setenv("ENGINEER_NAME", "t")
    busctl = tmp_path / "busctl"
    busctl.write_text("")
    proc = tmp_path / "proc_cgroup"
    proc.write_text("0::/user.slice/other.service\n")
    monkeypatch.setattr(task_scope, "BUSCTL", str(busctl))
    monkeypatch.setattr(task_scope, "PROC_CGROUP", proc)
    calls: list[list[str]] = []

    def stand_in(args):
        calls.append(args)
        proc.write_text(f"0::/user.slice/x/{args[9]}\n")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(task_scope, "_call", stand_in)
    return calls


def start(tmp_path, monkeypatch, adw_id="ts1"):
    monkeypatch.chdir(tmp_path)
    cfg = SSSFConfig()
    cfg.observability.db = str(tmp_path / "sssf.db")
    cfg.defaults.data_root = str(tmp_path / "data")
    tracer, run = session._start(cfg, adw_id, None)
    return cfg, tracer, run


def events(tmp_path, name):
    with sqlite3.connect(tmp_path / "sssf.db") as conn:
        rows = conn.execute("select payload_json from events where name=?", (name,)).fetchall()
    return [json.loads(r[0]) for r in rows]


@pytest.fixture
def registered(monkeypatch):
    got = []
    monkeypatch.setattr(session, "atexit", types.SimpleNamespace(
        register=lambda fn, *a: got.append((fn, a))))
    return got


def test_one_call_names_this_pid_before_any_other_process(tmp_path, monkeypatch, scope_on, registered):
    order: list[str] = []
    real_row = Tracer.process_start

    def row(self, *a, **k):
        order.append("process_row")
        return real_row(self, *a, **k)

    monkeypatch.setattr(Tracer, "process_start", row)
    first = task_scope._call

    def recording(args):
        order.append("scope")
        return first(args)

    monkeypatch.setattr(task_scope, "_call", recording)

    class Popen(subprocess.Popen):
        def __init__(self, *a, **k):
            order.append("popen")
            super().__init__(*a, **k)

    monkeypatch.setattr(subprocess, "Popen", Popen)
    start(tmp_path, monkeypatch)
    name =f"sssf-ts1-{os.getpid()}.scope"
    assert len(scope_on) == 1
    call = scope_on[0]
    assert call == task_scope.argv(name, os.getpid(), 4000)
    tail = call[call.index("PIDs"):]
    assert tail[:4] == ["PIDs", "au", "1", str(os.getpid())]
    assert tail[4:7] == ["TasksMax", "t", "4000"]
    at = order.index("process_row")
    assert order[at + 1] == "scope"
    assert "popen" not in order[at:order.index("scope")]
    assert events(tmp_path, "task_scope") == [{"scope": name, "tasks_max": 4000}]


def raise_(error):
    def _call(args):
        raise error
    return _call


def result(code, err=""):
    return lambda args: subprocess.CompletedProcess(args, code, "", err)


@pytest.mark.parametrize("case", ["no_busctl", "refused", "timeout", "oserror", "never_moved", "off"])
def test_no_scope_cases_start_the_run_and_say_why(case, tmp_path, monkeypatch, scope_on, registered):
    if case == "no_busctl":
        monkeypatch.setattr(task_scope, "BUSCTL", str(tmp_path / "missing"))
        want = "no "
    elif case == "refused":
        monkeypatch.setattr(task_scope, "_call", result(1, "Failed to connect to bus: No medium found\n"))
        want = "Failed to connect to bus"
    elif case == "timeout":
        monkeypatch.setattr(task_scope, "_call", raise_(subprocess.TimeoutExpired("busctl", 6)))
        want = "did not answer"
    elif case == "oserror":
        monkeypatch.setattr(task_scope, "_call", raise_(OSError("boom")))
        want = "could not start"
    elif case == "never_moved":
        monkeypatch.setattr(task_scope, "_call", result(0))
        monkeypatch.setattr(task_scope, "MOVE_SECONDS", 0.05)
        want = "was not in"
    else:
        monkeypatch.setenv("SSSF_TASK_SCOPE", "off")
        want = "turned off"
    cfg, tracer, run = start(tmp_path, monkeypatch)
    assert run is not None
    with sqlite3.connect(tmp_path / "sssf.db") as conn:
        assert conn.execute("select count(*) from sessions where adw_id='ts1'").fetchone()[0] == 1
    (got,) = events(tmp_path, "task_scope")
    assert got["scope"] is None and want in got["reason"]
    assert registered == []
    if case in ("no_busctl", "off"):
        assert scope_on == []


def test_a_hanging_call_is_held_to_its_timeout(tmp_path, monkeypatch):
    import time
    assert task_scope.CALL_SECONDS == 6
    assert "--timeout=5" in task_scope.argv("n.scope", 1, 4000)
    fake = tmp_path / "hang"
    fake.write_text("#!/bin/sh\nexec sleep 30\n")
    fake.chmod(0o755)
    monkeypatch.setattr(task_scope, "BUSCTL", str(fake))
    monkeypatch.setattr(task_scope, "CALL_SECONDS", 0.5)
    monkeypatch.setattr(task_scope, "_call", _real_call)
    began = time.monotonic()
    scope = task_scope.enter("hang")
    assert time.monotonic() - began < 3
    assert "did not answer" in scope.reason


_real_call = task_scope._call


def test_the_move_waits_for_proc_self_cgroup(tmp_path, monkeypatch):
    proc = task_scope.PROC_CGROUP

    def late(args):
        threading.Timer(0.1, lambda: proc.write_text(f"0::/user.slice/x/{args[9]}\n")).start()
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(task_scope, "_call", late)
    scope = task_scope.enter("late")
    assert scope.name
    assert scope.cgroup == str(task_scope.CGROUP_ROOT / "user.slice" / "x" / scope.name)


def reporting(tmp_path, monkeypatch, events_text, peak=None):
    _, tracer, run = start(tmp_path, monkeypatch, "rep")
    folder = tmp_path / "cg"
    folder.mkdir()
    if events_text is not None:
        (folder / "pids.events").write_text(events_text)
    if peak is not None:
        (folder / "pids.peak").write_text(peak)
    scope = task_scope.Scope(name="s.scope", limit=4000, cgroup=str(folder))
    task_scope.report(scope, tracer, run.console, "rep")
    return events(tmp_path, "task_limit")


def test_max_3_writes_the_event_and_the_console_line(tmp_path, monkeypatch, capsys):
    got = reporting(tmp_path, monkeypatch, "max 3\n", "4000\n")
    assert len(got) == 1 and got[0]["refused"] == 3 and got[0]["peak"] == 4000
    out = capsys.readouterr()
    assert "reached its own limit of 4000 processes" in out.out + out.err
    with sqlite3.connect(tmp_path / "sssf.db") as conn:
        assert conn.execute("select type from events where name='task_limit'").fetchone()[0] == "error"


def test_max_0_writes_neither(tmp_path, monkeypatch, capsys):
    assert reporting(tmp_path, monkeypatch, "max 0\n", "10\n") == []
    out = capsys.readouterr()
    assert "reached its own limit" not in out.out + out.err


def test_no_pids_events_writes_neither_and_missing_peak_is_null(tmp_path, monkeypatch):
    assert reporting(tmp_path, monkeypatch, None) == []
    folder = tmp_path / "cg2"
    folder.mkdir()
    (folder / "pids.events").write_text("other 1\nmax 3\n")
    assert task_scope.refused(task_scope.Scope(name="s", cgroup=str(folder))) == (3, None)


def test_start_registers_the_report_when_there_is_a_scope(tmp_path, monkeypatch, registered):
    _, tracer, run = start(tmp_path, monkeypatch)
    assert len(registered) == 1
    fn, args = registered[0]
    assert fn is task_scope.report
    assert args[0].name == f"sssf-ts1-{os.getpid()}.scope"


def test_names_differ_by_pid_and_hold_only_safe_characters():
    assert task_scope.unit_name("a", 1) != task_scope.unit_name("a", 2)
    name = task_scope.unit_name("a/b c", 3)
    assert name == "sssf-a_b_c-3.scope"


# ── real systemd, from child processes (the engineer runs these on the host) ──

def _user_session() -> bool:
    try:
        return Path("/usr/bin/busctl").is_file() and subprocess.run(
            ["/usr/bin/busctl", "--user", "--timeout=5", "status"], capture_output=True,
            stdin=subprocess.DEVNULL, timeout=6).returncode == 0
    except Exception:
        return False


real = pytest.mark.skipif(not _user_session(), reason="no systemd user session")

CHILD = """
import json, subprocess, sys, time
sys.path.insert(0, {adws!r})
from adw_modules import task_scope
scope = task_scope.enter({adw!r}, limit=50)
kids, refused_at = [], None
try:
    for i in range(1, 61):
        if {hold}:
            break          # a holding child starts no sleep: nothing is left running
        try:
            kids.append(subprocess.Popen(["sleep", "30"]))
        except OSError:
            refused_at = i
            break
    if {hold}:
        print(json.dumps({{"name": scope.name, "reason": scope.reason, "cgroup": scope.cgroup}}), flush=True)
        time.sleep(5)
    else:
        print(json.dumps({{"name": scope.name, "reason": scope.reason, "refused_at": refused_at,
                           "refused": task_scope.refused(scope)}}))
finally:
    for k in kids:
        k.kill()
        k.wait()
"""


def child(tmp_path, adw, hold=False):
    script = tmp_path / f"child_{adw}.py"
    script.write_text(CHILD.format(adws=str(SKILL / "templates" / "adws"), adw=adw, hold=hold))
    env = {k: v for k, v in os.environ.items() if k != "SSSF_TASK_SCOPE"}
    return subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE, text=True, env=env,
                            start_new_session=True)


def end(proc):
    """End the child's whole process group, and whatever it started."""
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    proc.wait()


@pytest.mark.host_only
@real
def test_a_child_is_held_to_its_limit_and_the_test_is_not(tmp_path):
    proc = child(tmp_path, "lim")
    try:
        out, _ = proc.communicate(timeout=60)
    finally:
        end(proc)
    got = json.loads(out)
    assert got["name"], got
    assert got["refused_at"] is not None and got["refused_at"] <= 60
    assert got["refused"][0] >= 1
    assert subprocess.run([sys.executable, "-c", "pass"]).returncode == 0


@pytest.mark.host_only
@real
def test_a_second_scope_for_the_same_run(tmp_path):
    a = b = None
    try:
        a = child(tmp_path, "again", hold=True)
        first = json.loads(a.stdout.readline())
        b = child(tmp_path, "again", hold=True)
        second = json.loads(b.stdout.readline())
    finally:
        for proc in (a, b):
            if proc is not None:
                end(proc)
    assert first["name"] and second["name"] and first["name"] != second["name"]
    for got in (first, second):
        procs = Path(got["cgroup"]) / "cgroup.procs"
        deadline = time.monotonic() + 2
        while procs.exists() and procs.read_text().strip() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert not procs.exists() or not procs.read_text().strip(), f"left in {got['name']}"
