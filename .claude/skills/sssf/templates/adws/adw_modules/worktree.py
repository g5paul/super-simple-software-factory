"""A run on its own branch, in its own worktree. Opt-in with `--worktree`.

Without it, a chain works and commits in the checkout it was launched from, as
it always has. With it, the run gets `sssf/<adw_id>`, cut from the tip of the
launch branch, checked out at `<data_dir>/worktrees/<adw_id>`. Its work reaches
the launch branch only when the engineer runs `just merge <adw_id>`.

The split is: SSSF itself (the chain's code, the roster, the prompts, and the
trace) stays in the launch checkout, and the work (every agent, check, and
commit) happens in the worktree. `enter()` makes that true by anchoring the
config's paths to the launch checkout and then moving the process into the
worktree, so every git call, quality block, and agent below it follows the
worktree with no flag of its own.

The worktree lives inside the repo, under the gitignored data dir, so a
container session that mounts only the repo can still reach it.

More than one can run at once, up to `max_worktree_runs` in repo.yaml. A
lock in the git dir keeps two launches from both passing that count, and
another keeps two merges, rebases, or discards from meeting in the checkout.
Merge and rebase refuse while a recheck of the run (`just quality --adw-id`) is live.
Under `host_agents: false` a rebase is refused, because it runs the run's code on this machine.

Design: docs/designs/branch-per-run.md and parallel-worktree-runs.md in the
SSSF repo.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from . import checkout, repo_settings, session_files
from .data_types import EventRecord, SSSFConfig
from .tracer import Tracer
from .utils import GIT_NO_PROGRAMS, git_location_env, host_python, just, new_id, own_uv_run

BRANCH_PREFIX = "sssf/"
AGENTLESS = "agentless"  # the `name` of an agentless launch's `adw` process row
LOCK_SECONDS = 30
LOCKED = {"launch": "launch", "land": "merge, rebase, or discard"}


class WorktreeError(RuntimeError):
    """A worktree run that cannot start, resume, merge, or be discarded as asked."""


def git(*args: str, cwd: Path | None = None, check: bool = True,
        env: dict | None = None) -> subprocess.CompletedProcess:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=env)
    if check and result.returncode != 0:
        raise WorktreeError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result


def common_dir() -> Path:
    """The repo's shared git dir, found without git's location variables."""
    return Path(git("rev-parse", "--path-format=absolute", "--git-common-dir",
                    env=git_location_env()).stdout.strip())


def in_repo() -> bool:
    """Whether the working folder is in a git repo, by the same lookup as common_dir()."""
    return git("rev-parse", "--git-dir", check=False, env=git_location_env()).returncode == 0


def checkout_folder() -> Path | None:
    """The first folder at or above the working folder holding a `.git` entry. Plain path
    checks: no git call and no environment, so it still answers when git can't."""
    here = Path.cwd().resolve()
    return next((folder for folder in (here, *here.parents) if (folder / ".git").exists()), None)


def checkout_here() -> bool:
    """Whether the working folder or a parent holds a `.git` entry."""
    return checkout_folder() is not None


def branch_for(adw_id: str) -> str:
    return f"{BRANCH_PREFIX}{adw_id}"


def path_for(root: Path, cfg: SSSFConfig, adw_id: str) -> Path:
    return root / cfg.defaults.data_dir / "worktrees" / adw_id


def main_checkout() -> Path:
    """The repo's main checkout, even when called from inside a worktree.

    Found with git's location variables (GIT_DIR, GIT_WORK_TREE, ...) removed from the
    child's environment. A run's own `.env` or the engineer's shell can set them, and
    `host_agents`, the spend caps and the trace all read the main checkout, so a repo
    that git was pointed at must not be taken for it. os.environ is not changed.

    The lookup is checkout.py's, shared with utils.py and the template justfile: a plain
    clone, a linked worktree, a submodule (its own checkout) and a separate-git-dir repo's
    main worktree answer. A bare repo with worktrees, and a linked worktree of a
    separate-git-dir repo, have no main checkout to find: WorktreeError, as does a working
    folder outside any repo."""
    try:
        found = checkout.main_checkout_from(Path.cwd())
    except checkout.NoMainCheckout as stop:
        raise WorktreeError(str(stop)) from stop
    if found is None:
        raise WorktreeError("not in a git repository")
    return found


