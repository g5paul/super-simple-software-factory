"""Stop a run by adw_id: the chain first, then its coding agents.

The trace records every process a run starts (`processes`, see tracer.py), so
the adw_id is enough to find them. Two things decide the order and the checks:

- The chain goes first. Stopped first, an agent's exit would look like a
  failed call, and a phase with retries would start a new one. The chain turns
  SIGTERM into a clean exit that marks the run `fail` (session._finalize_when_killed).
- That exit also marks every process row ended, while the agent it was waiting
  on is still alive. So the rows are read before any signal is sent.
- The chain can't finish exiting while its agent runs: a thread reading the
  agent's output keeps it alive. So kill waits only until the chain has closed
  the run, which means no retry can start, then stops the agents, then waits
  for everything.

A pid can be reused once its process is gone, so each one is checked before it
is signalled: its whole command line (`ps -ww`) has to name what was recorded (the chain's script,
or the agent's binary), and it has to be at least as old as its trace row. A
process that fails either check is left alone and reported.

A row whose process is already gone is ended, so a dead recheck's row doesn't linger.
"""

from __future__ import annotations

import os
import signal
import socket
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

from .agent_cc import CLAUDE_PATH
from .agy_guard import BINARY_NAME as AGY_BINARY
from .agent_pi import PI_PATH
from .tracer import Tracer
from .utils import just

BINARIES = {"claude_code": Path(CLAUDE_PATH).name, "pi": Path(PI_PATH).name, "agy": AGY_BINARY}
CLOCK_SLACK_SECONDS = 5     # the row is written just after the spawn, not before
# On WSL, `ps` sometimes gives a process a few milliseconds old an age of
# 441,077,234 days: its start reads as just after "now", and the negative age
# wraps. Any age past this is that wrap, so the process has only just started.
WRAPPED_AGE_SECONDS = 100 * 365 * 86400
WAIT_SECONDS = 10


def _rows(db: str, adw_id: str) -> list[tuple[str, str, int, str, str, str | None]]:
    with sqlite3.connect(db) as conn:
        return conn.execute(
            "select kind, name, pid, command, started_at, host from processes "
            "where adw_id=? and ended_at is null order by case kind when 'adw' then 0 else 1 end, id",
            (adw_id,)).fetchall()


def _seconds(etime: str) -> int:
    """`ps -o etime` reads [[dd-]hh:]mm:ss, on Linux and macOS alike."""
    days, _, clock = etime.strip().rpartition("-")
    parts = [int(p) for p in clock.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    hours, minutes, seconds = parts
    return (int(days or 0) * 24 + hours) * 3600 + minutes * 60 + seconds


def _live(pid: int) -> tuple[int, str] | None:
    """(age in seconds, command line) for a running pid, or None. A zombie has
    exited and only waits for its parent to reap it, so it counts as gone.
    `-ww` asks for the whole command line. Without it `ps` can cut the line at
    80 columns, or at `COLUMNS`, and a cut line loses the script name `identify`
    looks for."""
    done = subprocess.run(["ps", "-ww", "-o", "stat=", "-o", "etime=", "-o", "args=", "-p", str(pid)],
                          capture_output=True, text=True)
    fields = done.stdout.split(None, 2)
    if done.returncode != 0 or len(fields) < 2 or fields[0].startswith("Z"):
        return None
    age = _seconds(fields[1])
    if age > WRAPPED_AGE_SECONDS:
        age = 0
    return age, fields[2].strip() if len(fields) > 2 else ""


def _expected(kind: str, command: str) -> str:
    """The name the live command line must contain for this row."""
    first = command.split()[0] if command.split() else ""
    return first if kind == "adw" else BINARIES.get(first, first)


def identify(kind: str, command: str, started_at: str, live: tuple[int, str]) -> str:
    """Why this live process is not the recorded one, or "" when it is."""
    age, args = live
    want = _expected(kind, command)
    if not want or want not in {Path(token).name for token in args.split()}:
        return f"its command is now '{args[:120]}', not {want or 'what was recorded'}"
    recorded = datetime.fromisoformat(started_at)
    if age + CLOCK_SLACK_SECONDS < (datetime.now(timezone.utc) - recorded).total_seconds():
        return "it started after the run recorded it, so the pid was reused"
    return ""


def _closed(db: str, adw_id: str) -> bool:
    with sqlite3.connect(db) as conn:
        row = conn.execute("select status from sessions where adw_id=?", (adw_id,)).fetchone()
    return not row or row[0] != "running"


def _wait(until, seconds: float = WAIT_SECONDS) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if until():
            return True
        time.sleep(0.2)
    return until()


def kill(db: str, adw_id: str) -> list[str]:
    """Stop every live process the trace records for this run. Returns one line each."""
    if not Path(db).is_file():
        return [f"no trace at {db}"]
    rows = _rows(db, adw_id)
    if not rows:
        return [f"no live processes recorded for {adw_id}"]
    # A pid is only this host's to signal when this host recorded it. The
    # container and the machine it runs on share the trace, not their pids.
    here = socket.gethostname()
    away = sorted({row[5] for row in rows if row[5] and row[5] != here})
    if away:
        return [f"{adw_id}: NOT stopped, it runs on {', '.join(away)} and this is {here}. "
                f"Run `{just('kill')}` there."]
    report: dict[int, str] = {}
    signalled: list[tuple[str, int]] = []
    gone: list[int] = []
    for kind, name, pid, command, started_at, _ in rows:
        label = f"{kind} {name} {pid}".replace("  ", " ")
        if pid < 0:
            # A stand-in for a process in the run's VM (sandbox_remote), never a
            # host pid. The chain deletes its VM as it stops.
            report[pid] = f"{label}: in the run's sandbox VM, deleted as the run stops"
            continue
        live = _live(pid)
        if live is None:
            report[pid] = f"{label}: already gone"
            gone.append(pid)
            continue
        why = identify(kind, command, started_at, live)
        if why:
            report[pid] = f"{label}: NOT stopped, {why}"
            continue
        os.kill(pid, signal.SIGTERM)
        signalled.append((label, pid))
        if kind == "adw":
            # Rows come chain first. Once it has closed the run, it can't
            # start another agent, so its agents are safe to stop.
            _wait(lambda: _closed(db, adw_id) or _live(pid) is None)
    _wait(lambda: all(_live(pid) is None for _, pid in signalled))
    for label, pid in signalled:
        report[pid] = (f"{label}: stopped" if _live(pid) is None else
                       f"{label}: sent SIGTERM, still running after {WAIT_SECONDS}s")
    # A chain that was already dead, or was killed some other way, never
    # finalized. Close the run so the trace stops saying it is in flight.
    if not _closed(db, adw_id) and all(_live(r[2]) is None for r in rows if r[0] == "adw"):
        Tracer(db, os.devnull).session_finish(adw_id, ok=False)
    if gone:
        # A row whose process is gone (a recheck killed with SIGKILL) is ended, so it doesn't
        # linger in the trace. The run's status is not touched.
        ender = Tracer(db, os.devnull)
        for pid in gone:
            ender.process_end(adw_id, pid)
    return [report[row[2]] for row in rows]
