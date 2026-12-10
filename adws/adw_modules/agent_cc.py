"""Claude Code coding agent interface.

Runs `claude -p --output-format stream-json` and tails its JSONL stdout line
by line, forwarding each event to a callback WHILE the agent works, exactly
like agent_pi. Two things differ from pi and shape everything below:

- A session is created with `--session-id <uuid>` and continued with
  `--resume <uuid>`; pi's one create-or-continue flag has no equivalent. The
  first send records the session in a small ledger under `session_dir`, and
  every later send (JSON retries, gate corrections, a rejoining phase) finds
  it there and resumes.
- `total_cost_usd` in the final `result` event is CUMULATIVE over a resumed
  session, while its `usage` covers only the current send. The ledger keeps
  the last running total so each send is billed only its own difference.

Agents run isolated from the operator's own Claude Code setup: `--safe-mode`
drops their CLAUDE.md, skills, plugins, hooks, and MCP servers, so a factory
agent sees its system.md and nothing else. Safe mode keeps environment
variables, so a repo's refuse rules reach the agent as a shell prefix,
sssf_refuse.py, not as a hook. Protected secret files (secret_files.py) are
denied to Read and Grep (and to Bash reads, by Claude Code itself) with
`--disallowedTools "Read(//<abs>)"`, one per
file, with the path's pattern characters escaped (deny_rule), which
--safe-mode and bypassPermissions keep; checked by hand on claude 2.1.319.
Claude Code applies those denies to any tool that reads the file, Bash
included, so it may deny `cat .env` before sssf_refuse.py runs. Each denial
arrives as a `permission_denied` system event, whose `message` is a string. The
forwarder (agents._event_forwarder, via rules.denied) counts that call as
refused, on a Claude Code stream only, by its `tool_use_id`, and the trace records it from its `tool_result`.
Keys .env names don't reach the agent (guard_env.agent_env). Under local_guard: agentsh,
Claude Code agents run from the run's own CLAUDE_CONFIG_DIR, sessions/<adw_id>/claude-config,
and sign in with CLAUDE_CODE_OAUTH_TOKEN. Under local_guard: none, auth stays on the operator's
subscription login unless SSSF_CLAUDE_AUTH=api_key.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Callable, Optional

from . import account, agentsh_guard, budget, guard_env, guard_run, prices, rules, session_files, silence
from .agent_pi import ToolCallTracker as _PiToolCallTracker
from .guard_env import agent_env, mark_agent, operator_env
from .guard_run import GUARD_PYTHONS, VM_SH
from .guard_types import AgentRequest, AgentResult, UsageBreakdown

# In a VM only this value's file name crosses. When it is `claude`, `Remote.start` runs the `claude` it
# resolved under the VM's system folders and checked. Any other file name is found through the VM's
# `PATH`, unchecked, as before.
CLAUDE_PATH = os.environ.get("CLAUDE_CODE_PATH", "claude")
HARNESS = "claude_code"   # agents._event_forwarder reads only Claude Code's event types for rules
# subscription: strip API keys from the child so the operator's login pays,
# and refuse a run that would bill the API anyway. api_key: pass them through.
AUTH = os.environ.get("SSSF_CLAUDE_AUTH", "subscription")
API_KEY_VARS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")

# The roster speaks pi's tool names. Claude has no LS tool (it drops the name
# silently), so both of pi's listing tools land on Glob.
TOOL_NAMES = {"read": "Read", "bash": "Bash", "edit": "Edit", "write": "Write",
              "grep": "Grep", "find": "Glob", "ls": "Glob"}
# Claude's --effort has no off switch; the lowest it goes is low.
EFFORT = {"off": "low", "minimal": "low", "low": "low", "medium": "medium",
          "high": "high", "xhigh": "xhigh", "max": "max"}


def model_id(model: str) -> str:
    """`anthropic/claude-opus-5-5` -> `claude-opus-5-5`. Claude serves only
    Anthropic models, so any other provider is a config error."""
    if "/" not in model:
        return model
    provider, name = model.split("/", 1)
    if provider != "anthropic":
        raise ValueError(f"model {model!r}: claude_code runs anthropic/* models only, "
                         f"not {provider!r}")
    return name


def map_tools(tools: Optional[list[str]]) -> Optional[list[str]]:
    """Translate a roster tool list to Claude's names. None stays None (the
    default set). A capitalized name is already Claude's and passes through."""
    if tools is None:
        return None
    mapped = []
    for tool in tools:
        name = TOOL_NAMES.get(tool) or (tool if tool[:1].isupper() else None)
        if name is None:
            raise ValueError(f"tool {tool!r} has no Claude Code equivalent "
                             f"(known: {sorted(TOOL_NAMES)}, or a Claude tool name)")
        if name not in mapped:
            mapped.append(name)
    return mapped


class NotLoggedIn(RuntimeError):
    pass


_logged_in = False


