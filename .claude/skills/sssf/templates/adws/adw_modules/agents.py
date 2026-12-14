"""Config loading/validation and agent execution.

Every ADW validates its agents before running (fail fast, nothing spawns
against a half-valid config). Every agent call parses against a concrete
output type; parse failures and gate violations re-prompt the SAME session
with a correction — context intact, bounded retries. Agent proposes, code
disposes.
"""

from __future__ import annotations

import inspect
import json
import os
import uuid
from pathlib import Path
from typing import Optional

import yaml

from . import (account, agent_agy, agent_cc, agent_pi, agentsh_guard, agy_guard, budget, permissions, prices, prompts, repo_settings,
               rules, sandbox, secret_files, session_files, silence)
from .data_types import (AgentCall, AgentConfig, AgentRequest, AgentResult,
                         EnvelopeBase, EventRecord, GateCheck, GateReport, Phase,
                         SSSFConfig, UsageBreakdown)
from .guard_types import load_config  # noqa: F401  (re-export; tests patch agents.load_config)
from .utils import new_id

JSON_FIX_ATTEMPTS = 2      # continue-with-correction attempts for malformed JSON

# The event types each harness writes that the stream check reads for rules.
# An event of another type, which only a command writing to the harness's
# stdout can add, counts for nothing; one whose type starts `agentsh_` doesn't reach
# the forwarder at all.
RULE_EVENT_TYPES = {
    "pi": frozenset({"message_end", "tool_execution_start", "tool_execution_end"}),
    "claude_code": frozenset({"assistant", "user", "system"}),
    "agy": frozenset({"agy_tool_call", "agy_tool_result", "agy_refused"}),
}


class GateFailure(RuntimeError):
    pass


class AgentFailed(RuntimeError):
    """The agent itself reported status fail or blocked. Its summary says why."""


# ── config ───────────────────────────────────────────────────────────────────

# load_config lives in guard_types.py (guard code) and is imported above.

def resolve(cfg: SSSFConfig, name: str) -> AgentConfig:
    for agent in cfg.agents:
        if agent.name == name:
            return agent
    raise SystemExit(f"agent {name!r} is not defined in the config — "
                     f"available: {[a.name for a in cfg.agents]}")


def validate(cfg: SSSFConfig, required: list[str]) -> None:
    """Fail fast: every required name must resolve to a usable agent."""
    problems = []
    for name in required:
        try:
            agent = resolve(cfg, name)
        except SystemExit as e:
            problems.append(str(e))
            continue
        for label, ref in (("system", agent.prompt_engineering.system),
                           ("user", agent.prompt_engineering.user)):
            if not Path(ref).is_file():
                problems.append(f"agent {name!r}: {label} prompt not found: {ref}")
        if agent.coding_agent == "claude_code":
            problems += [f"agent {name!r}: {p}" for p in _claude_code_problems(agent)]
            continue
        if agent.coding_agent == "agy":
            problems += [f"agent {name!r}: {p}" for p in _agy_problems(agent)]
            continue
        try:
            agent_pi.resolve_model(agent.model)
        except ValueError as e:
            problems.append(f"agent {name!r}: {e}")
        except sandbox.SandboxFailed as e:
            # The container's broker couldn't sign pi in: no pi agent can run,
            # so stop now rather than ask it again for every agent.
            raise SystemExit(f"config validation failed:\n- agent {name!r}: {e}") from None
    if problems:
        raise SystemExit("config validation failed:\n- " + "\n- ".join(problems))


def _claude_code_problems(agent: AgentConfig) -> list[str]:
    """What pi accepts but claude cannot run. The model is checked for shape
    only: claude has no offline catalog, so an unknown id fails at its run."""
    problems = []
    for check in (lambda: agent_cc.model_id(agent.model),
                  lambda: agent_cc.map_tools(agent.tools)):
        try:
            check()
        except ValueError as e:
            problems.append(str(e))
    if agent.harness_engineering:
        problems.append(f"harness_engineering {agent.harness_engineering} are pi "
                        "extensions; claude_code cannot load them, so remove them "
                        "(and the tools they register) from this agent")
    return problems


def _agy_problems(agent: AgentConfig) -> list[str]:
    """What pi accepts but agy cannot run. The model is checked against the session's own
    options at the call, since agy has no offline catalog."""
    problems = []
    if agent.max_call_cost is not None:
        problems.append("max_call_cost is set, but agy reports no dollars, so SSSF can't cap a call; remove it")
    if agent.harness_engineering:
        problems.append(f"harness_engineering {agent.harness_engineering} are pi extensions; agy "
                        "cannot load them, so remove them from this agent")
    if agent.thinking not in agent_agy.LEVELS:
        problems.append(f"thinking {agent.thinking!r} is not one of agy's levels: {', '.join(agent_agy.LEVELS)}")
    problems += agy_guard.tool_problems(agent.tools)
    if not (agent.model or "").strip():
        problems.append("model is empty; name a value of agy's `model` option")
    return problems