def anchor(cfg: SSSFConfig, root: Path) -> None:
    """Pin every path SSSF reads or writes to the launch checkout.

    The trace db, run folders, prompts, and Pi extensions are relative paths,
    which follow the process's working folder. A worktree run moves that
    folder, so they become absolute first. `data_dir` itself stays relative:
    permissions and budget use it as a pathspec inside whatever tree they check.
    A VM run re-anchors pi extensions to its clone afterwards (`sandbox.extensions_in_clone`).
    """
    def pin(value: str) -> str:
        return value if not value or Path(value).is_absolute() else str(root / value)

    cfg.defaults.data_root = pin(cfg.defaults.data_dir)
    cfg.observability.db = pin(cfg.observability.db)
    for agent in cfg.agents:
        agent.prompt_engineering.system = pin(agent.prompt_engineering.system)
        agent.prompt_engineering.user = pin(agent.prompt_engineering.user)
        agent.harness_engineering = [pin(p) if (root / p).exists() else p
                                     for p in agent.harness_engineering]


@contextlib.contextmanager
def locked(name: str, doing: str):
    """Hold `<git dir>/sssf-<name>.lock` while the block runs.

    `launch` covers a start, from the count of live runs to the trace rows
    that make this one count. `land` covers merge, rebase, and discard, which
    all move refs and worktrees in the main checkout. The lock is a file in
    the shared git dir, so a host and a container session see the same one.
    A second caller waits LOCK_SECONDS, then refuses.
    """
    common = common_dir()
    with (common / f"sssf-{name}.lock").open("a+") as handle:
        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() > deadline:
                    raise WorktreeError(
                        f"another {LOCKED[name]} in this repo held its lock for {LOCK_SECONDS}s, so "
                        f"{doing} did not start. Nothing was changed; try again when it is done."
                    ) from None
                time.sleep(0.5)
        try:
            yield
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


@contextlib.contextmanager
def launching():
    """The launch lock, or nothing outside a git repo, where no worktree runs."""
    if not in_repo():
        yield
        return
    with locked("launch", "this run"):
        yield


def _query(db: str, sql: str, *params) -> list[tuple]:
    """Rows from the trace, or none before the tracer has made its schema.
    A db can exist without tables: sqlite3 creates an empty file when a trace
    recipe such as `just sessions` reads it before the first run."""
    if not Path(db).is_file():
        return []
    try:
        with sqlite3.connect(db) as conn:
            return conn.execute(sql, params).fetchall()
    except sqlite3.OperationalError as e:
        if "no such table" in str(e):
            return []
        raise


def recorded(db: str, adw_id: str) -> dict | None:
    """The `worktree` event this run's start wrote, or None for a plain run."""
    rows = _query(db, "select payload_json from events where adw_id=? and name='worktree' "
                      "order by rowid desc limit 1", adw_id)
    return json.loads(rows[0][0]) if rows else None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def live_runs(db: str, exclude: str = "") -> list[str]:
    """adw_ids of worktree runs whose chain process is still alive.

    A pid means something only on the host that recorded it: the container
    and the machine it runs on share this trace but not their pids. A run
    from the other side counts as alive while its session says `running`.
    A row from before hosts were recorded is taken to be from this one.
    """
    here = socket.gethostname()
    # This runs before the run opens its own Tracer, so bring an older trace
    # up to date first: it may not have the host column yet.
    Tracer(db, os.devnull).conn.close()
    rows = _query(db, "select distinct p.adw_id, p.pid, p.host, s.status from processes p "
                      "join events e on e.adw_id = p.adw_id and e.name = 'worktree' "
                      "left join sessions s on s.adw_id = p.adw_id "
                      "where p.kind = 'adw' and p.ended_at is null and p.adw_id != ?", exclude)
    return sorted({adw_id for adw_id, pid, host, status in rows
                   if _row_alive(pid, host, status, here)})


def _row_alive(pid: int, host: str | None, status: str | None, here: str) -> bool:
    return _alive(pid) if pid and (host or here) == here else status == "running"


def live_processes(db: str, adw_id: str, name: str | None = None) -> list[int]:
    """Pids of the run's open `adw` process rows that are alive, as live_runs
    counts alive, with no join on the `worktree` event: a plain run counts.
    `name` narrows to rows of that name."""
    here = socket.gethostname()
    Tracer(db, os.devnull).conn.close()
    rows = _query(db, "select p.pid, p.host, s.status, p.name from processes p "
                      "left join sessions s on s.adw_id = p.adw_id "
                      "where p.kind = 'adw' and p.ended_at is null and p.adw_id = ?", adw_id)
    return sorted(pid for pid, host, status, pname in rows
                  if (name is None or pname == name) and _row_alive(pid, host, status, here))


