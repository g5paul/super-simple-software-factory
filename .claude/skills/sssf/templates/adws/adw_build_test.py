#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
# /// script
# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]
# ///
"""ADW Build Test — implement, then verify; failures flow back into the builder.

Usage:
    sh adws/sssf_run.sh adws/adw_build_test.py "<prompt or path/to/prompt.md>" [--config adws/adw_sssf_config/sssf.config.yaml] [--adw-id a1b2c3d4] [--worktree] [--sandbox vercel|e2b|openshell|none]

Phases: engineer(request) -> builder -> code(test) [-> builder(fix) -> code(test) ... bounded]
        [-> code(commit), in a worktree run with a green suite]

Under a VM the verified-tree binding is not ended, so `close()` refuses any commit that isn't the verified tree.

Testing is CODE. The suite's command is written down in adw_modules/quality.py,
so running it needs no judgement — only repairing it does. Failures reach the
builder as an envelope through `quality.as_envelope`, which is the same door an
agent's report came through, so the repair loop is unchanged.

The builder is told, in a slot code writes once before its first call
(`verify_next`), which command the suite runs after it and that a test the
sandbox denied on a file the test itself made is not its to fix: the suite runs
outside the sandbox and decides.

A failing suite does NOT fail its phase: the runner did its job, the code is
what failed. It fails the run, checked at the end, after the bounded fix loop
has had its chances.

In a worktree run (--worktree, or --sandbox), green work is committed, since
`just merge` lands only the branch's commits. A run on the current branch
leaves its work uncommitted, as it always has.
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

from adw_modules import agents, gates, git_helper, plan_checks, quality, session, utils
from adw_modules.worktree import in_run_worktree
from adw_modules.data_types import AgentCall, BuildOutput, PhaseParams

REQUIRED_AGENTS = ["builder"]
MAX_FIX_LOOPS = 3


def main(prompt: str, config: str = "adws/adw_sssf_config/sssf.config.yaml", adw_id: str | None = None,
         worktree: bool = False, sandbox_name: str | None = None) -> int:
    cfg = agents.load_config(config)
    agents.validate(cfg, REQUIRED_AGENTS)
    run = session.ensure(cfg, adw_id, use_worktree=worktree, sandbox_name=sandbox_name,
                         repo_sandbox=True)

    def record(ph, result) -> None:
        ph.log(passed=result.passed, checks=result.tally(),
               artifacts=", ".join(result.artifacts))

    with run.phase(PhaseParams(name="request", kind="engineer", owner=run.engineer,
                               description="Capture the incoming ask")) as ph:
        ph.log(input=prompt)

    # Once per run, before any builder call: the command verify will run after it.
    verify_next = plan_checks.builder_brief(run, None, base=quality.run_tests)

    with run.phase(PhaseParams(name="build", kind="agent", owner="builder", retries=1,
                               description="Implement the request")) as ph:
        built = previous = ph.call(AgentCall(output_type=BuildOutput, prompt=prompt,
                                             verify_next=verify_next,
                                             gates=[gates.diff_matches_claims]))

    test = None
    for i in range(1, MAX_FIX_LOOPS + 1):
        with run.phase(PhaseParams(name=f"test_{i}", kind="code", owner="quality",
                                   description="Run the suite — a known command, so code runs "
                                               "it and no agent has to rediscover it")) as ph:
            test = plan_checks.verify(run, None, base=quality.run_tests)
            record(ph, test)

        if test.passed:
            break
        if i == MAX_FIX_LOOPS:
            break                           # a fix after the last test is never checked

        with run.phase(PhaseParams(name=f"fix_{i}", kind="agent", owner="builder", retries=1,
                                   description="Repair what the suite reported, from its "
                                               "verbatim output")) as ph:
            previous = ph.call(AgentCall(output_type=BuildOutput, prompt=prompt,
                                         previous=quality.as_envelope(test, "tests"),
                                         verify_next=verify_next,
                                         gates=[gates.diff_matches_claims]))

    if test is not None and test.passed and in_run_worktree():
        with run.phase(PhaseParams(name="commit", kind="code", owner="git",
                                   description="Commit the green work to the run's branch, "
                                               "which is all `just merge` lands")) as ph:
            message = built.commit_message or f"sssf({run.adw_id}): {built.summary}"
            ph.log(sha=git_helper.commit_all(message, run=run), message=message)

    return run.finish(accepted=test is not None and test.passed,
                      reason=f"the suite still failed after {MAX_FIX_LOOPS - 1} fix attempt(s)")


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
