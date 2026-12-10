#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
# /// script
# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]
# ///
"""ADW Simple SDLC — plan, build, test, review, document, committing as it goes.

Usage:
    sh adws/sssf_run.sh adws/adw_simple_sdlc.py "<prompt or path/to/prompt.md>" [--config adws/adw_sssf_config/sssf.config.yaml] [--adw-id a1b2c3d4] [--worktree] [--sandbox vercel|e2b|openshell|none]

Phases: engineer(request) -> planner -> git(commit_plan)
        -> builder -> code(verify) [-> builder(fix) -> code(verify) ... bounded]
           (still red after the last verify: the run ends here, with no review)
        -> reviewer [-> builder(revise) -> reviewer ... bounded]
        -> code(reverify, only if a revision changed code)
        -> git(commit_build) -> code(changes: sandbox.verify_done first)
        -> documenter -> git(commit_docs)

Three commits, three work products, three authors. The plan, the code, and the
write-up each land in their own commit, and each commit message is the words of
the agent that produced it — `commit_message` on PlanOutput describes the spec,
on BuildOutput the code, on DocumentOutput the write-up. No agent's sentence is
ever reused for another agent's diff. Under a VM the code commit is held to the
tree the last green verify round passed; the docs commit is not (verify did not
check it, and it is held to the documenter's `writes`), so `changes` begins with
`sandbox.verify_done()`, which ends that binding.

Testing is CODE, not an agent. `bun test` is a command, not a judgement call:
an agent rediscovering it every run costs a million tokens to learn what a
subprocess already knows. Failures travel back to the builder as an envelope,
so the repair loop is unchanged — only the runner became free and repeatable.

Verify runs EVERY block in quality.py (test, lint, format, typecheck, build),
not the suite alone. The chain should check what CI checks before anything
is committed; a block a repo never wired up is a placeholder that passes.

Two different questions still get asked, in order. The suite asks "does it
run"; the reviewer asks "is this what was asked for", against `plan.md` — and
neither can answer the other's. A revision that closes a review finding
re-enters the suite, so the tree that gets committed is the tree that was both
tested and approved. The reviewer does not run the suite, so the chain writes
the latest green verify's checks into its brief as `host_verify`; a test the
agent's sandbox denied is judged by that result, and by `reverify` after a
revision. The builder is told, in a slot code writes once before its first call
(`verify_next`), which commands verify will run after it and that a test the
sandbox denied on a file the test itself made is not its to fix: verify runs
them outside the sandbox and decides.

The code commit lands after verification, not straight after the build: fixes
and revisions are part of the same work product, and red code has no business
on the branch. A run that fails verification therefore leaves the plan
committed and the working tree dirty — the spec is a real artifact either way,
and the unfinished code stays where the engineer can see it.

The documenter measures against the commit this run STARTED from, not against
`main`, because by then the run has moved `main` itself. That baseline is
pinned before the first commit phase and printed in the request phase.
"""

import sys  # SSSF path header: stays above every other import (tests/test_script_path.py).
if __name__ == "__main__":
    if not sys.flags.safe_path:
        sys.path.pop(0)                      # started without sssf_run.sh: Python put this folder first
    import os
    os.environ.pop("PYTHONSAFEPATH", None)   # sssf_run.sh set it for this process only
    _sssf_file = os.path.join(os.path.dirname(os.path.realpath(__file__)), "adw_modules", "_source_only.py")
    try:                                     # adws/ is never on sys.path: adw_modules loads from .py source only
        with open(_sssf_file, "rb") as _sssf_source:
            _sssf_code = compile(_sssf_source.read(), _sssf_file, "exec")
    except OSError as _sssf_error:
        sys.exit(f"SSSF: can't read {_sssf_file} ({_sssf_error.strerror}), so adw_modules can't load. Restore it with git, or run `just sssf-update`.")
    exec(_sssf_code, {"__name__": "__sssf_source_only__", "__file__": _sssf_file})

import argparse
import sys

from adw_modules import agents, changes, gates, git_helper, plan_checks, quality, sandbox, session, utils
from adw_modules.data_types import (AgentCall, BuildOutput, ChangeCapture,
                                    DocumentOutput, PhaseParams, PlanOutput,
                                    ReviewOutput)