def check_login(guard=None) -> None:
    """Stop before the first agent when claude has no login it can use.

    In the operator container, the session signed in from its token but the
    shell that launched the ADW did not have it, and the planner ended "Not
    logged in" (sssf-sandbox a03e7b00). The check runs with the agents' own
    environment, once per process. Under an agentsh guard the agents sign in
    with a token, so the check does too, from a private config folder: the
    run's own folder is agent-writable, and this runs outside the wrap.
    """
    global _logged_in
    if _logged_in:
        return
    under_agentsh = guard is not None and guard.mode == "agentsh"
    folder = None
    if under_agentsh:
        # Not under /tmp or $TMPDIR: every agent policy allows those in full, and an agent could plant a
        # settings.json here before this runs outside the wrap. sssf-credentials denies this folder to agents.
        home = agentsh_guard.TOKEN_FILE.parent
        home.mkdir(parents=True, exist_ok=True, mode=0o700)
        folder = tempfile.TemporaryDirectory(prefix="sssf-claude-login-", dir=home)
    try:
        try:
            env = child_env(guard=guard, config_dir=folder.name) if folder else child_env()
        except agentsh_guard.AgentshRefused as error:
            raise NotLoggedIn(str(error)) from None
        result = subprocess.run([CLAUDE_PATH, "auth", "status"], capture_output=True,
                                text=True, check=False, env=env)
    finally:
        if folder:
            folder.cleanup()
    try:
        status = json.loads(result.stdout)
    except json.JSONDecodeError:
        status = {}
    if not status.get("loggedIn"):
        if under_agentsh:
            raise NotLoggedIn(
                "the Claude Code token did not sign in (claude auth status: "
                f"{status.get('authMethod', 'no answer')}). Run `claude setup-token` in a terminal "
                "and save CLAUDE_CODE_OAUTH_TOKEN=<token> in ~/.config/sssf-sandbox/token.env, "
                "mode 600, or export it where the ADW is launched.")
        raise NotLoggedIn(
            "claude has no login the agents can use (claude auth status: "
            f"{status.get('authMethod', 'no answer')}). Log in with `claude`, or, "
            "with a token, export CLAUDE_CODE_OAUTH_TOKEN where the ADW is "
            "launched; a Claude Code session does not pass its own token to "
            "the shells it runs.")
    _logged_in = True


def child_env(agent_name: str = "", adw_id: str = "", allowed=(), *, guard=None,
              config_dir: str = "") -> dict[str, str]:
    """The operator's environment less the keys .env set (guard_env.agent_env),
    except SSSF_*, OBS_*, CLAUDE_CODE_OAUTH_TOKEN and `allowed` (repo.yaml
    agent_env). Claude Code gets no provider keys beyond those. Under an agentsh
    `guard` it also gets `config_dir` as CLAUDE_CONFIG_DIR, the token (from the
    operator's environment, else the token file) and DISABLE_AUTOUPDATER=1, and
    raises AgentshRefused when there is no token. An empty CLAUDE_CONFIG_DIR is dropped."""
    env = mark_agent(agent_env(operator_env(), allowed), agent_name, adw_id)
    if AUTH == "subscription":
        for var in API_KEY_VARS:
            env.pop(var, None)
    agentsh = guard is not None and guard.mode == "agentsh"
    env.update(agentsh_guard.claude_env(guard, agentsh_guard.claude_token(env) if agentsh else "", config_dir))
    if env.get("CLAUDE_CONFIG_DIR") == "":
        # Claude Code reads an empty one's user settings from <cwd>/settings.json, not the home,
        # so it is dropped: the agent then gets the home, which is what the check plans from.
        del env["CLAUDE_CONFIG_DIR"]
    return env


# SSSF's refusing shell for agent_rules marked `on_match: refuse` (rules.py).
REFUSE_SHELL = Path(__file__).with_name("sssf_refuse.py")
# Its first line names one interpreter; no PATH lookup, and root must own it.
REFUSE_PYTHON = GUARD_PYTHONS[0]
REFUSE_FIRST_LINE = f"#!{REFUSE_PYTHON} -IS"


def refuse_python_problem(python: str) -> str | None:
    """Why `python` isn't an interpreter only root can change, or None.

    Walks the path from `/` one component at a time, following every link (at
    most 40). Each folder walked through and the file reached must be owned by
    uid 0 with no group or other write bit; the file must be a regular file with
    an exec bit. A link needs no check of its own: the folder holding it was
    checked. Starts no program."""
    def bad(path: str, st: os.stat_result) -> str | None:
        if st.st_uid != 0:
            return f"{path} is owned by uid {st.st_uid}"
        if st.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
            return f"{path} is writable by group or others"
        return None

    cur = "/"
    problem = bad(cur, os.lstat(cur))
    if problem:
        return problem
    parts = [p for p in python.split("/") if p]
    links = 0
    while parts:
        name = parts.pop(0)
        if name == ".":
            continue
        if name == "..":
            cur = os.path.dirname(cur)
            continue
        path = os.path.join(cur, name)
        try:
            st = os.lstat(path)
        except OSError:
            return f"{path} is missing"
        if stat.S_ISLNK(st.st_mode):
            links += 1
            if links > 40:
                return f"{python} is a loop of links"
            target = os.readlink(path)
            if target.startswith("/"):
                cur = "/"
            parts = [p for p in target.split("/") if p] + parts
            continue
        problem = bad(path, st)
        if problem:
            return problem
        if parts:
            if not stat.S_ISDIR(st.st_mode):
                return f"{path} is not a folder"
            cur = path
        elif not stat.S_ISREG(st.st_mode) or not st.st_mode & 0o111:
            return f"{path} is not an executable file"
    return None