def refuse_agy(cfg: SSSFConfig, names: list[str], chain: str) -> None:
    """Stop a chain that doesn't run agy agents (design decision 12) when one of `names` is one."""
    found = []
    for name in names:
        try:
            if resolve(cfg, name).coding_agent == "agy":
                found.append(name)
        except SystemExit:
            continue
    if found:
        raise SystemExit(f"{chain} doesn't run agy agents (decision 12), and {', '.join(map(repr, found))} "
                         "is coding_agent: agy; move it to pi or claude_code")


def _interface(agent: AgentConfig):
    """The module that runs this agent: agent_pi, agent_cc or agent_agy, same contract."""
    if agent.coding_agent == "claude_code":
        return agent_cc
    return agent_agy if agent.coding_agent == "agy" else agent_pi


# ── execution ────────────────────────────────────────────────────────────────

def prompt_variables(run, phase: Phase, call: AgentCall) -> dict[str, str]:
    """The {{placeholders}} every prompt can use. phase_name tells a repeated
    phase (review_1, review_2) which round it is, so it can name its files."""
    return {
        "prompt": call.prompt,
        # Both slots are written by the chain's code, never from `call.previous`.
        # getattr: a call object that predates the fields renders as no slot.
        "host_verify": getattr(call, "host_verify", "") or "(none)",
        "verify_next": getattr(call, "verify_next", ""),
        "previous_envelope": call.previous.model_dump_json(indent=2) if call.previous else "(none)",
        "context_handoff_dir": str(run.context_handoff_dir),
        "phase_name": phase.params.name,
        "protected_files": "\n".join(f"- `{p}`" for p in permissions.protected(run.cfg))
                           or "(none)",
    }


_unlisted_warned: set[tuple[str, str]] = set()


def warn_unlisted(run, phase: Phase, agent_name: str, models: list[str]) -> None:
    """Once per run and model: a Claude model the price table doesn't list. The
    call itself reported its cost; the warning is for the next one SSSF kills."""
    for model in models:
        if prices.listed(model) or (run.adw_id, model) in _unlisted_warned:
            continue
        _unlisted_warned.add((run.adw_id, model))
        run.console.advise(prices.unlisted_warning(model))
        run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                     type="log", name="unlisted_model",
                                     payload={"agent": agent_name, "model": model,
                                              "message": prices.unlisted_warning(model)}))


