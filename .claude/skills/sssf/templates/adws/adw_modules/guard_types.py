"""The config and request models the guard reads, and the loader that builds the config.
Guard code.

`writes`, `protected_files`, `refuse_rules`, `stop_rules`, `secret_files`, `agent_env` and `local_guard`
decide verdicts, so the models that carry them live here and `permissions`, `gates`,
`agent_cc` and `agent_pi` import them from here, not from `data_types.py`. `data_types.py`
re-exports these names; `agents.py` re-exports `load_config`. Imports: standard library,
pydantic and yaml.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal, Optional

import yaml
from pydantic import BaseModel, Field


# ── Envelopes (agent output types) ───────────────────────────────────────────

class EnvelopeBase(BaseModel):
    """Base of every agent's final JSON response. Output types extend this."""

    status: Literal["success", "fail"]
    summary: str = ""
    artifacts: list[str] = Field(default_factory=list)
    notes_for_next_agent: str = ""


# ── Gates ────────────────────────────────────────────────────────────────────

class GateCheck(BaseModel):
    """One thing a gate looked at, and what it found.

    `note` is the evidence — "exists, 2.1KB", "exit 0", "not in the diff". On a
    failed check it doubles as the reason, so it is what the agent is told.
    """

    item: str                       # what was checked: a path, a command, a test
    ok: bool
    note: str = ""


class GateReport(BaseModel):
    """What every gate returns: the checks it ran. Violations are derived.

    Authoring stays a one-liner per item — `report.check(...)` appends and
    returns self, so a gate is a loop and a return.
    """

    checks: list[GateCheck] = Field(default_factory=list)

    def check(self, item: str, ok: bool, note: str = "") -> "GateReport":
        self.checks.append(GateCheck(item=item, ok=ok, note=note))
        return self

    @property
    def violations(self) -> list[str]:
        return [f"{c.item}: {c.note or 'failed'}" for c in self.checks if not c.ok]

    @property
    def passed(self) -> bool:
        return not self.violations


# ── Config ───────────────────────────────────────────────────────────────────

class PromptEngineering(BaseModel):
    system: str                     # path to system.md
    user: str                       # path to user.md


class AgentConfig(BaseModel):
    name: str
    coding_agent: Literal["pi", "claude_code", "agy"] = "pi"
    model: str = "google/gemini-3.6-flash"
    thinking: str = "medium"        # off | minimal | low | medium | high | xhigh | max
    color: str = ""                 # hex swatch for this agent's lane in the UI
    purpose: str = ""
    prompt_engineering: PromptEngineering
    harness_engineering: list[str] = Field(default_factory=list)
    tools: Optional[list[str]] = None    # allowlist; None = all tools usable
    # What this agent may MODIFY in the repo, enforced in code after every call
    # (see adw_modules/permissions.py). `tools` cannot express this: `bash` runs
    # anything and `write` reaches any path, so an agent's capability list is a
    # statement of intent that nothing checks.
    #   None  -> unrestricted, except the roster-wide `protected_files` paths and
    #            SSSF's fixed factory files (`permissions.FACTORY_FILES`: all of
    #            `adws/` and `.claude/`, and more)
    #   []    -> read-only: may modify nothing tracked
    #   [...] -> only these. A trailing "/" means a directory prefix; a "*"
    #            makes it a glob; anything else is an exact path.
    writes: Optional[list[str]] = None
    # Claude Code only: the most one call may spend, in estimated dollars,
    # passed to `claude -p --max-budget-usd` (see adw_modules/budget.py).
    # None = no cap on the call; the run's max_run_cost still applies.
    max_call_cost: Optional[float] = None


