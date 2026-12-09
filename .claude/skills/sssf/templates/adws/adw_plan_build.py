#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
# /// script
# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]
# ///
"""ADW Plan Build — two-agent chain: planner -> envelope -> builder.

Usage:
    sh adws/sssf_run.sh adws/adw_plan_build.py "<prompt or path/to/prompt.md>" [--config adws/adw_sssf_config/sssf.config.yaml] [--adw-id a1b2c3d4]

Phases: engineer(request) -> planner -> builder -> git(commit)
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

from adw_modules import agents, gates, git_helper, session, utils
from adw_modules.data_types import AgentCall, BuildOutput, PhaseParams, PlanOutput

REQUIRED_AGENTS = ["planner", "builder"]


def main(prompt: str, config: str = "adws/adw_sssf_config/sssf.config.yaml", adw_id: str | None = None) -> int:
    cfg = agents.load_config(config)
    agents.validate(cfg, REQUIRED_AGENTS)
    run = session.ensure(cfg, adw_id)

    with run.phase(PhaseParams(name="request", kind="engineer", owner=run.engineer,
                               description="Capture the incoming ask")) as ph:
        ph.log(input=prompt)

    with run.phase(PhaseParams(name="plan", kind="agent", owner="planner", retries=1,
                               description="Turn the request into an implementable plan")) as ph:
        plan = ph.call(AgentCall(output_type=PlanOutput, prompt=prompt,
                                 gates=gates.PLAN))

    with run.phase(PhaseParams(name="build", kind="agent", owner="builder", retries=1,
                               description="Implement the plan exactly")) as ph:
        build = ph.call(AgentCall(output_type=BuildOutput, prompt=prompt, previous=plan,
                                  gates=[gates.diff_matches_claims]))

    with run.phase(PhaseParams(name="commit", kind="code", owner="git",
                               description="Land the builder's changes, using the message it wrote")) as ph:
        message = build.commit_message or f"sssf({run.adw_id}): {build.summary}"
        ph.log(sha=git_helper.commit_all(message, run=run), message=message)

    return run.finish()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="inline text or a path to a prompt file")
    parser.add_argument("--config", default="adws/adw_sssf_config/sssf.config.yaml")
    parser.add_argument("--adw-id", default=None, help="join or pin an existing session")
    args = parser.parse_args()
    sys.exit(main(utils.resolve_prompt(args.prompt), args.config, args.adw_id))