def _with_refusals(env: dict[str, str], refuse_rules: list[dict], tree) -> dict[str, str]:
    """Run every Bash call through sssf_refuse.py when the repo has refuse rules
    or a protected secret file (SSSF's built-in secret-file rule is one).
    Claude Code takes the prefix as one path, not a command line, and a prefix
    it can't run fails every call, so the tree installs it first and the
    prefix is the path install returns. In a VM that is the tree's launcher,
    which runs the protected script on a fixed `python3 -I`; the agent can't
    write it on OpenShell, and can't without `sudo` on Vercel and E2B. Under
    `sandbox: none` it is this machine's own sssf_refuse.py, started by
    its first line, `/usr/bin/python3 -IS`, so nothing beside it, on
    `PYTHONPATH` or in site-packages loads, and agentsh is the guard there. The
    call is refused when that Python isn't owned by root, with no folder above
    it another user can write, for the repo's refuse rules and the built-in
    secret-file rule alike. An operator's own prefix still runs after SSSF's
    on this machine."""
    if not refuse_rules:
        return env
    if tree is guard_run.LOCAL:
        problem = refuse_python_problem(REFUSE_PYTHON)
        if problem is None:
            try:
                first = Path(REFUSE_SHELL).read_text().splitlines()[0]
            except (OSError, IndexError):
                first = ""
            if first != REFUSE_FIRST_LINE:
                problem = f"the first line of {REFUSE_SHELL} is not {REFUSE_FIRST_LINE}"
        if problem:
            raise guard_run.SandboxFailed(
                "SSSF checks each Bash call against this repo's refuse rules and its secret-file rule "
                f"(a .env is enough to have one) on {REFUSE_PYTHON}, which must be owned by root with no "
                f"folder above it that another user can write: {problem}. Install the system Python "
                "(Debian/Ubuntu: `sudo apt install python3`; macOS: `xcode-select --install`), or run in "
                "a VM with `--sandbox`. No agent started.")
    shell = str(tree.install(REFUSE_SHELL))
    env["SSSF_REFUSE_RULES"] = json.dumps(refuse_rules)
    previous = env.get("CLAUDE_CODE_SHELL_PREFIX")
    if previous and tree is guard_run.LOCAL:
        env["SSSF_NEXT_SHELL_PREFIX"] = previous
    env["CLAUDE_CODE_SHELL_PREFIX"] = shell
    return env


def _text_of(content) -> str:
    """Tool result content is a string, or a list of blocks like a message."""
    if isinstance(content, str):
        return content
    return "".join(part.get("text", "") for part in content or []
                   if isinstance(part, dict) and part.get("type") == "text")


def _message(event: dict) -> dict:
    """An event's `message`, or {} when it isn't a dict. Claude Code 2.1.319's
    permission_denied system event carries a string there, one per denied call."""
    message = event.get("message")
    return message if isinstance(message, dict) else {}


class ToolCallTracker(_PiToolCallTracker):
    """Folds Claude's stream into ONE normalized record per completed call.

    Claude announces a call as a `tool_use` block in an `assistant` event and
    answers it with a `tool_result` block in a `user` event, joined by id. The
    record is the same shape agent_pi emits, so the tracer and UI need nothing.
    """

    # Glob and Grep send both a pattern and a path; the pattern is the call.
    primary_args = ("command", "pattern", "file_path", "path", "query", "url")

    def observe(self, event: dict) -> list[dict]:
        etype = event.get("type", "")
        blocks = [b for b in _message(event).get("content") or []
                  if isinstance(b, dict)]
        if etype == "assistant":
            for block in blocks:
                if block.get("type") == "tool_use":
                    self._announce(block.get("id"), block.get("name"), block.get("input"))
            return []
        if etype != "user":
            return []
        return [self._finish(block.get("tool_use_id"), None, None,
                             not block.get("is_error", False),
                             _text_of(block.get("content")))
                for block in blocks if block.get("type") == "tool_result"]


# ── the settings-file check (spec 7ef4c269) ──────────────────────────────────
# SSSF adds no flag, so every settings source Claude Code loads still applies to an agent. Those files
# can be written by an earlier agent (and carry `env`, which sets CLAUDE_CODE_SHELL_PREFIX and
# SSSF_REFUSE_RULES), so `session.ensure` takes a snapshot of them at run start (snapshot_settings)
# and `run` compares before every Claude Code agent call, resume included (check_settings).
#
# Watched, as of claude 2.1.335 (a floor: add a path the bundle shows is loaded, never drop one):
#   whole files, by SHA-256 of their bytes ("absent" is a value): <cwd>/.claude/settings.json and
#   settings.local.json; the same two in the main checkout when it differs (host only; a VM's clone
#   is its own root); <config dir>/settings.json.
#   keys only: top-level `env` and every `projects[*].env` of the global config (`.claude.json`,
#   in CLAUDE_CONFIG_DIR when set, else ~/.claude.json) and of the legacy `<config dir>/.config.json`.
# remote-settings.json is NOT watched: Claude Code rewrites it itself at every `-p` call's startup
# (seen in a run's claude-config: it appears, 2 bytes, with remote-settings.json.synced-at), so
# watching it would stop every ordinary run at its second call. It stays open (config.md, docs/open.md).
# Also watched, keys only like `.claude.json`: `.claude-staging-oauth.json`, `-local-oauth` and
# `-custom-oauth` beside it. A relaunch stops when its stored snapshot lacks a stored path, and names each one.
# The config dir is the one the agent's environment names: the run's sessions/<adw_id>/claude-config
# under agentsh, else $CLAUDE_CONFIG_DIR if the agent gets it (a `.env` key only when repo.yaml's
# `agent_env` lists it; a value that isn't absolute stops the run), else ~/.claude; in a VM it is resolved inside the VM. The VM read names
# /bin/sh (guard_run.VM_SH) itself, and Remote._run now also maps a bare `sh` to it.
# Not watched: managed settings (/etc/claude-code, root only), policy-limits.json, --settings (none passed).
#
# Where the snapshot lives: the part compared across launches (every host path; a VM's clone paths)
# is written once to SNAPSHOT_HOME/<main checkout key>/<adw_id>.json, SHA-256 values only, never
# rewritten. A VM's every watched file (the clone's two and the home's) is read right after the VM
# opens and before `worktree_setup` (read_vm_home), compared after set-up (a difference stops the
# launch, first or resumed, before a snapshot file is written); the home part is then held in
# memory for the launch. Under `sandbox: none` without agentsh an agent
# can rewrite the file on disk before a relaunch; the ADW process's memory copy holds for a launch.
SNAPSHOT_HOME = agentsh_guard.TOKEN_FILE.parent / "settings-watch"
_SNAPSHOTS: dict[str, dict] = {}     # adw_id -> {"paths": {path: fingerprint}, "main": ..., "file": Path}


