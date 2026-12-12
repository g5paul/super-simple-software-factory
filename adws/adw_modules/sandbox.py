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

`Command`, `Process`, `Sandbox`, `LocalProcess`, `Local`, `LOCAL`, `current`, `use` and
`SandboxFailed` (and the private helpers) are re-exports from `guard_run.py`, guard code,
where the verdict code, `agentsh_guard` and `sandbox_openshell` read them. Don't move them back: a copy here would not be the one
the guard reads.
"""

from __future__ import annotations

import contextlib
import os
import subprocess
from pathlib import Path

from .guard_run import (  # noqa: F401  (re-exports)
    LOCAL, Command, Local, LocalProcess, Process, Sandbox, SandboxFailed,
    _decode, _kill_group, _stop_command, current, use,
)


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


class LeftoverSurvived(SandboxFailed):
    """A process an agent call started was still alive after the kill, an unreadable pid was found, or
    the sweep that looks for them couldn't run. `RemoteProcess.wait` only records it on the box
    (`leftovers`) and logs `sandbox_leftovers`; `agents.send` raises it after the call's result is recorded,
    and `Remote.start` raises it while it is recorded. `sandbox_remote` re-exports it."""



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
    from . import agy_guard
    agy_guard.refuse_roster(cfg, f"--sandbox {provider}")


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
