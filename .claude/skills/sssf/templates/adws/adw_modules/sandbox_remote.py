"""A run's tree in a remote VM (docs/designs/remote-sandboxes.md).

The ADW stays on the host. The VM holds a clone of the run's branch at the
same absolute path as the host worktree, and the run's context_handoff folder
at its host path too, so every path the run passes means the same thing on
both sides. Each command goes through `run` or `start` below:

- `run` is a check, git, or setup. It gets SSSF's own and obs variables, never the
  Claude token. `run`, `commit` and `start` refuse when the env a VM command would
  get holds an API key (ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN): `_env` checks it. No command gets OBS_AUTH_TOKEN (HELD), which would let code in
  the VM copy it into the clone and back to the host branch.
- `start` is an agent. A Claude Code agent gets the token from
  ~/.config/sssf-sandbox/token.env (a roster of pi agents only needs no file); a pi
  agent gets its ChatGPT token as OPENAI_API_KEY, never the Claude token. And the handoff folder is copied in before it and back out after it. A pi
  agent whose events obs should get (`relay_obs`) gets an obs relay of its own
  for the call, on the VM's loopback (obs_relay.py, sssf_obs_relay.cjs).
- `start` runs a file named `claude` or `pi` from the absolute path `open` resolved under the
  system folders and checked (`_check_bins`: root owns it and every folder above), wrapped in
  `/usr/bin/setsid -w /bin/sh`; any other name is found through the VM's `PATH`, as before.
- After each `git commit`, the new commits come back to the host branch as a
  git bundle, so the host keeps them if the VM dies. The host judges every commit
  first (permissions.judge_commits) from objects its own `git bundle unbundle`
  hashed; a refused bundle lands nothing and is kept as sandbox-refused.bundle.
  A `git commit` run by `commit()` that exits 0 and leaves the VM's HEAD at the
  last sync stops the run (sandbox_commit_not_landed).
- At the end, uncommitted work is saved as a patch in the run's folder, not
  applied, and the VM is deleted.
- Verify runs in a VM of its own (`open_verify`, used through `sandbox.verifying`): the
  work a commit would hold (the real index plus `git add -A`, in a copy of the index) is
  taken out as one patch, judged on the host (`permissions.judge_commits`), and applied
  to the index of a new VM that holds the branch at the last sync; the VM's tree id must
  be the host's before any file is written, and every file is then checked out from that
  index (a clean checkout of the verified tree). `worktree_setup` runs there, then
  every check, and the VM is deleted. It starts no agent, lands no commit, and the build
  VM is not changed. The chain's first round binds it: from then on every commit that
  comes back (a sync or `close()`) must hold the tree of the last green round, except
  at a `wrote` path with the blob the chain hashed, or the bundle is refused; before the first green round nothing lands. A
  red or failed round keeps the last green tree, a green one replaces it, and the
  chain's own commit (`commit`) moves the binding to its tree. Only `end_verified`
  (`sandbox.verify_done`) ends it. Nothing the build VM reports decides any of this.

A provider (sandbox_vercel, sandbox_e2b, sandbox_openshell) makes the VM and hands back an
object with Vercel's SDK calls: run_process, create_process, stop, destroy.
Sessions are capped, so before a command that might not fit in what is left,
the VM is stopped and resumed with a fresh session and its files kept.
SSSF_SANDBOX_SESSION_MINUTES shortens the session, for tests.


After every agent call in a VM (`RemoteProcess.wait`), SSSF kills each process alive that was not
running when the agent started (a baseline of `pid:starttime` the host keeps in memory) and raises
`LeftoverSurvived` for a survivor or a sweep that can't run. SSSF's own VM commands run with
`PATH` = SYSTEM_PATH (`Remote._own`); on a stop `stop_tree` runs the session `pkill`, then a sweep, and only one sweep runs at a time on a box, the relay starts with `/usr/bin/setsid` and the resolved
`node`, `bash` is resolved and owner-checked at `open`, and an agent's `PATH` starts with SYSTEM_PATH.
"""

from __future__ import annotations

import ast
import base64
import dataclasses
import hashlib
import importlib
import io
import json
import os
import queue
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
from pathlib import Path

from . import obs_relay, session_files
from .guard_run import GUARD_PYTHONS, VM_SH  # noqa: F401  (re-exports)
from .sandbox import LeftoverSurvived, SandboxFailed

TOKEN_FILE = Path.home() / ".config" / "sssf-sandbox" / "token.env"
# Where a VM holds SSSF's refusal files: under /usr, which the OpenShell policy reads and never writes.
GUARD_DIR = "/usr/local/share/sssf"
# GUARD_PYTHONS (the interpreters the launcher may use, by absolute path, in folders only
# root writes) and VM_SH (the shell SSSF starts in a VM) are defined in guard_run.py, guard code.
# Where `open` looks up claude, pi and node: only these system folders, never the VM's PATH.
SYSTEM_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
# The setsid that wraps every start, by fixed path, so none on the VM's PATH runs first.
VM_SETSID = "/usr/bin/setsid"
# SSSF's own VM commands run as `VM_SH -c OWN SYSTEM_PATH program args`: PATH is SYSTEM_PATH for the
# program and what it starts. OWN_THEN keeps the provider's PATH after it, for a tool outside the system folders.
OWN = 'PATH=$0; export PATH; exec "$@"'
OWN_THEN = 'PATH="$0${PATH:+:$PATH}"; export PATH; exec "$@"'
# The file names `start` runs from the path `open` resolved and checked.
AGENT_BINS = ("claude", "pi")
# The owners a file or folder above one may have. Tests add their own uid, since a stand-in can't chown.
ROOT_UIDS = ("0",)
# One line per argument: a bare name is looked up under the first argument (SYSTEM_PATH), an
# absolute path is tested with [ -x ] as the launcher does. Prints name, path and any #! line.
RESOLVE = ('PATH=$1; shift; for n in "$@"; do '
           'case $n in /*) if [ -x "$n" ]; then p=$n; else printf "%s\\tmissing\\n" "$n"; continue; fi;; '
           '*) p=$(command -v "$n" 2>/dev/null); '
           'case $p in /*) ;; *) printf "%s\\tmissing\\n" "$n"; continue;; esac;; esac; '
           'l=$(head -c 300 "$p" 2>/dev/null | head -n 1); case $l in "#!"*) ;; *) l=;; esac; '
           'printf "%s\\t%s\\t%s\\n" "$n" "$p" "$l"; done')
# For each path (or its nearest existing parent) and its readlink -f: the owner of it and of every folder up to /.
OWNERS = ('PATH=$1; shift; for p in "$@"; do '
          'while [ ! -e "$p" ] && [ "$p" != / ]; do p=$(dirname "$p"); done; '
          'for q in "$p" "$(readlink -f "$p")"; do while :; do stat -c "%u %n" "$q"; '
          '[ "$q" = / ] && break; q=$(dirname "$q"); done; done; done')
GUARD_LAUNCHER = "sssf_refuse"
REFUSE_SCRIPT = "sssf_refuse.py"
MAJOR_MINOR = re.compile(r"\d+\.\d+", re.ASCII)
UV_DROPPED = ("UV_PROJECT_ENVIRONMENT",)   # set per run by worktree._own_environment: the run's, not the engineer's
ANSWER_MAX = 200   # how much of a bad Python answer a message keeps
PASSED = ("SSSF_", "OBS_")          # the host variables a VM command gets, with UV_PYTHON (vm_python)
HELD = ("OBS_AUTH_TOKEN",)          # named variables no VM command gets, whatever PASSED says
PI_NO_CACHE = {"JITI_FS_CACHE": "false"}   # must match agent_pi.NO_EXTENSION_CACHE (a test pins it)
PI_NO_COMPILE_CACHE = {"NODE_DISABLE_COMPILE_CACHE": "1"}   # must match agent_pi.NO_COMPILE_CACHE (a test pins it)
# The names Claude Code reads as an API key; they match agent_cc.API_KEY_VARS. A VM
# command whose env holds one is refused.
KEY_NAMES = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
AGENT_SECONDS = 30 * 60             # what an agent call may need of a session
COMMAND_SECONDS = 60                # what a command with no timeout may need: git, a read
MARGIN_SECONDS = 30
# How long an SDK call may run past the time its command asked for. The
# SDKs wait on a running command with no timeout of their own, so a dropped
# connection held run 80481cd6 for 15.7 minutes, until the host's TCP gave up.
CALL_SECONDS = 120
# An agent's output stream has no deadline of its own either, and a dropped
# connection can hold it with nothing in flight for TCP to retry. After
# QUIET_SECONDS with no line the host asks the VM whether the agent still runs
# (decisions 28 to 35 in docs/designs/remote-sandboxes.md). Once the agent is
# gone or stopped, its stream gets DRAIN_SECONDS to end before it counts as dead.
QUIET_SECONDS = 120
DRAIN_SECONDS = 10
POLL_SECONDS = 1.0
# The obs relay (decisions 37 to 50): its folder in the VM, outside the clone,
# and how long it may take to say which port it listens on.
OBS_ROOT = "/tmp"
RELAY_START_SECONDS = 10
RELAY_SECONDS = 30          # each of the relay's own SDK calls
# The relay, then its follower on the relay's file as the live stream, in one
# session of their own: one pkill stops both. The relay's port line comes
# first. Both are the same Node script, which waits on the pipe before it
# writes more; `tail` died on the first full pipe, since node makes the
# shared pipe non-blocking. The relay's pid goes beside the session id, so
# the host can tell at the end whether it died during the call.
RELAY_SHELL = ('echo $$ > "$0"; "$3" "$1" "$2" & echo $! > "$0.relay"; '
               'exec "$3" "$1" --follow "$2"')   # $3: the node path _check_bins resolved
# Run at the end of a call: says whether the relay and its follower were
# still up, then stops both.
# A zombie counts as down: the relay's parent is the follower, which never
# reaps it. The state is the field after the last ")" in /proc/<pid>/stat.
RELAY_STOP = ('up() { p=$(cat "$1" 2>/dev/null) || return 1; '
              's=$(sed "s/.*) //" "/proc/$p/stat" 2>/dev/null | cut -d" " -f1); '
              '[ -n "$s" ] && [ "$s" != Z ]; }; '
              'r=down; up "$0.relay" && r=up; f=down; up "$0" && f=up; '
              'echo "relay=$r follower=$f"; pkill -KILL -s "$(cat "$0")"')
# The sweep after an agent call. A process is `pid:starttime` (field 22 of /proc/<pid>/stat, the 20th word
# after the last ") "; the file is read whole because comm can hold a newline or ")"). _PROCS lists the
# non-zombie processes. _SWEEP ($1 kill or left, the rest the baseline's words) skips zombies, the baseline,
# and its own shell with every ancestor; `kill` sends KILL to the rest, for up to SWEEP_ROUNDS rounds; `left`
# prints "pid base64(comm)" for each remaining, then done.
SWEEP_ROUNDS = 5
SWEEP_SECONDS = 60
# info PID sets st (state), pp (parent) and start (field 22) from /proc/PID/stat, read with builtins only
# (no program per pid, so a leftover that kills every `cat` can't blind the sweep); it fails when the file
# can't be read. dead PID: a zombie with at most one entry in /proc/PID/task (a zombie leader whose other
# threads still run is alive). kernel: the flags (field 9, $8 after the pid is put first) hold PF_KTHREAD,
# so a kernel thread is never a leftover. kept PID: the process, or any parent above it up to (not
# including) pid 1 or an ancestor of the sweep's own shell, ran before the agent started (is in the
# baseline), so what a pre-call service started for the agent is not a leftover. kept overwrites what
# info read, so it is called last. All are tested under dash and bash.
_INFO = ('info() { s=; { while IFS= read -r l || [ -n "$l" ]; do s="$s $l"; done < "/proc/$1/stat"; } 2>/dev/null\n'
         '         [ -n "$s" ] || return 1; r=${s##*) }; set -- "$1" $r; st=$2; pp=$3; fl=$8; start=${21}; }\n'
         'dead() { [ "$st" = Z ] || return 1; set -- /proc/$1/task/[0-9]*; [ $# -le 1 ]; }\n'
         'kernel() { [ $((fl & 2097152)) -ne 0 ]; }\n'
         'kept() { k=$1; while :; do info "$k" || return 1\n'
         '         case $anc in *" $k "*) return 1;; esac; [ "$k" = 1 ] && return 1\n'
         '         case $base in *" $k:$start "*) return 0;; esac; k=$pp; [ "${k:-0}" = 0 ] && return 1; done; }\n')