MAX_SETTINGS_BYTES = 8 * 1024 * 1024


class SettingsChanged(guard_run.SandboxFailed):
    """A watched Claude Code settings file differs from the run's snapshot, or a host run's
    CLAUDE_CONFIG_DIR is not an absolute path."""


_VM_SCRIPT = r'''PATH=/usr/bin:/bin
c="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
for a; do
  case "$a" in
    @config/*) p="$c/${a#@config/}";;
    @home/*) if [ -n "$CLAUDE_CONFIG_DIR" ]; then p="$c/${a#@home/}"; else p="$HOME/${a#@home/}"; fi;;
    *) p="$a";;
  esac
  if [ ! -e "$p" ]; then echo A
  elif [ -f "$p" ] && d=$(base64 -w0 < "$p" 2>/dev/null); then echo "F $d"
  else echo U; fi
done
'''


def _claude_dir(guard, data_root: str, adw_id: str) -> str:
    """The run's own CLAUDE_CONFIG_DIR under an agentsh guard, else ''."""
    if guard is None or guard.mode != "agentsh":
        return ""
    return os.path.abspath(Path(data_root) / "sessions" / adw_id / agentsh_guard.CLAUDE_HOME)


OAUTH_CONFIG_SUFFIXES = ("-staging-oauth", "-local-oauth", "-custom-oauth")


def settings_sources(cwd: str, main: Optional[str], config_dir: str,
                     global_config: str) -> list[tuple[str, str, str, str]]:
    """(source name, path, kind, part): kind `file` or `keys`; part `stored` (compared across
    launches) or `home` (a VM's home, marked with @config/ or @home/, held in memory)."""
    out: list[tuple[str, str, str, str]] = []
    trees = [("project", cwd)] + ([("main checkout", main)] if main and main != cwd else [])
    for label, root in trees:
        out.append((f"{label} settings", f"{root}/.claude/settings.json", "file", "stored"))
        out.append((f"{label} local settings", f"{root}/.claude/settings.local.json", "file", "stored"))
    part = "home" if config_dir.startswith("@") else "stored"
    out += [("user settings", f"{config_dir}/settings.json", "file", part),
            ("global config env", global_config, "keys", part),
            ("legacy global config env", f"{config_dir}/.config.json", "keys", part)]
    base = global_config[:-len(".json")]
    out += [(f"{suffix[1:]} global config env", f"{base}{suffix}.json", "keys", part)
            for suffix in OAUTH_CONFIG_SUFFIXES]
    seen: set[str] = set()
    return [s for s in out if not (s[1] in seen or seen.add(s[1]))]


def _env_of(value) -> dict:
    return value.get("env") if isinstance(value, dict) and isinstance(value.get("env"), dict) else {}


def _fingerprint(kind: str, data: Optional[bytes]) -> str:
    if kind == "file":
        return "absent" if data is None else "sha256:" + hashlib.sha256(data).hexdigest()
    if data is None:
        data = b"{}"
    try:
        top = json.loads(data)
    except ValueError:
        return "unparsable"
    if not isinstance(top, dict):
        return "unparsable"
    projects = top.get("projects") if isinstance(top.get("projects"), dict) else {}
    keep = {"env": _env_of(top),
            "projects": {k: _env_of(v) for k, v in projects.items() if _env_of(v)}}
    keep = {k: v for k, v in keep.items() if v}
    return "sha256:" + hashlib.sha256(json.dumps(keep, sort_keys=True).encode()).hexdigest()


def _read_local(paths) -> dict[str, Optional[bytes]]:
    out: dict[str, Optional[bytes]] = {}
    for path in paths:
        # Never block on a FIFO, never read a device or a huge file: those are `<unreadable>`.
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK)
        except FileNotFoundError:
            out[path] = None
            continue
        except OSError:
            out[path] = b"<unreadable>"
            continue
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SETTINGS_BYTES:
                out[path] = b"<unreadable>"
            else:
                with os.fdopen(fd, "rb", closefd=False) as handle:
                    out[path] = handle.read(MAX_SETTINGS_BYTES + 1)
                if len(out[path]) > MAX_SETTINGS_BYTES:
                    out[path] = b"<unreadable>"
        except OSError:
            out[path] = b"<unreadable>"
        finally:
            os.close(fd)
    return out


def _read_vm(tree, paths, env) -> dict[str, Optional[bytes]]:
    try:
        done = tree.run([VM_SH, "-c", _VM_SCRIPT, "sh", *paths], env=env)
        lines = (done.stdout or "").splitlines()
        if done.returncode != 0 or len(lines) != len(paths):
            raise ValueError("bad answer")
        out: dict[str, Optional[bytes]] = {}
        for path, line in zip(paths, lines):
            if line == "A":
                out[path] = None
            elif line == "U":
                out[path] = b"<unreadable>"
            elif line.startswith("F"):
                out[path] = base64.b64decode(line[2:], validate=True)
            else:
                raise ValueError("bad line")
        return out
    except SettingsChanged:
        raise
    except Exception:
        raise SettingsChanged("the Claude Code settings files could not be read in the VM, so the "
                              "run stops before the agent starts") from None


