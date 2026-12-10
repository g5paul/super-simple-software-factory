"""Small shared helpers. Anything bigger belongs in its own module.

`AGENT_KEYS`, `AGENT_PREFIXES`, `DOTENV_KEYS`, `agent_env`, `mark_agent` and `operator_env`
are re-exports from `guard_env.py`, and `GIT_NO_PROGRAMS` from `guard_run.py`: guard code,
where the verdict code reads them. Don't move them back.
"""

from __future__ import annotations

import functools
import os
import re
import secrets
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from .checkout import GIT_LOCATION_VARS, git_location_env  # noqa: F401
from .guard_env import (  # noqa: F401  (re-exports)
    AGENT_KEYS, AGENT_PREFIXES, DOTENV_KEYS, agent_env, mark_agent, operator_env,
    _uv_cache, _uv_run_env,
)
from .guard_run import GIT_NO_PROGRAMS  # noqa: F401  (re-export)


# SSSF's own host `uv` calls read no project files. Three flags, for three reasons:
#   --no-config stops uv.toml, [tool.uv], .python-version and .python-versions;
#   an absolute --python stops .venv, which nothing else does (an empty value falls
#   back to .venv, so host_python never returns one);
#   --no-project stops the sync and build of the folder's project for a script with
#   no inline metadata.
# They are flags, not UV_NO_CONFIG / UV_PYTHON, because an environment variable would
# reach the repo's own checks (`uv run pytest`), which must read the repo's config.
# The lookup also cleans PATH: a relative or empty entry would make uv run a `python3`
# from the checkout. SSSF's scripts need HOST_PYTHON_FLOOR or later (the same floor is in
# sssf_run.sh and the justfile's uv_run).
HOST_PYTHON_FIND = ("uv", "python", "find", "--no-config", "--no-project", "--system")
HOST_PYTHON_FLOOR = "3.11"


def lookup_path(path: str | None = None) -> str:
    """PATH (or `path`) with only the entries that start with `/`, in order."""
    raw = os.environ.get("PATH", "") if path is None else path
    return os.pathsep.join(e for e in raw.split(os.pathsep) if e.startswith("/"))


def lookup_env(env: dict | None = None) -> dict:
    """A copy of the environment whose PATH holds absolute entries only."""
    out = dict(os.environ if env is None else env)
    out["PATH"] = lookup_path(out.get("PATH", ""))
    return out


def host_python() -> str:
    """Absolute path of a Python outside the repo that meets the floor. Never cached, never empty."""
    why = (f"SSSF's own uv calls need Python {HOST_PYTHON_FLOOR} or later outside the repo, and "
           f"`uv python find --system` gave none. Install one with `uv python install 3.12`.")
    env = lookup_env()
    if not env["PATH"]:
        raise SystemExit(why + " PATH has no absolute folder.")
    try:
        done = subprocess.run([*HOST_PYTHON_FIND, f">={HOST_PYTHON_FLOOR}"], capture_output=True,
                              text=True, timeout=60, env=env)
        found = done.stdout.strip() if done.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        found = ""
    if not found or "\n" in found or not os.path.isabs(found):
        raise SystemExit(why)
    return found


def own_uv_run(*args: str, python: str | None = None) -> list[str]:
    """argv of a host `uv run` that reads no uv.toml, pin file or .venv, and builds no project."""
    return ["uv", "run", "--no-config", "--no-project", "--python", python or host_python(), *args]


# Install from a cache by copying, never by hardlink, so a tree SSSF builds shares no file with a cache.
#   UV_LINK_MODE=copy: uv, docs.astral.sh/uv/reference/environment/#uv_link_mode
#     (values clone, copy, hardlink, symlink; hardlink is the default on Linux).
#   npm_config_package_import_method=copy: pnpm's package-import-method,
#     pnpm.io/settings#packageimportmethod (auto, hardlink, copy, clone, clone-or-copy); pnpm reads
#     settings from npm_config_* env vars, as cache_env's npm_config_store_dir relies on.
#   bun has no environment setting: `bun install --help` (1.4.4) and bun's docs
#     (bun.com/docs/pm/cli/install, --backend) give only the `--backend=copyfile` flag, and
#     bun's environment variables (bun.com/docs/runtime/env) name none. A repo's own `bun install`
#     must say `--backend=copyfile`; the launch walk refuses what it links.
COPY_MODES = {"UV_LINK_MODE": "copy", "npm_config_package_import_method": "copy"}


def copy_installs(env: dict[str, str], mode: str | None) -> dict[str, str]:
    """env with COPY_MODES set when `mode` is "agentsh"; env unchanged otherwise.
    A case-variant of a key already in env is replaced. The cache folders are left alone."""
    if mode != "agentsh":
        return env
    wanted = {k.lower() for k in COPY_MODES}
    out = {k: v for k, v in env.items() if k.lower() not in wanted}
    out.update(COPY_MODES)
    return out


# The same test as install.py's loads_module.
MOD_LINE = re.compile(r"^\s*mod\s+sssf(\s+['\"]sssf\.just['\"])?\s*$", re.MULTILINE)


@functools.lru_cache(maxsize=1)
def _recipe_prefix() -> str:
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                         env=git_location_env())
    root = Path(top.stdout.strip()) if top.returncode == 0 else Path.cwd()
    justfile = root / "justfile"
    loads = justfile.is_file() and MOD_LINE.search(justfile.read_text()) is not None
    return "just sssf" if loads else "just"


def just(recipe: str) -> str:
    """An SSSF recipe as this repo runs it: `just sssf <recipe>` when the
    repo's own justfile loads SSSF's recipes as the `sssf` module, else
    `just <recipe>`. Every message that names a recipe goes through here."""
    return f"{_recipe_prefix()} {recipe}"


def new_id(length: int = 8) -> str:
    return secrets.token_hex(length // 2)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def resolve_prompt(arg: str) -> str:
    """CLI prompt arg: a file path resolves to its contents, else inline text."""
    try:
        p = Path(arg)
        if p.is_file():
            return p.read_text()
    except OSError:
        pass
    return arg


def engineer_name() -> str:
    name = os.environ.get("ENGINEER_NAME", "").strip()
    if name:
        return name
    try:
        out = subprocess.run(["git", "config", "user.name"],
                             capture_output=True, text=True, timeout=5)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except OSError:
        pass
    return os.environ.get("USER", "engineer")
