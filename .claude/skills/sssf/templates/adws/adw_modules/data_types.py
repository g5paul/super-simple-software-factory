"""Concrete data types for the SSSF ADW system.

RULE (four-param rule): any function that takes more than 4 parameters takes
ONE of these objects instead. AgentCall and PhaseParams are the pattern.

Every agent call declares a concrete output type — an EnvelopeBase subclass —
that its final JSON response is parsed against. No untyped handoffs.

EnvelopeBase, GateCheck, GateReport, PromptEngineering, AgentConfig, ConfigDefaults,
ObservabilityConfig, SSSFConfig, EventRecord, Policy, LocalGuard, AgentRequest,
UsageBreakdown and AgentResult are re-exports from `guard_types.py`, guard code, where
the verdict code reads them. Don't move them back: a copy here would not be the one the
guard reads.
"""

from __future__ import annotations

import re
from typing import Any, Callable, Literal, Optional, Type

from pydantic import BaseModel, Field, ValidationInfo, field_validator

from .guard_types import (  # noqa: F401  (re-exports)
    AgentConfig, AgentRequest, AgentResult, ConfigDefaults, EnvelopeBase, EventRecord,
    GateCheck, GateReport, LocalGuard, ObservabilityConfig, Policy, PromptEngineering,
    SSSFConfig, UsageBreakdown,
)

PhaseKind = Literal["engineer", "agent", "code"]
PhaseStatus = Literal["queued", "running", "success", "fail"]


# ── Phases ────────────────────────────────────────────────────────────────────

class PhaseParams(BaseModel):
    """Everything run.phase() needs. Passed as one object, never loose params."""

    name: str                       # short id, unique within the run: "plan", "build"
    kind: PhaseKind                 # which lane the block renders in
    owner: str                      # engineer's name, "git", or an agent name from config
    description: str                # REQUIRED: what this phase does and why — see below
    retries: int = 0                # agent phases: gate-failure retries via continue

    @field_validator("description")
    @classmethod
    def _description_must_be_earned(cls, value: str, info: ValidationInfo) -> str:
        """A phase name identifies; a description explains. Both are required.

        The description is the only sentence the trace, the console, and the
        phase block in the UI ever show about intent — everything else is ids,
        statuses, and timings. `commit_plan: "Commit the plan"` tells a reader
        nothing they could not already see, so an echo is rejected the same way
        a blank one is. This is a construction-time error on purpose: it fires
        before the phase opens, not after a run is already in the trace.
        """
        text = " ".join(value.split())
        name = str(info.data.get("name", "?"))
        if not text:
            raise ValueError(
                f"phase {name!r}: description is required — one sentence on what this "
                f"phase does and why. It is what the trace and the UI show.")
        if text.rstrip(".").casefold() == name.replace("_", " ").casefold():
            raise ValueError(
                f"phase {name!r}: description {text!r} only restates the phase name — "
                f"say what it does and why instead.")
        return text


class Phase(BaseModel):
    """The persisted phase record — PhaseParams plus lifecycle."""

    phase_id: str
    adw_id: str
    seq: int
    params: PhaseParams
    status: PhaseStatus = "fail"    # success must be earned
    attempt: int = 0
    error: Optional[str] = None
    started_at: Optional[str] = None
    ended_at: Optional[str] = None


# ── Envelopes (agent output types) ───────────────────────────────────────────

class GenericOutput(EnvelopeBase):
    pass


# A command that passes only when git sees no uncommitted change: `git diff`
# with --exit-code or --quiet, `git diff-index` with either, `git status` with
# --porcelain or --short. A --cached or --staged diff is left alone, since
# verify never stages.
_GIT_CLEAN_TREE = re.compile(
    r"\bgit\b(?:\s+-C\s+\S+)?\s+(?:"
    r"(?:diff|diff-index)\b(?![^;&|]*--(?:cached|staged)\b)[^;&|]*--(?:exit-code|quiet)\b"
    r"|status\b[^;&|]*(?:--porcelain|--short|\s-s\b))")

class PlanOutput(EnvelopeBase):
    # Subject for committing the PLAN — the spec file the planner wrote, not the
    # implementation it describes. Each agent's commit_message covers its own
    # work product, so a chain that commits per step never reuses one agent's
    # words for another agent's diff.
    commit_message: str = ""
    # Commands that prove THIS plan is done, beyond quality.py's fixed blocks:
    # a validation script the plan adds, a targeted test file. Verify runs
    # them as code beside the blocks, so a check the plan requires cannot pass
    # on a reviewer's reading alone (pi-agent-observability 0e822c23).
    checks: list[str] = Field(default_factory=list)

    @field_validator("checks")
    @classmethod
    def _checks_must_be_passable(cls, value: list[str]) -> list[str]:
        """Verify runs the checks before the build is committed, so a check
        that wants a clean tree against HEAD fails on every build that does its
        job. A project's run spent two fix rounds on `... && git diff
        --exit-code config.toml.example` for a file the build had to change.
        Rejecting it here sends the error back to the planner, in its own
        session, to rewrite the check before anything is built."""
        for command in value:
            if _GIT_CLEAN_TREE.search(command):
                raise ValueError(
                    f"check `{command}` compares the tree with git, but verify runs the checks "
                    f"before the build is committed, so it can never pass once the build "
                    f"changes that file. Check the content instead, for example by "
                    f"regenerating to a temp file and comparing it with `diff`.")
        return value