def _plan(tree, cwd: str, main: Optional[str], claude_dir: str, env) -> list[tuple[str, str, str, str]]:
    if tree is not guard_run.LOCAL:
        return settings_sources(cwd, None, "@config", "@home/.claude.json")
    if claude_dir:
        return settings_sources(cwd, main, claude_dir, f"{claude_dir}/.claude.json")
    set_dir = (env or {}).get("CLAUDE_CONFIG_DIR")
    if set_dir and not set_dir.startswith("/"):
        source = ("a key the repo's .env names and repo.yaml's agent_env passes to agents (a shell "
                  "export of the same name overrides .env's value)"
                  if "CLAUDE_CONFIG_DIR" in guard_env.DOTENV_KEYS else "the operator's environment")
        raise SettingsChanged(
            f"CLAUDE_CONFIG_DIR is {set_dir!r}, from {source}, and is not an absolute path. Claude Code "
            f"uses the value as given, so the agent's Claude Code would read its settings under {cwd}, "
            "its working folder, where an agent can write them, and this check would read another folder. "
            "Set it to an absolute path (a `~` in .env is not expanded) or unset it, then run again. "
            "The run stops before `claude` starts.")
    if set_dir:
        return settings_sources(cwd, main, set_dir, f"{set_dir}/.claude.json")
    home = str(Path.home())
    return settings_sources(cwd, main, f"{home}/.claude", f"{home}/.claude.json")


def _shown(path: str) -> str:
    """A watched path as a stop message names it. A VM home marker becomes the path an engineer
    looks for: @config/x -> ~/.claude/x, @home/x -> ~/x. Any other path is already real.
    This matches where the VM's Claude Code reads: `_VM_SCRIPT` resolves @config/ to
    ${CLAUDE_CONFIG_DIR:-$HOME/.claude} and @home/ to $HOME in the VM's own environment, and SSSF
    never sets CLAUDE_CONFIG_DIR there (Remote._env passes only SSSF_/OBS_ keys; Remote.start adds
    only cc_env and the token), so the config dir is ~/.claude. The one exception is an image that
    sets CLAUDE_CONFIG_DIR itself: the read follows it, the message still says ~/.claude."""
    if path.startswith("@config/"):
        return "~/.claude/" + path[len("@config/"):]
    if path.startswith("@home/"):
        return "~/" + path[len("@home/"):]
    return path


def _fingerprints(tree, sources, env) -> dict[str, str]:
    paths = [s[1] for s in sources]
    data = _read_local(paths) if tree is guard_run.LOCAL else _read_vm(tree, paths, env)
    return {s[1]: _fingerprint(s[2], data[s[1]]) for s in sources}


def _snapshot_file(main: Optional[str], cwd: str, adw_id: str) -> Path:
    key = hashlib.sha256(str(Path(main or cwd).resolve()).encode()).hexdigest()[:16]
    return SNAPSHOT_HOME / key / f"{adw_id or 'run'}.json"


def _look_first(tree, sources) -> str:
    """What to check before deleting the snapshot file, for the run's mode."""
    if tree is guard_run.LOCAL:
        configs = ", ".join(s[1] for s in sources if s[2] == "keys")
        return ("First look at each watched settings file as it is on disk now: .claude/settings.json "
                "and .claude/settings.local.json in the run's tree and the main checkout, the "
                "config dir's settings.json (`git status` leaves out a gitignored one; "
                "`git status --ignored` lists it), and the `env` keys of the global configs "
                f"{configs}. The next launch takes them all as they are. ")
    return ("First read the run branch's commits since its base, including every script "
            "worktree_setup runs; the tree on this machine doesn't show what set-up writes in a VM. "
            "The next launch makes a new VM from that branch and takes the new snapshot there, and a "
            "settings file the branch commits becomes the baseline. ")


_SNAPSHOT_CAUSE = ("the agent's environment, the main checkout or the SSSF version differs from the "
                   "launch that took the snapshot; a newer SSSF watches more files")


def _not_in_snapshot(missing, where: str, tree, sources, file) -> str:
    """`missing` is a list of (name, path)."""
    named = "; ".join(f"the {name} {_shown(path)}{where}" for name, path in missing)
    verb = "is" if len(missing) == 1 else "are"
    return (f"{named} {verb} not in the run's settings snapshot ({_SNAPSHOT_CAUSE}). "
            f"{_look_first(tree, sources)}Then delete {file} and relaunch to take a new snapshot.")


def read_vm_home(cwd: str, tree, *, allowed=()) -> Optional[dict[str, str]]:
    """The fingerprints of every watched source in a VM (the home's, and the clone's two files),
    read before `worktree_setup` so that `snapshot_settings` can compare them after it. None on
    the host."""
    if tree is guard_run.LOCAL:
        return None
    env = child_env(allowed=allowed)
    return _fingerprints(tree, _plan(tree, cwd, None, "", env), env)


