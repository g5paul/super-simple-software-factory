#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
# /// script
# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]
# ///
"""Stop a run by adw_id: the chain first, then its coding agents.

Usage:
    sh adws/sssf_run.sh adws/adw_kill.py <adw_id> [--config adws/adw_sssf_config/sssf.config.yaml]

Each pid is checked against what the trace recorded before it is signalled,
because pids get reused. The run ends `fail`. A worktree run keeps its branch
and folder; `just discard <adw_id>` removes them.
"""

import sys  # SSSF path header: stays above every other import (tests/test_script_path.py).
if __name__ == "__main__":
    if not sys.flags.safe_path:
        sys.path.pop(0)                      # started without sssf_run.sh: Python put this folder first
    import os
    os.environ.pop("PYTHONSAFEPATH", None)   # sssf_run.sh set it for this process only
    import importlib.util                    # adws/ is never on sys.path: adw_modules loads by its path
    _sssf_dir = os.path.join(os.path.dirname(os.path.realpath(__file__)), "adw_modules")
    _sssf_spec = importlib.util.spec_from_file_location(
        "adw_modules", os.path.join(_sssf_dir, "__init__.py"), submodule_search_locations=[_sssf_dir])
    sys.modules["adw_modules"] = importlib.util.module_from_spec(_sssf_spec)
    _sssf_spec.loader.exec_module(sys.modules["adw_modules"])

import argparse
import sys

from adw_modules import agents, kill, worktree


def main(adw_id: str, config: str) -> int:
    cfg = agents.load_config(config)
    worktree.anchor(cfg, worktree.main_checkout())
    report = kill.kill(cfg.observability.db, adw_id)
    for line in report:
        print(line)
    return 1 if any("NOT stopped" in line or "still running" in line for line in report) else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("adw_id")
    parser.add_argument("--config", default="adws/adw_sssf_config/sssf.config.yaml")
    args = parser.parse_args()
    sys.exit(main(args.adw_id, args.config))