_PROCS = (_INFO + 'for d in /proc/[0-9]*; do p=${d#/proc/}; info "$p" || continue; '
          'dead "$p" && continue; kernel && continue; [ -n "$start" ] && echo "$p:$start"; done; echo done')
# `targets` fills t (readable, alive, not baseline, not an ancestor) and u (a /proc folder whose stat can't
# be read: reported as "<pid> ?", never killed).
_SWEEP = (_INFO + 'mode=$1; shift; base=" $* "; anc=" "; q=$$; '
          'while [ -n "$q" ] && [ "$q" != 0 ]; do anc="$anc$q "; info "$q" || break; q=$pp; done\n'
          'targets() { t=; u=; for d in /proc/[0-9]*; do p=${d#/proc/}; case $anc in *" $p "*) continue;; esac; '
          'if info "$p"; then dead "$p" && continue; kernel && continue; kept "$p" && continue; t="$t $p"; '
          'else [ -e "/proc/$p" ] && u="$u $p"; fi; done; }\n'
          'if [ "$mode" = kill ]; then n=0; while [ $n -lt ROUNDS ]; do targets; [ -z "$t" ] && break; '
          'for p in $t; do kill -KILL "$p" 2>/dev/null; done; n=$((n+1)); sleep 0.2; done; exit 0; fi\n'
          'targets; for p in $t; do printf "%s " "$p"; base64 -w0 < "/proc/$p/comm" 2>/dev/null; echo; done; '
          'for p in $u; do echo "$p ?"; done; echo done').replace("ROUNDS", str(SWEEP_ROUNDS))


# The tools a VM must have, by what the roster runs (docs/designs/remote-sandboxes.md,
# "As built: the tool check"). `min` is the oldest version SSSF has run on, or
# the tool's own floor; a VM below it fails before any agent starts. `tested`
# is the newest major SSSF has run on: a newer one is noted in the trace, not
# refused, because Vercel updates its image on its own. These version commands use the VM's PATH
# at `open`; `claude` and `pi` are then started by the resolved path `_check_bins` checks.
TOOLS = {
    "git":    {"command": "git --version"},
    "uv":     {"command": "uv --version"},
    "claude": {"command": "claude --version", "min": "2.1.312", "tested": 2, "for": "claude_code"},
    "node":   {"command": "node --version", "min": "22.19.0", "for": "pi"},   # pi's engines field
    "pi":     {"command": "NODE_DISABLE_COMPILE_CACHE=1 pi --version", "min": "1.4.0", "tested": 1, "for": "pi"},
}
MISSING = "missing"
FOUND = "found"
# The repo's own commands (quality.py's checks, repo.yaml's worktree_setup) are
# looked up too: the quality.py beside this module, read as text, never run.
QUALITY_FILE = Path(__file__).with_name("quality.py")
QUALITY_MAX = 1024 * 1024
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,63}", re.ASCII)
# A constant script: names are positional arguments, never part of its text.
LOOKUP = 'for n in "$@"; do if command -v "$n" >/dev/null 2>&1; then echo y; else echo n; fi; done'
SKIPPED_MAX = 50
# The pi the 2026-11-03 ChatGPT live check ran. Both image scripts (the OpenShell
# Containerfile and scripts/e2b_template.py) read it.
# tests/test_agent_pi.py pins what this pi loads under --no-extensions (no built-in
# extension, so no mcp.json); a new pin means reading that again.
PI_VERSION = "1.5.0"


def _version(text: str) -> tuple[int, ...] | None:
    found = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text)
    return tuple(int(n) for n in found.groups() if n is not None) if found else None


def harnesses(cfg) -> set[str]:
    """The coding agents a roster uses."""
    return {a.coding_agent for a in getattr(cfg, "agents", None) or []}


def tools_needed(cfg) -> list[str]:
    """The TOOLS a roster's agents need in the VM, in TOOLS order. A roster with an agy agent is
    refused: agy runs only on the host under agentsh, so a caller that skipped check_roster stops here."""
    from . import agy_guard
    agy_guard.refuse_roster(cfg, "a sandbox VM")
    agents = harnesses(cfg)
    return [name for name, tool in TOOLS.items() if tool.get("for") in (None, *agents)]


# --- the repo's own commands, read as text ------------------------------------
# The tool check also looks up, in the VM, the command names quality.py's checks
# and repo.yaml's worktree_setup run. quality.py is parsed, never imported or
# called; whatever can't be judged gets a row in `skipped`.

def _row(source: str, what, why: str) -> dict[str, str]:
    return {"from": source, "what": str(what)[:120], "why": why}


def _argv_commands(value: ast.expr, source: str, commands: list, skipped: list) -> None:
    """Read one `argv=` value: commands are (source, text, is_shell) triples."""
    shown = ast.unparse(value)
    if isinstance(value, (ast.List, ast.Tuple)) and value.elts \
            and isinstance(value.elts[0], ast.Constant) and isinstance(value.elts[0].value, str):
        first = value.elts[0].value
        commands.append((source, first, False))
        if first in ("sh", "bash") and len(value.elts) >= 2:
            flag = value.elts[1]
            if len(value.elts) >= 3 and isinstance(flag, ast.Constant) and flag.value == "-c":
                third = value.elts[2]
                if not (isinstance(third, ast.Constant) and isinstance(third.value, str)):
                    skipped.append(_row(source, shown, "shell string isn't a literal"))
                elif first == "sh":
                    commands.append((source, third.value, True))
                else:
                    # bash builtins (pushd, shopt, let) are unknown to the sh the lookup runs under
                    skipped.append(_row(source, shown, "bash string: looked up under sh"))
            else:
                skipped.append(_row(source, shown, "shell flags aren't read"))
        return
    if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func.id == "_placeholder":
        skipped.append(_row(source, shown, "placeholder"))
    else:
        skipped.append(_row(source, shown, "argv isn't a literal list"))


def _argv_calls(node: ast.AST) -> list[ast.expr]:
    return [kw.value for call in ast.walk(node) if isinstance(call, ast.Call)
            for kw in call.keywords if kw.arg == "argv"]


def _holds_spec(node: ast.AST) -> bool:
    for call in ast.walk(node):
        if isinstance(call, ast.Call):
            func = call.func
            if any(kw.arg == "argv" for kw in call.keywords) \
                    or (isinstance(func, ast.Name) and func.id == "QualityCheckSpec") \
                    or (isinstance(func, ast.Attribute) and func.attr == "QualityCheckSpec"):
                return True
    return False


def quality_commands(path: Path) -> tuple[list[tuple[str, str, bool]], list[dict[str, str]]]:
    """The commands quality.py's blocks run, read as text: `(commands, skipped)`.
    A command is `(source, text, is_shell)`. Nothing is imported or run."""
    commands: list[tuple[str, str, bool]] = []
    skipped: list[dict[str, str]] = []
    try:
        if path.stat().st_size > QUALITY_MAX:
            return [], [_row("quality.py", path.name, "quality.py is over 1 MiB")]
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError, RecursionError, MemoryError) as error:
        return [], [_row("quality.py", f"{path.name}: {type(error).__name__}", "quality.py couldn't be read")]
    defs: dict[str, ast.AST] = {}
    bound: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs[node.name] = node
        elif isinstance(node, ast.ClassDef):
            bound.add(node.name)
        elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            bound.update(n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name))
    # A def under if/try/with/for/while/match may not be the one the host runs: not read.
    nested = {inner.name for node in tree.body
              if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
              for inner in ast.walk(node) if isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef))}
    entries = {name: defs[name] for name in ("run_quality", "run_tests") if name in defs}
    loaded: dict[str, None] = {}
    for entry in entries.values():
        for n in ast.walk(entry):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                loaded[n.id] = None
    listed: dict[str, ast.AST] = {}
    for name in loaded:
        if name in entries:
            continue
        if name in defs:
            listed[name] = defs[name]
        elif name in nested:
            skipped.append(_row(f"quality:{name}", name, "defined under if/try/with"))
        elif name in bound:
            skipped.append(_row(f"quality:{name}", name, "not a def"))
    for name, node in defs.items():
        if name not in entries and name not in listed and _holds_spec(node):
            skipped.append(_row(f"quality:{name}", name, "not named in run_quality or run_tests"))
    if not listed:
        skipped.append(_row("quality.py", path.name, "no block named in run_quality or run_tests"))
    for name, node in {**entries, **listed}.items():
        calls = _argv_calls(node)
        if not calls and name in listed:
            skipped.append(_row(f"quality:{name}", name, "no argv= list"))
        for value in calls:
            _argv_commands(value, f"quality:{name}", commands, skipped)
    return commands, skipped


SHELL_PLAIN = re.compile(r"[A-Za-z0-9_ \t./:@%+,=&|;-]*")
SHELL_BARE = {"export", ".", "source", "alias", "eval", "hash", "set", "unset"}


def _segments(text: str) -> list[list[str]] | None:
    """The word lists of a plain shell string's segments, or None when it isn't read."""
    if not SHELL_PLAIN.fullmatch(text) or "PATH" in text:
        return None
    segments = []
    for part in re.split(r"&&|\|\||;|\|", text):
        words = part.split()
        if not words or "&" in part:
            return None
        if "=" in words[0] or words[0] in SHELL_BARE:
            return None
        segments.append(words)
    return segments


def shell_words(text: str) -> list[str] | None:
    """The first word of each segment of a plain shell string; None when skipped."""
    segments = _segments(text)
    return None if segments is None else [words[0] for words in segments]


def _may_install(name: str, pool: list[str]) -> bool:
    pattern = re.compile(rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])")
    return any(pattern.search(text) for text in pool)


def repo_commands(quality_file: Path, setup: list[str], known) -> tuple[dict[str, str], list[dict[str, str]]]:
    """`(names, skipped)`: the command names to look up in the VM, each mapped to
    the source that named it first (quality.py's first), and a row for what isn't."""
    commands, skipped = quality_commands(quality_file)
    pool: list[str] = []
    for index, entry in enumerate(setup):
        segments = _segments(str(entry))
        source = f"worktree_setup:{index}"
        if segments is None:
            pool.append(str(entry))
            skipped.append(_row(source, entry, "not a plain shell string"))
            continue
        pool.extend(word for words in segments for word in words[1:])
        commands.extend((source, words[0], False) for words in segments)
    names: dict[str, str] = {}
    for source, text, is_shell in commands:
        if is_shell:
            words = shell_words(text)
            if words is None:
                skipped.append(_row(source, text, "not a plain shell string"))
                continue
            # a shell string inside quality.py: its first words are commands too
            candidates = words
        else:
            candidates = [text]
        for name in candidates:
            if "/" in name:
                skipped.append(_row(source, name, "a path"))
            elif not NAME.fullmatch(name):
                skipped.append(_row(source, name, "not a plain command name"))
            elif name in known:
                continue
            elif _may_install(name, pool):
                skipped.append(_row(source, name, "worktree_setup may install it"))
            else:
                names.setdefault(name, source)
    return names, skipped


def judge_tools(found: dict[str, str]) -> tuple[list[str], list[str]]:
    """What stops the run, and what is only noted, for the versions found."""
    problems, notes = [], []
    for name, text in found.items():
        tool, version = TOOLS[name], _version(text)
        if text == MISSING or version is None:
            problems.append(f"{name} is {'missing' if text == MISSING else f'unreadable ({text[:60]!r})'}")
            continue
        if "min" in tool and version < _version(tool["min"]):
            problems.append(f"{name} is {'.'.join(map(str, version))}, and SSSF needs {tool['min']} or later")
        elif "tested" in tool and version[0] > tool["tested"]:
            notes.append(f"{name} {'.'.join(map(str, version))} is a newer major than SSSF has run on "
                         f"({tool['tested']}.x); the run goes on")
    return problems, notes


CPU_READ = ("awk -v hz=\"$(getconf CLK_TCK)\" "
            "'/^cpu /{printf \"%.2f\\n\", ($2+$3+$4+$7+$8+$9)/hz; exit}' /proc/stat")