def snapshot_settings(adw_id: str, cwd: str, main, guard, data_root: str, tree, *,
                      allowed=(), note: Optional[Callable[[str], None]] = None,
                      home_before: Optional[dict[str, str]] = None, resumed: bool = False) -> None:
    """Take the run's settings snapshot: load the stored part if it exists, else read and write it
    once. A VM's home part is read now and kept in memory only; when `home_before` (read_vm_home,
    before worktree_setup, the clone's two files included) is given, every source that differs
    from it, home or clone, stops the launch before anything is stored. Called by session.ensure.
    The paths are planned from the environment the agent's Claude Code gets (`child_env` with the
    repo's `agent_env` as `allowed`), never the operator's, so a `.env` key the agent doesn't get
    never moves the watched paths. A relaunch whose stored file lacks stored paths stops and names
    them all; a host CLAUDE_CONFIG_DIR that isn't absolute stops at the plan."""
    main = str(main) if main else None
    env = child_env(allowed=allowed)
    sources = _plan(tree, cwd, main, _claude_dir(guard, data_root, adw_id), env)
    current = _fingerprints(tree, sources, env)
    if home_before is not None:
        for name, path, _kind, part in sources:
            if home_before.get(path) == current[path]:
                continue
            was = home_before.get(path)
            what = ("appeared" if was == "absent" else "went away" if current[path] == "absent"
                    else "changed")
            fix = ("Take the write out of what worktree_setup runs, or put the setting in the VM's "
                   "image, before you run again." if part == "home" else
                   "Take the write out of what worktree_setup runs before you run again; a setting "
                   "the agents need belongs in a committed .claude/settings.json.")
            cause = ("wrote it, running the run branch's code, which on a resume includes earlier "
                     "agents' commits." if resumed else "wrote it, running the launch branch's code.")
            raise SettingsChanged(
                f"the {name} {_shown(path)} {what} in the VM while worktree_setup ran. A set-up command "
                f"{cause} No agent was started. {fix}")
    file = _snapshot_file(main if tree is guard_run.LOCAL else None, cwd, adw_id)
    stored_paths = [s[1] for s in sources if s[3] == "stored"]
    stored: dict[str, str] = {}
    if file.exists():
        try:
            stored = dict(json.loads(file.read_text())["paths"])
        except (ValueError, KeyError, TypeError, OSError):
            raise SettingsChanged(f"the settings snapshot {file} is unreadable. {_look_first(tree, sources)}"
                                  "Then delete it and relaunch to take a new one") from None
        missing = [(name, path) for name, path, _kind, part in sources
                   if part == "stored" and path not in stored]
        if missing:
            raise SettingsChanged(_not_in_snapshot(missing, "", tree, sources, file))
    else:
        stored = {p: current[p] for p in stored_paths}
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp = file.with_name(f".{file.name}.{os.getpid()}.tmp")
        temp.write_text(json.dumps({"version": 1, "paths": stored}, indent=1))
        temp.chmod(0o600)
        os.replace(temp, file)
        if note:
            note("the settings-file comparison starts from this launch")
    _SNAPSHOTS[adw_id] = {"paths": {p: stored.get(p, current[p]) for p in current},
                          "main": main, "file": file}


def _main_of(cwd: str) -> Optional[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    done = guard_run.LOCAL.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"],
                             env=env)
    common = done.stdout.strip()
    return str(Path(common).parent) if done.returncode == 0 and common else None


def check_settings(request: AgentRequest, tree, env: dict[str, str]) -> None:
    """Raise SettingsChanged when a watched file differs from the run's snapshot. The branch that
    takes a snapshot here serves callers that reached `run` without `ensure`."""
    if request.adw_id not in _SNAPSHOTS:
        snapshot_settings(request.adw_id, request.cwd, _main_of(request.cwd) if tree is guard_run.LOCAL else None,
                          request.local_guard, request.data_root, tree, allowed=request.agent_env)
    state = _SNAPSHOTS[request.adw_id]
    sources = _plan(tree, request.cwd, state["main"],
                    _claude_dir(request.local_guard, request.data_root, request.adw_id), env)
    now = _fingerprints(tree, sources, env)
    for name, path, kind, _part in sources:
        was, is_ = state["paths"].get(path), now[path]
        if was == is_:
            continue
        where = " (in the VM)" if path.startswith("@") else ""
        if was is None:
            raise SettingsChanged(_not_in_snapshot([(name, path)], where, tree, sources, state["file"]))
        what =("appeared" if was == "absent" else "went away" if is_ == "absent" else "changed")
        hint = ("`git status`, the run's trace" if tree is guard_run.LOCAL
                else "the run's trace and the run branch's commits")
        raise SettingsChanged(
            f"the {name} {_shown(path)}{where} {what} since the run's first snapshot. An agent of this run may have "
            f"written it: look at what wrote it before running again ({hint}). "
            "If you changed it yourself during the run, that stops the run the same way. "
            f"{_look_first(tree, sources)}Once the file "
            f"is as you want it, delete {state['file']} and relaunch; the next launch takes a new snapshot.")


def _ledger(request: AgentRequest) -> Path:
    return Path(request.session_dir) / f"{request.session_id}.json"


# Claude Code reads a Read(...) rule as a gitignore-style pattern. Checked by
# hand on claude 2.1.319 (bypassPermissions, --safe-mode) in `weird [x] dir`:
# the raw path let the agent read .env; each of these escaped denied it.
_RULE_SPECIAL = frozenset("[]*?!\\ ")


def deny_rule(path: str) -> str:
    """The Read deny for one absolute path, in Claude Code's //<abs> form,
    with gitignore pattern characters escaped so it matches only that file."""
    return "Read(/" + "".join("\\" + c if c in _RULE_SPECIAL else c for c in path) + ")"