class BuildOutput(EnvelopeBase):
    changed_files: list[str] = Field(default_factory=list)
    commit_message: str = ""        # consumed by the git commit phase


class ScoutFinding(BaseModel):
    file: str
    note: str = ""


class ScoutOutput(EnvelopeBase):
    findings: list[ScoutFinding] = Field(default_factory=list)


class ReviewFinding(BaseModel):
    """One thing the request (or plan) asked for, and whether it is there."""

    requirement: str                # the ask, in the requester's words
    met: bool
    evidence: str = ""              # where it lives, or what is missing


class ReviewOutput(EnvelopeBase):
    """Confirmation that what was built is what was asked for — not a test run."""

    approved: bool = False
    findings: list[ReviewFinding] = Field(default_factory=list)
    blocking: list[str] = Field(default_factory=list)   # what must change before approval


class TrialAttempt(BaseModel):
    """One attempt as a trial's panel sees it: a label and a diff, nothing that names its roster."""

    label: str
    diff_path: str


class TrialAttempts(EnvelopeBase):
    """What a panel reviewer is handed: every attempt at the request, in its own order."""

    attempts: list[TrialAttempt] = Field(default_factory=list)


class PanelVerdict(BaseModel):
    """One panel reviewer's ruling on one attempt."""

    label: str
    approved: bool = False
    findings: list[ReviewFinding] = Field(default_factory=list)
    blocking: list[str] = Field(default_factory=list)


class PanelOutput(EnvelopeBase):
    """A trial panel reviewer's verdict on every attempt, and its ranking of them."""

    verdicts: list[PanelVerdict] = Field(default_factory=list)
    ranking: list[str] = Field(default_factory=list)    # labels, best first


class AxisFinding(BaseModel):
    """One finding on one review axis: standards, or spec."""

    where: str = ""                 # file:line, or the hunk
    problem: str
    source: str = ""                # the standard broken, the smell, or the spec line quoted
    blocking: bool = False          # a smell or a judgement call never is


class AxisReviewOutput(EnvelopeBase):
    """One axis of mattpocock/skills' two-axis code review, blind to the other."""

    findings: list[AxisFinding] = Field(default_factory=list)

    @property
    def blocking(self) -> list[AxisFinding]:
        return [f for f in self.findings if f.blocking]


class DocumentOutput(EnvelopeBase):
    """Where the write-up of a completed change landed."""

    document_path: str = ""         # the doc in the repo, e.g. app_docs/<adw_id>_<slug>.md
    documented_files: list[str] = Field(default_factory=list)
    commit_message: str = ""


# ── Deterministic quality blocks ─────────────────────────────────────────────

QualityArea = Literal["frontend", "backend", "plan"]
QualityOperation = Literal["lint", "format", "typecheck", "build", "check"]


class QualityCheckSpec(BaseModel):
    """One deterministic quality command."""

    name: str
    area: QualityArea
    operation: QualityOperation
    argv: list[str]
    timeout_seconds: int = 120


class QualityCheckResult(BaseModel):
    """Captured evidence from one quality command."""

    name: str
    area: QualityArea
    operation: QualityOperation
    command: str
    returncode: int
    passed: bool
    duration_seconds: float
    output_artifact: str
    # The tail of stdout+stderr, verbatim and unparsed. A failure has to travel
    # back to the builder as an envelope, and the builder cannot open a log file
    # it was never handed — so the evidence rides along. Deliberately raw: every
    # runner formats failures differently and a generic parser would be
    # confidently wrong. The full log is always at output_artifact.
    output_tail: str = ""

    @property
    def configured(self) -> bool:
        """False while the block still runs quality.py's placeholder echo."""
        return not (self.command.startswith("echo ") and "PLACEHOLDER " in self.command)


class QualityResult(BaseModel):
    """Aggregate result from a quality block: every check it ran, and the verdict."""

    passed: bool
    checks: list[QualityCheckResult] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)
    artifacts: list[str] = Field(default_factory=list)

    def tally(self) -> str:
        """"5/5", or "4/4 passed, 1 not configured (build)". A block still on
        quality.py's placeholder echo exits 0, so counting it as a pass would
        claim a check that never ran."""
        real = [c for c in self.checks if c.configured]
        line = f"{sum(c.passed for c in real)}/{len(real)}"
        idle = [c.name for c in self.checks if not c.configured]
        return f"{line} passed, {len(idle)} not configured ({', '.join(idle)})" if idle else line


