#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
# /// script
# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]
# ///
"""Signs agy in, with the driver's own profile and environment.

Usage: just agy-login [HUB]   (the recipe runs this hub copy with --repo <project's main checkout>)

The recipe runs the hub's copy, never the project's: a script in the project tree would load a planted
`yaml.pyc` from `templates/adws/`. The binary gets the driver's environment (`agent_agy.agy_env`): no `.env`
key of the hub or the project reaches it, apart from `SSSF_*` and `OBS_*`. It writes the profile's settings the way a run does (telemetry off), then runs
`<pinned binary> acp --login` in your terminal, outside agentsh, with HOME = the profile, so the
sign-in lands at ~/.sssf/agy/.gemini/antigravity-cli/antigravity-oauth-token (a file, not the OS
keyring). The link it prints opens in any browser. Sign in while no run is going. SSSF never opens the
sign-in file: it only looks at it with lstat. It refuses inside a run (SSSF_ADW_ID set).
"""

import argparse
import os
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from dotenv import dotenv_values  # noqa: E402

from adw_modules import agent_agy, agy_guard, guard_env  # noqa: E402


def project_env_names(repo: Path) -> set[str]:
    """The names in <repo>/.env, minus the ones the driver keeps (SSSF_*, OBS_*). A missing file gives none;
    an unreadable one raises OSError."""
    names = dotenv_values(Path(repo) / ".env")      # a missing file gives {}
    return {name for name in names if not name.startswith(guard_env.AGENT_PREFIXES)}


def inside_refusal(script: Path, repo: Path, recipe: str) -> str:
    """A refusal text when `script` lies inside `repo`, else ''."""
    root = Path(repo).resolve()
    if Path(script).resolve().is_relative_to(root):
        return (f"this script is inside {root}; run the hub's copy: "
                f"just {recipe} <hub> from the project, or uv run --directory <hub> "
                f".claude/skills/sssf/scripts/{Path(script).name} --repo <project>")
    return ""


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="agy-login")
    parser.add_argument("--repo", required=True, help="the project's main checkout")
    args = parser.parse_args(argv)
    text = inside_refusal(Path(__file__), Path(args.repo), "agy-login")
    if text:
        print(f"Refusing: {text}", file=sys.stderr)
        return 1
    try:
        names = project_env_names(Path(args.repo))
    except OSError as error:
        print(f"Refusing: can't read {Path(args.repo) / '.env'}: {error}", file=sys.stderr)
        return 1
    for name in names:
        os.environ.pop(name, None)
    if os.environ.get("SSSF_ADW_ID"):
        print("Refusing: agy-login is the engineer's to run, outside an SSSF run (SSSF_ADW_ID is set).",
              file=sys.stderr)
        return 1
    try:
        agent_agy.check_install()
    except agent_agy.AgyNotInstalled as error:
        print(f"Refusing: {error}", file=sys.stderr)
        return 1
    except agent_agy.AgyNotSignedIn:
        pass
    try:
        hook = agy_guard.install_hook()
        agy_guard.check_hook(hook)
        profile = agy_guard.profile()
        agy_guard.write_profile(profile, hook, agy_guard.calls_root())
    except agy_guard.AgyGuardError as error:
        print(f"Refusing: {error}", file=sys.stderr)
        return 1
    env = agent_agy.agy_env(guard_env.operator_env(), profile)
    cmd = [agy_guard.binary_path(), "acp", "--login"]
    print(f"running {' '.join(cmd)} with HOME={profile}; the sign-in link it prints opens in any browser")
    sys.stdout.flush()
    try:
        done = subprocess.run(cmd, env=env, cwd=profile)
    except OSError as error:
        print(f"agy didn't start: {error}", file=sys.stderr)
        return 1
    if done.returncode != 0:
        print(f"agy exited {done.returncode}", file=sys.stderr)
        return 1
    try:
        agent_agy.check_install()
    except (agent_agy.AgyNotInstalled, agent_agy.AgyNotSignedIn) as error:
        print(str(error), file=sys.stderr)
        return 1
    print(f"signed in: {agy_guard.sign_in_path(profile)}")
    print("next: `just agy-smoke`")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
