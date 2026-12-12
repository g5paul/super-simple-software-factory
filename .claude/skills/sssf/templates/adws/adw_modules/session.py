"""Session lifecycle: pin-or-create an adw_id, build the Run object.

`ensure(cfg, adw_id)` joins the session if it exists or creates it under
exactly that id (pinned ids for repeatable runs); omitted, a fresh id is
minted and printed so the next ADW can pick it up.

`host_agents` is the one check behind repo.yaml's `host_agents: false`: it runs first in
`ensure` (and in trial.start), before any run row, worktree or agent exists. It reads the main checkout's repo.yaml, found
without git's location variables (`worktree.main_checkout`). An agentless launch (adw_quality)
gets `host_checks` instead: it refuses to run the repo's checks on a run's code.
An agentless launch that names an existing run is a recheck: it is refused while the run (worktree or not)
or a recheck of it is live, and its tracer never writes the run's status or ends the run's process rows.
That decision is made again under the launch lock (see `ensure`).

`ensure` calls `sandbox.prepare` (the SDK fetch and re-exec) before `worktree.enter`, for a
resume without the flag too, so the re-exec runs from the launch folder, not a run's worktree.

`_start` moves the run into its own systemd scope (`task_scope.py`) right after the run's process
row is written, and reports at exit if the scope's process limit was reached.
"""

from __future__ import annotations

import atexit
import json
import os
import signal
import sys
from pathlib import Path

import yaml

from . import (account, agent_agy, agent_cc, agents, agentsh_guard, agy_guard, budget, changes, permissions, repo_settings,
               rules, sandbox, silence, task_scope, worktree)
from .data_types import EventRecord, PhaseParams, SSSFConfig
from .runner import Run
from .tracer import Tracer
from .utils import engineer_name, just, new_id


def _finalize_when_killed(run: Run) -> None:
    """A killed run still closes its own trace.

    Python's default SIGTERM handling exits without unwinding, so `just kill`
    (or any `kill <pid>`) would leave the session reading `running` forever and
    its process rows open — the trace would claim work is in flight that is
    already dead. Turning the signal into SystemExit both finalizes here and
    lets the phase context manager record the phase as failed on the way out.
    """
    def handler(signum, _frame):
        run.tracer.session_finish(run.adw_id, ok=False)   # also closes process rows
        raise SystemExit(128 + signum)

    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, handler)


# Failures SSSF raises on purpose. Each one's message says what happened and
# what to do, and the trace already holds the failed phase, so a Python
# traceback on top adds nothing but noise. Anything else is a crash, and
# keeps its traceback.
STOPS = (agents.GateFailure, agents.AgentFailed, permissions.PermissionBreach,
         budget.BudgetStop, account.RateLimitStop, changes.ChangeCaptureError,
         agent_cc.NotLoggedIn, worktree.SetupFailed, rules.RuleBreach, sandbox.SandboxFailed,
         silence.SilentStop)


def _report_stops_plainly(run: Run) -> None:
    """A stop ends the run with its full message and exit code 1, not a traceback.

    The phase line clips its error to one line, and a breach message lists
    paths over several, so the message is printed again here in full.
    """
    default = sys.excepthook

    def hook(kind, error, trace):
        if isinstance(error, STOPS):
            run.console.advise(f"{kind.__name__}: {error}")
        else:
            default(kind, error, trace)

    sys.excepthook = hook


def _start(cfg: SSSFConfig, adw_id: str, place: dict | None, recheck: bool = False,
           agentless: bool = False) -> tuple[Tracer, Run]:
    tracer = Tracer(cfg.observability.db,
                    f"{cfg.defaults.data_root}/sessions/{adw_id}/events.jsonl",
                    data_root=cfg.defaults.data_root, recheck=recheck)
    run = Run(cfg=cfg, adw_id=adw_id, tracer=tracer, engineer=engineer_name())
    tracer.session_start(adw_id, run.engineer, adw_name=Path(sys.argv[0]).stem)
    # This process is the run. Record it before any phase opens, so a run that
    # hangs in its first agent call is still killable by adw_id.
    tracer.process_start(adw_id, "adw", worktree.AGENTLESS if agentless else "", os.getpid(),
                         " ".join([Path(sys.argv[0]).name, *sys.argv[1:]]))
    # Before this run starts any other process, so everything it starts later is in the scope.
    scope = task_scope.enter(adw_id)
    tracer.event(EventRecord(adw_id=adw_id, phase_id="", type="log", name="task_scope",
                             payload=task_scope.payload(scope)))
    if scope.name:
        atexit.register(task_scope.report, scope, tracer, run.console, adw_id)
    if place and not place["resumed"]:
        tracer.event(EventRecord(adw_id=adw_id, phase_id="", type="log", name="worktree",
                                 payload={k: v for k, v in place.items() if k != "resumed"}))
    return tracer, run