REQUIRED_AGENTS = ["planner", "builder", "reviewer", "documenter"]
MAX_FIX_LOOPS = 3
MAX_REVISION_LOOPS = 2

DOCUMENT_NOTES = ("Read diff_path in full before writing. Document only what the "
                  "diff shows, then copy the write-up into app_docs/ as your task "
                  "describes.")


def main(prompt: str, config: str = "adws/adw_sssf_config/sssf.config.yaml", adw_id: str | None = None,
         worktree: bool = False, sandbox_name: str | None = None) -> int:
    cfg = agents.load_config(config)
    agents.validate(cfg, REQUIRED_AGENTS)
    run = session.ensure(cfg, adw_id, use_worktree=worktree, sandbox_name=sandbox_name,
                         repo_sandbox=True)
    baseline = git_helper.rev("HEAD")     # pinned before this run commits anything

    def commit(ph, envelope, only: list[str] | None = None) -> None:
        """Commit what the preceding phase produced, in that agent's own words."""
        message = envelope.commit_message or f"sssf({run.adw_id}): {envelope.summary}"
        ph.log(sha=git_helper.commit_all(message, only, run=run), message=message)

    def record(ph, result) -> None:
        """Log a deterministic block's verdict — the same shape every ADW uses."""
        ph.log(passed=result.passed, checks=result.tally(),
               artifacts=", ".join(result.artifacts))

    with run.phase(PhaseParams(name="request", kind="engineer", owner=run.engineer,
                               description="Capture the incoming ask")) as ph:
        ph.log(input=prompt, baseline=git_helper.short_sha(baseline))

    with run.phase(PhaseParams(name="plan", kind="agent", owner="planner", retries=1,
                               description="Turn the request into an implementable plan")) as ph:
        plan = ph.call(AgentCall(output_type=PlanOutput, prompt=prompt,
                                 gates=gates.PLAN))

    with run.phase(PhaseParams(name="commit_plan", kind="code", owner="git",
                               description="Put the spec on record before any code exists to blur it")) as ph:
        # Only what the planner may write. A resumed run can find the failed
        # attempt's code in the tree, and that belongs in the code commit, after
        # verify and review (agentsh run 3c724f0e).
        planner = next((a for a in cfg.agents if a.name == "planner"), None)
        commit(ph, plan, planner.writes if planner else None)

    # Once per run, before any builder call, so the dry run never sees a tree a builder touched.
    verify_next = plan_checks.builder_brief(run, plan)

    with run.phase(PhaseParams(name="build", kind="agent", owner="builder", retries=1,
                               description="Implement the plan exactly")) as ph:
        build = ph.call(AgentCall(output_type=BuildOutput, prompt=prompt, previous=plan,
                                  verify_next=verify_next,
                                  gates=[gates.diff_matches_claims]))
    # The first build describes the whole change. A fix or a revision reports
    # only its own repair, so its message must never name the code commit.
    built = build

    test = None
    verified_by = ""
    for i in range(1, MAX_FIX_LOOPS + 1):
        with run.phase(PhaseParams(name=f"verify_{i}", kind="code", owner="quality",
                                   description="Run the suite and every quality check — known "
                                               "commands, so code runs them and no agent has "
                                               "to rediscover them")) as ph:
            test = plan_checks.verify(run, plan)
            record(ph, test)
            verified_by = f"verify_{i}"

        if test.passed:
            break
        if i == MAX_FIX_LOOPS:
            break                           # a fix after the last check is never checked

        with run.phase(PhaseParams(name=f"fix_{i}", kind="agent", owner="builder", retries=1,
                                   description="Repair what the checks reported, from their "
                                               "verbatim output")) as ph:
            build = ph.call(AgentCall(output_type=BuildOutput, prompt=prompt,
                                      previous=quality.as_envelope(test, "checks"),
                                      verify_next=verify_next,
                                      gates=[gates.diff_matches_claims]))

    # Code that never went green is never committed, so a review of it would
    # spend reviewer calls on work the run throws away. The plan commit stands.
    if test is None or not test.passed:
        return run.finish(accepted=False,
                          reason=f"the checks still failed after {MAX_FIX_LOOPS - 1} fix attempt(s)")

    review = None
    revised = False
    for i in range(1, MAX_REVISION_LOOPS + 1):
        with run.phase(PhaseParams(name=f"review_{i}", kind="agent", owner="reviewer",
                                   description="Confirm the build matches the plan")) as ph:
            review = ph.call(AgentCall(output_type=ReviewOutput, prompt=prompt, previous=build,
                                       host_verify=plan_checks.verify_brief(test, verified_by, revised),
                                       gates=[gates.artifacts_exist, gates.verdict_consistent]))

        if review.approved or i == MAX_REVISION_LOOPS:
            break

        with run.phase(PhaseParams(name=f"revise_{i}", kind="agent", owner="builder", retries=1,
                                   description="Close the reviewer's blocking findings")) as ph:
            build = ph.call(AgentCall(output_type=BuildOutput, prompt=prompt, previous=review,
                                      verify_next=verify_next,
                                      gates=[gates.diff_matches_claims]))
            revised = True

    # A revision edited code after the checks last ran, so the green light is
    # stale. Re-run them rather than commit on a result that predates the change.
    if revised and review is not None and review.approved:
        with run.phase(PhaseParams(name="reverify", kind="code", owner="quality",
                                   description="Re-run every check — the revision changed code "
                                               "after the last green result")) as ph:
            test = plan_checks.verify(run, plan)
            record(ph, test)

    # A rejected review, or a revision that broke the checks, stops the chain here: the code stays
    # uncommitted and nothing is documented, because there is nothing worth
    # describing yet. The plan commit stands — it is a record of what was asked.
    verified = (test is not None and test.passed
                and review is not None and review.approved)
    if verified:
        with run.phase(PhaseParams(name="commit_build", kind="code", owner="git",
                                   description="Land the code only now: green suite, approved review")) as ph:
            commit(ph, built)

        with run.phase(PhaseParams(name="changes", kind="code", owner="git",
                                   description="Diff the whole run against its pinned baseline, for the documenter")) as ph:
            sandbox.verify_done()     # the docs commit is not the tree verify checked
            changeset = changes.capture(run, ChangeCapture(base=baseline))
            ph.log(base=f"{changeset.base.label} @ {changeset.base.commit[:7]}",
                   reason=changeset.base.reason,
                   files=len(changeset.files) + len(changeset.untracked),
                   lines=f"+{changeset.insertions} -{changeset.deletions}",
                   diff=changeset.diff_path)
            if changeset.empty:
                raise RuntimeError(
                    f"nothing changed since {changeset.base.label} "
                    f"({changeset.base.reason}) — there is nothing to document.")

        with run.phase(PhaseParams(name="document", kind="agent", owner="documenter", retries=1,
                                   description="Write up the completed change")) as ph:
            document = ph.call(AgentCall(output_type=DocumentOutput, prompt=prompt,
                                         previous=changes.as_envelope(changeset, DOCUMENT_NOTES),
                                         gates=[gates.artifacts_exist, gates.files_non_empty]))

        with run.phase(PhaseParams(name="commit_docs", kind="code", owner="git",
                                   description="Ship the write-up in its own commit, beside the code it describes")) as ph:
            commit(ph, document)

    return run.finish(accepted=verified,
                      reason="the suite or the review never came back clean")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="inline text or a path to a prompt file")
    parser.add_argument("--config", default="adws/adw_sssf_config/sssf.config.yaml")
    parser.add_argument("--adw-id", default=None, help="join or pin an existing session")
    parser.add_argument("--worktree", action="store_true",
                        help="work on branch sssf/<adw_id> in its own worktree; `just merge <adw_id>` lands it")
    parser.add_argument("--sandbox", choices=["vercel", "e2b", "openshell", "none"], default=None,
                        help="do the run's work in a remote VM, which implies --worktree, or on "
                             "this machine with none; repo.yaml's `sandbox` when left out")
    args = parser.parse_args()
    sys.exit(main(utils.resolve_prompt(args.prompt), args.config, args.adw_id, args.worktree,
                  args.sandbox))
