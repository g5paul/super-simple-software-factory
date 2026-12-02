#!/usr/bin/env -S sh -c 'exec uv run --no-config --python "$(uv python find --no-config --no-project --system)" "$0" "$@"'
# /// script
# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]
# ///
"""ADW Quality — lint, typecheck, and build the project.

Usage:
    uv run adws/adw_quality.py "<reason for the quality run>" [--config adws/adw_sssf_config/sssf.config.yaml] [--adw-id a1b2c3d4]

Phases: engineer(request) -> code(quality)

Under `host_agents: false` in repo.yaml it refuses in a run's worktree, on a run's branch
(`sssf/...`, or a detached HEAD at a commit only run branches hold) and with `--adw-id` naming a
worktree run that worked on this machine: the checks would run an agent's code on this machine
(session.host_checks). `--adw-id` naming a VM run reruns the checks in a new VM of that run. That
recheck records its own result (`quality_recheck` in the trace), leaves the run's status as it was,
and is refused while the run (worktree or not) or another recheck of it is still going.
`just merge` and `just rebase` refuse while the recheck runs. An `--adw-id` whose run starts
while this launch is starting is refused: run it again.

Under a VM the verified-tree binding is not ended, so `close()` refuses any commit that isn't the verified tree.
"""

import argparse
import sys

from adw_modules import agents, plan_checks, session, utils
from adw_modules.data_types import PhaseParams

REQUIRED_AGENTS: list[str] = []


def main(prompt: str, config: str = "adws/adw_sssf_config/sssf.config.yaml", adw_id: str | None = None) -> int:
    cfg = agents.load_config(config)
    agents.validate(cfg, REQUIRED_AGENTS)
    run = session.ensure(cfg, adw_id, agentless=True)

    with run.phase(PhaseParams(name="request", kind="engineer", owner=run.engineer,
                               description="Capture why quality verification was requested")) as ph:
        ph.log(input=prompt)

    with run.phase(PhaseParams(name="quality", kind="code", owner="quality",
                               description="Run the deterministic quality blocks")) as ph:
        result = plan_checks.verify(run, None)
        ph.log(passed=result.passed, checks=result.tally(),
               artifacts=", ".join(result.artifacts))
        if not result.passed:
            raise RuntimeError("quality failed: " + "; ".join(result.failures))

    return run.finish()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", help="inline text or a path to a prompt file")
    parser.add_argument("--config", default="adws/adw_sssf_config/sssf.config.yaml")
    parser.add_argument("--adw-id", default=None, help="recheck an existing run (its status is left alone), or pin a new session's id")
    args = parser.parse_args()
    sys.exit(main(utils.resolve_prompt(args.prompt), args.config, args.adw_id))
