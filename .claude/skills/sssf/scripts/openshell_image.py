# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml", "python-dotenv", "pydantic", "rich"]
# ///
"""Build SSSF's OpenShell sandbox image with Podman, which `--sandbox openshell`
makes each sandbox from: `localhost/sssf-openshell:<hash>`.

The image is per machine and per repo layout. It bakes in the folder the repo
and its worktrees share, owned by the sandbox user, and the Python (`sandbox_python`
when repo.yaml sets it, else the Python uv picks in the repo), so the tag's hash
covers both. `just openshell-setup` runs this. It refuses under a Python below its
`requires-python`, naming the pin file that caused it.

    sh adws/sssf_run.sh <skill>/scripts/openshell_image.py [--repo .] [--print | --tag]

--tag writes only the image tag and a newline, and runs no Podman: the form for
scripts. --print writes the tag on its first line, then the Containerfile, for a
person to read, and runs no Podman. Without either it builds the image, and
refuses while SSSF_ADW_ID is set, as `just openshell-setup` does.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import script_python  # noqa: E402

script_python.check(Path(__file__))

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "templates" / "adws"))

from adw_modules import sandbox_openshell as openshell  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--repo", default=".", help="the repo to size the image for (default: .)")
    only = parser.add_mutually_exclusive_group()
    only.add_argument("--print", action="store_true", dest="show",
                      help="write the tag, then the Containerfile, for reading; runs no Podman")
    only.add_argument("--tag", action="store_true",
                      help="write only the tag and a newline, for scripts; runs no Podman")
    args = parser.parse_args()
    if os.environ.get("SSSF_ADW_ID") and not (args.show or args.tag):
        print("Refusing: building the OpenShell image is the engineer's to run, "
              "outside an SSSF run (SSSF_ADW_ID is set). --print and --tag still work.",
              file=sys.stderr)
        return 1
    try:
        folder = openshell.folder_for(Path(args.repo).resolve())
        python = openshell.image_python(Path(args.repo).resolve())
    except (ValueError, subprocess.SubprocessError, OSError) as error:
        print(f"openshell_image: {error}", file=sys.stderr)
        return 2
    tag, text = openshell.image_tag(folder, python), openshell.containerfile(folder, python)
    if args.tag:
        print(tag)
        return 0
    if args.show:
        print(tag)
        print(text)
        return 0
    with tempfile.TemporaryDirectory() as empty:
        code = subprocess.run(["podman", "build", "-t", tag, "-f", "-", empty],
                              input=text.encode()).returncode
    if code == 0:
        print(tag)
    return code


if __name__ == "__main__":
    sys.exit(main())