def execute(run, phase: Phase, call: AgentCall) -> EnvelopeBase:
    """One agent call: render prompts -> coding agent run -> typed parse -> gates -> envelope."""
    agent = resolve(run.cfg, phase.params.owner)
    if agent.coding_agent == "claude_code":
        try:
            agent_cc.check_login(getattr(run, "local_guard", None) if sandbox.current() is sandbox.LOCAL else None)
        except agent_cc.NotLoggedIn as stop:
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="error", name="not_logged_in",
                                         payload={"agent": agent.name, "error": str(stop)}))
            raise
        try:
            account.check(run.cfg.defaults.rate_limit_stop)
        except account.RateLimitStop as stop:
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="error", name="rate_limit_stop",
                                         payload={"agent": agent.name, "error": str(stop),
                                                  "sample": account.latest()}))
            raise
    agent_dir = run.session_dir / agent.name
    agent_dir.mkdir(parents=True, exist_ok=True)

    variables = prompt_variables(run, phase, call)
    system_text = repo_settings.with_agent_rules(
        prompts.render(agent.prompt_engineering.system, variables), Path.cwd())
    settings = repo_settings.load(Path.cwd())
    protected, builtin = _secret_guard(run)
    enforced = list(settings.agent_rules)
    if builtin:
        enforced.append(builtin)
    user_text = prompts.render(agent.prompt_engineering.user, variables)
    prompts.save(agent_dir / "prompts", "system.md", system_text, root=run.data_root)
    prompts.save(agent_dir / "prompts", "user.md", user_text, root=run.data_root)

    session_key = f"{agent.name}:{call.session}" if call.session else agent.name
    session_id = _agent_session_id(run, agent, session_key)
    run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                 type="agent_start", name=agent.name,
                                 payload={"model": agent.model, "thinking": agent.thinking,
                                          "color": agent.color,
                                          "session_id": session_id,
                                          "coding_agent": agent.coding_agent,
                                          "purpose": agent.purpose,
                                          "tools": agent.tools,  # None = all tools
                                          "harness_engineering": agent.harness_engineering}))
    run.console.agent_started(agent.name, agent.model, session_id)

    # Parse retries and gate corrections re-enter the SAME session, so the
    # last send is the one whose context occupancy is current — while spend is
    # the opposite: every send costs, so usage accumulates across all of them.
    latest: AgentResult | None = None
    spent = UsageBreakdown()
    interface = _interface(agent)

    quiet = repo_settings.load(run.repo_root).max_silence_minutes
    silent_after = quiet * 60 if quiet else None

    def count_partial(stop) -> None:
        """A call killed mid-turn sent no final usage. What its turns reported,
        priced by the interface, still counts."""
        if stop.partial:
            run.add_usage(stop.partial.tokens, stop.partial.cost)
            spent.merge(stop.partial.usage)

    def send(prompt_text: str) -> AgentResult:
        nonlocal latest
        # Before every send, not once per agent: retries spend too.
        budget.check_run(run, agent.name, phase.phase_id)
        budget.check_live(run, agent.name, phase.phase_id)
        budget.check_daily(run, agent.name, phase.phase_id)
        budget.check_machine(run, agent.name, phase.phase_id)
        tally = rules.RefusalTally()     # per send; agentsh's exec denials add to it too
        request = AgentRequest(
            prompt=prompt_text,
            system_prompt=system_text,
            agent_name=agent.name,
            adw_id=run.adw_id,
            model=agent.model,
            thinking=agent.thinking,
            session_id=session_id,
            # absolute (lexically, never resolve(): it would follow an agent's link);
            # these are read by the subprocess, which runs in repo_root
            session_dir=os.path.abspath(agent_dir / f"{agent.coding_agent}_sessions"),
            raw_output_path=os.path.abspath(agent_dir / "raw_output.jsonl"),
            data_root=str(run.data_root),
            tools=agent.tools,
            extensions=agent.harness_engineering,
            cwd=str(run.repo_root),
            max_cost=agent.max_call_cost,
            stop_on_usage_credits=run.cfg.defaults.rate_limit_stop is not None,
            refuse_rules=rules.refusing(enforced, builtin=builtin),
            max_silence_seconds=silent_after,
            secret_files=protected,
            agent_env=settings.agent_env,
            local_guard=getattr(run, "local_guard", None),
            refusal_tally=tally,
            agent=agent,
            cfg=run.cfg,
            stop_rules=_stop_rules(agent, enforced),
        )
        forward = _event_forwarder(run, phase, agent.name, interface, enforced,
                                   uncounted=(builtin,) if builtin else (), tally=tally)
        try:
            try:
                result = interface.run(
                    request,
                    on_event=forward,
                    on_spawn=lambda pid: run.tracer.process_start(
                        run.adw_id, "agent", agent.name, pid,
                        f"{agent.coding_agent} {agent.name} {agent.model}"),
                    on_exit=lambda pid: run.tracer.process_end(run.adw_id, pid))
            except (rules.RuleBreach, budget.BudgetStop, account.RateLimitStop, silence.SilentStop):
                raise
            except Exception as error:
                forward.ended(getattr(error, "partial", None))   # the agent died with a refuse-rule call pending
                raise
            forward.ended(result)
        except budget.CallBudgetStop as stop:
            spent.merge(stop.result.usage)
            raise budget.record_call_stop(run, agent.name, phase.phase_id,
                                          agent.max_call_cost, stop) from None
        except rules.RuleBreach as breach:
            count_partial(breach)
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="error", name="rule_breach",
                                         payload={"agent": agent.name, "error": str(breach),
                                                  "rule": breach.rule, "pattern": breach.pattern,
                                                  "command": breach.command,
                                                  "refusals": breach.refusals,
                                                  "spent": breach.partial.cost if breach.partial else 0.0,
                                                  "cost_reported": bool(breach.partial and breach.partial.cost_reported)}))
            raise
        except agentsh_guard.AgentshRefused as stop:
            count_partial(stop)
            raise
        except account.RateLimitStop as stop:
            # Killed mid-call when the plan moved onto usage credits.
            count_partial(stop)
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="error", name="rate_limit_stop",
                                         payload={"agent": agent.name, "error": str(stop),
                                                  "usage_credits": agent.coding_agent != "agy",
                                                  "spent": stop.partial.cost if stop.partial else 0.0,
                                                  "sample": account.latest()}))
            raise
        except silence.SilentStop as stop:
            count_partial(stop)
            stop.running = forward.tracker.running()
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="error",
                                         # A VM stream that went dead stops the same way, and
                                         # is named apart (remote-sandboxes.md, decision 30).
                                         name="agent_stream_lost" if stop.lost else "agent_silent",
                                         payload={"agent": agent.name, "error": str(stop),
                                                  "minutes": stop.minutes,
                                                  "running": stop.running.get("label", ""),
                                                  "running_since": stop.running.get("started_at", ""),
                                                  "spent": stop.partial.cost if stop.partial else 0.0}))
            raise
        except agent_pi.UsageLimitStop as stop:
            # Named like Claude's usage stop, so the trace and the dashboard
            # read both the same way; `provider` tells them apart.
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="error", name="rate_limit_stop",
                                         payload={"agent": agent.name, "provider": "openai",
                                                  "error": str(stop)}))
            raise
        if result.leftovers_stopped:
            # Not a failure: the agent had answered. Logged so the trace says
            # why a background command it started never finished.
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="log", name="leftovers_stopped",
                                         payload={"agent": agent.name, "minutes": quiet}))
        run.add_usage(result.tokens, result.cost)
        spent.merge(result.usage)
        if agent.coding_agent != "agy":
            warn_unlisted(run, phase, agent.name, result.models)
        latest = result
        # A VM whose sweep found a survivor, or couldn't run, stopped nothing while the call ended: the
        # result is recorded above, then the run stops here. No further agent starts in that VM.
        left = getattr(sandbox.current(), "leftovers", "")
        if left:
            vm = getattr(sandbox.current(), "vm", "")
            raise sandbox.LeftoverSurvived(
                f"VM {vm}: {left}. SSSF stops the run; the VM's deletion at the run's close ends them.")
        return result

    git_before = None
    tree_before = None      # None: the call failed before the baseline was taken
    head_before = None
    settled = False         # the success path's undo and rollback ran to their end
    try:
        # What the tree looked like before this agent got its hands on it. Every
        # send in this phase — first prompt, JSON retries, gate corrections — is
        # measured against this one baseline.
        tree_before = permissions.snapshot(run)
        head_before = permissions.head(run)
        git_before = permissions.guard_git_dir(run)
        ran = getattr(run, "ran", None)
        if ran is None:
            ran = run.ran = []
        if agent not in ran:
            ran.append(agent)

        result = send(user_text)
        envelope, attempt = _parse_with_retries(run, phase, call, result, send)

        # claim gates — violations flow back into the SAME session as corrections
        start = (head_before.get("sha") or None) if isinstance(head_before, dict) else None
        for gate_attempt in range(1, max(1, phase.params.retries + 1) + 1):
            # Gates run git, and git would run a hook or fsmonitor the agent
            # planted. A changed git directory skips the gates; the check below
            # puts it back and stops the run.
            try:
                if permissions.git_dir_changed(git_before):
                    break
            except Exception:
                break                       # the check below reports it
            violations = []
            for gate in call.gates:
                report = _as_report(_judge(gate, envelope, run, start))
                found = report.violations
                run.tracer.gate_row(phase, gate.__name__, report, gate_attempt)
                run.tracer.event(EventRecord(
                    adw_id=run.adw_id, phase_id=phase.phase_id,
                    type="gate_fail" if found else "gate_pass", name=gate.__name__,
                    payload={"attempt": gate_attempt, "violations": found,
                             "checks": [c.model_dump() for c in report.checks]}))
                run.console.gate_result(gate.__name__, report)
                violations.extend(found)
            if not violations:
                break
            if gate_attempt > phase.params.retries:
                raise GateFailure(f"{agent.name} failed gates after {gate_attempt} attempt(s):\n- "
                                  + "\n- ".join(violations))
            phase.attempt = gate_attempt
            run.console.retry(agent.name, gate_attempt, phase.params.retries,
                              f"{len(violations)} gate violation(s)")
            correction = ("Your previous response failed validation:\n- "
                          + "\n- ".join(violations)
                          + "\n\nFix these problems, then re-emit ONLY your Report JSON.")
            result = send(correction)
            envelope, attempt = _parse_with_retries(run, phase, call, result, send)

        # Permission is checked after every send is done, and before the envelope is
        # accepted: an agent does not get to report success on a phase in which it
        # wrote somewhere it was not allowed to.
        # An agent's own commit would hide its changes from enforce, so it is
        # undone first and its changes go back in the tree, unstaged.
        # A git-directory breach that was put back still gets the commit undo
        # and the rollback, so touching .git shields nothing. So does one that
        # left only something git reads as no config (hooks/, info/): SSSF's git
        # runs no hook and the run still stops, naming it. A git config file
        # that could not be put back gets no git at all: git would run what
        # the agent left in it.
        # The ref check (a commit moved onto another ref) runs inside enforce,
        # after the git-directory restore and the commit undo.
        try:
            git_breach = None
            try:
                permissions.restore_git_dir(run, git_before)
            except permissions.PermissionBreach as found:
                git_breach = found
            except Exception as failed:     # a crash is handled below, by whether the directory is back
                git_breach = permissions.PermissionBreach(
                    f"Could not check or put back the git directory and git config: {failed!r}. "
                    "Check them by hand before the next git command in this repo. "
                    "The tree may still hold the agent's writes. Check `git status` and "
                    "`git log` by hand.")
                _note(run, str(git_breach), advise=True)
            if not _git_dir_back(git_before):
                nothing = ("The git config could not be put back, so SSSF ran no git command: "
                           "none of the agent's commits was undone and nothing was rolled back. "
                           "The tree may still hold the agent's writes. Check `git status` and "
                           "`git log` by hand before the next run, commit or `just`.")
                run.console.advise(nothing)
                raise permissions.PermissionBreach(f"{git_breach}\n{nothing}" if git_breach else nothing)
            try:
                undone = permissions.undo_commits(run, head_before)
                if undone:
                    _trace(run, EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                            type="log", name="agent_committed",
                                            payload={"agent": agent.name, "undone": undone}))
                    _note(run, f"{agent.name} committed {len(undone)} time(s) itself "
                               f"({', '.join(undone)}). Undid the commits and kept the changes.")
                touched = permissions.enforce(run, phase, agent, tree_before, head_before)
            except permissions.PermissionBreach as found:
                if git_breach:
                    raise permissions.PermissionBreach(f"{git_breach}\n{found}") from found
                raise
            except Exception as failed:     # a crash in the undo or rollback keeps the git breach
                raise permissions.PermissionBreach(
                    (f"{git_breach}\n" if git_breach else "")
                    + f"Could not undo the agent's commits or roll back its writes: {failed!r}. "
                    "Check the tree by hand.") from failed
            if git_breach:
                raise git_breach
        except permissions.PermissionBreach as breach:
            settled = True
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="error", name="permission_breach",
                                         payload={"agent": agent.name, "error": str(breach),
                                                  "writes": agent.writes,
                                                  "protected_files": permissions.protected(run.cfg)}))
            raise
        settled = True
        if touched:
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="log", name="paths_touched",
                                         payload={"agent": agent.name, "paths": touched}))

        _persist_envelope(run, phase, agent.name, call, envelope, attempt, valid=True)
        run.console.envelope_summary(envelope)
        context = latest or result
        run.tracer.agent_session_row(run.adw_id, agent, session_id,
                                     context_tokens=context.context_tokens,
                                     context_window=context.context_window)
        run.save_agent_map(session_key, {"session_id": session_id, "model": agent.model,
                                        "coding_agent": agent.coding_agent})
        run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                     type="handoff", name=agent.name,
                                     payload={"artifacts": envelope.artifacts,
                                              "summary": envelope.summary}))
    except BaseException as original:
        # A failed call is put back like a finished one: first the git directory
        # (a planted hook must not run on the engineer's next commit), then the
        # agent's commits and its unauthorized writes, then the spend event.
        failed_restore = None
        try:
            put_back = permissions.restore_git_dir(run, git_before, breach=False)
            if put_back:
                _trace(run, EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                        type="error", name="git_dir_restored",
                                        payload={"agent": agent.name, "paths": put_back}))
        except Exception as failed:
            # The restore itself failed. Say so loudly: the engineer's next git
            # command in this repo could run what the agent left.
            failed_restore = failed
            _trace(run, EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                    type="error", name="git_dir_restore_failed",
                                    payload={"agent": agent.name, "error": str(failed)}))
            _note(run, str(failed))
        # Decided by the guard alone: a trace failure after a good restore isn't a
        # failed restore. Not back covers a restore that crashed, was interrupted
        # (the success path's check had started and never finished), or left a
        # git config file as the agent changed it.
        git_dir_failed = None if _git_dir_back(git_before) else (
            failed_restore or permissions.PermissionBreach(
                "the check that puts it back did not finish, or did not put everything back"))
        if tree_before is not None and not settled:
            _roll_back_failed(run, phase, agent, tree_before, head_before, original,
                              git_dir_failed)
        # A failed phase spent too. The caps and the dashboard total agent_end
        # events, so without one here its spend would vanish from both.
        if spent.total_tokens or spent.total_cost:
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="agent_end", name=agent.name,
                                         tokens=spent.total_tokens,
                                         payload={"cost": spent.total_cost,
                                                  "usage": spent.model_dump(),
                                                  "stopped": True}))
        raise
    run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                 type="agent_end", name=agent.name,
                                 # Phase totals, not the last send's: a retried
                                 # phase paid for every attempt.
                                 tokens=spent.total_tokens,
                                 payload={"cost": spent.total_cost,
                                          "usage": spent.model_dump(),
                                          "context_tokens": context.context_tokens,
                                          "context_window": context.context_window}))
    run.console.agent_finished(agent.name, spent.total_tokens, spent.total_cost)
    if envelope.status != "success":
        raise AgentFailed(f"{agent.name} reported status={envelope.status!r}: {envelope.summary}")
    return envelope