def live_spend(db: str) -> dict[str, float]:
    """What each live run, plain or worktree, has spent in its current attempt:
    the cost of the calls that ended since its process started. Alive means
    what it means for live_runs."""
    here = socket.gethostname()
    Tracer(db, os.devnull).conn.close()
    rows = _query(db, "select p.adw_id, p.pid, p.host, s.status, coalesce((select "
                      "sum(json_extract(e.payload_json, '$.cost')) from events e "
                      "where e.adw_id = p.adw_id and e.type = 'agent_end' "
                      "and e.started_at >= p.started_at), 0) from processes p "
                      "left join sessions s on s.adw_id = p.adw_id "
                      "where p.kind = 'adw' and p.ended_at is null")
    spent: dict[str, float] = {}
    for adw_id, pid, host, status, cost in rows:
        if _row_alive(pid, host, status, here):
            spent[adw_id] = max(spent.get(adw_id, 0.0), float(cost))
    return spent



def spend_since(db: str, since: str) -> list[tuple[str, float]]:
    """Every call that ended at or after `since`, oldest first: when, and what it cost."""
    Tracer(db, os.devnull).conn.close()
    return [(at, float(cost or 0)) for at, cost in
            _query(db, "select started_at, json_extract(payload_json, '$.cost') from events "
                       "where type = 'agent_end' and started_at >= ? order by started_at", since)]


def dirty(root: Path) -> bool:
    return bool(git(*GIT_NO_PROGRAMS, "status", "--porcelain", cwd=root).stdout.strip())


def uncommitted(path: Path) -> list[str]:
    """The paths a worktree holds that aren't committed, ignored files aside.
    Empty when the folder is gone."""
    if not path.is_dir():
        return []
    lines = git(*GIT_NO_PROGRAMS, "status", "--porcelain", "--untracked-files=all", cwd=path).stdout.splitlines()
    return [line[3:] for line in lines if line.strip()]


def in_run_worktree() -> bool:
    """Whether this process works in a run's worktree, not the main checkout."""
    here = Path(git("rev-parse", "--show-toplevel", env=git_location_env()).stdout.strip()).resolve()
    return here != main_checkout()


def enter(cfg: SSSFConfig, adw_id: str, requested: bool) -> dict | None:
    """Anchor SSSF to the launch checkout, then start or resume the run's worktree.

    Returns what the trace should record about the worktree, or None for a plain
    run. A run that already has a worktree resumes in it whether or not
    `--worktree` was passed again, so a resume can never land in the wrong tree.
    """
    inside_repo = in_repo()
    root = main_checkout() if inside_repo else Path.cwd().resolve()
    anchor(cfg, root)
    if not inside_repo:
        if requested:
            raise WorktreeError("--worktree needs a git repository")
        return None

    db = cfg.observability.db
    path = path_for(root, cfg, adw_id)
    record = recorded(db, adw_id)
    if path.is_dir() and record:
        os.chdir(path)
        _own_environment(record.get("environment"))
        return {**record, "resumed": True}
    if record:
        raise WorktreeError(
            f"run {adw_id} worked in {record['worktree']}, which is gone: it was merged or "
            "discarded. Start a new run instead of resuming this one.")
    if not requested:
        return None

    os.chdir(root)
    launch = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    if launch == "HEAD":
        raise WorktreeError("--worktree needs a branch to merge back into; HEAD is detached. "
                            "Check out a branch first.")
    cap = repo_settings.max_worktree_runs(root)
    others = live_runs(db, exclude=adw_id)
    if len(others) >= cap:
        raise WorktreeError(
            f"worktree run{'s' if len(others) > 1 else ''} {', '.join(others)} "
            f"{'are' if len(others) > 1 else 'is'} still going in this repo, and "
            f"max_worktree_runs in {repo_settings.PATH} allows {cap} at once. Wait for one, "
            f"or stop it with `{just('kill <adw_id>')}`.")
    try:
        checkout.from_common(common_dir())      # refuse before any branch or folder is made
    except checkout.NoMainCheckout as stop:
        raise WorktreeError(str(stop)) from stop
    git("worktree", "prune")
    branch = branch_for(adw_id)
    if git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", check=False).returncode == 0:
        raise WorktreeError(f"branch {branch} already exists. Merge or delete it, or use "
                            "another adw_id.")
    git("worktree", "add", "-b", branch, str(path), "HEAD")
    os.chdir(path)
    place = {"branch": branch, "worktree": str(path), "launch_branch": launch,
             "base": git("rev-parse", "--short", "HEAD").stdout.strip(),
             "launch_dirty": dirty(root), "resumed": False, "just": just("").strip()}
    shared = os.environ.get("UV_PROJECT_ENVIRONMENT", "")
    if shared:
        place["environment"] = f"{shared.rstrip('/')}-{adw_id}"
        _own_environment(place["environment"])
    return place