class ConfigDefaults(BaseModel):
    coding_agent: Literal["pi", "claude_code", "agy"] = "pi"
    model: str = "google/gemini-3.6-flash"
    thinking: str = "medium"
    color: str = ""
    harness_engineering: list[str] = Field(default_factory=list)
    tools: Optional[list[str]] = None    # roster-wide allowlist; None = all tools usable
    # Off-limits to every agent that has not named them in its own `writes`.
    # The factory's own code is the default: an agent must not be able to edit
    # the machinery that decides whether its work passed. specs/ is on record
    # once commit_plan lands, so only the planner, which names it, may change it.
    # SSSF's fixed factory files (`permissions.FACTORY_FILES`: all of `adws/` and
    # `.claude/`, and more) are always checked on top of this list, and can't be
    # dropped here.
    protected_files: list[str] = Field(default_factory=lambda: [
        "adws/adw_modules/", "adws/adw_sssf_config/", "adws/adw_*.py", "specs/",
    ])
    data_dir: str = "adws/adw_data"
    # Set at run time, never in the yaml: data_dir as an absolute path in the
    # launch checkout, where a worktree run still keeps its trace and run folders.
    data_root: str = ""
    # Claude Code agents only: stop before an agent starts when the account's
    # 5-hour or 7-day usage window is at or over this fraction (see
    # adw_modules/account.py). None turns the check off.
    rate_limit_stop: Optional[float] = 0.8
    # Stop before any send once the run has spent this much, in estimated
    # dollars from the coding agent's own cost reports. None = no cap.
    max_run_cost: Optional[float] = 5.0
    max_call_cost: Optional[float] = None    # roster-wide default for agents


class ObservabilityConfig(BaseModel):
    db: str = "adws/adw_data/sssf.db"
    poll_ms: int = 500


class SSSFConfig(BaseModel):
    defaults: ConfigDefaults = Field(default_factory=ConfigDefaults)
    observability: ObservabilityConfig = Field(default_factory=ObservabilityConfig)
    agents: list[AgentConfig] = Field(default_factory=list)


def load_config(path: str = "adws/adw_sssf_config/sssf.config.yaml") -> SSSFConfig:
    raw = yaml.safe_load(Path(path).read_text()) or {}
    defaults = raw.get("defaults", {}) or {}
    for agent in raw.get("agents", []) or []:
        for key in ("coding_agent", "model", "thinking", "color", "tools", "writes", "max_call_cost"):
            if key in defaults:
                agent.setdefault(key, defaults[key])
        agent.setdefault("harness_engineering", defaults.get("harness_engineering", []))
    return SSSFConfig(**raw)


# ── Tracing ──────────────────────────────────────────────────────────────────

class EventRecord(BaseModel):
    """One traced event, always logged against adw_id + phase."""

    adw_id: str
    phase_id: str = ""
    type: str                       # phase_start | agent_start | tool_call | handoff | gate_pass | gate_fail | log | agent_end | phase_end | error
    name: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    parent_id: str = ""
    tokens: Optional[int] = None
    # Spans: set both when an event covers real elapsed time (a tool call), so
    # the UI lays it out on a time axis without parsing payload JSON. Left unset,
    # the tracer stamps started_at with the moment the event was recorded.
    started_at: Optional[str] = None
    ended_at: Optional[str] = None


# ── Coding agent interface (agent_pi, agent_cc) ──────────────────────────────

class Policy(BaseModel):
    """One generated agentsh policy: its name and the exact text installed under it."""
    model_config = {"frozen": True}
    name: str
    text: str


class LocalGuard(BaseModel):
    """How local agents are held, read once by session.ensure and carried on every request.
    A request without one refuses to start on a local tree; only mode="none" means no layer."""
    model_config = {"frozen": True}
    mode: Literal["none", "agentsh"]
    root: str = ""                       # the resolved path agents are wrapped at
    policies: dict[str, Policy] = {}     # by harness: "claude", "pi"
    config_template: str = ""            # agentsh_sssf.yaml, read once, for the machine check
    agent_cache: str = ""                # the agents' own tool caches, under agentsh
    git_common_dir: str = ""             # the git common dir, walked with root for links outside them