# ── internals ────────────────────────────────────────────────────────────────

def _judge(gate, envelope, run, start):
    """Run one gate. A gate that names a `start` parameter also gets the id of the
    commit the call started from. It comes from here, from head_before, taken before
    the agent ran: at gate time HEAD and every ref are whatever the agent left."""
    try:
        takes_start = "start" in inspect.signature(gate).parameters
    except (TypeError, ValueError):
        takes_start = False
    return gate(envelope, run, start=start) if takes_start else gate(envelope, run)


def _git_dir_back(guard) -> bool:
    """Whether every git config file is known to be as it was before the agent ran.
    True with no guard (no git directory was saved), or once restore_git_dir
    finished and found or put every watched config path back, or git reads the
    same config bytes through every config path even though a folder on the way
    moved and was linked back (the breach still names it). A hooks folder or
    an ignore file left changed doesn't count: SSSF's git runs no hook. False
    while a restore has not finished, was interrupted, crashed, or could not put
    a config path back: git would then run what the agent left in it."""
    return not guard or guard.get("restored") is True


def _trace(run, record) -> None:
    """Write a trace event; a failing trace never replaces the rollback or the
    original exception."""
    try:
        run.tracer.event(record)
    except Exception as failed:
        _note(run, f"SSSF could not write the trace event {record.name!r}: {failed!r}")


