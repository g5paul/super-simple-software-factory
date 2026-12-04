"""Each run in its own systemd scope, with its own process limit.

A run started from a terminal pane stays in that terminal's systemd service, which shares
one task limit with every other pane. A run that starts processes without end then uses the
limit up, and programs in other panes can't start a thread. `enter` moves this process into
a transient scope of its own, `sssf-<adw_id>-<pid>.scope`, with `TasksMax` set, so a runaway
run hits its own limit.

The one `busctl` call names this process's pid. Nothing is launched again, so the pid, which
`just kill` and the trace depend on, stays the same, and everything the run starts later is in
the scope too.

A machine without a systemd user session (macOS, a container, a VM, WSL without systemd)
runs where it is: a missing `busctl`, a refused or timed-out call, or a process that never
moved gives a `Scope` with a `reason` and raises nothing. `report` reads the scope's
`pids.events` when the run ends and says so if the kernel refused a process there.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from .data_types import EventRecord

BUSCTL = "/usr/bin/busctl"  # absolute, never looked up on PATH
TASKS_MAX = 4000  # the busiest this machine's panes have been together is 501
CALL_SECONDS = 6  # subprocess timeout; busctl's own is --timeout=5
MOVE_SECONDS = 1.0  # how long to wait for /proc/self/cgroup to name the scope
OFF_VAR = "SSSF_TASK_SCOPE"  # "off" turns the move off (the test suite sets it)
PROC_CGROUP = Path("/proc/self/cgroup")
CGROUP_ROOT = Path("/sys/fs/cgroup")


@dataclass(frozen=True)
class Scope:
    name: str = ""
    limit: int = 0
    cgroup: str = ""  # the scope's folder under CGROUP_ROOT
    reason: str = ""  # why there is no scope; empty when there is one


def unit_name(adw_id: str, pid: int) -> str:
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", adw_id)
    return f"sssf-{safe}-{pid}.scope"


def argv(name: str, pid: int, limit: int) -> list[str]:
    return [BUSCTL, "--user", "--timeout=5", "call", "org.freedesktop.systemd1",
            "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager",
            "StartTransientUnit", "ssa(sv)a(sa(sv))", name, "fail", "2", "PIDs", "au", "1",
            str(pid), "TasksMax", "t", str(limit), "0"]


def _call(args: list[str]) -> subprocess.CompletedProcess:
    """The one place a process is started. Tests replace it."""
    return subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=CALL_SECONDS)


def _own_cgroup(name: str) -> str | None:
    """The cgroup path of this process when it names the scope, else None."""
    try:
        lines = PROC_CGROUP.read_text().splitlines()
    except OSError:
        return None
    for line in lines:
        path = line.split(":", 2)[-1]
        if path.endswith("/" + name):
            return path
    return None


def enter(adw_id: str, limit: int = TASKS_MAX) -> Scope:
    try:
        if os.environ.get(OFF_VAR) == "off":
            return Scope(reason=f"turned off by {OFF_VAR}=off")
        if not Path(BUSCTL).is_file():
            return Scope(reason=f"no {BUSCTL} on this machine")
        name = unit_name(adw_id, os.getpid())
        try:
            done = _call(argv(name, os.getpid(), limit))
        except subprocess.TimeoutExpired:
            return Scope(reason=f"busctl did not answer in {CALL_SECONDS} seconds")
        except OSError as error:
            return Scope(reason=f"busctl could not start: {error}")
        if done.returncode != 0:
            lines = (done.stderr or "").strip().splitlines()
            return Scope(reason="systemd refused the scope: " + (lines[0][:200] if lines else ""))
        deadline = time.monotonic() + MOVE_SECONDS
        while True:
            path = _own_cgroup(name)
            if path:
                return Scope(name=name, limit=limit, cgroup=str(CGROUP_ROOT / path.lstrip("/")))
            if time.monotonic() >= deadline:
                return Scope(reason=f"the process was not in {name} after {MOVE_SECONDS:g} second")
            time.sleep(0.01)
    except Exception as error:  # never stop a run for this
        return Scope(reason=f"the scope could not be made: {error}")


def payload(scope: Scope) -> dict:
    if scope.name:
        return {"scope": scope.name, "tasks_max": scope.limit}
    return {"scope": None, "reason": scope.reason}


def refused(scope: Scope) -> tuple[int, int | None]:
    """(processes the kernel refused in the scope, pids.peak or None)."""
    if not scope.name or not scope.cgroup:
        return 0, None
    folder = Path(scope.cgroup)
    try:
        count = 0
        for line in (folder / "pids.events").read_text().splitlines():
            words = line.split()
            if len(words) == 2 and words[0] == "max":
                count = int(words[1])
    except (OSError, ValueError):
        return 0, None
    try:
        peak: int | None = int((folder / "pids.peak").read_text().strip())
    except (OSError, ValueError):
        peak = None
    return count, peak


def report(scope: Scope, tracer, console, adw_id: str) -> None:
    """At the end of the run: say so if the scope's limit was reached."""
    try:
        count, peak = refused(scope)
        if count == 0:
            return
        console.advise(
            f"This run reached its own limit of {scope.limit} processes: the kernel refused "
            f"a new process {count} time(s). Other terminals were not affected.")
        tracer.event(EventRecord(adw_id=adw_id, phase_id="", type="error", name="task_limit",
                                 payload={"refused": count, "peak": peak, "scope": scope.name,
                                          "tasks_max": scope.limit}))
    except Exception:
        pass