def require_sdk(provider: str, module: str, requirement: str) -> None:
    """Make sure the provider's SDK can be imported, before the run starts.

    The chains don't declare it, so a run without --sandbox never fetches it.
    A sandbox run without it starts again once, under `uv run --with`. The start again
    happens in session.ensure's `sandbox.prepare`, before `worktree.enter`, so the working
    folder is the launch folder. The start again passes --no-config and an absolute --python
    (utils.own_uv_run), so uv reads no uv.toml, pin file or .venv. From inside a worktree it
    still refuses: that folder's .env and sys.argv[0] are a VM run's agent's to commit."""
    try:
        importlib.import_module(module)
    except ImportError:
        if os.environ.get("SSSF_SANDBOX_SDK"):
            raise SystemExit(f"--sandbox {provider} needs {requirement}, and uv could not add it")
        from . import worktree
        try:
            inside = worktree.in_run_worktree()
        except worktree.WorktreeError as error:
            inside = False
            if worktree.checkout_here():
                raise SystemExit(f"SSSF won't fetch {requirement} from {Path.cwd()}: git can't "
                                 f"answer there ({error}). Launch from the main checkout.") from None
        if inside:
            raise SystemExit(f"SSSF won't fetch {requirement} from inside the worktree {Path.cwd()}, "
                             "because uv would read that folder's config. Launch from the main "
                             f"checkout, {worktree.main_checkout()}.")
        from .utils import own_uv_run
        argv = own_uv_run("--quiet", "--with", requirement, sys.argv[0], *sys.argv[1:])
        os.environ["SSSF_SANDBOX_SDK"] = "1"     # after the lookup, which can refuse
        os.execvp("uv", argv)


def _token() -> str:
    if not TOKEN_FILE.is_file():
        raise SandboxFailed(f"no Claude token at {TOKEN_FILE}. Run `claude setup-token` in a "
                            "terminal and save CLAUDE_CODE_OAUTH_TOKEN=<token> there, mode 600.")
    for line in TOKEN_FILE.read_text().splitlines():
        key, _, value = line.strip().partition("=")
        if key == "CLAUDE_CODE_OAUTH_TOKEN" and value.strip():
            return value.strip().strip('"').strip("'")
    raise SandboxFailed(f"{TOKEN_FILE} has no CLAUDE_CODE_OAUTH_TOKEN line")


def _key_check(env) -> None:
    """Refuse when `env` holds an API key under a name Claude Code reads."""
    for name in KEY_NAMES:
        if env.get(name):
            raise SandboxFailed(f"{name} would reach the VM, and there it would win over the "
                                "subscription token. Unset it before a sandbox run.")


def credentials(keys: tuple[str, ...], reaches=None) -> None:
    """`reaches` is the env a VM command would get; None judges the whole host env."""
    missing = [k for k in keys if not os.environ.get(k)]
    if missing:
        raise SandboxFailed(f"{', '.join(missing)} not set. Put them in the repo's .env; "
                            "see docs/designs/remote-sandboxes.md, decision 19.")
    _key_check(os.environ if reaches is None else reaches)