def _note(run, text: str, *, advise: bool = False) -> None:
    """Tell the engineer, never raising."""
    try:
        (run.console.advise if advise else run.console.note)(text)
    except Exception:
        pass


def _roll_back_failed(run, phase: Phase, agent: AgentConfig, tree_before, head_before, original,
                      git_dir_failed: BaseException | None = None) -> None:
    """A failed call gets the same undo and rollback a finished one gets.
    The original exception is the one the caller sees: this never raises.
    With `git_dir_failed`, a git config file could not be put back, so no git
    runs here: it would run what the agent left in it.
    The note says "rolled back" only when `enforce` reports every breached path
    put back and no ref left moved (`breach.left == []`, not `breach.refs_left`).
    Otherwise it names what wasn't put back (everything, for a breach with no
    list) and says the tree may still hold the agent's writes."""
    undone: list = []
    found = ""
    breach_seen = None
    try:
        if git_dir_failed is not None:
            raise permissions.PermissionBreach(
                f"git config could not be put back ({git_dir_failed}), so no git "
                "command was run to undo the agent's commits or writes")
        if head_before is not None:
            undone = permissions.undo_commits(run, head_before)
        try:
            permissions.enforce(run, phase, agent, tree_before, head_before)
        except permissions.GitFailed:
            raise                       # enforce couldn't read the tree: nothing was rolled back
        except permissions.PermissionBreach as breach:
            found = str(breach)         # enforce rolled back, then named each path
            breach_seen = breach
    except BaseException as failed:
        # On purpose BaseException: a second Ctrl-C during the rollback lands
        # here, is reported as a failed rollback, and the original exception
        # is the one re-raised by execute.
        kind = type(original).__name__
        detail = str(failed) if isinstance(failed, permissions.PermissionBreach) else repr(failed)
        message = (f"{agent.name}'s call failed ({kind}), and SSSF could not undo its commits "
                   f"or roll back its writes: {detail.rstrip('. ')}. The tree may still hold the agent's "
                   "writes. Check `git status` and `git log` by hand before the next run, "
                   "commit or `just`.")
        if undone:
            message += f" Commits already undone: {', '.join(undone)}."
        try:
            run.console.advise(message)
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="error", name="failed_call_rollback_failed",
                                         payload={"agent": agent.name, "failed_with": kind,
                                                  "undone": undone, "error": message}))
        except BaseException:
            pass
        failed.__context__ = original.__cause__ or original.__context__
        original.__cause__ = failed
        return
    if not undone and not found:
        return
    kind = type(original).__name__
    undid = f"undid {len(undone)} commit(s) ({', '.join(undone)})" if undone else ""
    complete = breach_seen is None or (breach_seen.left == [] and not breach_seen.refs_left)
    if complete:
        parts = ([undid] if undid else []) + (["rolled back its unauthorized writes"] if found else [])
        note = f"{agent.name}'s call failed ({kind}); SSSF " + " and ".join(parts) + "."
    else:
        left = breach_seen.left
        what = ("everything the agent wrote" if left is None else
                ", ".join(left[:5]) + (f" and {len(left) - 5} more" if len(left) > 5 else ""))
        if breach_seen.refs_left:
            what = ("the commits on other refs named below" if not left else
                    what + " and the commits on other refs named below")
        note = (f"{agent.name}'s call failed ({kind}); SSSF " + (f"{undid}, but " if undid else "")
                + f"could not put back {what}. The tree may still hold the agent's writes. "
                "Check `git status` and `git log` by hand before the next run, commit or `just`.")
    try:
        run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                     type="error", name="failed_call_rollback",
                                     payload={"agent": agent.name, "failed_with": kind,
                                              "undone": undone, "error": found,
                                              "writes": agent.writes,
                                              "protected_files": permissions.protected(run.cfg)}))
        run.console.note(note)
        if found:
            run.console.advise(found)
    except BaseException as failed:
        # Reporting must never replace the original exception, a second Ctrl-C
        # included. Chained the way the first branch does.
        failed.__context__ = original.__cause__ or original.__context__
        original.__cause__ = failed
        return


