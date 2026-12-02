"""The check three scripts run first: refuse a Python below their own `requires-python`.

uv honours a `.python-version` below a script's `requires-python` with only a warning,
so the script then dies on a missing module. SSSF's own calls (recipes, shebangs) pass
`--python` from `uv python find --system ">=3.11"`, so on a machine whose only Python is older the
script refuses here; a hand-typed `uv run` still reads pin files. This runs under that too-old interpreter,
so it is stdlib-only, written in syntax Python 3.8 parses, and starts no program.
It reads at most 4096 bytes of a pin file and never prints any of its text.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

FLOOR = re.compile(r'^#\s*requires-python\s*=\s*"\s*>=\s*(\d+)\.(\d+)\s*"\s*$', re.M)
PIN = re.compile(r"(\d+)\.(\d+)(\.\d+)?")
READ_MAX = 4096


def floor_of(script: Path):
    """(major, minor) from the script's own `# requires-python = ">=X.Y"` line, else None."""
    try:
        text = Path(script).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    found = FLOOR.search(text)
    return (int(found.group(1)), int(found.group(2))) if found else None


def _pins(path: Path, running, first_only: bool) -> bool:
    try:
        with open(path, "rb") as handle:
            text = handle.read(READ_MAX).decode("utf-8", errors="replace")
    except OSError:
        return False
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        found = PIN.fullmatch(line)
        if found and (int(found.group(1)), int(found.group(2))) == tuple(running):
            return True
        if first_only:
            return False
    return False


def pin_file(start: Path, running):
    """The `.python-version` or `.python-versions` that pins `running`, in `start` or the
    nearest parent holding either one (where uv looks), else None."""
    start = Path(start)
    for folder in [start, *start.parents]:
        one, many = folder / ".python-version", folder / ".python-versions"
        if not (one.exists() or many.exists() or one.is_symlink() or many.is_symlink()):
            continue
        if _pins(one, running, True):
            return one
        if _pins(many, running, False):
            return many
        return None
    return None


def check(script: Path) -> None:
    """Return when the running Python meets the script's floor; else say why on stderr and exit 2."""
    floor = floor_of(script)
    running = tuple(sys.version_info[:2])
    if floor is None or running >= floor:
        return
    name = Path(script).name
    want, have = "%d.%d" % floor, "%d.%d" % running
    cwd = Path.cwd()
    pin = pin_file(cwd, running)
    if pin is not None:
        why = ", which %s pins. A pin there also sets the Python of SSSF's own scripts." % pin
    else:
        why = (". No .python-version or .python-versions in %s or a parent folder pins it, "
               "so it is the first Python of 3.11 or later that `uv python find --system` gives: install a newer one "
               "with `uv python install %s`." % (cwd, "%d.%d" % floor))
    print("%s needs Python %s or later, and uv gave it %s%s Remove it, and to give the VM %s set "
          'sandbox_python: "%s" in adws/adw_sssf_config/repo.yaml.' % (name, want, have, why, have, have),
          file=sys.stderr)
    raise SystemExit(2)