def choose_sandbox(asked: str | None, db: str, adw_id: str | None) -> str | None:
    """The provider a run of a chain that takes --sandbox works in, or None
    for this machine. The flag wins, and `none` means this machine. Without
    it, a new run takes repo.yaml's `sandbox`. A run that already exists keeps
    where it ran: a VM run resumes in a new VM (design decision 12), and a
    host run stays on the host, so a setting added since can't move it (under
    `host_agents: false` that resume refuses, see host_agents)."""
    if asked:
        return None if asked == "none" else asked
    root = budget._root()
    path = Path(db) if Path(db).is_absolute() else root / db
    if adw_id and worktree._query(str(path), "select 1 from sessions where adw_id=?", adw_id):
        return None
    name = repo_settings.load(root).sandbox
    return None if name == "none" else name


def _vm_resume(cfg: SSSFConfig, adw_id: str | None) -> bool:
    """Whether adw_id is a run that already works in a VM. Wrong either way can only
    refuse: the wrap depends on the tree being local alone."""
    if not adw_id:
        return False
    return bool((worktree.recorded(_db_path(cfg.observability.db), adw_id) or {}).get("sandbox"))


def _db_path(db: str) -> str:
    path = Path(db) if Path(db).is_absolute() else budget._root() / db
    return str(path)


class HostAgentsRefused(SystemExit):
    """host_agents: false, and this launch would put its agents on this machine."""


class RecheckRefused(SystemExit):
    """The run named by a recheck's --adw-id is still going."""


class LiveRunRefused(SystemExit):
    """A launch with agents named a run an agentless launch is working on."""


def _refuse_live_recheck(db: str, adw_id: str) -> None:
    if worktree.live_processes(db, adw_id):
        raise RecheckRefused(
            f"run {adw_id}, or a recheck of it, is still going, so it can't be rechecked now. "
            f"Wait for it, or stop it with `{just(f'kill {adw_id}')}`. "
            "No check ran and nothing of the run was changed.")


def _decide_under_lock(db: str, adw_id: str, named: bool, agentless: bool, recheck: bool) -> None:
    """The recheck decision again, under the launch lock, where no other launch writes rows."""
    if not named:
        return
    if agentless:
        exists = bool(worktree._query(db, "select 1 from sessions where adw_id=?", adw_id))
        if exists and not recheck:
            raise RecheckRefused(
                f"run {adw_id} started while this check was starting, so this is now a recheck of "
                "it. Nothing was changed and no check ran; run the same command again to recheck it.")
        if recheck:
            _refuse_live_recheck(db, adw_id)
    elif worktree.live_processes(db, adw_id, worktree.AGENTLESS):
        raise LiveRunRefused(
            f"a `just quality` run or recheck of {adw_id} is still going, so a run with agents can't "
            f"use that id now. Wait for it, or stop it with `{just(f'kill {adw_id}')}`. "
            "Nothing was changed.")


