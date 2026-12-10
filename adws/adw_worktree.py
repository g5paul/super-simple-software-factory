#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
# /// script
# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]
# ///
"""Land or drop a worktree run: the merge step for chains started with --worktree.

Usage:
    sh adws/sssf_run.sh adws/adw_worktree.py merge <adw_id> [--ff-only] [--config adws/adw_sssf_config/sssf.config.yaml]
    sh adws/sssf_run.sh adws/adw_worktree.py discard <adw_id> [--config ...]
    sh adws/sssf_run.sh adws/adw_worktree.py rebase <adw_id> [--config ...]

merge: only a successful run. Fast-forward when it can, a merge commit when the
launch branch moved on, never a rebase. A conflict aborts and keeps the branch.
It refuses a worktree with uncommitted changes, which the merge would lose.
--ff-only refuses a merge commit, for a repo that keeps a linear history. So
does `merge: ff_only` in adws/adw_sssf_config/repo.yaml, unless this machine's
.env sets SSSF_MERGE_FF_ONLY=0.
discard: removes the run's worktree and branch, whatever state they are in, and
says how many uncommitted files went with them.
rebase: only when the engineer asks, for a fast-forward-only repo. Moves a
successful run's branch onto the launch branch's tip and reruns adw_quality in
its worktree. A conflict or a failed check puts the branch back as it was.
Refused under `host_agents: false` in repo.yaml: it would run the run's code on this machine.

None of them pushes. Run them in the main checkout, on the run's launch branch.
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

from adw_modules import agents, repo_settings, worktree


def main(action: str, adw_id: str, config: str, ff_only: bool = False) -> int:
    cfg = agents.load_config(config)
    try:
        done = (worktree.merge(cfg, adw_id, ff_only) if action == "merge"
                else worktree.rebase(cfg, adw_id) if action == "rebase"
                else worktree.discard(cfg, adw_id))
    except worktree.WorktreeError as error:
        print(f"{action} {adw_id}: {error}", file=sys.stderr)
        return 1
    print(done)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["merge", "discard", "rebase"])
    parser.add_argument("adw_id")
    parser.add_argument("--config", default="adws/adw_sssf_config/sssf.config.yaml")
    parser.add_argument("--ff-only", action="store_true",
                        help="refuse a merge commit; repo.yaml's `merge: ff_only` turns it on too")
    args = parser.parse_args()
    ff_only = args.ff_only or repo_settings.merge_ff_only(worktree.main_checkout())
    sys.exit(main(args.action, args.adw_id, args.config, ff_only))
