"""How the guard runs a command in the run's tree. Guard code.

`permissions`, `gates`, `agent_cc` and `agent_pi` run every git command, file read and
agent start through `current()`. The default is `Local`: the tree is a checkout on this
machine, and each call is a subprocess here. `use` chooses another sandbox for the run.
`sandbox.py` re-exports these names for the rest of SSSF; `_current` lives here only, so
`sandbox.use(box)` still sets what the guard reads. `agentsh_guard` and `sandbox_openshell`
read `LOCAL`, `Local` and `SandboxFailed` from here too, never from `sandbox.py`.

The contract follows subprocess, so callers keep their error handling: `run`
returns a CompletedProcess and raises TimeoutExpired or OSError as
subprocess.run does, and `start` returns a Process whose stdout yields lines.

Also here: GIT_NO_PROGRAMS (moved from utils.py), GUARD_PYTHONS and VM_SH (moved from
sandbox_remote.py), which the guard's command builders read. Imports: standard library only.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import IO, Iterable, Optional, Protocol, Union

# Two overrides for SSSF's own host git calls in a VM run's worktree, the values permissions.py
# uses: an empty fsmonitor (`false` would run the program `false` before git 2.36) and no
# hooks. `-c` wins over GIT_CONFIG_COUNT. GIT_CONFIG_* itself is kept, see above.
GIT_NO_PROGRAMS = ("-c", "core.fsmonitor=", "-c", "core.hooksPath=/dev/null")

# The interpreters the launcher may use, by absolute path, in folders only root writes.
GUARD_PYTHONS = ("/usr/bin/python3", "/usr/local/bin/python3")
# The shell SSSF starts in a VM for every call (the agent start wrapper included) and the setsid that
# wraps every start, by fixed path, so none on the VM's PATH runs first.
VM_SH = "/bin/sh"

Command = Union[list[str], str]


class SandboxFailed(RuntimeError):
    """A remote VM could not be made, set up, or reached, so the run stops."""


class Process(Protocol):
    pid: int
    stdout: Iterable[str]
    stderr: Optional[IO[str]]

    def wait(self) -> int: ...
    def kill(self) -> None: ...
    def stop_tree(self) -> None:
        """Kill the process and everything it started."""


class Sandbox(Protocol):
    name: str

    def run(self, command: Command, *, cwd=None, env=None, timeout=None,
            shell: bool = False, text: bool = True) -> subprocess.CompletedProcess: ...
    def start(self, command: list[str], *, cwd=None, env=None) -> Process: ...
    def exists(self, path) -> bool: ...
    def is_file(self, path) -> bool: ...
    def size(self, path) -> int: ...
    def read_text(self, path) -> str: ...
    def write_text(self, path, text: str) -> None: ...
    def install(self, path) -> str: ...
    def remove(self, path) -> None: ...


class LocalProcess:
    """A subprocess.Popen on this machine, with SSSF's tree stop."""

    def __init__(self, popen: subprocess.Popen):
        self._popen = popen
        self.pid = popen.pid
        self.stdout = popen.stdout
        self.stderr = popen.stderr
        self.stdin = popen.stdin     # None unless Local.start was asked for a pipe

    def wait(self) -> int:
        return self._popen.wait()

    def kill(self) -> None:
        self._popen.kill()

    def stop_tree(self) -> None:
        from . import rules
        rules.stop_tree(self.pid)


def _kill_group(proc: subprocess.Popen) -> None:
    """Kill the process group `proc` leads, and so everything it started."""
    import signal
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except PermissionError:
        # A seccomp filter can refuse every kill with a negative pid, so kill
        # each process in the group by its own pid.
        try:
            listing = subprocess.run(["ps", "-A", "-o", "pid=", "-o", "pgid="],
                                     capture_output=True, text=True).stdout
        except OSError:
            listing = ""
        members = []
        for line in listing.splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit() \
                    and int(parts[1]) == proc.pid:
                members.append(int(parts[0]))
        for pid in members:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass


def _stop_command(proc: subprocess.Popen) -> None:
    """Kill the command's descendants by pid, so a child that called setsid is
    still found through its parent, then kill its group."""
    try:
        from . import rules
        rules.stop_tree(proc.pid)
    except Exception:
        pass
    _kill_group(proc)