class SetupFailed(RuntimeError):
    """A worktree_setup command failed, so the run stops before any agent."""


RETRY_WAIT = 5


def _pause(seconds: float) -> None:
    """The wait before a second try. Tests replace this; never patch time.sleep."""
    time.sleep(seconds)


def run_setup(commands: list[str], cwd: Path, timeout: int, log_dir: Path, root: Path, box=None, copy: bool = False,
              retried: list | None = None) -> str:
    """Run repo.yaml's worktree_setup in a worktree. Returns "" when every
    command passed, or why the first that failed did, with its output's tail.
    Each command's output goes to `log_dir/NN.log`, written under `root`, the
    run's data root, so a link an agent left there is replaced. `box` is the run's sandbox;
    a rebase, which runs after the run has ended, sets up on this machine.
    `copy` (under local_guard: agentsh) sets uv and pnpm to install by copy, so the tree shares no file with a cache.
    In a VM, a command that exits non-zero (not a time-out) runs once more after
    RETRY_WAIT seconds; the first try's failure is the one reported. Each retry is
    appended to `retried` as {"command", "first_exit", "passed"}."""
    from . import sandbox
    from .utils import copy_installs, operator_env
    in_vm = box is not None and box is not sandbox.LOCAL
    box = box or sandbox.LOCAL

    def attempt() -> tuple[int, str, bool]:
        try:
            done = box.run(["sh", "-c", command], cwd=cwd, env=copy_installs(operator_env(), "agentsh" if copy else None), timeout=timeout)
            return done.returncode, done.stdout + done.stderr, False
        except subprocess.TimeoutExpired as error:
            # Its output comes back as bytes even with text=True.
            out = "".join(part.decode(errors="replace") if isinstance(part, bytes) else part
                          for part in (error.stdout or "", error.stderr or ""))
            return 124, out + f"\nTimed out after {timeout}s.", True

    for n, command in enumerate(commands, 1):
        code, out, timed_out = attempt()
        log = log_dir / f"{n:02d}.log"
        if code != 0 and in_vm and not timed_out:
            session_files.write(log, f"$ {command}\nexit: {code}\n\n--- first try: exit {code} ---\n{out}", root)
            _pause(RETRY_WAIT)
            code2, out2, _ = attempt()
            if retried is not None:
                retried.append({"command": command, "first_exit": code, "passed": code2 == 0})
            session_files.write(log, f"$ {command}\nexit: {code2}\n\n--- first try: exit {code} ---\n{out}\n"
                                     f"--- second try: exit {code2} ---\n{out2}", root)
            if code2 != 0:
                tail = "\n".join(out.strip().splitlines()[-15:])
                return (f"`{command}` exited {code}, and its second try failed too (exit {code2}). "
                        f"The last of the first try's output ({log}):\n{tail}")
            continue
        session_files.write(log, f"$ {command}\nexit: {code}\n\n{out}", root)
        if code != 0:
            tail = "\n".join(out.strip().splitlines()[-15:])
            return f"`{command}` exited {code}. The last of its output ({log}):\n{tail}"
    return ""


def set_up(run) -> None:
    """The setup phase: repo.yaml's worktree_setup, before the run's first agent."""
    from . import sandbox
    from .data_types import PhaseParams
    settings = repo_settings.load(main_checkout())
    if not settings.worktree_setup:
        return
    with run.phase(PhaseParams(name="setup", kind="code", owner="worktree",
                               description="Run repo.yaml's worktree_setup in the new worktree")) as ph:
        retried: list = []
        why = run_setup(settings.worktree_setup, Path.cwd(), settings.worktree_setup_timeout,
                        run.context_handoff_dir / "setup", run.data_root, sandbox.current(),
                        copy=getattr(getattr(run, "local_guard", None), "mode", None) == "agentsh",
                        retried=retried)
        for r in retried:
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=ph.phase.phase_id, type="log",
                                         name="setup_retry", payload={**r, "phase": "setup"}))
        ph.log(commands=len(settings.worktree_setup), passed=not why)
        if why:
            raise SetupFailed(f"worktree_setup failed, so no agent started. {why}\n"
                              f"Fix repo.yaml or the repo, then `{just(f'discard {run.adw_id}')}` "
                              "and run the request again.")


