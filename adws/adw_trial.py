#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
# /// script
# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]
# ///
"""ADW Trial — one request, several rosters, the best one merged.

Usage:
    sh adws/sssf_run.sh adws/adw_trial.py start [--sandbox vercel|e2b|openshell|none] "<prompt or path/to/prompt.md>" <roster> <roster> [...]
    sh adws/sssf_run.sh adws/adw_trial.py review <trial>
    sh adws/sssf_run.sh adws/adw_trial.py show <trial>
    sh adws/sssf_run.sh adws/adw_trial.py merge <trial> <adw_id> [--ff-only]
    sh adws/sssf_run.sh adws/adw_trial.py discard <trial>

start: one adw_simple_sdlc worktree run per roster, from the same commit. A
roster is `main` (adws/adw_sssf_config/sssf.config.yaml) or the <name> of
adws/adw_sssf_config/sssf.config.<name>.yaml; the same one twice is allowed.
Every roster must be signed in and every attempt must have a worktree slot,
or nothing starts. With --sandbox vercel, e2b or openshell, each attempt works in its
own remote VM; repo.yaml's `sandbox:` is the default. Once all have ended, the panel reviews them and the
scorecard prints.
Under `host_agents: false` in repo.yaml no trial starts: the panel's reviewers work on this machine.
review: run the panel again, for a trial whose `start` died or whose panel failed.
show: the scorecard, at any point.
merge: land the engineer's pick like `just merge`, then discard the other attempts.
discard: drop every attempt's branch. The traces stay.

Design: docs/designs/trials.md in the SSSF repo.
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

from adw_modules import repo_settings, trial, utils, worktree


def main(args: argparse.Namespace) -> int:
    # `just trial ... > trial.log` runs for minutes; each line should reach the log as it prints.
    sys.stdout.reconfigure(line_buffering=True)
    try:
        if args.action == "start":
            trial.start(utils.resolve_prompt(args.prompt), args.rosters, asked=args.sandbox)
            return 0
        if args.action == "review":
            return trial.review(args.trial)
        if args.action == "show":
            print(trial.show(args.trial))
            return 0
        if args.action == "merge":
            ff_only = args.ff_only or repo_settings.merge_ff_only(worktree.main_checkout())
            print(trial.merge(args.trial, args.adw_id, ff_only))
            return 0
        print(trial.discard(args.trial))
        return 0
    except (trial.TrialError, worktree.WorktreeError) as error:
        print(f"trial {args.action}: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest="action", required=True)
    start = actions.add_parser("start", help="launch one attempt per roster")
    start.add_argument("prompt", help="inline text or a path to a prompt file")
    start.add_argument("rosters", nargs="+", help="main, or the <name> of sssf.config.<name>.yaml")
    start.add_argument("--sandbox", choices=["vercel", "e2b", "openshell", "none"], default=None,
                       help="run every attempt in its own remote VM; none keeps them on this "
                            "machine. Default: repo.yaml's sandbox")
    for name in ("review", "show", "discard"):
        actions.add_parser(name).add_argument("trial")
    land = actions.add_parser("merge", help="land one attempt and drop the rest")
    land.add_argument("trial")
    land.add_argument("adw_id")
    land.add_argument("--ff-only", action="store_true",
                      help="refuse a merge commit; repo.yaml's `merge: ff_only` turns it on too")
    sys.exit(main(parser.parse_args()))