def _command(request: AgentRequest, resume: bool) -> list[str]:
    cmd = [
        CLAUDE_PATH, "-p", request.prompt,
        "--output-format", "stream-json", "--verbose",
        # For each message's final output count, in message_delta: the usage
        # on an assistant event is a snapshot from the message's start.
        "--include-partial-messages",
        "--model", model_id(request.model),
        "--effort", EFFORT.get(request.thinking, "medium"),
        "--resume" if resume else "--session-id", request.session_id,
        # Appended, not replaced: Claude Code's own prompt carries its tool
        # guidance; system.md adds the agent's identity on top.
        "--append-system-prompt", request.system_prompt,
        # Nobody is there to answer a permission prompt. What an agent may
        # change is enforced after the call by permissions.py, not here.
        "--permission-mode", "bypassPermissions",
        "--safe-mode", "--disable-slash-commands",
    ]
    tools = map_tools(request.tools)
    if tools is not None:
        cmd += ["--tools", ",".join(tools)]
    for path in request.secret_files:
        # One deny per file, in Claude Code's //<absolute path> form.
        cmd += ["--disallowedTools", deny_rule(path)]
    if request.max_cost is not None:
        cmd += ["--max-budget-usd", str(request.max_cost)]
    return cmd


def _context_tokens(usage: dict) -> int:
    return int(sum(usage.get(part) or 0 for part in
                   ("input_tokens", "cache_creation_input_tokens",
                    "cache_read_input_tokens", "output_tokens")))


def _usage(usage: dict, cost: float) -> UsageBreakdown:
    """One send's usage. Claude reports only a total cost, so the
    per-component cost fields stay zero."""
    return UsageBreakdown(
        input_tokens=usage.get("input_tokens") or 0,
        output_tokens=usage.get("output_tokens") or 0,
        cache_read_tokens=usage.get("cache_read_input_tokens") or 0,
        cache_write_tokens=usage.get("cache_creation_input_tokens") or 0,
        reasoning_tokens=(usage.get("output_tokens_details") or {}).get("thinking_tokens") or 0,
        total_tokens=_context_tokens(usage),
        total_cost=cost,
    )


def _partial(turns: dict[str, dict], output: dict[str, int]) -> AgentResult:
    """What a killed call used, from its messages' usage. Claude prices a call
    only in its final result, which a killed call never sends, so SSSF prices
    the tokens at list price (prices.py). A model the table doesn't list adds
    its tokens and no cost."""
    usage = UsageBreakdown()
    for message_id, message in turns.items():
        tokens = dict(message["usage"])
        tokens["output_tokens"] = max(tokens.get("output_tokens") or 0, output.get(message_id, 0))
        priced = prices.cost(str(message.get("model") or ""), tokens)
        usage.merge(_usage(tokens, priced or 0.0))
    return AgentResult(tokens=usage.total_tokens, cost=usage.total_cost, usage=usage,
                       cost_reported=False)


def _partial_from_final(final: dict, cost: float) -> AgentResult:
    usage = _usage(final.get("usage") or {}, cost)
    return AgentResult(tokens=usage.total_tokens, cost=usage.total_cost, usage=usage,
                       cost_reported=True)