def _own_environment(environment: str | None) -> None:
    """Point uv at this run's own project environment.

    The container sets UV_PROJECT_ENVIRONMENT to one path per repo, so two
    worktree runs would sync the same environment from their own lockfiles,
    each undoing the other. A worktree run gets that path with its adw_id on
    the end, which every agent and quality block inherits. On the host the
    variable is unset and each worktree builds its own .venv.
    """
    if environment:
        os.environ["UV_PROJECT_ENVIRONMENT"] = environment


def _log(cfg: SSSFConfig, adw_id: str, name: str, payload: dict) -> None:
    """Record how a run's branch ended, so the dashboard can tell a merged or
    discarded branch from one still waiting."""
    tracer = Tracer(cfg.observability.db, f"{cfg.defaults.data_root}/sessions/{adw_id}/events.jsonl",
                    data_root=cfg.defaults.data_root)
    tracer.event(EventRecord(adw_id=adw_id, phase_id="", type="log", name=name, payload=payload))


def _status(db: str, adw_id: str) -> str | None:
    rows = _query(db, "select status from sessions where adw_id=?", adw_id)
    return rows[0][0] if rows else None


def merge(cfg: SSSFConfig, adw_id: str, ff_only: bool = False) -> str:
    # The launch lock is held for the whole merge, so a recheck can't start between
    # the check and the worktree's removal. Order is land, then launch, everywhere.
    with locked("land", f"the merge of {adw_id}"), locked("launch", f"the merge of {adw_id}"):
        return _merge(cfg, adw_id, ff_only)


def _refuse_during_recheck(db: str, adw_id: str, doing: str) -> None:
    pids = live_processes(db, adw_id)
    if pids:
        raise WorktreeError(
            f"a recheck of run {adw_id} (`just quality --adw-id`) is still going "
            f"(pid {', '.join(map(str, pids))}), so {doing} did not start and nothing was changed. "
            f"Wait for it, or stop it with `{just(f'kill {adw_id}')}`.")


def _merge(cfg: SSSFConfig, adw_id: str, ff_only: bool) -> str:
    """Merge a successful run's branch into its launch branch, then clean up.

    Fast-forward when it can, a merge commit when the launch branch moved on,
    never a rebase. A conflict is aborted, so the checkout is left as it was,
    and the run's branch and worktree stay for a hand merge. With `ff_only`,
    for a repo that keeps a linear history, a launch branch that moved on is
    refused before anything changes.
    """
    root = main_checkout()
    anchor(cfg, root)
    db = cfg.observability.db
    record = recorded(db, adw_id)
    if not record:
        raise WorktreeError(f"run {adw_id} did not run in a worktree; there is nothing to merge.")
    branch, path, launch = record["branch"], Path(record["worktree"]), record["launch_branch"]
    if git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", cwd=root,
           check=False).returncode != 0:
        raise WorktreeError(f"branch {branch} is gone: run {adw_id} was merged or discarded.")
    status = _status(db, adw_id)
    if status != "success":
        raise WorktreeError(
            f"run {adw_id} is {status}, and only a successful run merges through this recipe. "
            f"To take its work anyway, merge {branch} yourself with git.")
    _refuse_during_recheck(db, adw_id, f"the merge of {adw_id}")
    current = git("rev-parse", "--abbrev-ref", "HEAD", cwd=root).stdout.strip()
    if current != launch:
        raise WorktreeError(f"run {adw_id} merges into {launch}, but {current} is checked out. "
                            f"Run `git switch {launch}` first.")
    if dirty(root):
        raise WorktreeError("the checkout has uncommitted changes. Commit or stash them first: "
                            "a merge that has to abort can't promise to put them back.")
    # The merge lands only the branch's commits, then removes the worktree, so
    # work left uncommitted there would go with it.
    left = uncommitted(path)
    if left:
        shown = ", ".join(left[:10]) + (f" and {len(left) - 10} more" if len(left) > 10 else "")
        raise WorktreeError(
            f"run {adw_id}'s worktree ({path}) has uncommitted changes: {shown}. The merge "
            f"takes only {branch}'s commits and then removes the worktree, so they'd be lost. "
            f"Check `git -C {path} status` first for anything the run didn't make: a failed "
            f"agent call can leave files behind. Then commit them there "
            f"(`git -C {path} add -A && git -C {path} commit`) and merge "
            f"again, or `{just(f'discard {adw_id}')}` to drop the run.")
    fast_forward = git("merge-base", "--is-ancestor", "HEAD", branch, cwd=root,
                       check=False).returncode == 0
    if ff_only and not fast_forward:
        raise WorktreeError(
            f"{launch} has moved on since run {adw_id} started, so {branch} can't fast-forward "
            f"it, and this merge is fast-forward only. Nothing was changed. To land it, "
            f"`{just(f'rebase {adw_id}')}` moves it onto {launch} and reruns the checks, then "
            f"`{just(f'merge {adw_id}')}` again.")
    result = git("merge", "--ff", "--no-edit", branch, cwd=root, check=False)
    if result.returncode != 0:
        if git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=root, check=False).returncode == 0:
            git("merge", "--abort", cwd=root, check=False)
        raise WorktreeError(
            f"merging {branch} into {launch} failed, so it was aborted and the checkout is as "
            f"it was:\n{(result.stdout + result.stderr).strip()}\n"
            f"The branch and its worktree ({path}) are kept. To merge by hand: "
            f"`git merge {branch}`, resolve, commit, then `{just(f'discard {adw_id}')}`.")
    after = git("rev-parse", "--short", "HEAD", cwd=root).stdout.strip()
    how = "fast-forward" if fast_forward else "merge commit"
    left = _remove(root, path, branch, record.get("environment"), force_branch=False)
    _log(cfg, adw_id, "worktree_merged", {"into": launch, "how": how, "head": after})
    return (f"merged {branch} into {launch} ({how}), now at {after}; removed its worktree "
            f"and branch{left}")