def _as_report(result) -> GateReport:
    """Accept a GateReport, or a legacy gate that returned a violations list."""
    if isinstance(result, GateReport):
        return result
    return GateReport(checks=[GateCheck(item=str(v), ok=False) for v in (result or [])])


def _agent_session_id(run, agent: AgentConfig, key: str) -> str:
    entry = run.agent_map.get(key)
    if (entry and entry.get("model") == agent.model
            and entry.get("coding_agent", "pi") == agent.coding_agent):
        return entry["session_id"]           # rejoin the existing context window
    if agent.coding_agent == "claude_code":
        return str(uuid.uuid4())             # claude accepts only a UUID
    return f"sssf-{run.adw_id}-{agent.name}-{new_id(4)}"


def _secret_guard(run) -> tuple[list[str], Optional[rules.AgentRule]]:
    """The secret files to keep from an agent, and the shell rule that refuses
    commands naming them. Found at each agent start, in the repo and the run's
    worktree."""
    settings = repo_settings.load(Path.cwd())
    data = run.cfg.defaults.data_dir
    roots = {Path.cwd().resolve(), Path(run.repo_root).resolve()}
    files = secret_files.find(roots, settings.secret_files,
                              skip=[root / data for root in roots])
    return files, secret_files.shell_rule(files)


def _stop_rules(agent, enforced: list) -> Optional[list]:
    """The stop rules agy's judge applies: rules.stopping(enforced) for an agy agent, else None."""
    return rules.stopping(enforced) if agent.coding_agent == "agy" else None