# ── Change capture (git diff, deterministic) ─────────────────────────────────

class ChangeCapture(BaseModel):
    """Everything documentation.capture() needs. One object, never loose params."""

    base: str = "main"              # the ref the work is measured against
    max_diff_lines: int = 2000      # the diff artifact is truncated past this
    include_untracked: bool = True  # a brand-new file is part of the change
    exclude: list[str] = Field(default_factory=lambda: ["adws/", ".claude/skills/sssf/"])
                                    # SSSF's own files (git_helper.SSSF_PATHS): not the change


class BaseRef(BaseModel):
    """The commit a change is measured from, and why that one.

    `reason` is the line the trace shows. A diff is only as trustworthy as the
    thing it was taken against, so the ADW records that choice instead of
    leaving the reader to infer it.
    """

    ref: str                        # what was asked for: "main", or a pinned sha
    commit: str                     # the commit actually diffed against
    reason: str = ""

    @property
    def label(self) -> str:
        """Display form — a named ref as itself, a pinned raw sha shortened."""
        if len(self.ref) == 40 and all(c in "0123456789abcdef" for c in self.ref):
            return self.ref[:7]
        return self.ref


class ChangeSet(BaseModel):
    """What changed since the base commit — pure git facts, no judgement."""

    base: BaseRef
    files: list[str] = Field(default_factory=list)
    untracked: list[str] = Field(default_factory=list)
    insertions: int = 0
    deletions: int = 0
    stat: str = ""                  # `git diff --stat` output, verbatim
    diff_path: str = ""             # the full diff, written into context_handoff/
    truncated: bool = False

    @property
    def empty(self) -> bool:
        return not (self.files or self.untracked)


class ChangesOutput(EnvelopeBase):
    """A ChangeSet shaped as an envelope so an agent can be handed it directly.

    Same adapter idea as VerifyOutput: code computes the diff, the documenter
    consumes it through the one door every agent handoff uses.
    """

    base: str = ""                  # "<ref> @ <commit> — <reason>"
    changed_files: list[str] = Field(default_factory=list)
    insertions: int = 0
    deletions: int = 0
    stat: str = ""
    diff_path: str = ""             # read this for the full diff


class VerifyOutput(EnvelopeBase):
    """A deterministic result, shaped as an envelope so an agent can consume it.

    Agents hand each other typed envelopes; code blocks return QualityResult.
    This is the adapter, so a failing lint or test run flows back into the
    builder through exactly the same door a tester agent's report used to —
    the ADW script is the only thing that knows the difference.
    """

    passed: bool = False
    failures: list[str] = Field(default_factory=list)


# ── Agent calls ──────────────────────────────────────────────────────────────

class AgentCall(BaseModel):
    """One agent invocation: prompt in, typed envelope out, gates verified."""

    model_config = {"arbitrary_types_allowed": True}

    output_type: Type[EnvelopeBase]
    prompt: str
    previous: Optional[EnvelopeBase] = None
    gates: list[Callable] = Field(default_factory=list)   # gate(envelope, run) -> list[str]
    # Calls to one agent that name the same session share its context window.
    # "" = the agent's one session for the run. adw_tickets gives every ticket
    # its own, so each ticket starts fresh and its retries keep their context.
    session: str = ""
    # What SSSF's own verify phase found, for a reviewer: written by the chain's
    # code through plan_checks.verify_brief, never from an agent's envelope.
    # "" = no verify ran before this call, or it ran no configured check.
    host_verify: str = ""
    # For a builder call that a host verify follows: the commands verify will
    # run, written by the chain's code through plan_checks.builder_brief, never
    # from an envelope. "" = no slot, and the prompt keeps its baseline bytes.
    verify_next: str = ""


# ── Config ───────────────────────────────────────────────────────────────────

class Ticket(BaseModel):
    """One `issues/NN-<slug>.md` file from mattpocock/skills' `to-tickets`."""

    number: str                     # "02", from the file name
    slug: str                       # "02-api", the file name without .md
    path: str
    title: str
    blocked_by: list[str] = Field(default_factory=list)   # ticket numbers
    done: bool = False              # its Status line says done


class Feature(BaseModel):
    """A `.scratch/<feature>/` folder: the spec, and its tickets blockers first."""

    slug: str
    folder: str
    spec: str
    tickets: list[Ticket]

    @property
    def todo(self) -> list[Ticket]:
        return [t for t in self.tickets if not t.done]