def host_agents(db: str, adw_id: str | None, sandbox_name: str | None) -> None:
    """Refuse a launch whose agents would work on this machine, when repo.yaml says
    `host_agents: false`. The file is the main checkout's, read before any worktree
    exists, so a run's own copy can't turn it off. The main checkout is found without
    git's location variables, so a `.env` or an export can't point it elsewhere. A resume is judged by the run's
    recorded worktree, as worktree.enter judges it, not by the flag; with no record,
    `sandbox_name` decides."""
    try:
        allowed = repo_settings.load(budget._root()).host_agents
    except (yaml.YAMLError, ValueError, OSError) as error:
        raise SystemExit(f"{repo_settings.PATH} is invalid: {error}") from None
    if allowed:
        return
    path = _db_path(db) if db else ""
    record = worktree.recorded(path, adw_id) if adw_id and path else None
    if record is not None:
        if record.get("sandbox"):
            return
    elif sandbox_name:
        return
    tail = (f" Or set host_agents: true in {repo_settings.PATH} in a commit; that is the engineer's call.")
    head = f"host_agents: false in {repo_settings.PATH} keeps every agent in a VM, and "
    if record is not None or (adw_id and path and worktree._query(path, "select 1 from sessions where adw_id=?", adw_id)):
        raise HostAgentsRefused(f"{head}run {adw_id} started on this machine; a resume stays where its run "
                                f"started. Start a new run with an ADW that takes --sandbox.{tail}")
    raise HostAgentsRefused(f"{head}{Path(sys.argv[0]).stem} would run agents on this machine. Use an ADW that "
                            f"takes --sandbox (just sdlc, sdlc-quality, simple-sdlc, build-test or tickets), "
                            f"and drop --sandbox none if you passed it.{tail}")


def host_checks(cfg: SSSFConfig, adw_id: str | None) -> None:
    """Refuse an agentless launch (adw_quality) that would run the repo's checks on this
    machine on a run's code, when repo.yaml says `host_agents: false`. No agent runs, but
    the code is an agent's. What counts as a run's code is worktree.run_code. Read from the
    main checkout's repo.yaml, as host_agents reads it. `--adw-id` naming a VM run is not
    refused by itself: `ensure` sends its checks to a VM. A chain's own quality phase calls
    plan_checks.verify in its own process and never comes here."""
    root = budget._root()
    try:
        allowed = repo_settings.load(root).host_agents
    except (yaml.YAMLError, ValueError, OSError) as error:
        raise SystemExit(f"{repo_settings.PATH} is invalid: {error}") from None
    if allowed:
        return
    what = worktree.run_code(root, cfg, _db_path(cfg.observability.db), adw_id)
    if not what:
        return
    path = repo_settings.PATH
    recheck = just('quality "<why>" --adw-id <adw_id>')
    raise HostAgentsRefused(
        f"host_agents: false in {path} keeps every agent in a VM, and {Path(sys.argv[0]).stem} would "
        f"run the repo's checks on this machine on {what}: code an agent wrote. No check ran. The "
        f"run's own chain checks it in its VM. A run that worked in a VM can be rechecked in a new "
        f"VM with `{recheck}` from the main checkout on your own "
        f"branch. To check it here, review the run's diff, land it with "
        f"`{just('merge <adw_id>')}`, then run the checks on your own branch. Or set host_agents: true "
        f"in {path} in a commit; that is the engineer's call.")