def _event_forwarder(run, phase: Phase, agent_name: str, interface, enforced: list = (),
                     can_refuse: bool = True, uncounted: tuple = (), tally=None):
    """One tool_call event per real tool call, with its exact args and result.
    Raises RuleBreach the moment a call breaks a forbid rule; the interface
    then kills the agent before the call can finish.

    A refuse rule waits for the call's result instead: sssf_rules.ts refuses
    for pi, sssf_refuse.py for Claude Code. On pi, SSSF's refusal counts when
    pi's result shows it never ran the call (rules.blocked) and the text is the
    refusal; any other result means it ran. On Claude Code, the prefix's refusal
    text (`_CLAUDE_REFUSED`) counts, as does Claude Code's own `permission_denied`
    (read by rules.denied), because Claude Code's stream can't tell a real
    prefix refusal from a forged one (see sssf_refuse.py). A call still pending
    when the agent ends raises RuleBreach through `forward.ended`.

    Refusals by a rule in `uncounted` (the built-in secret-file rule, by
    identity) don't count toward MAX_REFUSALS, so a command that only mentions
    .env never ends a run; the cost caps bound a loop. A call by such a rule
    that the stream check doesn't count as refused still
    raises RuleBreach. A RuleBreach for a rule in `uncounted` names it as
    SSSF's secret-file rule.

    On agy, the driver sends an `agy_refused` event for each call its judge refused, built from the
    judge's own record; `refused` counts it (not a built-in secret-file refusal, `counted` false),
    traces it as `rule_refused`, and raises RuleBreach at the third. Only calls the judge allowed are
    announced as `agy_tool_call`, so a forbid rule's match there stops the run at once.
    The judge denies a stop rule's match before the command runs, and the driver raises that
    RuleBreach itself, without an `agy_refused` event. The two stop-rule checks here are the backstop,
    for a deny the judge made before its command check and for a request that carried no stop rules.
    The check on a refused call searches only a line of at most agy_guard.MAX_COMMAND characters,
    the lines the judge itself matches.
    On any other harness an `agy_` event counts for nothing.

    The rule reads cover only the event types of the harness `interface` runs
    (`interface.HARNESS`, `RULE_EVENT_TYPES`). On pi, Claude Code's
    `permission_denied`, `user` results and `assistant` announcements count for
    nothing; on Claude Code, pi's results and announcements count for nothing.
    Every event still reaches the tracker. A `type` that isn't a string is none
    of the harness's types. An interface with no `HARNESS` (a
    test's stand-in) reads every type."""
    is_builtin = lambda rule: any(rule is u for u in uncounted)
    tracker = interface.ToolCallTracker()
    harness = getattr(interface, "HARNESS", None)   # agent_pi or agent_cc; None only for a test's stand-in
    pending: dict[str, tuple] = {}      # call id -> (rule, pattern, command)
    denied: set[str] = set()            # call ids Claude Code denied itself (permission_denied)
    tally = tally if tally is not None else rules.RefusalTally()
    refusals = 0

    def check(event: dict) -> None:
        nonlocal refusals
        denied.update(rules.denied(event))
        pi_blocked = set(rules.blocked(event))
        message = event.get("message") or {}
        never_runs = (event.get("type") == "message_end" and message.get("role") == "assistant"
                      and message.get("stopReason") in ("error", "aborted"))
        for call_id, command in rules.calls(event):
            found = rules.breach(list(enforced), command)
            # agy announces only calls its judge allowed, so a refuse rule's match is running: stop at once.
            if found and can_refuse and found[0].on_match == "refuse" and harness != "agy":
                if never_runs:
                    continue    # a turn pi ended in error: it never runs the call, and retries with new ids
                pending.setdefault(call_id, (*found, command))
            elif found:
                raise rules.RuleBreach(agent_name, *found, command, builtin=is_builtin(found[0]))
        for call_id, text in rules.results(event):
            if call_id not in pending:
                denied.discard(call_id)
                continue
            rule, pattern, command = pending.pop(call_id)
            by_claude = call_id in denied
            denied.discard(call_id)
            by_text = rules.refused(text) and (call_id in pi_blocked or not rules.pi_result(event))
            if not (by_claude or by_text):
                raise rules.RuleBreach(agent_name, rule, pattern, command, builtin=is_builtin(rule))
            if not is_builtin(rule):
                refusals = tally.add()
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="log", name="rule_refused",
                                         payload={"agent": agent_name, "rule": rule.rule,
                                                  "pattern": pattern, "command": command,
                                                  "refusals": refusals}))
            run.console.advise(f"refused {agent_name}: `{command[:200]}` ({rule.rule})")
            if refusals >= rules.MAX_REFUSALS:
                raise rules.RuleBreach(agent_name, rule, pattern, command, refusals=refusals,
                                       builtin=is_builtin(rule))

    def refused(event: dict) -> None:
        """A call agy's judge refused, from a driver-built event (agent_agy never forwards a raw line).
        Counts unless it was the built-in secret-file rule; three counted ones stop the run.
        A `run_command` line over agy_guard.MAX_COMMAND characters is not searched by the stop rules:
        it is counted like any other deny, and its trace row has `over_cap` true."""
        nonlocal refusals
        reason = str(event.get("reason") or "")
        args = event.get("args") if isinstance(event.get("args"), dict) else {}
        tool = str(event.get("tool") or "")
        command = agent_agy.label(tool, args)
        counted = bool(event.get("counted"))
        line = args.get("CommandLine") if tool == "run_command" else None
        # A line over the judge's cap was denied before any rule ran. It isn't searched here either: a
        # search holds the GIL, and a slow one on a long line stalls the driver past agy's hook timeout.
        over_cap = isinstance(line, str) and len(line) > agy_guard.MAX_COMMAND
        if isinstance(line, str) and not over_cap:
            # A stop rule stops the run on a match, refused or not: the attempt is the breach.
            found = rules.breach([r for r in enforced if getattr(r, "on_match", "") != "refuse"], line)
            if found:
                raise rules.RuleBreach(agent_name, *found, line, builtin=is_builtin(found[0]))
        if counted:
            refusals = tally.add()
        run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                     type="log", name="rule_refused",
                                     payload={"agent": agent_name, "rule": reason, "pattern": "",
                                              "command": command, "refusals": refusals, "tool": tool,
                                              **({"over_cap": True} if over_cap else {})}))
        run.console.advise(f"refused {agent_name}: `{command[:200]}` ({reason[:200]})")
        if counted and refusals >= rules.MAX_REFUSALS:
            raise rules.RuleBreach(agent_name, rules.AgentRule(rule=reason), "", command,
                                   refusals=refusals, builtin=False)

    def forward(event: dict) -> None:
        etype = event.get("type")
        if etype == "agentsh_note":
            # A store note from check_machine, sent by agentsh_guard.start before the agent starts;
            # the read loops drop any agentsh_ event from the agent's stream (agentsh_guard.guard_event).
            # Never a refusal.
            run.console.advise(f"agentsh: {event.get('note', '')}")
            return
        if etype == "agentsh_denials":
            # Denials the policy made outside the exec count: traced with their paths,
            # never counted. Sent by agentsh_guard.close; the read loops drop any agentsh_ event
            # from the agent's stream (agentsh_guard.guard_event).
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="log", name="agentsh_denials",
                                         payload={"agent": agent_name,
                                                  "denials": event.get("denials", []),
                                                  "notes": event.get("notes", []),
                                                  "polls": event.get("polls"),
                                                  "pages": event.get("pages"),
                                                  "slowest_poll_seconds": event.get("slowest_poll_seconds"),
                                                  "drops": event.get("drops")}))
            return
        if harness == "agy" and etype == "agy_refused":
            refused(event)
            return
        if harness is None or (isinstance(etype, str) and etype in RULE_EVENT_TYPES[harness]):
            check(event)
        # The call's span rides the columns; duration_ms stays in the payload as
        # the interface's own number.
        for record in tracker.observe(event):
            run.tracer.event(EventRecord(adw_id=run.adw_id, phase_id=phase.phase_id,
                                         type="tool_call", name=record.pop("label"),
                                         started_at=record.pop("started_at", None),
                                         ended_at=record.pop("ended_at", None),
                                         payload={**record, "agent": agent_name}))
    forward.tracker = tracker      # a silent stop asks it what was running

    def ended(partial=None) -> None:
        """The agent's process is gone. A refuse-rule call still waiting for its
        result may have run (`<command>; kill -9 $PPID`): raise RuleBreach for the first one."""
        if pending:
            rule, pattern, command = next(iter(pending.values()))
            breach = rules.RuleBreach(agent_name, rule, pattern, command, builtin=is_builtin(rule))
            breach.partial = partial
            raise breach
    forward.ended = ended
    return forward


