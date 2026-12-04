"""Where a run's tree lives: every process and file read SSSF does in it.

A run's agents, quality checks, plan checks, gates, git, worktree setup, and
adw_tickets' done marks go through `current()`. The default is `Local`: the tree is a
checkout on this machine, and each call is a subprocess here. Under a VM, `verifying`
swaps in a fresh VM for one verify round. A remote
sandbox (docs/designs/remote-sandboxes.md in the SSSF repo) keeps these calls
and runs them in a VM, so nothing above this module changes when one exists.

Work on the host doesn't come through here: making and merging worktrees,
checking sign-ins, launching trials, and killing runs.

The contract follows subprocess, so callers keep their error handling: `run`
returns a CompletedProcess and raises TimeoutExpired or OSError as
subprocess.run does, and `start` returns a Process whose stdout yields lines.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
from pathlib import Path
from typing import IO, Iterable, Optional, Protocol, Union

Command = Union[list[str], str]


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

    def start(self, command: list[str], *, cwd=None, env=None) -> LocalProcess:
        # stdin is DEVNULL: an agent's prompt travels in argv, and an inherited
        # non-TTY stdin can leave the child waiting forever (see agent_pi).
        return LocalProcess(subprocess.Popen(command, stdin=subprocess.DEVNULL,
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


@contextlib.contextmanager
def verifying(run):
    """One verify round's sandbox. Under `Local` it yields None and changes
    nothing. Under a VM, the box makes a fresh VM from the run's branch at the last
    sync plus the builder's patch (`open_verify`), `current()` is that VM inside the
    scope, and it is deleted on the way out, pass, fail or exception. A box that
    can't make one raises SandboxFailed: no check runs in the build VM. The yielded
    box is what `plan_checks.verify` marks green, so a box's `open_verify` must
    return something with `mark_green`."""
    box = current()
    if box is LOCAL:
        yield None
        return
    opener = getattr(box, "open_verify", None)
    if opener is None:
        raise SandboxFailed("the run's sandbox can't make a fresh VM for verify, "
                            "and verify never runs in the VM the agents work in")
    fresh = opener()
    use(fresh)
    try:
        yield fresh
    finally:
        use(box)
        fresh.close()


def verify_done() -> None:
    """A chain calls this once its verify is over and before a commit verify did not
    check (the documenter's). Under a VM it brings back what is there, still held to
    the verified tree, then ends the binding (`Remote.end_verified`). Under `Local`
    it does nothing. Raises PermissionBreach."""
    end = getattr(current(), "end_verified", None)
    if end is not None:
        end()


# --- remote sandboxes -------------------------------------------------------

PROVIDERS = ("vercel", "e2b", "openshell")


class SandboxFailed(RuntimeError):
    """A remote VM could not be made, set up, or reached, so the run stops."""


class LeftoverSurvived(SandboxFailed):
    """A process an agent call started was still alive after the kill, an unreadable pid was found, or
    the sweep that looks for them couldn't run. Raised out of `RemoteProcess.wait`, so the run stops
    before the next agent. Defined here so the runners can catch it; `sandbox_remote` re-exports it."""


def finish_wait(process, stops: tuple, left_by, dog=None) -> int:
    """`process.wait()` for a runner's `finally`. A call that is already leaving by one of `stops`, or
    whose watchdog found it silent, keeps that stop: the sweep's failure is recorded (the box refuses
    the next start) and the code is -1. Any other call lets `LeftoverSurvived` out."""
    try:
        return process.wait()
    except LeftoverSurvived:
        if isinstance(left_by, stops) or (dog is not None and dog.hung):
            return -1
        raise


def _provider(name: str):
    import importlib
    return importlib.import_module(f".sandbox_{name}", __package__)


def prepare(provider: str, cfg) -> None:
    """Check a remote run can start, before anything is created: the provider
    is known, the roster can run there, and its SDK imports (see sandbox_remote)."""
    check_roster(provider, cfg)
    if any(a.coding_agent == "pi" for a in cfg.agents):
        from . import agent_pi
        agent_pi.vm_token()             # the host's ChatGPT sign-in can hand out a token
    _provider(provider).require_sdk()


def check_roster(provider: str, cfg) -> None:
    """The provider is known and every agent in the roster can run in its VM.
    pi extensions are checked at launch by `extensions_in_clone`. A trial checks this for every roster without importing the SDK, which
    would start the trial again under `uv run --with`."""
    if provider not in PROVIDERS:
        raise SystemExit(f"--sandbox {provider}: SSSF knows {', '.join(PROVIDERS)}")
    pi = [a for a in cfg.agents if a.coding_agent == "pi"]
    other = [a.name for a in pi if not str(a.model).startswith("openai/")]
    if other:
        raise SystemExit(f"--sandbox runs pi agents on the ChatGPT sign-in only (openai/ models), "
                         f"and {', '.join(other)} use another provider, whose key would have to "
                         "go into the VM.")


def extensions_in_clone(cfg, root: Path, commit: str, tree: Path) -> None:
    """For a VM run, before its VM opens: every pi agent's harness_engineering
    path must be a file inside the repo at `root`, committed at `commit`, the
    run's starting commit. Each is then anchored to `tree`, where the run's
    branch is cloned in the VM, so pi loads it, and what it imports, from the
    clone (design decisions 21, 22). Imports aren't followed. Anything else
    stops the run, naming the agent and the path. Call it once per process:
    `tree` is inside `root`."""
    agents = [a for a in cfg.agents if a.coding_agent == "pi" and a.harness_engineering]
    if not agents:
        return
    if not commit:
        raise SystemExit("--sandbox can't check harness_engineering extensions: "
                         "the run's starting commit isn't known.")
    found = subprocess.run(["git", "rev-parse", "--verify", "--quiet", f"{commit}^{{commit}}"],
                           cwd=root, capture_output=True, text=True)
    sha = found.stdout.strip()
    if found.returncode != 0 or not sha:
        raise SystemExit(f"--sandbox can't check harness_engineering extensions: "
                         f"the run's starting commit {commit} can't be read.")
    for agent in agents:
        moved = []
        for p in agent.harness_engineering:
            full = Path(os.path.normpath(p if Path(p).is_absolute() else root / p))
            try:
                rel = full.relative_to(root)
            except ValueError:
                rel = Path(".")
            if rel == Path("."):
                raise SystemExit(f"--sandbox loads {agent.name}'s harness_engineering extension {p} "
                                 f"from the VM's clone of the repo, and it is outside the repo ({root}). "
                                 "Move it into the repo and commit it, or run with --sandbox none.")
            parent = rel.parent.as_posix()
            listing = subprocess.run(["git", "ls-tree", "-z", f"{sha}:{'' if parent == '.' else parent}"],
                                     cwd=root, capture_output=True, text=True)
            ok = False
            if listing.returncode == 0:
                for entry in listing.stdout.split("\0"):
                    meta, _, name = entry.partition("\t")
                    fields = meta.split()
                    if (name == rel.name and len(fields) == 3 and fields[1] == "blob"
                            and fields[0] in ("100644", "100755")):
                        ok = True
            if not ok:
                raise SystemExit(f"--sandbox loads {agent.name}'s harness_engineering extension {p} "
                                 f"from the VM's clone, and it is not a file committed at the run's "
                                 f"starting commit ({sha[:12]}). Commit it before the run starts, "
                                 "or run with --sandbox none.")
            moved.append(str(tree / rel))
        agent.harness_engineering = moved


def extensions_in_repo(cfg, root: Path) -> None:
    """For a run in the operator container, before it starts: every pi agent's
    harness_engineering path must be inside the repo at `root`, the only code
    the container mounts (decision 14 of docs/designs/container-operator.md).
    Committed or not, existing or not: only the location is checked. Symlinks
    and imports aren't followed, as in extensions_in_clone."""
    for agent in cfg.agents:
        if agent.coding_agent != "pi":
            continue
        for p in agent.harness_engineering or []:
            expanded = os.path.expanduser(p)
            full = Path(os.path.normpath(expanded if Path(expanded).is_absolute()
                                         else root / expanded))
            try:
                full.relative_to(root)
            except ValueError:
                raise SystemExit(
                    f"{agent.name}'s harness_engineering extension {p} is outside the repo "
                    f"({root}), and the operator container mounts only the repo, so pi can't "
                    "load it there. Move it into the repo, or start the session on the host."
                ) from None


def open_remote(provider: str, run, branch: str, project: str, live: set[str]):
    """The run's remote sandbox, not yet opened, after deleting this project's
    VMs left by runs that aren't live. Returns it and what was deleted."""
    module = _provider(provider)
    try:
        swept = module.sweep(project, live)
    except Exception as error:
        raise SandboxFailed(f"could not list the project's {provider} VMs: {error}") from None
    return module.Box(run, branch, project), swept