def ensure(cfg: SSSFConfig, adw_id: str | None = None, use_worktree: bool = False,
           sandbox_name: str | None = None, repo_sandbox: bool = False,
           agentless: bool = False) -> Run:
    """Join or create the session. With `use_worktree`, or when this adw_id
    already has a worktree, the process moves into the run's worktree first
    (see worktree.py), so everything after this works there. With
    `sandbox_name`, the run's work goes to a VM (see sandbox.py); that implies
    a worktree. `repo_sandbox` is for the chains that take --sandbox: it reads
    `sandbox_name` as the flag, `none` included, and fills a missing one from
    repo.yaml (see choose_sandbox). `agentless` is for a chain that never calls an agent
    (adw_quality); every other launch is checked first against `host_agents: false`, before
    anything else here, and an agentless one gets `host_checks` at the same point. An agentless launch that names an existing
    run is a recheck: refused while `live_runs` lists the run, and its tracer never writes the run's
    status or ends the run's process rows. That decision is made again under the launch lock; a
    recheck of any live run (worktree or not) is refused, a quality launch whose run appeared
    meanwhile is refused, and a chain is refused while an agentless launch on its id is live."""
    try:
        if repo_sandbox:
            sandbox_name = choose_sandbox(sandbox_name, cfg.observability.db, adw_id)
        if not agentless:
            host_agents(cfg.observability.db, adw_id, sandbox_name)   # before a VM check, a worktree or a run row
        else:
            host_checks(cfg, adw_id)                                  # same point: no agent, but maybe an agent's code
        # An agentless launch naming an existing run is a recheck: refused while the run is going.
        recheck = agentless and bool(adw_id) and bool(worktree._query(
            _db_path(cfg.observability.db), "select 1 from sessions where adw_id=?", adw_id))
        if recheck:
            _refuse_live_recheck(_db_path(cfg.observability.db), adw_id)
    except worktree.WorktreeError as error:     # git can't find the main checkout
        raise SystemExit(f"WorktreeError: {error}") from None
    named = bool(adw_id)
    adw_id = adw_id or new_id(8)
    if sandbox_name:
        use_worktree = True
        sandbox.prepare(sandbox_name, cfg)
    elif (recorded := (worktree.recorded(_db_path(cfg.observability.db), adw_id) or {}).get("sandbox")):
        # A resume without the flag: the SDK re-exec happens here, before worktree.enter
        # moves the process into the run's worktree, whose uv.toml and .env are the agent's.
        sandbox.prepare(recorded, cfg)
    elif os.environ.get("SSSF_PI_TOKEN_SOCKET"):
        sandbox.extensions_in_repo(cfg, worktree.main_checkout())   # the operator container (decision 14)
    # Read once, here: before worktree.enter moves the process, and before any agent
    # can rewrite repo.yaml or the worktree's .git file (agentsh_guard.py).
    guard = agentsh_guard.read(cfg)
    if agy_guard.agy_agents(cfg):
        # Per roster, not per required agent: ensure doesn't know which agents a chain will call. Before
        # check_machine, a worktree or a run row.
        recorded_vm = (worktree.recorded(_db_path(cfg.observability.db), adw_id) or {}).get("sandbox") if adw_id else None
        agent_agy.check_run(worktree.main_checkout(), guard,
                            sandbox_name or (recorded_vm if recorded_vm not in (None, "", "none") else None))
    if guard.mode == "agentsh" and not sandbox_name and not _vm_resume(cfg, adw_id):
        try:
            agentsh_guard.check_machine(guard)   # before a worktree or a run row exists
        except agentsh_guard.AgentshRefused as error:
            raise SystemExit(str(error)) from None
        if "claude_code" in guard.policies and not agentsh_guard.claude_token():
            raise SystemExit(agentsh_guard.NO_TOKEN)
    try:
        # Held until this run's process and worktree rows are written, so two
        # launches at once can't both count the other runs before either counts.
        with worktree.launching():
            _decide_under_lock(_db_path(cfg.observability.db), adw_id, named, agentless, recheck)
            budget.check_launch(cfg)
            place = worktree.enter(cfg, adw_id, use_worktree)
            if place and sandbox_name and not place["resumed"]:
                place["sandbox"] = sandbox_name
            tracer, run = _start(cfg, adw_id, place, recheck=recheck, agentless=agentless)
    except (worktree.WorktreeError, budget.LiveBudgetStop, budget.DailyBudgetStop,
            budget.MachineBudgetStop) as error:
        raise SystemExit(f"{type(error).__name__}: {error}") from None
    # The caps this run is held to, so the dashboard can draw spend against
    # them. A joined run records them again; the latest row wins.
    tracer.event(EventRecord(adw_id=adw_id, phase_id="", type="log", name="run_caps",
                             payload={"max_run_cost": cfg.defaults.max_run_cost,
                                      "rate_limit_stop": cfg.defaults.rate_limit_stop,
                                      "max_live_cost": budget.max_live_cost(),
                                      "max_daily_cost": budget.max_daily_cost(),
                                      "machine_daily_cost": budget.machine_daily_cost()}))
    # An attempt of a trial says which trial and roster it is, once, at its
    # start. `just trial` passes the tag in; see trial.py.
    tag = os.environ.get("SSSF_TRIAL")
    if tag and not (place and place["resumed"]):
        tracer.event(EventRecord(adw_id=adw_id, phase_id="", type="log", name="trial",
                                 payload=json.loads(tag)))
    _finalize_when_killed(run)
    _report_stops_plainly(run)
    if guard.mode == "agentsh":
        guard = guard.model_copy(update={"root": str(Path(run.repo_root).resolve())})
        if not (sandbox_name or (place and place.get("sandbox"))):
            try:
                agentsh_guard.check_root(guard.root)   # before a VM, set-up or any agent
            except agentsh_guard.AgentshRefused:
                tracer.session_finish(adw_id, ok=False)
                raise
    run.local_guard = guard
    run.console.session_started(adw_id, run.engineer)
    if recheck:
        run.console.note(f"rechecking run {adw_id}: these checks report their own result, and the run's "
                         f"status stays {worktree._status(_db_path(cfg.observability.db), adw_id)}")

    def _agent_env() -> list:
        # The list agents.py gives each request, read from the run's tree. An invalid repo.yaml
        # gives (): the first agent call reports it, and an empty list only makes the check stricter.
        try:
            return repo_settings.load(Path.cwd()).agent_env
        except (ValueError, yaml.YAMLError, OSError):
            return []

    home_before = None
    if place:
        verb = "resuming in" if place["resumed"] else "working in"
        run.console.note(f"{verb} {place['worktree']} on {place['branch']}, from "
                         f"{place['launch_branch']} at {place['base']}; "
                         f"`{just(f'merge {adw_id}')}` lands it")
        if place.get("launch_dirty") and not place["resumed"]:
            run.console.note("the launch checkout has uncommitted changes; they are not part of this run")
        # A run that asked for a sandbox keeps it on a resume, with a new VM
        # made from the host branch and set up again (design decision 12).
        provider = place.get("sandbox")
        if provider:
            _open_sandbox(run, place, provider, sandbox_name)
            if not agentless:
                # The VM's settings files as the image and the branch's commits have them, before
                # set-up runs the branch's code.
                try:
                    home_before = agent_cc.read_vm_home(run.repo_root, sandbox.current(),
                                                        allowed=_agent_env())
                except agent_cc.SettingsChanged:
                    tracer.session_finish(adw_id, ok=False)
                    raise
        if not place["resumed"] or provider:
            worktree.set_up(run)
    if not agentless:
        # After the VM is open and set up, before any agent: the baseline for every Claude Code call.
        # The VM's files, the clone's included, were read before set-up; snapshot_settings
        # compares them here.
        try:
            agent_cc.snapshot_settings(adw_id, run.repo_root, worktree.main_checkout(), run.local_guard,
                                       cfg.defaults.data_root, sandbox.current(), allowed=_agent_env(),
                                       note=run.console.note if place and place["resumed"] else None,
                                       home_before=home_before,
                                       resumed=bool(place and place["resumed"]))
        except agent_cc.SettingsChanged:
            tracer.session_finish(adw_id, ok=False)
            raise
    # Work already in a local tree when the process starts (the engineer's edits, a
    # resumed run's earlier work) may be committed as it is: the commit check
    # passes a path holding exactly this tree's mode and blob.
    if sandbox.current() is sandbox.LOCAL and worktree.dirty(Path(run.repo_root)):
        run.carried = permissions.carried_tree(run.repo_root)
    return run