def discard(cfg: SSSFConfig, adw_id: str) -> str:
    """Remove a run's worktree and branch, whatever state they are in."""
    with locked("land", f"the discard of {adw_id}"):
        return _discard(cfg, adw_id)


def _discard(cfg: SSSFConfig, adw_id: str) -> str:
    root = main_checkout()
    anchor(cfg, root)
    db = cfg.observability.db
    record = recorded(db, adw_id)
    if not record:
        raise WorktreeError(f"run {adw_id} did not run in a worktree; there is nothing to discard.")
    if adw_id in live_runs(db):
        raise WorktreeError(f"run {adw_id} is still going. Stop it with `{just(f'kill {adw_id}')}` first.")
    dropped = len(uncommitted(Path(record["worktree"])))
    left = _remove(root, Path(record["worktree"]), record["branch"], record.get("environment"),
                   force_branch=True)
    _log(cfg, adw_id, "worktree_discarded", {"uncommitted": dropped})
    lost = f", with {dropped} uncommitted file{'s' if dropped != 1 else ''}" if dropped else ""
    return f"discarded {record['branch']} and its worktree{lost}{left}"


def rebase(cfg: SSSFConfig, adw_id: str) -> str:
    """Move a successful run's branch onto its launch branch's tip, then recheck it.

    For a repo whose merges are fast-forward only, where the second of two runs
    cut from the same tip can never land as it is. Only the engineer starts
    this: `just merge` never rebases. A conflict aborts and leaves the branch
    as it was. So do checks that fail on the rebased code, so the branch tip
    is always code that passed. The lock is held through the checks, so no
    merge can land the rebased tip before they pass.

    Under `host_agents: false` it refuses before the lock, any git change, any
    worktree_setup and any check: all three would run the run's code here.
    """
    _rebase_on_host(adw_id)
    with locked("land", f"the rebase of {adw_id}"):
        return _rebase(cfg, adw_id)


def _rebase_on_host(adw_id: str) -> None:
    """Refuse a rebase under `host_agents: false`, whatever the run."""
    root = main_checkout()
    try:
        allowed = repo_settings.load(root).host_agents
    except Exception as failed:
        raise WorktreeError(
            f"{root / repo_settings.PATH} doesn't load, so nothing was rebased: {failed}\n"
            f"Fix the file and run `{just(f'rebase {adw_id}')}` again.") from failed
    if allowed:
        return
    path = repo_settings.PATH
    raise WorktreeError(
        f"host_agents: false in {path} keeps every agent in a VM, and a rebase runs worktree_setup "
        f"and the repo's checks on this machine, on run {adw_id}'s code, which an agent wrote. "
        f"Nothing was changed. Review the run's diff, then `{just(f'merge {adw_id}')}`; or "
        f"`{just(f'discard {adw_id}')}` and run the request again from the launch branch as it is "
        f"now. In a `merge: ff_only` repo whose launch branch has moved, only the second lands it "
        f"through SSSF. Or set host_agents: true in {path} in a commit; that is the engineer's call.")