class AgentRequest(BaseModel):
    """Everything one non-interactive coding-agent run needs, pi or claude."""

    prompt: str
    system_prompt: str
    agent_name: str = ""            # the roster name, for observers such as the obs extension
    adw_id: str = ""                # the run this call belongs to, for the same observers
    model: str                      # provider/id, resolved by the interface
    thinking: str = "medium"
    session_id: str                 # pi: any string; claude: a UUID
    session_dir: str                # pi: --session-dir; claude: SSSF's resume/cost ledger
    raw_output_path: str            # JSONL stream lands here
    data_root: str                  # the folder above `sessions/`; SSSF's own writes under it never follow a link
    tools: Optional[list[str]] = None
    extensions: list[str] = Field(default_factory=list)
    cwd: str = "."                  # set from run.repo_root — the codebase root agents work in
    max_cost: Optional[float] = None  # claude: --max-budget-usd for this call
    stop_on_usage_credits: bool = True  # claude: kill the call once the plan moves onto credits
    refuse_rules: list[dict] = Field(default_factory=list)  # sssf_rules.ts (pi), sssf_refuse.py (claude)
    max_silence_seconds: Optional[float] = None  # stop the agent after this long with no output (silence.py)
    secret_files: list[str] = Field(default_factory=list)  # absolute paths, found at agent start
    agent_env: list[str] = Field(default_factory=list)     # repo.yaml agent_env: .env keys agents keep
    local_guard: Optional[LocalGuard] = None   # None refuses at launch on a local tree
    refusal_tally: Any = Field(default=None, exclude=True)   # rules.RefusalTally, shared with the forwarder
    agent: Any = Field(default=None, exclude=True)   # the resolved AgentConfig (agy's judge: permissions.permitted)
    cfg: Any = Field(default=None, exclude=True)     # the run's SSSFConfig (the same)
    # agy's judge only: rules.stopping(...)'s output. None on pi and Claude Code, which never read it.
    stop_rules: Any = Field(default=None, exclude=True)


class UsageBreakdown(BaseModel):
    """Tokens and the dollars they cost, per component, summed over a call.

    Mirrors pi's `usage` shape one-for-one so the numbers reconcile with what
    pi itself reports: `input` EXCLUDES cache reads, which bill at their own
    (cheaper) rate — add them to learn the size of the prompt that was sent.
    """
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    # Thinking tokens. NOT a fifth component: measured across every session on
    # disk, reasoning is always <= output and the four components above always
    # sum to totalTokens, so reasoning is the thinking SHARE of output, billed
    # at the output rate. Report it nested under output, never added to it.
    reasoning_tokens: int = 0
    total_tokens: int = 0
    input_cost: float = 0.0
    output_cost: float = 0.0
    cache_read_cost: float = 0.0
    cache_write_cost: float = 0.0
    total_cost: float = 0.0

    def add_turn(self, usage: dict, total_tokens: int) -> None:
        """Fold in one pi `message_end` usage object.

        `total_tokens` is passed in rather than re-derived: the caller already
        computes it pi's way (totalTokens, else the sum of the parts).
        """
        cost = usage.get("cost") or {}
        self.input_tokens += usage.get("input") or 0
        self.output_tokens += usage.get("output") or 0
        self.cache_read_tokens += usage.get("cacheRead") or 0
        self.cache_write_tokens += usage.get("cacheWrite") or 0
        self.reasoning_tokens += usage.get("reasoning") or 0
        self.total_tokens += total_tokens
        self.input_cost += cost.get("input") or 0.0
        self.output_cost += cost.get("output") or 0.0
        self.cache_read_cost += cost.get("cacheRead") or 0.0
        self.cache_write_cost += cost.get("cacheWrite") or 0.0
        self.total_cost += cost.get("total") or 0.0

    def merge(self, other: "UsageBreakdown") -> None:
        """Add another call's usage — a phase that retries spends more than once."""
        for field in type(self).model_fields:
            setattr(self, field, getattr(self, field) + getattr(other, field))


class AgentResult(BaseModel):
    text: str = ""
    returncode: int = 0
    session_id: str = ""
    tokens: int = 0
    cost: float = 0.0
    usage: UsageBreakdown = Field(default_factory=UsageBreakdown)
    # Context occupancy after the LAST turn — not a sum. `tokens` bills every
    # turn; this is how full the window is right now, which is what the
    # visualizer's context bar measures against `context_window`.
    context_tokens: int = 0
    context_window: int = 0         # 0 when the registry declares no ceiling
    # False when the harness never reported a price, as for a Claude call
    # killed before its final result: `cost` is then SSSF's list-price estimate.
    cost_reported: bool = True
    models: list[str] = []          # every model that answered, subagents' included
    # True when the agent had sent its result but stayed alive, quiet, and the
    # watchdog stopped what was left (silence.py). The result stands.
    leftovers_stopped: bool = False