def _extract_json(text: str) -> dict:
    candidate = text
    if "```" in text:
        for block in text.split("```")[1::2]:
            block = block.removeprefix("json").strip()
            if block.startswith("{"):
                candidate = block
                break
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object found in the response")
    return json.loads(candidate[start:end + 1])


def _parse_with_retries(run, phase: Phase, call: AgentCall, result, send):
    """Parse the final response against the declared output type; on failure,
    continue the SAME session with a correction (bounded)."""
    for attempt in range(1, JSON_FIX_ATTEMPTS + 2):
        try:
            payload = _extract_json(result.text)
            return call.output_type.model_validate(payload), attempt
        except Exception as error:
            _persist_envelope(run, phase, phase.params.owner, call, None, attempt,
                              valid=False, raw=result.text)
            if attempt > JSON_FIX_ATTEMPTS:
                raise RuntimeError(
                    f"{phase.params.owner} never produced valid "
                    f"{call.output_type.__name__} JSON: {error}") from error
            run.console.retry(phase.params.owner, attempt, JSON_FIX_ATTEMPTS,
                              f"invalid {call.output_type.__name__} JSON: {error}")
            fields = ", ".join(call.output_type.model_fields.keys())
            result = send(
                f"Your response was not valid JSON for the required structure "
                f"({error}). Respond again with ONLY a JSON object with these "
                f"fields: {fields}. No prose, no code fences.")


def _persist_envelope(run, phase: Phase, agent_name: str, call: AgentCall,
                      envelope: Optional[EnvelopeBase], attempt: int,
                      valid: bool, raw: str = "") -> None:
    payload_json = envelope.model_dump_json(indent=2) if envelope else json.dumps({"raw": raw[-2000:]})
    run.tracer.envelope_row(phase, agent_name, call.output_type.__name__,
                            payload_json, valid, attempt)
    if envelope:
        record = {"agent_name": agent_name, "purpose": resolve(run.cfg, agent_name).purpose,
                  "output_type": call.output_type.__name__, "attempt": attempt,
                  **envelope.model_dump()}
        session_files.write(run.session_dir / agent_name / "envelope.json", json.dumps(record, indent=2), run.data_root)