def run_code(root: Path, cfg: SSSFConfig, db: str, adw_id: str | None) -> str:
    """What here is a run's code, as a short phrase for a refusal, or "" when nothing is.
    Pure reads. In order: `--adw-id` naming a worktree run that worked on this machine (a VM
    run's checks go to a new VM of its own, so it goes on to the other tests), a run's
    worktree folder, a run's branch (`sssf/...`), a detached HEAD at a commit only run
    branches hold."""
    if adw_id:
        from . import sandbox                      # lazy, as set_up does
        record = recorded(db, adw_id)
        if record is not None and record.get("sandbox") not in sandbox.PROVIDERS:
            return f"run {adw_id}, a worktree run that worked on this machine, named by --adw-id"
    here = Path.cwd().resolve()
    folders = [(root / cfg.defaults.data_dir / "worktrees").resolve()]
    for (payload,) in _query(db, "select payload_json from events where name='worktree'"):
        try:
            folder = json.loads(payload).get("worktree")
        except (ValueError, AttributeError):
            continue
        if folder:
            folders.append(Path(folder).resolve())
    if any(here == f or f in here.parents for f in folders):
        return f"a run's worktree ({here})"
    if not in_repo():
        return ""
    head = git("symbolic-ref", "-q", "HEAD", check=False, env=git_location_env())
    if head.returncode == 0:
        name = head.stdout.strip().removeprefix("refs/heads/")
        return f"{name}, a run's branch" if name.startswith(BRANCH_PREFIX) else ""
    if head.returncode != 1:
        return "a checkout whose branch git can't name"
    held = git("for-each-ref", "--format=%(refname)", "--contains", "HEAD", "refs/heads",
               check=False, env=git_location_env())
    if held.returncode != 0:
        return ""
    names = [line.strip().removeprefix("refs/heads/") for line in held.stdout.splitlines() if line.strip()]
    if names and all(n.startswith(BRANCH_PREFIX) for n in names):
        return (f"a detached HEAD at a commit only {', '.join(names[:3])} "
                f"hold{'s' if len(names) == 1 else ''}")
    return ""