def _decode(stream, data, text: bool):
    """What a timed-out read of `stream` holds, as communicate would have
    returned it: decoded with the pipe's encoding and errors for text."""
    if data is None:
        data = "" if text else b""
    if not text or not isinstance(data, bytes):
        return data
    encoding = getattr(stream, "encoding", None) or "utf-8"
    try:
        s = data.decode(encoding, getattr(stream, "errors", None) or "strict")
    except UnicodeDecodeError:
        s = data.decode(encoding, "replace")
    return s.replace("\r\n", "\n").replace("\r", "\n")


class Local:
    """The tree is a checkout on this machine. A relative path or a missing
    cwd means this process's working directory, as with subprocess."""

    name = "local"

    def run(self, command: Command, *, cwd=None, env=None, timeout=None,
            shell: bool = False, text: bool = True) -> subprocess.CompletedProcess:
        if timeout is None:
            return subprocess.run(command, cwd=cwd, env=env, shell=shell,
                                  capture_output=True, text=text)
        # With a timeout, the command gets its own process group, and a timeout
        # or an interrupt kills the whole group. subprocess.run kills only the
        # process it started, so a check run as `uv run pytest` left pytest
        # running: one hung for 4.5 hours after guard run 0ece22a5's verify.
        # On a timeout it first kills the command's descendants by pid (a child
        # that called setsid left the group but is still found through its
        # parent), then the group; if the group kill is refused, it kills each
        # group member by pid. TimeoutExpired then carries the output and stderr
        # read so far (str with text=True, bytes otherwise), even if something
        # still holds the pipes after 5 s.
        # stdin is DEVNULL, since a process outside the terminal's session
        # can't read it anyway.
        with subprocess.Popen(command, cwd=cwd, env=env, shell=shell, text=text,
                              stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, start_new_session=True) as proc:
            try:
                out, err = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired as first:
                out, err = first.output, first.stderr
                _stop_command(proc)
                try:
                    out, err = proc.communicate(timeout=5)
                except subprocess.TimeoutExpired as second:   # something still holds the pipes
                    out, err = second.output, second.stderr
                raise subprocess.TimeoutExpired(
                    command, timeout, output=_decode(proc.stdout, out, text),
                    stderr=_decode(proc.stderr, err, text)) from None
            except BaseException:
                _stop_command(proc)
                raise
        return subprocess.CompletedProcess(command, proc.returncode, out, err)

    def start(self, command: list[str], *, cwd=None, env=None, stdin: bool = False) -> LocalProcess:
        # stdin is DEVNULL: an agent's prompt travels in argv, and an inherited
        # non-TTY stdin can leave the child waiting forever (see agent_pi).
        # `stdin=True` gives the child a pipe instead (line-buffered text), for a harness that
        # talks to its child over stdin (agent_agy's ACP). The default keeps every other call as it is.
        return LocalProcess(subprocess.Popen(command, stdin=subprocess.PIPE if stdin else subprocess.DEVNULL,
                                             stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                             text=True, bufsize=1, cwd=cwd, env=env))

    def exists(self, path) -> bool:
        return Path(path).exists()

    def is_file(self, path) -> bool:
        return Path(path).is_file()

    def size(self, path) -> int:
        return Path(path).stat().st_size

    def read_text(self, path) -> str:
        return Path(path).read_text()

    def write_text(self, path, text: str) -> None:
        Path(path).write_text(text)

    def install(self, path) -> str:
        """Return the path the tree's processes run SSSF's file from, executable
        (in a VM, for the refusal script, the launcher that runs it).
        Here it is `path` itself, already there; only the mode can be missing,
        since a copy of the skill may drop it."""
        mode = Path(path).stat().st_mode
        if mode & 0o111 != 0o111:
            Path(path).chmod(mode | 0o755)
        return str(path)

    def remove(self, path) -> None:
        Path(path).unlink()


LOCAL = Local()
_current: Sandbox = LOCAL


def current() -> Sandbox:
    """The sandbox this process's run works in. One run per process, so one
    sandbox: `Local` unless a run has chosen another with `use`."""
    return _current


def use(sandbox: Sandbox) -> None:
    global _current
    _current = sandbox
