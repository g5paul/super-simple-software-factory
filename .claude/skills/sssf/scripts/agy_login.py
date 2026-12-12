#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
# /// script
# dependencies = ["pydantic", "python-dotenv", "pyyaml", "rich"]
# ///
"""Signs agy in, with the driver's own profile and environment.

Usage: just agy-login

It writes the profile's settings the way a run does (telemetry off), then runs
`<pinned binary> acp --login` in your terminal, outside agentsh, with HOME = the profile, so the
sign-in lands at ~/.sssf/agy/.gemini/antigravity-cli/antigravity-oauth-token (a file, not the OS
keyring). The link it prints opens in any browser. Sign in while no run is going. SSSF never opens the
sign-in file: it only looks at it with lstat. It refuses inside a run (SSSF_ADW_ID set).
"""

import os
import subprocess
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import agent_agy, agy_guard, guard_env  # noqa: E402


def main(argv: list[str]) -> int:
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
    env = agent_agy.profile_env(guard_env.operator_env(), profile)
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