def run(request: AgentRequest, on_event: Optional[Callable[[dict], None]] = None,
        on_spawn: Optional[Callable[[int], None]] = None,
        on_exit: Optional[Callable[[int], None]] = None) -> AgentResult:
    """Run one non-interactive claude turn. Same contract as agent_pi.run."""
    ledger = _ledger(request)
    resume = ledger.is_file()
    prior_cost = json.loads(ledger.read_text()).get("cost", 0.0) if resume else 0.0
    cmd = _command(request, resume)

    raw_path = Path(request.raw_output_path)
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    ledger.parent.mkdir(parents=True, exist_ok=True)

    result = AgentResult(session_id=request.session_id)
    final: dict = {}
    turns: dict[str, dict] = {}     # message id -> the message, for a call killed mid-turn
    output: dict[str, int] = {}     # message id -> its output tokens so far, from message_delta
    streaming: dict = {}            # parent_tool_use_id -> the message id now streaming
    background = 0                  # Claude Code's background tasks still running
    # sandbox.start gives the child a DEVNULL stdin, for the reason agent_pi gives.
    tree = guard_run.current()
    guard, config_dir = None, ""
    if tree is guard_run.LOCAL and request.local_guard is not None and request.local_guard.mode == "agentsh":
        # The run's own Claude Code folder, the same for every call and rejoin of the run. The link-safe
        # walk makes it a real folder, replacing an agent's link, file or FIFO in its place.
        guard = request.local_guard
        config_dir = _claude_dir(guard, request.data_root, request.adw_id)
        session_files.write(Path(config_dir) / ".sssf", "", request.data_root)
    env = _with_refusals(child_env(request.agent_name, request.adw_id, request.agent_env,
                                   guard=guard, config_dir=config_dir),
                         request.refuse_rules, tree)
    check_settings(request, tree, env)      # raises before any claude process exists
    process = agentsh_guard.start(
        tree, HARNESS, cmd, cwd=request.cwd, env=env,
        guard=request.local_guard, tally=request.refusal_tally, on_event=on_event)
    if on_spawn:
        on_spawn(process.pid)
    left_by = None

    def keep_spend(stop) -> None:
        if final:
            cumulative = float(final.get("total_cost_usd") or 0.0)
            session_files.write(ledger, json.dumps({"cost": cumulative}), request.data_root)
            stop.partial = _partial_from_final(final, max(0.0, cumulative - prior_cost))
        else:
            stop.partial = _partial(turns, output)

    with silence.watch(process, request.max_silence_seconds) as dog:
        try:
            with session_files.open_append(raw_path, request.data_root) as raw:
                assert process.stdout is not None
                for line in process.stdout:
                    dog.touch()
                    try:
                        event = json.loads(line) if line.strip() else None
                    except json.JSONDecodeError:
                        event = None
                    if isinstance(event, dict) and event.get("type") == "stream_event":
                        # Partial messages: only their usage is read. The rest is
                        # the text token by token, kept out of the raw log.
                        inner = event.get("event") or {}
                        stream = event.get("parent_tool_use_id")
                        if inner.get("type") == "message_start":
                            streaming[stream] = _message(inner).get("id")
                        elif inner.get("type") == "message_delta" and streaming.get(stream):
                            output[streaming[stream]] = (inner.get("usage") or {}).get("output_tokens") or 0
                            raw.write(line)
                            raw.flush()
                        continue
                    raw.write(line)
                    raw.flush()
                    if not isinstance(event, dict):
                        continue
                    etype = event.get("type")
                    if etype == "system" and event.get("subtype") == "background_tasks_changed":
                        background = len(event.get("tasks") or [])
                    if etype == "system" and event.get("subtype") == "init":
                        dog.reopen()
                        source = event.get("apiKeySource")
                        if AUTH == "subscription" and source not in (None, "none"):
                            process.kill()
                            raise RuntimeError(
                                f"claude would bill the API (apiKeySource={source!r}) on a "
                                "subscription run; remove that key source or set "
                                "SSSF_CLAUDE_AUTH=api_key")
                        if not resume:
                            # The session exists from here on, so a send that dies
                            # mid-turn is still resumed next time, never re-created.
                            session_files.write(ledger, json.dumps({"cost": 0.0}), request.data_root)
                    if etype == "assistant":
                        # Per message, subagents' too: a killed call never sends the
                        # result event that totals them.
                        message = _message(event)
                        if message.get("id") and message.get("usage"):
                            turns[message["id"]] = message
                    if etype == "assistant" and not event.get("parent_tool_use_id"):
                        # One API message streams as one event per content block,
                        # each repeating the same usage: read occupancy, never sum it.
                        turn = _context_tokens(_message(event).get("usage") or {})
                        if turn:
                            result.context_tokens = turn
                    elif etype == "rate_limit_event" and event.get("rate_limit_info"):
                        account.record(event["rate_limit_info"], source=request.cwd)
                        if (AUTH == "subscription" and request.stop_on_usage_credits
                                and account.on_credits(event["rate_limit_info"])):
                            process.stop_tree()
                            stop = account.RateLimitStop(account.CREDITS)
                            stop.partial = _partial(turns, output)
                            raise stop
                    elif etype == "result":
                        final = event
                        dog.finished(waiting=background > 0)
                    # agentsh_ events come only from the guard (start/close); a stream copy is a command's forgery.
                    if on_event and not agentsh_guard.guard_event(event):
                        try:
                            on_event(event)
                        except Exception as error:
                            # A forbidden command (rules.RuleBreach), or a tracer
                            # failure: either way the agent must not run on unwatched.
                            process.stop_tree()
                            if isinstance(error, rules.RuleBreach):
                                error.partial = _partial(turns, output)
                            raise
        except BaseException as error:
            left_by = error
            # Leaving mid-call, by a stop or by `just kill`: the agent must not
            # run on. On the host the kill reaches it too, but in a sandbox VM
            # nothing else does, and the wait below would last until it finished.
            process.stop_tree()
            raise
        finally:
            stderr = process.stderr.read() if process.stderr else ""
            result.returncode = process.wait()
            agentsh_guard.close(process, on_event)
            if on_exit:
                on_exit(process.pid)
            if isinstance(left_by, Exception) and not isinstance(left_by, rules.RuleBreach):
                # Three denials replace whatever other stop the call was leaving by.
                stop = agentsh_guard.breach(process, request.agent_name)
                if stop:
                    keep_spend(stop)
                    raise stop from left_by

    try:
        agentsh_guard.check_stopped(process, request.agent_name)
    except (rules.RuleBreach, agentsh_guard.AgentshRefused) as stop:
        # agentsh's denials reached the limit, or its service failed. The call keeps its spend.
        keep_spend(stop)
        raise
    if dog.hung:
        stop = silence.SilentStop(request.agent_name, request.max_silence_seconds / 60, request.adw_id)
        stop.partial = _partial(turns, output)
        raise stop
    result.leftovers_stopped = dog.fired
    if not final:
        raise RuntimeError(f"claude exited {result.returncode} without a result: "
                           f"{stderr.strip()[-800:]}")
    cumulative = float(final.get("total_cost_usd") or 0.0)
    session_files.write(ledger, json.dumps({"cost": cumulative}), request.data_root)
    result.usage = _usage(final.get("usage") or {}, max(0.0, cumulative - prior_cost))
    result.tokens = result.usage.total_tokens
    result.cost = result.usage.total_cost
    models = final.get("modelUsage") or {}
    result.models = sorted(models)
    entry = models.get(model_id(request.model)) or max(
        models.values(), key=lambda m: m.get("contextWindow") or 0, default={})
    result.context_window = int(entry.get("contextWindow") or 0)
    if final.get("subtype") == "error_max_budget_usd":
        # Not a crash: the call ended itself at its cap. It is never retried,
        # and what it spent still counts, so the result travels with it.
        raise budget.CallBudgetStop(
            f"the call reached its max_call_cost: {'; '.join(final.get('errors') or [])}.",
            result=result)
    if final.get("is_error"):
        raise RuntimeError(f"claude ended {final.get('subtype')!r}: "
                           f"{str(final.get('result') or stderr.strip())[-800:]}")
    result.text = str(final.get("result") or "")
    return result
