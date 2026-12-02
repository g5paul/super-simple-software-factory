"""Small shared helpers. Anything bigger belongs in its own module."""

from __future__ import annotations

import functools
import os
import re
import secrets
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from dotenv import dotenv_values, find_dotenv, load_dotenv

from .checkout import GIT_LOCATION_VARS, NoMainCheckout, git_location_env, main_checkout_from

# Only the main checkout's .env loads (checkout.py finds it from this file's folder), so a
# worktree's own copy, which a run's commit or an agent's file could plant, is never read.
# Inside a git repo the first .env the walk from this copy finds (find_dotenv, the
# baseline's file) still gives names, so DOTENV_KEYS is never smaller than it was: its keys
# are held back from agents, but not loaded. Outside any git repo the baseline's walk
# loads, as there is no worktree to hide a .env in.
#
# Every key .env names, read from the file as dotenv_values does, not from what
# load_dotenv changed: a `just` recipe (`set dotenv-load`) or a shell export of
# the same name has already put the key in os.environ, and it is still .env's.
#
# agentsh denies an agent's processes the open of .env. Only there, inside the
# wrap (SSSF_AGENTSH=1, set by agentsh_guard.py), an unreadable .env loads
# nothing and names no key: the agent's environment was stripped by agent_env
# before the wrap started, and nothing in the wrap can read the file to put a
# key back. Every other process stops on it, because an agent can take the
# file's permissions away, and an orchestrator with no names here would hand
# agents every .env key its shell exports.
#
# The sign is read after the open failed, which is still before any .env loads:
# neither call writes os.environ before it opens the file, so no .env can set
# the sign for this process, and just's dotenv-load ran before the process
# started wherever the sign is read. The names are read first, so .env's keys
# are never in os.environ without being in DOTENV_KEYS.
DOTENV_KEYS: frozenset[str] = frozenset()
try:
    try:
        _main = main_checkout_from(Path(__file__).resolve().parent)
    except NoMainCheckout as _stop:
        raise SystemExit(f"SSSF: {_stop}") from None
    if _main is None:
        DOTENV_KEYS = frozenset(dotenv_values(find_dotenv()))
        load_dotenv()
    else:
        _file = _main / ".env"
        _walked = find_dotenv()
        _names = set(dotenv_values(_file)) if _file.is_file() else set()
        if _walked:
            _names |= set(dotenv_values(_walked))
        DOTENV_KEYS = frozenset(_names)
        if _file.is_file():
            load_dotenv(_file)
except PermissionError:
    if os.environ.get("SSSF_AGENTSH") != "1":
        raise
AGENT_PREFIXES = ("SSSF_", "OBS_")
AGENT_KEYS = frozenset({"CLAUDE_CODE_OAUTH_TOKEN"})


def agent_env(env: dict[str, str], allowed: Iterable[str] = ()) -> dict[str, str]:
    """env without the keys .env names (however they reached the environment),
    except SSSF's own (SSSF_*, OBS_*),
    CLAUDE_CODE_OAUTH_TOKEN and `allowed`. For agents only: quality checks,
    worktree_setup and git keep operator_env() whole."""
    keep = set(allowed) | AGENT_KEYS
    return {k: v for k, v in env.items()
            if k not in DOTENV_KEYS or k in keep or k.startswith(AGENT_PREFIXES)}


def mark_agent(env: dict[str, str], agent_name: str, adw_id: str) -> dict[str, str]:
    """Tell an agent's processes they belong to an SSSF agent: SSSF_ADW_ID is
    the run, SSSF_AGENT the roster name. A repo's own script can then refuse
    a command before it starts, which an agent_rules `forbid` can't promise:
        [ -z "${SSSF_ADW_ID:-}" ] || { echo "Refusing: ..."; exit 1; }
    It's a courtesy, not a lock. An agent can unset it, so keep `forbid` too.
    """
    if adw_id:
        env["SSSF_ADW_ID"] = adw_id
    if agent_name:
        env["SSSF_AGENT"] = agent_name
    return env


def operator_env() -> dict[str, str]:
    """The engineer's own environment, as their shell would hand it over.

    Agents and quality blocks are meant to see exactly what the operator sees:
    their PATH, their toolchains, their globally installed packages. Copying
    os.environ gets almost all the way there — but ADWs launch under `uv run`,
    which prepends its ephemeral venv's bin to PATH and sets VIRTUAL_ENV. That
    venv holds the ADW's OWN dependencies (pydantic, pyyaml), not the
    operator's, so anything a subprocess resolves through it — `python3`,
    `pip`, every globally pip-installed CLI — silently becomes the wrong one.

    Stripping the venv restores parity: `python3` in an agent's bash is the
    same `python3` the engineer gets in their terminal. The ADW's own imports
    are unaffected; this env is only ever handed to child processes.

    An ADW launched by another, as `just trial` launches each attempt, sits
    inside two `uv run` environments, and VIRTUAL_ENV names only the inner
    one. So every venv inside uv's cache leaves PATH too. A venv the engineer
    activated lives elsewhere and stays.

    Agents get agent_env(operator_env()); everything else gets all of it.
    """
    env = os.environ.copy()
    venv = env.pop("VIRTUAL_ENV", "")
    dropped = {str(Path(venv) / "bin")} if venv else set()
    cache = _uv_cache(env)
    parts = [p for p in env.get("PATH", "").split(os.pathsep)
             if p and p not in dropped and not _uv_run_env(p, cache)]
    env["PATH"] = os.pathsep.join(parts)
    return env


def _uv_cache(env: dict[str, str]) -> Path:
    """uv's cache folder: UV_CACHE_DIR, else $XDG_CACHE_HOME/uv, else ~/.cache/uv."""
    if env.get("UV_CACHE_DIR"):
        return Path(env["UV_CACHE_DIR"]).expanduser()
    return Path(env.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "uv"


def _uv_run_env(entry: str, cache: Path) -> bool:
    """True for a venv's bin inside uv's cache, which only `uv run` puts on PATH."""
    folder = Path(entry).parent
    return folder.is_relative_to(cache) and (folder / "pyvenv.cfg").is_file()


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


# Two overrides for SSSF's own host git calls in a VM run's worktree, the values permissions.py
# uses: an empty fsmonitor (`false` would run the program `false` before git 2.36) and no
# hooks. `-c` wins over GIT_CONFIG_COUNT. GIT_CONFIG_* itself is kept, see above.
GIT_NO_PROGRAMS = ("-c", "core.fsmonitor=", "-c", "core.hooksPath=/dev/null")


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