def _open_sandbox(run: Run, place: dict, provider: str, asked: str | None) -> None:
    if asked and asked != provider:
        raise SystemExit(f"run {run.adw_id} ran in a {provider} sandbox, so it resumes in one, "
                         f"not in {asked}")
    # sandbox.prepare already ran in `ensure`, before worktree.enter, flag or not.
    with run.phase(PhaseParams(name="sandbox", kind="code", owner="sandbox",
                               description=f"Make the run's {provider} VM and clone its branch in")) as ph:
        # Extensions come from the VM's clone, committed at the run's start
        # (design decisions 21, 22). Checked inside the phase, before the VM
        # exists, so a stop here ends the run failed, as a VM that won't start does.
        sandbox.extensions_in_clone(run.cfg, worktree.main_checkout(), place.get("base", ""), Path.cwd())
        box, swept = sandbox.open_remote(provider, run, place["branch"],
                                         worktree.main_checkout().name,
                                         set(worktree.live_runs(run.cfg.observability.db)))
        # Registered before the VM exists, so a failed setup still deletes it.
        atexit.register(box.close)
        box.open()
        sandbox.use(box)
        ph.log(provider=provider, vm=box.vm, swept=swept, tools=box.tools)
    run.console.note(f"working in {provider} VM {box.vm}; commits come back to {place['branch']}")