def _rebase(cfg: SSSFConfig, adw_id: str) -> str:
    root = main_checkout()
    anchor(cfg, root)
    db = cfg.observability.db
    record = recorded(db, adw_id)
    if not record:
        raise WorktreeError(f"run {adw_id} did not run in a worktree; there is nothing to rebase.")
    branch, path, launch = record["branch"], Path(record["worktree"]), record["launch_branch"]
    if not path.is_dir():
        raise WorktreeError(f"run {adw_id}'s worktree is gone: it was merged or discarded.")
    status = _status(db, adw_id)
    if status != "success":
        raise WorktreeError(f"run {adw_id} is {status}, and only a successful run is rebased "
                            "through this recipe.")
    with locked("launch", f"the rebase of {adw_id}"):
        _refuse_during_recheck(db, adw_id, f"the rebase of {adw_id}")
    if dirty(path):
        raise WorktreeError(f"{path} has uncommitted changes. Commit or remove them first.")
    old = git("rev-parse", "--short", "HEAD", cwd=path).stdout.strip()
    if git("merge-base", "--is-ancestor", launch, "HEAD", cwd=path, check=False).returncode == 0:
        return f"{branch} is already on top of {launch}; nothing to rebase. `{just(f'merge {adw_id}')}` lands it."
    try:
        settings = repo_settings.load(root)
    except Exception as failed:
        raise WorktreeError(
            f"{root / repo_settings.PATH} doesn't load, so nothing was rebased and {branch} is "
            f"still at {old}: {failed}\n"
            f"Fix the file and run `{just(f'rebase {adw_id}')}` again.") from failed
    try:
        python = host_python()      # before anything moves: a failed lookup must not leave a rebased branch
    except SystemExit as failed:
        raise WorktreeError(f"{failed} Nothing was rebased and {branch} is still at {old}.") from None
    result = git("rebase", launch, cwd=path, check=False)
    if result.returncode != 0:
        git("rebase", "--abort", cwd=path, check=False)
        _log(cfg, adw_id, "worktree_rebased", {"onto": launch, "old": old, "conflict": True, "kept": False})
        # git's hints say how to continue the rebase, which is already aborted.
        said = "\n".join(line for line in (result.stdout + result.stderr).strip().splitlines()
                         if not line.startswith("hint:"))
        raise WorktreeError(
            f"rebasing {branch} onto {launch} hit a conflict, so it was aborted and the branch "
            f"is still at {old}:\n{said}\n"
            f"To land it, merge it by hand, or `{just(f'discard {adw_id}')}` and run the request again.")
    new = git("rev-parse", "--short", "HEAD", cwd=path).stdout.strip()
    # The rebase may bring in a changed lockfile, so set the worktree up again.
    why = (_with_environment(record, lambda: run_setup(
        settings.worktree_setup, path, settings.worktree_setup_timeout,
        Path(cfg.defaults.data_root) / "sessions" / adw_id / "context_handoff" / "rebase_setup",
        Path(cfg.defaults.data_root), copy=settings.local_guard == "agentsh"))
        if settings.worktree_setup else "")
    if why:
        git("reset", "--hard", old, cwd=path)
        _log(cfg, adw_id, "worktree_rebased", {"onto": launch, "old": old, "new": new,
                                               "setup": False, "kept": False})
        raise WorktreeError(f"{branch} rebased cleanly onto {launch}, but worktree_setup failed "
                            f"on the result, so the branch is back at {old}. {why}")
    checks = new_id(8)
    passed = _recheck(root, path, record, adw_id, checks, python)
    payload = {"onto": launch, "old": old, "new": new, "checks": checks, "passed": passed}
    if not passed:
        git("reset", "--hard", old, cwd=path)
        _log(cfg, adw_id, "worktree_rebased", {**payload, "kept": False})
        raise WorktreeError(
            f"{branch} rebased cleanly onto {launch}, but the checks failed on the result "
            f"(run {checks}), so the branch is back at {old}. Nothing else changed.")
    _log(cfg, adw_id, "worktree_rebased", {**payload, "kept": True})
    return (f"rebased {branch} onto {launch}, {old} to {new}, and the checks passed (run "
            f"{checks}). `{just(f'merge {adw_id}')}` lands it.")


def _with_environment(record: dict, call):
    """Call with the run's own UV_PROJECT_ENVIRONMENT in place, if it has one."""
    saved = os.environ.get("UV_PROJECT_ENVIRONMENT")
    if record.get("environment"):
        os.environ["UV_PROJECT_ENVIRONMENT"] = record["environment"]
    try:
        return call()
    finally:
        if saved is None:
            os.environ.pop("UV_PROJECT_ENVIRONMENT", None)
        else:
            os.environ["UV_PROJECT_ENVIRONMENT"] = saved


def _recheck(root: Path, path: Path, record: dict, adw_id: str, checks: str,
             python: str | None = None) -> bool:
    """Run the quality chain in the run's worktree, as its own traced run."""
    env = os.environ.copy()
    if record.get("environment"):
        env["UV_PROJECT_ENVIRONMENT"] = record["environment"]
    argv = own_uv_run(str(root / "adws" / "adw_quality.py"), python=python)
    done = subprocess.run(
        [*argv,
         f"recheck {adw_id} after `just rebase`", "--adw-id", checks],
        cwd=path, env=env, stdout=sys.stderr)
    return done.returncode == 0


def _remove(root: Path, path: Path, branch: str, environment: str | None,
            force_branch: bool) -> str:
    """Remove the run's worktree, branch, and environment. Returns a note when
    the environment is on the other side of the container, where this process
    can't reach it, or "" when everything is gone."""
    if path.is_dir():
        # --force: a finished run's worktree holds a .venv and other ignored or
        # untracked build output. Its commits are already on the branch.
        git("worktree", "remove", "--force", str(path), cwd=root)
    git("worktree", "prune", cwd=root)
    if git("rev-parse", "--verify", "--quiet", f"refs/heads/{branch}", cwd=root,
           check=False).returncode == 0:
        git("branch", "-D" if force_branch else "-d", branch, cwd=root)
    if not environment:
        return ""
    if Path(environment).is_dir():
        shutil.rmtree(environment, ignore_errors=True)
        return ", and its environment"
    if Path(environment).parent.is_dir():
        return ""   # never built: the run synced nothing
    return (f"; its environment {environment} is in the container, so remove it from there "
            f"with `rm -rf {environment}`")
