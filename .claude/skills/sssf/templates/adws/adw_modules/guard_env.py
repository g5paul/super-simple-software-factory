"""What environment an agent gets. Guard code.

Reads the key names in .env (DOTENV_KEYS) and holds `agent_env`, which keeps them out of an
agent's environment. Moved from utils.py, which re-exports these names. Imports `.env` at
import, as utils.py did, so `permissions` must not import this module.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Iterable

from dotenv import dotenv_values, find_dotenv, load_dotenv

from .checkout import NoMainCheckout, main_checkout_from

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