def _host_git(*args: str, cwd: Path) -> str:
    from .utils import GIT_NO_PROGRAMS
    done = subprocess.run(["git", *GIT_NO_PROGRAMS, *args], cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        raise SandboxFailed(f"git {' '.join(args)} failed on the host: {done.stderr.strip()}")
    return done.stdout.strip()


def _host_git_with(args: list[str], cwd: Path, env: dict, input: bytes | None = None) -> str:
    """`_host_git` with extra environment and bytes on stdin. Same no-programs flags."""
    from .utils import GIT_NO_PROGRAMS
    done = subprocess.run(["git", *GIT_NO_PROGRAMS, *args], cwd=cwd, capture_output=True,
                          input=input, env={**os.environ, **env})
    if done.returncode != 0:
        raise SandboxFailed(f"git {' '.join(args)} failed on the host: "
                            f"{done.stderr.decode(errors='replace').strip()}")
    return done.stdout.decode(errors="replace").strip()


def _bundle_head(data: bytes, synced: str) -> str:
    """The head sha in a bundle's header, after checking its shape: version 2 or 3,
    no `@filter`, one prerequisite and it is `synced`, one `HEAD` ref. Anything
    else raises SandboxFailed. The VM's own answer for HEAD is never used."""
    from . import permissions
    head = data.split(b"\n\n", 1)[0].decode("utf-8", "replace").split("\n")
    if not head or head[0] not in ("# v2 git bundle", "# v3 git bundle"):
        raise SandboxFailed("the VM's bundle has no v2 or v3 bundle header")
    needs = [line[1:].split(" ", 1)[0] for line in head[1:] if line.startswith("-")]
    refs = [line for line in head[1:] if line and line[0] not in "-@"]
    if any(line.startswith("@filter") for line in head[1:]):
        raise SandboxFailed("the VM's bundle holds a filter, which the host won't unpack")
    if needs != [synced] or len(refs) != 1 or not refs[0].endswith(" HEAD"):
        raise SandboxFailed("the VM's bundle is not one HEAD on top of the last sync")
    tip = refs[0].split(" ", 1)[0]
    if not permissions._SHA.match(tip):
        raise SandboxFailed("the VM's bundle head is not a commit id")
    return tip


def _host_python(tree: Path, problems: list[str] | None = None) -> str:
    """The Python, as major.minor, that the host's first Python (no floor) gives.
    The VM's Python is `vm_python`, which prefers repo.yaml's `sandbox_python`.

    No file in the checkout picks the interpreter: uv runs with `--no-config --no-project
    --system`, so `.python-version`, `.python-versions`, `.venv/`, `uv.toml` and
    `pyproject.toml` are not read, and PATH is cleaned of relative and empty entries
    (utils.lookup_env), so no `python3` in the checkout runs. `tree` is only the working
    folder. The environment (UV_PYTHON, UV_PYTHON_PREFERENCE, UV_CONFIG_FILE ...) is the
    engineer's, except UV_PROJECT_ENVIRONMENT, which a host `just rebase` sets per run and
    which is dropped for this call.

    The VM's uv would pick its own: a `.python-version` is often untracked,
    so the clone doesn't have it, and the VM's image has another Python. A
    repo's tests can depend on the version, as argparse's help text does.
    The interpreter runs with `-I -S`, so nothing at its startup can print.
    "" when the host has no uv or no Python. "" too, with one line added to
    `problems`, when the answer isn't a major.minor."""
    problem = ""
    try:
        from . import utils
        env = utils.lookup_env({k: v for k, v in os.environ.items() if k not in UV_DROPPED})
        if not env["PATH"]:
            return ""
        found = subprocess.run(list(utils.HOST_PYTHON_FIND), cwd=tree, capture_output=True,
                               text=True, timeout=60, env=env)
        if found.returncode != 0:
            return ""
        interpreter = found.stdout.strip()
        if not interpreter:
            return ""
        if not os.path.isabs(interpreter):
            raise ValueError(f"not an absolute path: {interpreter[:ANSWER_MAX]!r}")
        version = subprocess.run([interpreter, "-I", "-S", "-c",
                                  "import sys; print('%d.%d' % sys.version_info[:2])"],
                                 capture_output=True, text=True, errors="replace", timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    except ValueError as error:     # uv's stdout didn't decode, or held a NUL
        problem = f"`uv python find` printed no usable path ({str(error)[:ANSWER_MAX]!r})"
    else:
        if version.returncode != 0:
            return ""
        answer = version.stdout.strip()
        if MAJOR_MINOR.fullmatch(answer):
            return answer
        problem = (f"the interpreter uv picks, {interpreter[:ANSWER_MAX]!r}, printed "
                   f"{answer[:ANSWER_MAX]!r}, not a Python major.minor")
    if problems is not None:
        problems.append(problem)
    return ""


PIN_LINE = re.compile(r"(?:cpython-?|python)?(\d+)\.(\d+)(?:\.\d+)?", re.ASCII)


def pinned_python(main: Path) -> tuple[str, str]:
    """(major.minor, why) from the main checkout's `.python-version`, read as text only.
    The first line that is neither blank nor a `#` comment counts. ("", "") when the file is
    missing or has no such line; ("", reason) when the line is not a plain version. The
    file's text is never passed to a program, and never put in the reason."""
    try:
        with open(main / ".python-version", "rb") as handle:
            text = handle.read(4096).decode("utf-8", errors="replace")
    except OSError:
        return "", ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        found = PIN_LINE.fullmatch(line)
        if found:
            return f"{found.group(1)}.{found.group(2)}", ""
        return "", ".python-version holds a line that is not a plain version like 3.12"
    return "", ""


def vm_python(main: Path, problems: list[str] | None = None, notes: list[str] | None = None) -> str:
    """repo.yaml's sandbox_python in the main checkout when set, else a plain `.python-version`
    there, else _host_python(main, problems).

    Always called with the main checkout, never a run's worktree: an agent's commit can
    change the worktree's repo.yaml. Fails closed: a repo.yaml that can't be read or
    validated raises ValueError (or OSError) and never falls back to the host's uv."""
    import yaml
    from . import repo_settings
    try:
        setting = repo_settings.load(main).sandbox_python
    except yaml.YAMLError as error:
        raise ValueError(f"{main / repo_settings.PATH}: {error}") from None
    if setting is not None:
        return setting
    pinned, why = pinned_python(main)
    if pinned:
        return pinned
    if why and notes is not None:
        notes.append(f"{why}, so the VM gets the host Python's version")
    return _host_python(main, problems)


def _tar(folder: Path) -> bytes:
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        tar.add(folder, arcname=".")
    return buffer.getvalue()


def _git_verb(argv: list[str]) -> str:
    """The subcommand of a git argv, past any `-c key=value` options."""
    if not argv or argv[0] != "git":
        return ""
    i = 1
    while i < len(argv) and argv[i] == "-c":
        i += 2
    return argv[i] if i < len(argv) else ""


class RemoteProcess:
    """An agent in the VM. Its pid is a negative stand-in, unique in the run:
    the trace records it, and `just kill` knows not to signal it on the host.

    Its output is read by a thread of its own, so the runner's read loop can
    stop waiting on a stream that has gone dead. When it does, the silence
    watchdog the runner watches it with (`watched`) is told, and the runner
    raises SilentStop for it."""

    def __init__(self, box: "Remote", process, sid_file: str, pid: int, relay: "_Relay | None" = None,
                 baseline: list[str] | None = None):
        self._baseline = baseline if baseline is not None else []
        self._box, self._process, self._sid_file = box, process, sid_file
        self._relay = relay
        self.pid = pid
        self._lines: queue.Queue = queue.Queue()
        self._stopped = threading.Event()
        self._abandoned = False       # the read ended before the stream did
        self._silent = False          # the VM didn't answer the probe
        self._dog = None
        self._done = False
        self._ending = False          # wait() has begun its end-of-call work: stop_tree runs no sweep
        self.started = time.time()
        threading.Thread(target=self._pump, args=(process.stdout,), daemon=True,
                         name=f"sssf-{box.name}-stream").start()
        self.stdout = self._read()
        self.stderr = _Stderr(self, process.stderr) if process.stderr is not None else None

    def watched(self, dog) -> None:
        self._dog = dog

    def _pump(self, source) -> None:
        try:
            for line in source:
                self._lines.put(line)
        except BaseException as error:      # the runner sees the stream's own error
            self._lines.put(error)
        finally:
            self._lines.put(None)

    def _read(self):
        heard = time.monotonic()
        ending = None                       # (since, why): the agent is gone or stopped
        while True:
            try:
                item = self._lines.get(timeout=POLL_SECONDS)
            except queue.Empty:
                now = time.monotonic()
                if ending is None and self._stopped.is_set():
                    ending = (now, "")
                if ending is None and now - heard >= QUIET_SECONDS:
                    alive = self._alive()
                    if alive:
                        heard = time.monotonic()
                        continue
                    if alive is None:
                        self._silent = True
                        self._lose("didn't answer when SSSF checked on the agent")
                        return
                    ending = (time.monotonic(), "said the agent had exited, but its stream never ended")
                if ending and time.monotonic() - ending[0] >= DRAIN_SECONDS:
                    self._abandoned = True
                    if ending[1]:
                        self._lose(ending[1])
                    return
                continue
            if item is None:
                return
            if isinstance(item, BaseException):
                raise item
            heard = time.monotonic()
            yield item

    def _alive(self) -> bool | None:
        """Whether the agent's session still has a live process (a zombie
        doesn't count), read from /proc so it needs no `ps`. None when the VM
        doesn't answer. A probe that can't tell says alive: keep reading, and
        the silence watchdog bounds it."""
        try:
            done = self._box._own(VM_SH, ["-c", _PROBE, self._sid_file])
        except Exception:
            return None
        return (done.stdout or "").strip() != "gone"

    def _lose(self, why: str) -> None:
        self._abandoned = True
        if self._dog is not None:
            self._dog.lose(why)
        if not self._stopped.is_set():
            try:
                self.stop_tree()            # once; the VM's end stops it otherwise
            except Exception:
                pass

    def wait(self) -> int:
        # Once stopped, or with its stream dead, the agent is gone or the VM may
        # be: a short wait, and no error of its own to hide why the call ended.
        # Otherwise, past the session's end the provider has stopped the VM.
        quick = self._abandoned or self._stopped.is_set()
        reach = not self._silent
        try:
            code = self._box._call(self._process.wait,
                                   deadline=CALL_SECONDS if quick else self._box.limit + CALL_SECONDS)
        except Exception:
            reach = False                   # the VM may be gone: ask it nothing more for obs
            self._begin_ending()
            if not quick:
                self._close_relay(reach)
                if not self._done:
                    self._done = True
                    self._record(self._sweep())   # the error below leaves the call
                raise
            code = -1
        self._begin_ending()
        self._close_relay(reach)            # the agent has exited, so its extension has flushed
        if not self._done:
            self._done = True
            self._record(self._sweep())     # after the relay's stop, before the write check, the handoff, anything that can fail
            try:
                self._box._call_end(self.started)
            except Exception:
                pass
            try:
                self._box.handoff_out()
            except Exception:
                if not (self._dog is not None and self._dog.hung):
                    raise           # a call that keeps its result needs its handoff
        return code

    def _record(self, failure: str | None) -> None:
        """A survivor or a sweep that failed is recorded on the box and logged; nothing is raised while a
        call ends. `agents.send` stops the run after the result is recorded, and `Remote.start` refuses."""
        if failure:
            self._box.leftovers = failure
            try:
                self._box._log("sandbox_leftovers", {"vm": self._box.vm, "why": failure}, type="error")
            except Exception:
                pass

    def _close_relay(self, reach: bool) -> None:
        if self._relay is not None:
            relay, self._relay = self._relay, None
            self._box._close_relay(relay, reach=reach)

    def kill(self) -> None:
        self.stop_tree()

    def _begin_ending(self) -> None:
        with self._box._sweep_lock:         # a stop_tree sweep in flight finishes first
            self._ending = True

    def stop_tree(self) -> None:
        """The baseline's session `pkill` first (what the sweep misses ends as it did), then the sweep, so
        a child that left the session is ended too. After `wait()` began its end-of-call work only the
        `pkill` runs, so no sweep meets another and a late stop never kills a command `wait()` runs."""
        self._stopped.set()
        with self._box._sweep_lock:         # under the lock, so wait()'s last look never sees the pkill's shell
            self._box._own(VM_SH, ["-c", 'pkill -KILL -s "$(cat "$0")"', self._sid_file])
            if not self._ending:
                try:
                    self._box._sweep_now("kill", self._baseline)
                except Exception:
                    pass                    # wait()'s own sweep looks again and records what it finds

    def _sweep(self) -> str | None:
        """Kill, then look for what is left. None when clean, else why the call can't be trusted."""
        try:
            self._box.sweep("kill", self._baseline)
            out = self._box.sweep("left", self._baseline)
        except Exception as error:
            return f"the sweep after the call couldn't run: {str(error)[-300:]}"
        left = []
        for line in out.splitlines():
            if line.strip() == "done":
                continue
            pid, _, b64 = line.strip().partition(" ")
            try:
                comm = base64.b64decode(b64).decode("latin-1").removesuffix("\n") if b64 not in ("", "?") else ""
            except Exception:
                return f"the sweep's answer couldn't be read: {line[:100]!r}"
            left.append(f"pid {pid} (unreadable, not killed)" if b64 == "?" else
                        f"pid {pid} ({repr(comm.encode('latin-1'))[2:-1]})")
        return f"left alive after the kill: {', '.join(left)}" if left else None


# Run once in the verify VM's fresh clone with the patch on stdin ($1 the last sync, $2 the
# host's tree id). The patch goes into the index, the tree id is compared before any file
# is written, then every file is checked out from that index under its own .gitattributes,
# and the index goes back to HEAD (the last sync) so the patch reads as uncommitted work.
_VERIFY_CHECKOUT = r"""set -e
git rm -r -q -f --ignore-unmatch .
git read-tree "$1"
git apply --cached --binary --whitespace=nowarn -
got=$(git write-tree)
if [ "$got" != "$2" ]; then echo "the verify VM built tree $got, not $2" >&2; exit 3; fi
git checkout-index -f -a
git reset -q
"""


# Prints "alive" or "gone" for the session whose id is in the file $0 names.
# /proc/<pid>/stat is "pid (comm) state ppid pgrp session ...", and comm can
# hold spaces or parentheses, so the fields are read after its last ")".
_PROBE = r"""sid=$(cat "$0") || exit 3
for f in /proc/[0-9]*/stat; do
  read -r line < "$f" 2>/dev/null || continue
  set -- ${line##*) }
  if [ "$4" = "$sid" ] && [ "$1" != Z ]; then echo alive; exit 0; fi
done
echo gone"""


class _Relay:
    """An obs relay in the VM, for one agent call. A thread reads its stdout:
    the first line says its port, and each line after it is an event, which
    goes to the call's Forwarder as it comes."""

    def __init__(self, process, sid_file: str, path: str, forwarder: obs_relay.Forwarder):
        # the relay's port line, then tail's lines from the relay's file
        self.sid_file, self.path, self.forwarder = sid_file, path, forwarder
        self.url = ""
        self.live = True                    # the live stream ended as it should
        self.ended = threading.Event()
        self._port: queue.Queue = queue.Queue()
        threading.Thread(target=self._pump, args=(process.stdout,), daemon=True,
                         name="sssf-obs-relay-stream").start()

    def _pump(self, source) -> None:
        first = True
        try:
            for line in source:
                if first:
                    first = False
                    self._port.put(line)
                else:
                    self.forwarder.feed(line)
        except BaseException:
            self.live = False
        finally:
            self._port.put(None)
            self.ended.set()

    def wait_port(self, seconds: float) -> int | None:
        try:
            line = self._port.get(timeout=seconds)
            port = json.loads(line)["sssf_obs_relay"] if line else None
        except (queue.Empty, ValueError, TypeError, KeyError):
            return None
        return port if isinstance(port, int) and not isinstance(port, bool) and 0 < port < 65536 else None


class _Stderr:
    """The agent's stderr. Read in full once its stdout has ended, as before;
    after a stop or a dead stream, read with a deadline, and empty if it has none."""

    def __init__(self, process: RemoteProcess, source):
        self._process, self._source = process, source

    def read(self) -> str:
        if not (self._process._abandoned or self._process._stopped.is_set()):
            return self._source.read()
        try:
            return self._process._box._call(self._source.read, deadline=DRAIN_SECONDS) or ""
        except Exception:
            return ""


def guard_path(path) -> str:
    """Where the VM holds the refusal file `path` names."""
    return f"{GUARD_DIR}/{Path(path).name}"


def launcher_path() -> str:
    """Where the VM holds the launcher that runs the refusal script."""
    return f"{GUARD_DIR}/{GUARD_LAUNCHER}"


def judge_owners(text: str, uids) -> list[str]:
    """The problems in OWNERS' answer: one per path whose owner isn't in `uids`,
    one per line it can't read, one for an empty answer."""
    problems = []
    lines = [line for line in text.splitlines() if line.strip()]
    for line in lines:
        uid, _, path = line.partition(" ")
        if not uid.isdigit() or not path:
            problems.append(f"the owner answer {line[:ANSWER_MAX]!r} can't be read")
        elif uid not in uids:
            problems.append(f"{path} is owned by uid {uid}, not root")
    if not lines:
        problems.append("the VM gave no owners")
    return list(dict.fromkeys(problems))


def owner_check_line(paths) -> str:
    """One shell line for an image build, run as root: for each path and its
    `readlink -f`, every file and folder up to / must be owned by uid 0, or it
    exits 1 naming the first that isn't."""
    quoted = " ".join(shlex.quote(p) for p in paths)
    return (f'for p in {quoted}; do for q in "$p" "$(readlink -f "$p")"; do while :; do '
            '[ "$(stat -c %u "$q")" = 0 ] || { echo "not owned by root: $q" >&2; exit 1; }; '
            '[ "$q" = / ] && break; q=$(dirname "$q"); done; done; done')


def launcher() -> str:
    """The /bin/sh script Claude Code's prefix names in a VM. It runs the
    refusal script on a python3 named by absolute path, with -I, so nothing in
    the agents' home or on PATH loads before the check."""
    pythons = " ".join(GUARD_PYTHONS)
    where = " or ".join(GUARD_PYTHONS)
    return ("#!/bin/sh\n"
            "# SSSF: run sssf_refuse.py on a fixed python3 with -I, so nothing in the agents' home or on PATH loads first.\n"
            f"for p in {pythons}; do\n"
            f'  [ -x "$p" ] && exec "$p" -I {GUARD_DIR}/{REFUSE_SCRIPT} "$@"\n'
            "done\n"
            f'echo "SSSF can\'t check this command: this VM has no python3 at {where}. Nothing ran." >&2\n'
            "exit 126\n")


class Remote:
    """What every provider shares. A provider sets the class attributes and
    writes `_create` and `_delete`."""

    guards_in_image = False     # whether the VM's image already holds the refusal files (OpenShell)
    guard_fix = "Start the run again. If it stops here again, something in the VM is rewriting the file."
    # What to do when claude, pi, setsid, sh, node or the guard folder isn't root's (Vercel's default).
    bins_fix = ("Vercel's image keeps it where the VM's user can write, or outside the system folders, and "
                "SSSF doesn't build that image. Use `--sandbox e2b` or `--sandbox openshell`.")
    name = ""
    keys: tuple[str, ...] = ()
    session_minutes = 45
    owner = ""                  # the VM's own user, who gets the host paths
    errors: tuple[type[BaseException], ...] = ()

    def __init__(self, run, branch: str, project: str):
        self.run_ = run
        self.tree = Path.cwd()
        self.handoff = Path(run.context_handoff_dir)
        self.branch = branch
        self.project = project
        self.limit = float(os.environ.get("SSSF_SANDBOX_SESSION_MINUTES") or self.session_minutes) * 60
        self.sandbox = None
        self.vm = ""
        self.refreshes = 0
        self.processes = 0
        self.installed: set[str] = set()    # paths install() has copied in
        self._obs_target: obs_relay.Target | None = None   # for the next start only
        self._obs_dir = ""
        self._relays: set[_Relay] = set()
        self.synced = ""
        # None: not bound; "": bound, no green round yet; else the last green round's tree.
        self._verified: str | None = None
        self.python = ""
        self.python_problem = ""
        self.tools: dict[str, str] = {}
        self._sweep_lock = threading.Lock()      # one sweep at a time on this box
        self.leftovers = ""                      # why a sweep stopped the run; no agent starts after
        self.node = ""                           # node's path under SYSTEM_PATH, once open resolved it
        self.bins: dict[str, list[str]] = {}    # claude and pi: the argv prefix open resolved and checked
        self._token = ""
        self._created = 0.0
        self._session = 0.0
        self.cpu_seconds: float | None = 0.0
        self._cpu_base: float | None = None

    # What a provider adds to a pi agent's env (`start` only).
    pi_env: dict[str, str] = {}
    # What a provider adds to a Claude Code agent's env: fixed values only.
    cc_env: dict[str, str] = {}

    # --- what a provider writes ---------------------------------------------

    def _create(self):
        """Make the VM, tagged with the project and adw_id. Returns the handle."""
        raise NotImplementedError

    def _delete(self) -> None:
        raise NotImplementedError

    def _call_end(self, started: float) -> None:
        """What a provider does when an agent call ends: `started` is the call's
        start, from time.time(). Must not raise."""
        return

    def _end(self, seconds: float) -> dict:
        """What the provider adds to the run's `sandbox_end` event."""
        return {}

    # --- lifecycle -------------------------------------------------------

    def open(self) -> None:
        """Make the VM and put the run's branch in it. Raises SandboxFailed."""
        credentials(self.keys, {**self._env(None), **self.pi_env, **self.cc_env})
        if harnesses(getattr(self.run_, "cfg", None)) != {"pi"}:
            self._token = _token()
        problems: list[str] = []
        notes: list[str] = []
        from . import worktree
        try:
            main = worktree.main_checkout()
        except worktree.WorktreeError as error:
            if worktree.checkout_here():
                raise SandboxFailed(f"cannot find the main checkout for the Python lookup: {error}") from None
            main = self.tree                    # not a repo at all: nothing of a run's to read
        try:
            self.python = vm_python(main, problems, notes)
        except (ValueError, OSError) as error:
            raise SandboxFailed(f"cannot read sandbox_python for the VM's Python: {error}") from None
        self.python_problem = problems[0] if problems else ""
        try:
            self.sandbox = self._create()
            self.vm = self.sandbox.name
            self._created = self._session = time.monotonic()
            self._cpu_base = self._cpu_now()
            self._log("sandbox", {"provider": self.name, "vm": self.vm,
                                  "session_minutes": self.limit / 60, "python": self.python,
                                  **({"python_note": notes[0]} if notes else {})})
            self._clone()
            self.handoff_in()
            self._check_tools()
            self._check_bins([n for n in AGENT_BINS if n in tools_needed(getattr(self.run_, "cfg", None))])
        except self.errors as error:
            raise SandboxFailed(f"{self.name} would not make or set up the VM: {error}") from None

    def _repo_names(self, known: list[str]) -> tuple[dict[str, str], list[dict[str, str]]]:
        """The repo's command names to look up (name -> source) and the rows for what
        can't be judged. Reads quality.py as text and repo.yaml with yaml.safe_load."""
        setup: list[str] = []
        skipped: list[dict[str, str]] = []
        try:
            from . import repo_settings, worktree
            setup = list(repo_settings.load(worktree.main_checkout()).worktree_setup or [])
        except Exception as error:
            skipped.append(_row("repo.yaml", type(error).__name__, "repo.yaml couldn't be read"))
        try:
            names, more = repo_commands(QUALITY_FILE, setup, set(known))
        except Exception as error:
            return {}, skipped + [_row("quality.py", type(error).__name__, "the commands couldn't be read")]
        return names, skipped + more

    def _check_tools(self) -> None:
        """Read the versions of the tools this run needs, in one call, before any
        agent starts, then look up the command names the repo's quality.py checks
        and worktree_setup run. Records them in the trace; raises SandboxFailed if
        one is missing or too old, so the run fails here, not partway through a call."""
        names = tools_needed(getattr(self.run_, "cfg", None))
        line = "; ".join(f"printf '%s=' {name}; {{ {TOOLS[name]['command']} 2>&1 || echo {MISSING}; }} | head -1"
                         for name in names)
        out = self._must(VM_SH, ["-c", line], path="both")
        found = {name: MISSING for name in names}
        for row in out.splitlines():
            name, _, text = row.partition("=")
            if name in found:
                text = text.strip()
                found[name] = MISSING if not text or "not found" in text else text
        problems, notes = judge_tools(found)
        wanted, skipped = self._repo_names(names)
        tools, missing = dict(found), []
        if wanted:
            listed = list(wanted)
            out = self._must(VM_SH, ["-c", LOOKUP, "sh", *listed], path="given")
            answers = out.split()
            if len(answers) == len(listed) and all(a in ("y", "n") for a in answers):
                for name, answer in zip(listed, answers):
                    tools[name] = FOUND if answer == "y" else MISSING
                    if answer == "n":
                        source, _, block = wanted[name].partition(":")
                        runs = f"quality.py's `{block}` check runs it" if source == "quality" \
                            else "worktree_setup runs it"
                        missing.append(f"{name} is missing; {runs}")
            else:
                skipped += [_row("vm", name, "the VM's answer couldn't be read") for name in listed]
        if len(skipped) > SKIPPED_MAX:
            rest = len(skipped) - (SKIPPED_MAX - 1)
            skipped = skipped[:SKIPPED_MAX - 1] + [_row("", "", f"{rest} more skips not listed")]
        self.tools = tools
        self._log("sandbox_tools", {"vm": self.vm, "tools": tools, "notes": notes,
                                    "problems": problems + missing, "skipped": skipped})
        for note in notes:
            self.run_.console.note(note)
        if missing:
            raise SandboxFailed(f"{self.name} VM {self.vm} can't run this repo's checks or setup: "
                                f"{'; '.join(problems + missing)}. Nothing ran in it. Add the command to "
                                "the VM's image or change the command; see docs/designs/remote-sandboxes.md, "
                                "\"As built: the tool check\".")
        if problems:
            raise SandboxFailed(f"{self.name} VM {self.vm} can't run this roster: {'; '.join(problems)}. "
                                "Nothing ran in it. Pick the other provider, or see "
                                "docs/designs/remote-sandboxes.md, \"As built: the tool check\".")

    def _check_bins(self, names: list[str]) -> None:
        """Once per VM, before any agent: look up setsid, sh, the agents in `names`,
        node, bash and the launcher's Python under SYSTEM_PATH, then check that root owns
        each and every folder above it (and the guard folder). Fills `self.bins`
        with what `start` runs. A user with `sudo` can change an owner after this."""
        out = self._must(VM_SH, ["-c", RESOLVE, "sh", SYSTEM_PATH, VM_SETSID, VM_SH, *names, "node", "bash", *GUARD_PYTHONS])
        found: dict[str, tuple[str, str]] = {}
        for row in out.splitlines():
            key, _, rest = row.partition("\t")
            path, _, shebang = rest.partition("\t")
            found[key] = ("" if path == MISSING else path, shebang)
        problems: list[str] = []
        prefixes: dict[str, list[str]] = {}
        checked = []
        needs_node = False
        for fixed in (VM_SETSID, VM_SH):
            if found.get(fixed, ("", ""))[0]:
                checked.append(fixed)
            else:
                problems.append(f"{fixed} is missing")
        for name in names:
            path, shebang = found.get(name, ("", ""))
            if not path:
                problems.append(f"{name} is not in {SYSTEM_PATH}")
                continue
            checked.append(path)
            words = shebang[2:].split()
            if words[:1] == ["/usr/bin/env"]:
                rest = words[1:]
                if rest[:1] != ["node"]:
                    problems.append(f"{path} starts with `{shebang}`, which SSSF can't start without a PATH lookup")
                    continue
                needs_node = True
                prefixes[name] = ["node", path]
            else:
                prefixes[name] = [path]
        node = found.get("node", ("", ""))[0]
        self.node = node
        if node and needs_node:
            checked.append(node)
        elif needs_node:
            problems.append(f"node is not in {SYSTEM_PATH}")
        elif node:
            # No roster tool starts with node: only the obs relay does. A node that isn't root's turns
            # the relay off (its existing warning); it doesn't stop the run.
            try:
                if judge_owners(self._must(VM_SH, ["-c", OWNERS, "sh", SYSTEM_PATH, node]), ROOT_UIDS):
                    self.node = ""
            except SandboxFailed:
                self.node = ""
        bash = found.get("bash", ("", ""))[0]
        if bash:
            checked.append(bash)
        else:
            problems.append(f"bash is not in {SYSTEM_PATH}")
        for name, prefix in prefixes.items():
            if prefix[0] == "node":
                prefix[0] = node
        python = next((found[p][0] for p in GUARD_PYTHONS if found.get(p, ("", ""))[0]), "")
        if python:
            checked.append(python)
        owners = self._must(VM_SH, ["-c", OWNERS, "sh", SYSTEM_PATH, *checked, GUARD_DIR])
        problems += judge_owners(owners, ROOT_UIDS)
        if problems:
            raise SandboxFailed(f"{self.name} VM {self.vm} can't start its agents from files only root can "
                                f"change: {'; '.join(problems)}. Nothing ran in it. {self.bins_fix}")
        self.bins = prefixes

    def _clone(self) -> None:
        bundle = self.run_.session_dir / "sandbox-in.bundle"
        _host_git("bundle", "create", "-q", str(bundle), self.branch, cwd=self.tree)
        name = _host_git("config", "user.name", cwd=self.tree)
        email = _host_git("config", "user.email", cwd=self.tree)
        # The run's session folder too, not only the handoff in it: a pi agent
        # writes its session files beside the handoff (<session>/<agent>/pi_sessions).
        self._must(VM_SH, ["-c", f'mkdir -p "$1" "$2" "$3" && chown -R {self.owner} "$1" "$2" "$3"',
                          "sh", str(self.tree), str(self.handoff), str(self.run_.session_dir)],
                   sudo=True)
        self._must(VM_SH, ["-c", "cat > /tmp/sssf-in.bundle"], input=bundle.read_bytes())
        self._must("git", ["clone", "-q", "--branch", self.branch, "/tmp/sssf-in.bundle", str(self.tree)])
        for args in (["remote", "remove", "origin"], ["config", "user.name", name],
                     ["config", "user.email", email]):
            self._must("git", args, cwd=str(self.tree))
        self.synced = self._must("git", ["rev-parse", "HEAD"], cwd=str(self.tree)).strip()
        bundle.unlink()

    def close(self, stop: bool = False) -> None:
        """Bring back what the run made, then delete the VM.

        Raises only PermissionBreach, and only with `stop=True` (`Run.finish`): the
        VM's commits were refused. The VM is deleted first either way. The `atexit`
        call tells the engineer instead of raising."""
        from . import permissions
        if self.sandbox is None:
            return
        patch = ""
        breach = None
        for relay in list(self._relays):    # a call the runner left before its wait()
            self._close_relay(relay)
        try:
            self.commits_out()
        except permissions.PermissionBreach as error:
            breach = error
        except Exception as error:
            self._log("sandbox_error", {"vm": self.vm, "error": str(error)[-500:]})
        try:
            done = self._own(VM_SH, ["-c", "git add -A && git diff --cached --binary HEAD"],
                             cwd=str(self.tree))
            if done.returncode == 0 and (done.stdout or "").strip():
                path = self.run_.session_dir / "sandbox-uncommitted.patch"
                session_files.write(path, done.stdout, self.run_.data_root)
                patch = str(path)
        except Exception as error:   # the VM may already be gone; deleting it still matters
            self._log("sandbox_error", {"vm": self.vm, "error": str(error)[-500:]})
        self._cpu_add()
        seconds = round(time.monotonic() - self._created, 1)
        try:
            self._call(self._delete)
            deleted = True
        except Exception as error:
            deleted = False
            self._log("sandbox_error", {"vm": self.vm, "error": f"delete failed: {error}"[-500:]})
        self._log("sandbox_end", {"provider": self.name, "vm": self.vm, "vm_seconds": seconds,
                                  "refreshes": self.refreshes, "deleted": deleted,
                                  "uncommitted_patch": patch,
                                  "cpu_seconds": None if self.cpu_seconds is None else round(self.cpu_seconds, 1),
                                  **self._end(seconds)})
        if patch:
            self.run_.console.note(f"uncommitted work from the VM is saved, not applied: {patch}")
            self._patch_note(patch)
        self.sandbox = None
        if breach is not None:
            if stop:
                raise breach
            tell = getattr(self.run_.console, "advise", self.run_.console.note)
            tell(f"The VM's commits were refused and did not land: {breach}")

    def _patch_note(self, patch: str) -> None:
        """Name the paths in the saved patch that no agent may write, or that are
        inside the git directory. Applies nothing."""
        from . import permissions
        cfg = getattr(self.run_, "cfg", None)
        if cfg is None:
            return
        try:
            done = subprocess.run([*permissions._REF_READ, "apply", "--numstat", "-z", patch],
                                  cwd=self.tree, capture_output=True)
            if done.returncode != 0:
                raise ValueError(done.stderr)
            words = done.stdout.decode("utf-8", "surrogateescape").split("\0")
            paths, i = [], 0
            while i < len(words):
                head = words[i].split("\t", 2)
                if len(head) == 3 and head[2] == "":       # a rename: both paths follow
                    paths += words[i + 1:i + 3]
                    i += 3
                else:
                    paths += head[2:3]
                    i += 1
        except Exception:
            self.run_.console.note("couldn't list the paths in the VM's patch: read it before "
                                   "you apply it")
            return
        bad = [p for p in dict.fromkeys(paths) if p and (
            permissions._in_git_dir(p)
            or not any(permissions.permitted(p, a, cfg) for a in cfg.agents))]
        if bad:
            shown = ", ".join(permissions._said_line(p) for p in bad[:20])
            more = f" and {len(bad) - 20} more" if len(bad) > 20 else ""
            self.run_.console.note(
                f"the patch holds paths no agent may write, read it before you apply it: "
                f"{shown}{more}")

    # --- the Sandbox protocol -----------------------------------------------

    def run(self, command, *, cwd=None, env=None, timeout=None,
            shell: bool = False, text: bool = True) -> subprocess.CompletedProcess:
        return self._run(command, cwd=cwd, env=env, timeout=timeout, shell=shell, text=text)

    def _run(self, command, *, cwd=None, env=None, timeout=None, shell: bool = False,
             text: bool = True, sync=None) -> subprocess.CompletedProcess:
        argv = [VM_SH, "-c", command] if shell else ([command] if isinstance(command, str) else list(command))
        self._refresh(timeout or COMMAND_SECONDS)
        started = time.monotonic()
        # A bare "sh" from a caller that also runs on the host (permissions.py, worktree.py, a quality.py
        # check) starts as VM_SH here, so none on the VM's PATH runs first. Only the program word changes.
        program, rest = (VM_SH if argv[0] == "sh" else argv[0]), argv[1:]
        if program == "git":    # a bare git, and what it starts, get PATH = SYSTEM_PATH, as SSSF's own commands do
            program, rest = VM_SH, ["-c", OWN_THEN, SYSTEM_PATH, "git", *rest]
        done = self._call(self.sandbox.run_process, program, rest, cwd=self._cwd(cwd),
                          env=self._env(env), capture_output=True, kill_after=timeout,
                          deadline=(timeout or COMMAND_SECONDS) + CALL_SECONDS)
        out, err = done.stdout or "", done.stderr or ""
        if timeout and done.returncode != 0 and time.monotonic() - started >= timeout - 1:
            raise subprocess.TimeoutExpired(command, timeout, output=out, stderr=err)
        if done.returncode == 0 and _git_verb(argv) == "commit":
            (sync or self.commits_out)()
        if not text:
            out, err = out.encode(), err.encode()
        return subprocess.CompletedProcess(command, done.returncode, out, err)

    def start(self, command: list[str], *, cwd=None, env=None) -> RemoteProcess:
        if self.leftovers:       # wait() recorded a survivor or a failed sweep; no agent starts after it
            raise LeftoverSurvived(f"{self.name} VM {self.vm}: no agent starts after {self.leftovers}")
        name = Path(command[0]).name
        if name in AGENT_BINS and name not in self.bins:
            raise SandboxFailed(f"{self.name} VM {self.vm}: {name} wasn't checked when the VM opened, "
                                "so SSSF won't start it.")
        target, self._obs_target = self._obs_target, None    # this start's, used or not
        argv = list(command)
        # The host's path means nothing in the VM. A file named claude or pi runs from the path
        # open resolved and checked; any other name is the VM's PATH lookup, as before.
        if name in AGENT_BINS:
            argv[:1] = self.bins[name]
        elif Path(argv[0]).is_absolute():
            argv[0] = name
        agent_env = self._env(env)
        self._refresh(AGENT_SECONDS)
        self.handoff_in()
        self.processes += 1
        relay = self._open_relay(target) if target is not None else None
        sid_file = f"/tmp/sssf-{uuid.uuid4().hex}.sid"
        if "OPENAI_API_KEY" in agent_env:    # only _env's rename of agent_pi's token sets this
            agent_env.update(self.pi_env)
            agent_env.update(PI_NO_CACHE)
            agent_env.update(PI_NO_COMPILE_CACHE)
        else:
            agent_env.update(self.cc_env)
            if self._token:
                agent_env["CLAUDE_CODE_OAUTH_TOKEN"] = self._token
        if relay is not None:
            agent_env["OBS_SERVER_URL"] = relay.url
            agent_env.pop("OBS_DISABLE", None)
        try:
            # What SSSF keeps running across calls, and why the sweep leaves each alone: the provider's own
            # daemons and per-exec helpers are in this baseline or are ancestors of the sweep's shell;
            # whatever worktree_setup started ran before the first agent, so it is in the baseline; this
            # call's obs relay and follower are in it too (read after they start), so a stop's sweep
            # leaves them for _close_relay, whose RELAY_STOP reports up or down and then kills them.
            # Nothing else of SSSF's outlives a call.
            baseline = self._baseline()
            # -w: where the exec is a process-group leader, as on OpenShell,
            # setsid forks, and without it the exec ends at once with code 0.
            process = self._call(self.sandbox.create_process, VM_SETSID,
                                 ["-w", VM_SH, "-c",
                                  'echo $$ > "$0"; PATH="$1${PATH:+:$PATH}"; export PATH; shift; exec "$@"',
                                  sid_file, SYSTEM_PATH, *argv],
                                 cwd=self._cwd(cwd), env=agent_env)
        except BaseException:
            if relay is not None:
                self._close_relay(relay)
            raise
        return RemoteProcess(self, process, sid_file, -self.processes, relay, baseline)

    def _baseline(self) -> list[str]:
        done = self._own(VM_SH, ["-c", _PROCS], deadline=SWEEP_SECONDS)
        words = (done.stdout or "").split()
        if done.returncode != 0 or not words or words[-1] != "done":
            raise SandboxFailed(f"{self.name} VM {self.vm}: SSSF couldn't list what was running before the "
                                "agent started, so no agent starts.")
        return words[:-1]

    def sweep(self, mode: str, baseline: list[str]) -> str:
        """Run the sweep script in the VM, one at a time on this box; its output, with `done` read.
        Raises if it can't run or be read."""
        with self._sweep_lock:
            return self._sweep_now(mode, baseline)

    def _sweep_now(self, mode: str, baseline: list[str]) -> str:
        done = self._own(VM_SH, ["-c", _SWEEP, "sh", mode, *baseline], deadline=SWEEP_SECONDS)
        out = done.stdout or ""
        if done.returncode != 0 or (mode == "left" and out.split()[-1:] != ["done"]):
            raise SandboxFailed(f"the sweep exited {done.returncode} or gave no answer: "
                                f"{(done.stderr or out).strip()[-200:]}")
        return out

    # --- the obs relay (decisions 37 to 50) ------------------------------------

    def relay_obs(self, target: obs_relay.Target) -> None:
        """Give the next agent this starts an obs relay posting to `target`.
        Only the next start: it takes the request whether it uses it or not."""
        self._obs_target = target

    def _open_relay(self, target: obs_relay.Target) -> _Relay | None:
        """Start a relay in a session of its own, so the stream probe never
        takes it for the agent. None, with one warning, if it won't start;
        the agent then runs with obs off. The script goes in for each call,
        so a VM that lost /tmp in a refresh still gets one."""
        try:
            if not self._obs_dir:
                self._obs_dir = f"{OBS_ROOT.rstrip('/')}/sssf-obs-{uuid.uuid4().hex}"
            self._must(VM_SH, ["-c", 'mkdir -p "$0" && cat > "$0/relay.cjs"', self._obs_dir],
                       input=obs_relay.RELAY_SCRIPT.read_bytes())
            name = uuid.uuid4().hex
            sid_file, path = f"{self._obs_dir}/{name}.sid", f"{self._obs_dir}/{name}.jsonl"
            if not self.node:
                raise SandboxFailed("node was not resolved under SYSTEM_PATH")
            process = self._call(self.sandbox.create_process, VM_SETSID,     # -w: see start
                                 ["-w", VM_SH, "-c", RELAY_SHELL, sid_file, f"{self._obs_dir}/relay.cjs", path,
                                  self.node])
        except Exception as error:
            self._relay_warning("start", f"the obs relay didn't start: {str(error)[-300:]}")
            return None
        target = dataclasses.replace(target, session_prefix=f"sssf-{self.run_.adw_id}-")
        relay = _Relay(process, sid_file, path, obs_relay.Forwarder(target))
        port = relay.wait_port(RELAY_START_SECONDS)
        if port is None:
            self._relay_warning("start", f"the obs relay gave no port in {RELAY_START_SECONDS}s; "
                                         "this call ran with obs off")
            self._stop_relay(relay)
            return None
        relay.url = f"http://127.0.0.1:{port}"
        relay.forwarder.live()
        self._relays.add(relay)
        return relay

    def _stop_relay(self, relay: _Relay) -> str:
        """Stop the relay and its follower. Returns "relay=up|down
        follower=up|down" as they were, or "" if the VM didn't say."""
        try:
            done = self._own(VM_SH, ["-c", RELAY_STOP, relay.sid_file], deadline=RELAY_SECONDS)
            return (done.stdout or "").strip()
        except Exception:
            return ""

    def _close_relay(self, relay: _Relay, reach: bool = True) -> None:
        """Stop the relay, post what its file holds that the live posts
        didn't, and record the call's counts and warnings, from this thread.
        With a VM that has stopped answering (`reach` False), it posts what
        came live and asks the VM nothing. Never raises: obs never fails a
        call (decision 39)."""
        self._relays.discard(relay)
        try:
            swept, state = None, ""
            if reach:
                state = self._stop_relay(relay)
                if "relay=down" in state:
                    self._relay_warning("died", "the obs relay stopped during the call; "
                                                "the agent's later events never reached it")
                relay.ended.wait(DRAIN_SECONDS)
                try:
                    done = self._own("head", ["-c", str(2 * obs_relay.MAX_BYTES), relay.path],
                                     deadline=RELAY_SECONDS * 2)
                    if done.returncode == 0:
                        swept = done.stdout or ""
                except Exception as error:
                    self._relay_warning("sweep", f"the relay's file couldn't be read: {str(error)[-300:]}")
            live = relay.live and relay.ended.is_set() and "follower=down" not in state
            relay.forwarder.finish(swept)
            for kind, why in relay.forwarder.warnings():
                self._relay_warning(kind, why)
            self._log("obs_relay", {"vm": self.vm, **relay.forwarder.counts(), "live": live,
                                    "swept": swept is not None})
        except Exception as error:
            try:
                self._relay_warning("close", str(error)[-300:])
            except Exception:
                pass

    def _relay_warning(self, kind: str, why: str) -> None:
        self._log("obs_relay_warning", {"vm": self.vm, "kind": kind, "why": why})

    def exists(self, path) -> bool:
        return self._test("-e", path)

    def is_file(self, path) -> bool:
        return self._test("-f", path)

    def size(self, path) -> int:
        done = self._own("stat", ["-c", "%s", self._path(path)])
        if done.returncode != 0:
            raise FileNotFoundError(path)
        return int(done.stdout.strip())

    def read_text(self, path) -> str:
        done = self._own("cat", [self._path(path)])
        if done.returncode != 0:
            raise FileNotFoundError(path)
        return done.stdout or ""

    def write_text(self, path, text: str) -> None:
        self._must(VM_SH, ["-c", 'cat > "$0"', self._path(path)], input=text.encode())

    def install(self, path) -> str:
        """Put one of SSSF's refusal files (`path`, on the host) in the VM at
        `guard_path(path)` and return the path the agent must use. For the
        refusal script that is the launcher (`launcher_path()`), a root-owned
        /bin/sh script that runs the script on a python3 named by absolute path
        with -I, so nothing in the agents' home or on PATH loads before the
        check. The VM's clone holds the repo's committed copy, which the agent
        can write and which can lag this SSSF, so nothing points at it.

        Vercel and E2B: once per VM, one root command per file takes the bytes
        as base64 in its own argv and writes them, owned by root, mode 755, in
        a folder root owns. Nothing is staged and no file of the user's is read
        by root (E2B's stdin would be one). The launcher's interpreter is then
        checked as the VM's user; a VM with none stops the run.
        OpenShell: the image holds the files (`guards_in_image`); nothing is
        copied, and the policy keeps `/usr` read-only. `open` has checked who owns
        the folders above `GUARD_DIR` and the launcher's Python.

        On every call, also a later one, the VM's copies are checked against the
        host's by SHA-256; a missing or different one stops the run, and
        nothing repairs it. The check runs as the VM's user. Where that user can
        become root (Vercel, E2B) it can replace `sha256sum` or a file after
        the check, so the check catches a missing or stale copy and not an agent
        with `sudo`. On OpenShell the agent can write neither, so it holds."""
        files = {guard_path(path): Path(path).read_bytes()}
        if Path(path).name == REFUSE_SCRIPT:
            files[launcher_path()] = launcher().encode()
        fresh_launcher = False
        if not self.guards_in_image:
            for where, data in files.items():
                if where in self.installed:
                    continue
                b64 = base64.b64encode(data).decode()
                self._must(VM_SH, ["-c", 'mkdir -p "$1" && chown root:root "$1" && chmod 755 "$1" && '
                                        'printf %s "$3" | base64 -d > "$2" && chown root:root "$2" && chmod 755 "$2"',
                                  "sh", GUARD_DIR, where, b64], sudo=True)
                self.installed.add(where)
                fresh_launcher = fresh_launcher or where == launcher_path()
        if fresh_launcher:
            found = self._own(VM_SH, ["-c", 'for p in "$@"; do [ -x "$p" ] && exit 0; done; exit 1',
                                      "sh", *GUARD_PYTHONS])
            if found.returncode != 0:
                raise SandboxFailed(f"VM {self.vm} has no python3 at {' or '.join(GUARD_PYTHONS)}, so SSSF's "
                                    f"refusal check can't run there and no agent starts.")
        done = self._own("sha256sum", list(files))
        digests = {}   # by file name: the files share one folder, and a name is unique in it
        for line in (done.stdout or "").splitlines():   # a missing file prints on stderr; the rest still print
            parts = line.split(None, 1)
            if len(parts) == 2:
                digests[Path(parts[1].strip().lstrip("*")).name] = parts[0]
        for where, data in files.items():
            if digests.get(Path(where).name) != hashlib.sha256(data).hexdigest():
                name = "SSSF's launcher" if where == launcher_path() else f"this SSSF's {Path(path).name}"
                raise SandboxFailed(f"SSSF's refusal file {where} in VM {self.vm} is missing or differs from "
                                    f"{name}, so no agent starts there. {self.guard_fix}")
        return launcher_path() if launcher_path() in files else guard_path(path)

    def remove(self, path) -> None:
        self._own("rm", ["-f", self._path(path)])

    # --- moving work between the VM and the host -----------------------------

    def handoff_in(self) -> None:
        self._must("tar", ["-xzf", "-", "-C", str(self.handoff)], input=_tar(self.handoff))

    def handoff_out(self) -> None:
        packed = self._must(VM_SH, ["-c", 'tar -czf - -C "$0" . | base64 -w0', str(self.handoff)])
        staging = Path(tempfile.mkdtemp())
        try:
            with tarfile.open(fileobj=io.BytesIO(base64.b64decode(packed)), mode="r:gz") as tar:
                tar.extractall(staging, filter="data")
            for found in sorted(staging.rglob("*")):
                if found.is_symlink() or not found.is_file():
                    continue
                session_files.write(self.handoff / found.relative_to(staging), found.read_bytes(),
                                    self.run_.data_root)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def commits_out(self, only=None, wrote=None, *, must_move: bool = False) -> None:
        """Fast-forward the host branch to the VM's, through a bundle of the new commits.

        With `must_move` (only `commit` sets it), a VM whose HEAD is still at the
        last sync stops the run: a `git commit` that exited 0 didn't land.

        The host judges every commit first (permissions.judge_commits), reading
        only objects its own `git bundle unbundle` hashed. A refused bundle lands
        nothing: it is kept as sandbox-refused.bundle and PermissionBreach is raised.

        While bound (from the chain's first verify round on), every commit of
        `synced..tip` must hold the tree of the last green round, except at a `wrote`
        path (path -> blob id) that holds exactly that blob as a regular file, or the
        whole bundle is refused. Before the first green round nothing
        lands. A red or failed round keeps the last green tree. A `must_move` call
        (`commit`) that lands moves the binding to its tree. Only `end_verified` ends
        it; a sync leaves it."""
        from . import permissions
        wrote = permissions.wrote_map(wrote)
        head = self._must("git", ["rev-parse", "HEAD"], cwd=str(self.tree)).strip()
        if head == self.synced:
            if not must_move:
                return
            self._log("sandbox_commit_not_landed",
                      {"vm": self.vm, "synced": self.synced[:12],
                       "only": list(only) if only else None}, type="error")
            raise permissions.PermissionBreach(
                f"`git commit` exited 0 in the VM but its HEAD is still at the last sync "
                f"({self.synced[:12]}), so the commit didn't land and the run stops; the host "
                f"branch is still at {self.synced[:12]}.")
        packed = self._must(VM_SH, ["-c", f"git bundle create -q - {self.synced}..HEAD | base64 -w0"],
                            cwd=str(self.tree))
        data = base64.b64decode(packed)
        bundle = self.run_.session_dir / "sandbox-out.bundle"
        session_files.write(bundle, data, self.run_.data_root)
        tip, refused, text = "", [], ""
        try:
            tip = _bundle_head(data, self.synced)
            _host_git("bundle", "unbundle", str(bundle), cwd=self.tree)
            cfg = getattr(self.run_, "cfg", None)
            if cfg is None:
                raise permissions.GitFailed("the run has no config to judge the VM's commits by")
            try:
                inside = Path(self.run_.session_dir).resolve().relative_to(self.tree.resolve()).as_posix()
            except ValueError:
                inside = ""
            refused = permissions.judge_commits(
                self.tree, self.synced, tip, cfg, getattr(self.run_, "ran", []), only=only,
                session=inside, wrote=wrote,
                taken=list(getattr(self.run_, "taken", ())))
            if not refused and self._verified is not None:
                # Every commit of synced..tip must hold the tree verify passed, except
                # at `wrote`. judge_commits refused any merge, root or tip that does not
                # descend from the sync, so this is one line of commits.
                line = _host_git("rev-list", "--reverse", f"{self.synced}..{tip}", cwd=self.tree).split()
                if self._verified == "":
                    refused = [(commit, ["no verify round has passed"]) for commit in line]
                    text = ("No verify round has gone green since this chain's first round "
                            "opened, so no commit made in the VM may land.")
                    line = []
                for commit in line:
                    got = _host_git("rev-parse", f"{commit}^{{tree}}", cwd=self.tree)
                    if got == self._verified:
                        continue
                    left = [p for p, status, mode, new in
                            permissions._diff_paths(self.tree, self._verified, got)
                            if not permissions.wrote_blob(wrote, p, status, mode, new)]
                    if left:
                        refused.append((commit, ["not the tree verify passed"]))
                        shown_paths = ", ".join(permissions._said_line(n) for n in left[:20])
                        text = (f"The tree verify passed is {self._verified[:12]}, and commit "
                                f"{commit[:12]} differs from it at: {shown_paths}. Every commit made "
                                f"after the last green verify must hold exactly what it checked.")
        except (permissions.PermissionBreach, SandboxFailed) as error:
            refused, text = [(tip or head, ["unreadable"])], str(error)
        if refused:
            kept = self.run_.session_dir / "sandbox-refused.bundle"
            session_files.write(kept, data, self.run_.data_root)
            bundle.unlink(missing_ok=True)
            shown = text or permissions.refusal_text(refused)
            self._log("sandbox_commits_refused",
                      {"vm": self.vm, "synced": self.synced[:12], "head": (tip or head)[:12],
                       "refused": [[c, p] for c, p in refused], "bundle": str(kept),
                       **({"verified": self._verified[:12]} if self._verified is not None else {})},
                      type="error")
            raise permissions.PermissionBreach(
                f"The VM's commits were refused and did not land (the host branch is still at "
                f"{self.synced[:12]}); the bundle is kept at {kept}:\n{shown}")
        _host_git("merge", "-q", "--ff-only", tip, cwd=self.tree)
        bundle.unlink()
        count = _host_git("rev-list", "--count", f"{self.synced}..{tip}", cwd=self.tree)
        self._log("sandbox_commits", {"vm": self.vm, "count": int(count), "head": tip[:12]})
        self.synced = tip
        if must_move and self._verified is not None:
            # The chain's own commit landed: what comes back next must hold its tree.
            self._verified = _host_git("rev-parse", f"{tip}^{{tree}}", cwd=self.tree)
        permissions.commit_passed(self.run_, only)

    # --- a fresh VM for verify ------------------------------------------------

    def _patch_out(self) -> bytes:
        """What a commit made now would hold, against the last sync, as one patch: this
        VM's real index plus `git add -A`, so a force-added ignored file and a
        skip-worktree entry are in it. Made with a copy of the index, so this VM's
        index, HEAD and tree are not changed. No git command writes into a pipe, so a
        failing one stops the round (SandboxFailed). Empty when there is none."""
        script = ('set -e; idx=$(mktemp -u); out=$(mktemp); trap \'rm -f "$idx" "$out"\' EXIT; '
                  'real=$(git rev-parse --git-path index); '
                  'if [ -e "$real" ]; then cp "$real" "$idx"; fi; '
                  'export GIT_INDEX_FILE="$idx"; git add -A; '
                  'git diff --cached --binary "$1" > "$out"; base64 -w0 "$out"')
        packed = self._must(VM_SH, ["-c", script, "sh", self.synced], cwd=str(self.tree))
        try:
            return base64.b64decode(packed.strip(), validate=True) if packed.strip() else b""
        except ValueError as error:
            raise SandboxFailed(f"{self.name} could not read the build VM's patch: {error}") from None

    def _judge_patch(self, patch: bytes) -> str:
        """Judge `patch` on the host before any of it goes into a VM: apply it to the
        last sync in a temporary index, make a commit of the result, and ask
        permissions.judge_commits. Raises PermissionBreach if it is refused or can't
        be read, keeping the patch as sandbox-refused-verify.patch. Moves no ref and
        touches no worktree or index of the host. Returns the id of the tree the patch
        makes (the last sync's tree for an empty patch, which is judged by nothing)."""
        from . import permissions
        if not patch:
            return _host_git("rev-parse", f"{self.synced}^{{tree}}", cwd=self.tree)
        folder = Path(tempfile.mkdtemp())
        refused, text, commit, tree = [], "", "", ""
        try:
            env = {"GIT_INDEX_FILE": str(folder / "index"),
                   "GIT_AUTHOR_NAME": "sssf", "GIT_AUTHOR_EMAIL": "sssf@localhost",
                   "GIT_COMMITTER_NAME": "sssf", "GIT_COMMITTER_EMAIL": "sssf@localhost"}
            try:
                _host_git_with(["read-tree", self.synced], self.tree, env)
                _host_git_with(["apply", "--cached", "--binary", "--whitespace=nowarn"], self.tree, env, input=patch)
                tree = _host_git_with(["write-tree"], self.tree, env)
                commit = _host_git_with(["commit-tree", tree, "-p", self.synced, "-m", "sssf verify"],
                                        self.tree, env)
                cfg = getattr(self.run_, "cfg", None)
                if cfg is None:
                    raise permissions.GitFailed("the run has no config to judge the VM's patch by")
                try:
                    inside = Path(self.run_.session_dir).resolve().relative_to(self.tree.resolve()).as_posix()
                except ValueError:
                    inside = ""
                refused = permissions.judge_commits(
                    self.tree, self.synced, commit, cfg, getattr(self.run_, "ran", []),
                    session=inside, taken=list(getattr(self.run_, "taken", ())))
            except (permissions.PermissionBreach, SandboxFailed) as error:
                refused, text = [(commit or self.synced, ["unreadable"])], str(error)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        if refused:
            kept = self.run_.session_dir / "sandbox-refused-verify.patch"
            session_files.write(kept, patch, self.run_.data_root)
            self._log("sandbox_verify_refused",
                      {"vm": self.vm, "synced": self.synced[:12], "head": (commit or self.synced)[:12],
                       "refused": [[c, p] for c, p in refused], "patch": str(kept)}, type="error")
            raise permissions.PermissionBreach(
                f"The VM's work was refused before verify and nothing was run (the host branch is "
                f"still at {self.synced[:12]}); the patch is kept at {kept}:\n"
                f"{text or permissions.refusal_text(refused)}")
        return tree

    def open_verify(self) -> "VerifyBox":
        """A new VM for one verify round: the branch at the last sync plus this VM's
        patch, applied to the index there; its tree id must be the host's `tree` (else
        the round fails before any file is written), and every file is then checked out
        from that index, so the checks see a clean checkout of the judged tree under its
        own `.gitattributes`. HEAD and the index stay at the last sync.
        `worktree_setup` is run in it; a command that exits non-zero there runs once
        more, and each retry writes a `setup_retry` event. Raises SandboxFailed or PermissionBreach.
        The build VM and the host branch are not changed. The caller closes the box.
        The first round of a chain binds it: from then on every commit that comes back
        must hold the tree of the last green round (see `commits_out`), and before the
        first green nothing lands. A later round, red or failed, keeps the last green
        tree; the box's `mark_green` replaces it with this round's tree (the one the
        host built from the judged patch). Only `end_verified` ends the binding."""
        if self._verified is None:
            self._verified = ""
        try:
            patch = self._patch_out()
        except OSError as error:
            raise SandboxFailed(f"{self.name} could not take the build VM's patch: {error}") from None
        tree = self._judge_patch(patch)
        inner = type(self)(self.run_, self.branch, self.project)
        inner.python, inner.python_problem = self.python, self.python_problem
        box = VerifyBox(inner, self, tree)
        try:
            began = time.monotonic()
            inner.sandbox = inner._create()
            inner.vm = inner.sandbox.name
            inner._created = inner._session = time.monotonic()
            inner._cpu_base = inner._cpu_now()
            made = time.monotonic()
            inner._clone()
            if inner.synced != self.synced:
                raise SandboxFailed(f"the fresh VM's clone is at {inner.synced[:12]}, not at the "
                                    f"last sync {self.synced[:12]}")
            cloned = time.monotonic()
            if patch:
                inner._must(VM_SH, ["-c", _VERIFY_CHECKOUT, "sh", self.synced, tree],
                            cwd=str(self.tree), input=patch)
            from . import repo_settings, worktree
            settings = repo_settings.load(worktree.main_checkout())
            if settings.worktree_setup:
                retried: list = []
                why = worktree.run_setup(settings.worktree_setup, self.tree,
                                         settings.worktree_setup_timeout,
                                         self.handoff / "setup_verify", self.run_.data_root, box,
                                         retried=retried)
                for r in retried:
                    self._log("setup_retry", {**r, "phase": "verify"})
                if why:
                    raise SandboxFailed(f"worktree_setup failed in the fresh VM for verify, "
                                        f"so no check ran. {why}")
            done = time.monotonic()
            self._log("sandbox_verify", {"provider": self.name, "vm": inner.vm, "build_vm": self.vm,
                                         "create_seconds": round(made - began, 1),
                                         "clone_seconds": round(cloned - made, 1),
                                         "setup_seconds": round(done - cloned, 1),
                                         "patch_bytes": len(patch), "tree": tree[:12]})
        except BaseException as error:
            if inner.sandbox is not None:
                box.close()
            if isinstance(error, (*self.errors, OSError)):
                raise SandboxFailed(f"{self.name} would not make or set up the verify VM: {error}") from None
            raise
        return box

    def commit(self, argv, *, only=None, wrote=None) -> subprocess.CompletedProcess:
        """Run a `git commit` in the VM and judge what comes back with `only` and `wrote`
        (path -> blob id: a `wrote` path passes only with that blob).
        A commit that exits 0 and doesn't move the VM's HEAD is refused."""
        return self._run(argv, sync=lambda: self.commits_out(only, wrote, must_move=True))

    def verified_text(self, path) -> str | None:
        """`path`'s text in the tree of the last green verify round, read from the host's
        object store. None when no round has gone green or the binding has ended. The
        build VM's disk is not read. Raises PermissionBreach (GitFailed) if the tree has
        no such file."""
        from . import permissions
        if not self._verified:
            return None
        return permissions._host_read(self.tree, ["cat-file", "blob", f"{self._verified}:{path}"]).decode("utf-8")

    def end_verified(self) -> None:
        """The chain's verify is over (sandbox.verify_done). Bring back what the VM holds
        while the binding is still in force, then end it. Raises PermissionBreach, and
        leaves the binding in force, if a commit there doesn't hold the verified tree."""
        from . import permissions
        if self._verified is None:
            return
        self.commits_out()
        self._verified = None
        permissions.commit_passed(self.run_, None)
        self._log("sandbox_verified_end", {"vm": self.vm, "synced": self.synced[:12]})

    # --- helpers ------------------------------------------------------------

    def _refresh(self, need: float) -> None:
        """Stop the VM when `need` seconds won't fit in this session, so it
        resumes in a new session, with its files.

        No command may ask for more than half a session, so a fresh one always
        has room for it. Otherwise a short session would stop the VM before
        every command, and Vercel limits how fast VMs resume (40 vCPUs a
        minute on Hobby)."""
        need = min(need, self.limit / 2)
        if time.monotonic() - self._session + need <= self.limit - MARGIN_SECONDS:
            return
        self._cpu_add()
        self._call(self.sandbox.stop)
        self._session = time.monotonic()
        self._cpu_base = self._cpu_now()
        self.refreshes += 1
        self._log("sandbox_refresh", {"vm": self.vm, "refreshes": self.refreshes})

    def _cpu_now(self) -> float | None:
        """The VM's busy CPU seconds since it booted, from /proc/stat: user,
        nice, system, irq, softirq and steal, summed over its vCPUs. Waiting
        is left out, as Vercel leaves it out of active CPU. None if unread."""
        try:
            done = self._own(VM_SH, ["-c", CPU_READ])
            return float(done.stdout.strip()) if done.returncode == 0 else None
        except Exception:
            return None

    def _cpu_add(self) -> None:
        """Add this session's CPU to the run's. A reading that fails makes the
        run's total unknown, never wrong. A count lower than its base means
        the VM booted again, and all of it is this session's."""
        now = self._cpu_now() if self.cpu_seconds is not None else None
        if now is None or self._cpu_base is None:
            self.cpu_seconds = None
        else:
            self.cpu_seconds += now - self._cpu_base if now >= self._cpu_base else now
        self._cpu_base = None

    def _env(self, env) -> dict[str, str]:
        source = os.environ if env is None else env
        passed = {k: v for k, v in source.items() if k.startswith(PASSED) and k not in HELD}
        # SSSF's refusing shell (sssf_refuse.py): the prefix names the VM's
        # launcher (launcher_path), which agent_cc got from install. An
        # operator's own prefix names a host path, so it stays behind.
        if "SSSF_REFUSE_RULES" in passed and source.get("CLAUDE_CODE_SHELL_PREFIX"):
            passed["CLAUDE_CODE_SHELL_PREFIX"] = source["CLAUDE_CODE_SHELL_PREFIX"]
        # A pi agent's ChatGPT token (agent_pi.vm_token), under the name pi reads.
        # Only this name crosses: an OPENAI_API_KEY on the host stays there.
        if "SSSF_PI_TOKEN" in passed:
            passed["OPENAI_API_KEY"] = passed.pop("SSSF_PI_TOKEN")
        out = {"UV_PYTHON": self.python, **passed} if self.python else passed
        _key_check(out)     # the one place every run, commit and start passes through
        return out

    def _cwd(self, cwd) -> str:
        return str(Path(cwd).resolve()) if cwd else os.getcwd()

    def _path(self, path) -> str:
        return str(Path(os.getcwd(), path))

    def _test(self, flag: str, path) -> bool:
        return self._own("test", [flag, self._path(path)]).returncode == 0

    def _own(self, program: str, args: list[str], **kwargs):
        """One of SSSF's own commands in the VM, with PATH = SYSTEM_PATH, so a program the agent
        planted in a folder on the provider's PATH never runs in its place."""
        return self._call(self.sandbox.run_process, VM_SH, ["-c", OWN, SYSTEM_PATH, program, *args],
                          capture_output=True, **kwargs)

    def _must(self, command: str, args: list[str], *, path: str = "system", **kwargs) -> str:
        """`path`: "system" (the default) runs it as `_own` does; "both" puts SYSTEM_PATH first and the
        provider's PATH after it (a tool outside the system folders is still found); "given" leaves
        the provider's PATH alone (a lookup that starts nothing)."""
        if path == "system":
            done = self._own(command, args, **kwargs)
        elif path == "both":
            done = self._call(self.sandbox.run_process, VM_SH, ["-c", OWN_THEN, SYSTEM_PATH, command, *args],
                              capture_output=True, **kwargs)
        else:
            done = self._call(self.sandbox.run_process, command, args, capture_output=True, **kwargs)
        if done.returncode != 0:
            raise SandboxFailed(f"{command} {' '.join(args)[:200]} failed in VM {self.vm}: "
                                f"{(done.stderr or done.stdout or '').strip()[-500:]}")
        return done.stdout or ""

    def _call(self, method, *args, deadline: float | None = None, **kwargs):
        """An SDK call, with its errors as OSError, as a subprocess's would be.
        One with no answer by `deadline` seconds raises OSError too. Its thread
        is left blocked on the dead connection; it is a daemon, so it never
        holds the ADW open."""
        deadline = COMMAND_SECONDS + CALL_SECONDS if deadline is None else deadline
        out: dict = {}

        def call() -> None:
            try:
                out["value"] = method(*args, **kwargs)
            except BaseException as error:
                out["error"] = error

        worker = threading.Thread(target=call, name=f"sssf-{self.name}-call", daemon=True)
        worker.start()
        worker.join(deadline)
        if worker.is_alive():
            what = getattr(method, "__name__", "call")
            raise OSError(f"{self.name} sandbox {self.vm}: {what} had no answer in {deadline:.0f}s")
        if "error" in out:
            if isinstance(out["error"], self.errors):
                raise OSError(f"{self.name} sandbox {self.vm}: {out['error']}") from out["error"]
            raise out["error"]
        return out.get("value")

    def _log(self, name: str, payload: dict, type: str = "log") -> None:
        from .data_types import EventRecord
        self.run_.tracer.event(EventRecord(adw_id=self.run_.adw_id, phase_id="", type=type,
                                           name=name, payload={**payload, "host": socket.gethostname()}))


class VerifyBox:
    """The VM of one verify round, made by `Remote.open_verify`. It can run a
    command, read a file and be closed, and nothing else: no `start`, `commit`,
    `install` or `open_verify`, so no agent starts in it, no commit lands from it
    and rounds don't nest."""

    name = "verify"

    def __init__(self, inner: Remote, outer: Remote, tree: str):
        self.inner = inner
        self.outer = outer
        self.tree = tree

    def mark_green(self) -> None:
        """This round passed: the build VM's commits from now on must hold this tree,
        replacing the earlier green's. A red or failed round never lifts it; only
        `end_verified` ends the binding. May be called after `close()`."""
        self.outer._verified = self.tree
        self.outer._log("sandbox_verified", {"vm": self.outer.vm, "tree": self.tree[:12]})

    def exists(self, path) -> bool:
        return self.inner.exists(path)

    def is_file(self, path) -> bool:
        return self.inner.is_file(path)

    def size(self, path) -> int:
        return self.inner.size(path)

    def read_text(self, path) -> str:
        return self.inner.read_text(path)

    @property
    def vm(self) -> str:
        return self.inner.vm

    def run(self, command, *, cwd=None, env=None, timeout=None,
            shell: bool = False, text: bool = True) -> subprocess.CompletedProcess:
        # A `git commit` a check runs here syncs nothing.
        return self.inner._run(command, cwd=cwd, env=env, timeout=timeout, shell=shell,
                               text=text, sync=lambda: None)

    def close(self) -> None:
        """Delete the VM. Never raises, never brings anything back."""
        inner = self.inner
        if inner.sandbox is None:
            return
        try:
            inner._cpu_add()
        except Exception:
            pass
        seconds = round(time.monotonic() - inner._created, 1)
        try:
            inner._call(inner._delete)
            deleted = True
        except Exception as error:
            deleted = False
            inner._log("sandbox_error", {"vm": inner.vm, "error": f"delete failed: {error}"[-500:]})
        try:
            inner._log("sandbox_end", {"provider": inner.name, "vm": inner.vm, "vm_seconds": seconds,
                                       "refreshes": inner.refreshes, "deleted": deleted,
                                       "uncommitted_patch": "", "verify": True,
                                       "cpu_seconds": None if inner.cpu_seconds is None
                                       else round(inner.cpu_seconds, 1),
                                       **inner._end(seconds)})
        except Exception:
            pass
        inner.sandbox = None
