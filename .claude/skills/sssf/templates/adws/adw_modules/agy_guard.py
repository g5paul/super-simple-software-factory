"""The judge for an `agy` agent's tool calls, its per-call server, and the files `agy` reads.

`agy` (Google's Antigravity CLI) runs the relay (agy_hook.py) before each tool call. The relay
sends the call to a HookServer in SSSF's process, which judges it here. The judge adds no rules
of its own: a command meets the agent's stop rules (rules.breach) and then sssf_refuse.refusal, a path
meets secret_files and permissions.permitted. A stop-rule deny is marked (Verdict.stop) and the driver
stops the run on it (agent_agy.py), so a stop rule's command never runs, a subagent's included.
What it adds is a closed table of the tools and argument shapes it knows (ARGS). Anything else is
denied, so a wrong guess costs a working tool, never an unchecked call.

One shape is still a guess:
  * write_file and edit_file take WRITE_PATH_KEY, and optionally WRITE_CONTENT_KEY, WRITE_OVERWRITE_KEY
    (a boolean) and toolSummary, and no other key. That is the shape of the spike's edit-kind requests
    and of the smoke run's write_file; an edit that carries old and new text is denied until it is
    recorded.
  * read_url and execute_url have no entry in ARGS, so every call to them is denied.
grep, find and ls map to no agy tool, so an agy agent searches through run_command.

A command is judged whole, because nothing in an `agy` command line is SSSF's wrapper (_command_refusal).
A command line over MAX_COMMAND characters is denied before any rule's regex runs: a match holds the GIL, and a slow one would stop the driver's timers while agy's hook timeout runs.
A path at or under /proc or /dev, or through a symlink to there, is denied as an unknown shape: it can
name a different file in SSSF's process than in the agent's. A symlink swapped after the verdict is
not caught here.

Any process in the wrap can connect to a call's socket and ask the judge, so a record is not proof
that agy made the call. The server serves at most MAX_CONNECTIONS at once, each for at most the
relay's give-up time, and denies past that. A relay that fails makes agy go on without it; commands,
writes and edits then still meet the permission-request judge (permission_option). That judge runs on the driver's main thread, so it waits
at most PERMISSION_WAIT for the matcher's lock and answers Reject when a flood keeps it.

agent_agy.py is the caller: it starts `agy acp`, serves each call's HookServer, binds every tool call agy
reports to a hook record, and stops the run on one with no verdict.

Imports guard modules only (tests/test_guard_imports.py).
"""

from __future__ import annotations

import json
import os
import platform
import re
import secrets
import shlex
import socket
import stat
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from . import agentsh_guard, agy_hook, permissions, rules, secret_files, sssf_refuse
from .guard_types import AgentConfig, SSSFConfig


class AgyGuardError(RuntimeError):
    pass


AGY_VERSION = "1.5.28"
# x86_64
AGY_SHA256 = "ac7c7ffdd49aad6a38cf7c71177782c29d2e8d6d7c7508951ba8674cca3dfb16"
AGY_URL = "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-x64/cli_linux_x64.tar.gz"
# aarch64
AGY_SHA256_ARM64 = "3939d744421f1dc2a201064330fc7b861d1647ea0ba6b76a8cb5641171b70932"
AGY_URL_ARM64 = "https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-arm/cli_linux_arm64.tar.gz"
# The tarball member that is the binary, matched on its base name. UNCONFIRMED: `just agy-install` refuses
# and lists the archive's plain files when no member, or more than one, has this base name.
AGY_MEMBER = "antigravity"
# A version change moves AGY_VERSION, AGY_SHA256, AGY_URL, AGY_SHA256_ARM64, AGY_URL_ARM64 and AGY_MEMBER together, in one guard run.
BINARY_NAME = "antigravity"
SIGN_IN = ".gemini/antigravity-cli/antigravity-oauth-token"

HOOK_NAME = "sssf"
HOOK_FILE = "hook/agy_hook.py"
PYTHON = "/usr/bin/python3"
SUN_PATH_MAX = 107
# Each connection can buffer MAX_BYTES, so the server holds at most this many at once.
MAX_CONNECTIONS = 16
# A command line longer than this is denied unjudged. A rule's regex runs in SSSF's process and holds
# the GIL for the whole match, so a slow match stops the driver's timers while agy's hook timeout runs.
# At this length the worst line found for the documented push pattern, "eval 'git" + " -git" * 817 + " '",
# judges in 0.57 s on an idle machine. agents.py's stop-rule search after a deny uses the same cap.
MAX_COMMAND = 4096
# One command line is matched at a time. Sixteen connections matching at once would hold the GIL in turn
# and leave the driver one of seventeen waiters, so its timers could run past agy's hook timeout; with
# one matcher the driver's timers and its wait for a verdict (agent_agy._bind) get the GIL after each match.
# The lock isn't fair, and the driver's main thread judges too, when it answers a permission request. So
# permission_option takes the lock once for its whole answer, waits at most PERMISSION_WAIT for it, and
# answers Reject unjudged when the judge is still busy: a flood on hook.sock can't keep the main thread
# from agy's reports. The lock is re-entrant, because judge takes it again on that thread.
_MATCHING = threading.RLock()
PERMISSION_WAIT = 0.5
_SAFE = re.compile(r"[A-Za-z0-9_./-]+")

WRITE_PATH_KEY = "Path"             # recorded: the spike's edit-kind requests and the smoke run of 2026-12-14
WRITE_CONTENT_KEY = "Content"       # recorded, the same
WRITE_OVERWRITE_KEY = "Overwrite"   # recorded on 5 of the spike's 15 edit-kind requests, always a boolean

TOOL_NAMES = {"read": ("read_file",), "bash": ("run_command",), "edit": ("edit_file",),
              "write": ("write_file",), "grep": (), "find": (), "ls": (),
              "WebSearch": ("search_web",), "WebFetch": ("read_url", "execute_url")}
ALWAYS = frozenset({"invoke_subagent", "send_message", "update_steps"})
NEVER = frozenset({"call_mcp_tool"})

_SUMMARY = "toolSummary"


def _args(required, optional=()):
    return (frozenset(required), frozenset(optional) | {_SUMMARY})


# tool -> (required keys, optional keys). Both closed. No entry for read_url or execute_url.
ARGS = {
    "run_command": _args({"CommandLine"}, {"WaitMsBeforeAsync", "BypassSandbox"}),
    "read_file": _args({"Path"}),
    "search_web": _args({"query"}),
    "invoke_subagent": _args({"Prompt"}, {"Role", "TypeName"}),
    "send_message": _args({"Message", "Recipient"}),
    "update_steps": _args({"steps"}),
    "write_file": _args({WRITE_PATH_KEY}, {WRITE_CONTENT_KEY, WRITE_OVERWRITE_KEY}),
    "edit_file": _args({WRITE_PATH_KEY}, {WRITE_CONTENT_KEY, WRITE_OVERWRITE_KEY}),
}

# An option's `kind`, never its id: real agy's ids are "allow" and "deny".
ALLOW_ONCE = "allow_once"
REJECT_ONCE = "reject_once"
KINDS = {"execute": ("run_command",), "edit": ("write_file", "edit_file"), "read": ("read_file",)}

ASK = ["command(*)", "write_file(*)", "edit_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)"]
_TAIL = "Don't try it another way: do the task without it, or say in your report that the task needs it."


def calls_root(home: Optional[str] = None) -> str:
    return os.path.join(home or str(Path.home()), agentsh_guard.AGY_CALLS)


def profile(home: Optional[str] = None) -> str:
    return os.path.join(home or str(Path.home()), agentsh_guard.AGY_PROFILE)


def pin() -> tuple[str, str]:
    """(URL, sha256) of the pinned build for this machine, read at call time. Never a fallback."""
    machine = platform.machine()
    if machine == "x86_64":
        return AGY_URL, AGY_SHA256
    if machine == "aarch64":
        return AGY_URL_ARM64, AGY_SHA256_ARM64
    raise AgyGuardError(f"SSSF pins no agy build for this machine ({machine!r}); it supports x86_64 and aarch64")


def binary_path(home: Optional[str] = None) -> str:
    return os.path.join(home or str(Path.home()), agentsh_guard.AGY_BIN, AGY_VERSION, BINARY_NAME)


def sign_in_path(profile_: str) -> str:
    return os.path.join(profile_, SIGN_IN)


def hook_path(home: Optional[str] = None) -> str:
    return os.path.join(home or str(Path.home()), agentsh_guard.AGY_BIN, HOOK_FILE)


def allowed_tools(tools: Optional[list[str]]) -> frozenset:
    """agy's tool names a roster `tools` list allows: ALWAYS plus the mapped ones."""
    names = set(ALWAYS)
    for key in (TOOL_NAMES if tools is None else tools):
        names.update(TOOL_NAMES.get(key, ()) if isinstance(key, str) else ())
    return frozenset(names)


# ── the judge ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class CallRules:
    agent: AgentConfig
    cfg: SSSFConfig
    root: str                    # the repo root the agent works in, absolute
    tools: Optional[list[str]]   # the agent's resolved tools, as AgentRequest.tools
    refuse_rules: list           # as AgentRequest.refuse_rules: rules.refusing(...)'s output
    secret_files: list           # as AgentRequest.secret_files: absolute paths
    stop_rules: list = ()        # as AgentRequest.stop_rules: rules.stopping(...)'s output


@dataclass(frozen=True)
class Verdict:
    allow: bool
    reason: str = ""
    builtin: bool = False        # SSSF's own secret-file rule made the deny, not a repo's rule or the tool table
    stop: Optional[tuple] = None  # (rule, pattern) when a stop rule made the deny: the driver stops the run


def tool_problems(tools: Optional[list[str]]) -> list[str]:
    """One message per name in a roster `tools` list that agy has no mapping for. A name that maps
    to no agy tool (grep, find, ls) is fine. None allows all and gives none."""
    if tools is None:
        return []
    return [f"tool {name!r} is not one an agy agent knows; use one of {', '.join(sorted(TOOL_NAMES))}"
            for name in tools if not isinstance(name, str) or name not in TOOL_NAMES]


HOST_ONLY = ("`coding_agent: agy` runs only on the host under agentsh (`sandbox: none` with "
             "`local_guard: agentsh`), and this run has {setting}. There is no tested way to get agy's "
             "sign-in into a VM, and without agentsh a planted hook's code would run with nothing around "
             "it. Move the agy agents to pi or claude_code, or change that setting.")


def agy_agents(cfg) -> list[str]:
    """The names of a roster's agents that run on agy."""
    return [a.name for a in getattr(cfg, "agents", None) or [] if getattr(a, "coding_agent", None) == "agy"]


def refuse_roster(cfg, setting: str) -> None:
    """SystemExit when the roster has an agy agent and the run's `setting` can't run it."""
    names = agy_agents(cfg)
    if names:
        raise SystemExit(f"agent(s) {', '.join(map(repr, names))}: " + HOST_ONLY.format(setting=setting))


def _label(name) -> str:
    known = {n for names in TOOL_NAMES.values() for n in names} | ALWAYS | NEVER
    if isinstance(name, str) and name in known:
        return name
    return json.dumps(name[:80] if isinstance(name, str) else "tool")


def _no_tool(name) -> Verdict:
    return Verdict(False, f"SSSF refused this {_label(name)} call: this agent may not use that tool. "
                          f"Nothing ran. {_TAIL}")


def _no_shape(name) -> Verdict:
    return Verdict(False, f"SSSF refused this {_label(name)} call: SSSF doesn't know these arguments for it, "
                          f"so it can't check them. Nothing ran. {_TAIL}")


def _too_long() -> Verdict:
    return Verdict(False, f"SSSF refused this run_command call: its command line is longer than SSSF judges "
                          f"({MAX_COMMAND} characters). Nothing ran. To run something long, write it to a file "
                          "with write_file and run that file. Don't send the same line again.")


def busy_reason() -> str:
    return ("SSSF rejected this permission request unjudged: its judge was busy with other "
            f"calls for {PERMISSION_WAIT} s (a flood on the call's hook.sock looks like this). Nothing ran.")


def _busy() -> Verdict:
    return Verdict(False, busy_reason())


def _fits(name: str, args: dict) -> bool:
    if name not in ARGS:
        return False
    required, optional = ARGS[name]
    keys = set(args)
    if not required <= keys or not keys <= (required | optional):
        return False
    if name == "run_command":
        return isinstance(args["CommandLine"], str)
    if name in ("read_file", "write_file", "edit_file"):
        key = "Path" if name == "read_file" else WRITE_PATH_KEY
        if name != "read_file" and not isinstance(args.get(WRITE_OVERWRITE_KEY, False), bool):
            return False
        return isinstance(args[key], str) and bool(args[key])
    return True


def _absolute(given: str, root: str) -> str:
    if "\x00" in given:
        raise ValueError("NUL in a path")
    return given if os.path.isabs(given) else os.path.join(root, given)


_PER_PROCESS = ("/proc", "/dev")


def _under_per_process(path: str) -> bool:
    return any(path == tree or path.startswith(tree + "/") for tree in _PER_PROCESS)


def _per_process(given: str, root: str) -> bool:
    """True when the path, or a symlink on the way to it, is /proc, /dev or under one. Such a path
    can name a different file in SSSF's process than in the agent's, so the judge can't check it."""
    absolute = _absolute(given, root)
    flat = os.path.normpath(absolute)
    if flat.startswith("//"):
        flat = "/" + flat.lstrip("/")
    if _under_per_process(flat):
        return True
    pending = [c for c in reversed(absolute.split("/"))]
    here, links = "/", 0
    while pending:
        part = pending.pop()
        if part in ("", "."):
            continue
        if part == "..":
            here = os.path.dirname(here)
        else:
            here = os.path.join(here, part)
        if _under_per_process(here):
            return True
        if part != ".." and os.path.islink(here):
            links += 1
            if links > 40:
                return True
            try:
                target = os.readlink(here)
            except OSError:
                return True
            here = os.path.dirname(here)
            if target.startswith("/"):
                here = "/"
            pending.extend(reversed(target.split("/")))
    return False


def _is_secret(given: str, rules_: CallRules) -> bool:
    absolute = _absolute(given, rules_.root)
    forms = {os.path.normpath(absolute), os.path.realpath(absolute)}
    secrets_ = {form for f in rules_.secret_files for form in (os.path.abspath(f), os.path.realpath(f))}
    return any(form in secrets_ or secret_files.is_default(os.path.basename(form)) for form in forms)


def _may_write(given: str, rules_: CallRules) -> bool:
    absolute = _absolute(given, rules_.root)
    lexical = os.path.relpath(os.path.normpath(absolute), os.path.normpath(rules_.root))
    resolved = os.path.relpath(os.path.realpath(absolute), os.path.realpath(rules_.root))
    for rel in (lexical, resolved):
        rel = Path(rel).as_posix()
        if rel == "." or not permissions.permitted(rel, rules_.agent, rules_.cfg):
            return False
    return True


def _wrapped(command: str) -> str:
    """`command` as the eval argument of Claude Code's wrapper, so sssf_refuse searches all of it."""
    return f"&& eval {shlex.quote(command)} < /dev/null && pwd -P"


def _command_refusal(line: str, refuse_rules: list) -> Optional[str]:
    """sssf_refuse's reason for the first part of `line` it refuses, or None. Nothing in an agy
    command line is a wrapper SSSF added, so the eval text in it buys nothing."""
    reason = sssf_refuse.refusal(line, refuse_rules)
    if reason is None:
        reason = sssf_refuse.refusal(_wrapped(line), refuse_rules)
    if reason is not None:
        return reason
    for match in sssf_refuse.ANY_EVAL.finditer(line):
        try:
            argument = " ".join(shlex.split(match.group(1)))
        except ValueError:
            continue
        if not argument:
            continue
        reason = sssf_refuse.refusal(_wrapped(argument), refuse_rules)
        if reason is not None:
            return reason
    return None


def _stop_verdict(rule, pattern: str) -> Verdict:
    return Verdict(False, f"{sssf_refuse.REFUSED}: it matches this repo's rule {rule.rule[:200]!r} "
                          f"(pattern {json.dumps(pattern)}). Nothing ran. SSSF is stopping the run, "
                          "because this rule stops a run on a match.", stop=(rule, pattern))


def judge(call, rules_: CallRules) -> Verdict:
    """The verdict for a hook's `toolCall`. Never raises."""
    name = call.get("name") if isinstance(call, dict) else None
    try:
        if not isinstance(call, dict) or not isinstance(name, str) or not isinstance(call.get("args"), dict):
            return _no_shape(name)
        args = call["args"]
        if name in NEVER or name not in allowed_tools(rules_.tools):
            return _no_tool(name)
        if not _fits(name, args):
            return _no_shape(name)
        if name == "run_command":
            if len(args["CommandLine"]) > MAX_COMMAND:
                return _too_long()
            with _MATCHING:
                found = rules.breach(list(rules_.stop_rules or ()), args["CommandLine"])
                if found:
                    return _stop_verdict(*found)
                reason = _command_refusal(args["CommandLine"], rules_.refuse_rules)
                if reason is None:
                    return Verdict(True)
                repo_only = [r for r in rules_.refuse_rules if not (isinstance(r, dict) and r.get("builtin"))]
                return Verdict(False, reason, builtin=_command_refusal(args["CommandLine"], repo_only) is None)
        if name in ("read_file", "write_file", "edit_file"):
            if _per_process(args["Path" if name == "read_file" else WRITE_PATH_KEY], rules_.root):
                return _no_shape(name)
        if name == "read_file":
            if _is_secret(args["Path"], rules_):
                return Verdict(False, f"SSSF refused this {name} call: {args['Path'][:200]} is one of this "
                                      "repo's secret files, which SSSF keeps from agents. Nothing was read. "
                                      f"{_TAIL}", builtin=True)
            return Verdict(True)
        if name in ("write_file", "edit_file"):
            path = args[WRITE_PATH_KEY]
            if not _may_write(path, rules_):
                return Verdict(False, f"SSSF refused this {name} call: this agent may not write {path[:200]} "
                                      "(its `writes` list and this repo's protected files decide). Nothing "
                                      f"was written. {_TAIL}")
        return Verdict(True)
    except Exception:
        return _no_shape(name)


def _option_id(params, allow: bool) -> str:
    """The `optionId` to answer a `session/request_permission` with. Options are picked by `kind`, as ACP
    means them to be: real agy's are {"optionId": "allow", "kind": "allow_once"} and {"optionId": "deny",
    "kind": "reject_once"}. With `allow`, the first id whose options all have kind `allow_once`; otherwise,
    or when there is none, the first id whose options all have kind `reject_once`. An id that two options
    of different kinds share is never sent, so an `allow_always` option is never chosen.

    When the request offers no such reject option (a malformed request), the answer is an id the request
    doesn't offer: `reject_once`, with `sssf-` put in front until no offered option holds it. agy can't
    read that as an allow, because it names none of its options, and agy 1.5.28 reads an id it didn't
    offer as a denial ("user denied permission to run command", the smoke run of 2026-12-14).
    Never raises on values JSON can hold."""
    options = params.get("options") if isinstance(params, dict) else None
    kinds: dict = {}
    for option in options if isinstance(options, list) else ():
        if isinstance(option, dict) and isinstance(option.get("optionId"), str):
            kind = option.get("kind")
            kinds.setdefault(option["optionId"], set()).add(kind if isinstance(kind, str) else None)
    for kind in ((ALLOW_ONCE, REJECT_ONCE) if allow else (REJECT_ONCE,)):
        for chosen, held in kinds.items():
            if chosen and held == {kind}:
                return chosen
    fallback = REJECT_ONCE
    while fallback in kinds:
        fallback = "sssf-" + fallback
    return fallback


def permission_option(params, rules_: CallRules) -> tuple[str, Verdict]:
    """The option id to send for a `session/request_permission`, and the verdict behind it. The id is the
    one `_option_id` picks by the option's kind. The driver's main thread calls this, so it waits at most
    PERMISSION_WAIT for the judge's lock and answers Reject when it can't get it. Each held name is judged
    at most once."""
    if not _MATCHING.acquire(timeout=PERMISSION_WAIT):
        return _option_id(params, False), _busy()
    try:
        call = params.get("toolCall") if isinstance(params, dict) else None
        kind = call.get("kind") if isinstance(call, dict) else None
        raw = call.get("rawInput") if isinstance(call, dict) else None
        if kind not in KINDS or not isinstance(raw, dict):
            verdict = _no_shape("tool")
        else:
            held = [n for n in KINDS[kind] if n in allowed_tools(rules_.tools)]
            if not held:
                verdict = _no_tool(KINDS[kind][0])
            else:
                verdict = None
                for n in held:
                    tried = judge({"name": n, "args": raw}, rules_)
                    if verdict is None or tried.allow:
                        verdict = tried
                    if tried.allow:
                        break
        return _option_id(params, verdict.allow), verdict
    except Exception:
        return _option_id(params, False), _no_shape("tool")
    finally:
        _MATCHING.release()


# ── the server ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Record:
    source: str                  # "hook" or "permission"
    conversation_id: str
    name: str
    args: dict
    allow: bool
    reason: str
    builtin: bool = False
    stop: Optional[tuple] = None


class HookServer:
    """One call's judge, listening on <calls root>/<session id>/hook.sock. SSSF's process makes the
    folder and the socket, outside the wrap; nothing in the folder is the agent's."""

    def __init__(self, calls_root_: str, session_id: str, rules_: CallRules):
        self.calls_root = calls_root_
        self.session_id = session_id
        self.rules = rules_
        self.folder = os.path.join(calls_root_, session_id) if isinstance(calls_root_, str) and isinstance(session_id, str) else ""
        self.path = os.path.join(self.folder, agy_hook.SOCKET_NAME)
        self._records: list[Record] = []
        self._lock = threading.Lock()
        self._listener: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._made = False
        self._closed = False
        self._active = 0

    def __enter__(self) -> "HookServer":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.close()

    def start(self) -> "HookServer":
        if not isinstance(self.session_id, str) or not agy_hook.SESSION_ID.match(self.session_id):
            raise AgyGuardError(f"{self.session_id!r} is not a session id the hook accepts")
        if not os.path.isabs(self.calls_root):
            raise AgyGuardError(f"the calls root {self.calls_root} is not an absolute path")
        os.makedirs(self.calls_root, mode=0o700, exist_ok=True)
        info = os.lstat(self.calls_root)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
            raise AgyGuardError(f"{self.calls_root} is not a folder of yours (a link, a file or another user's)")
        try:
            os.mkdir(self.folder, 0o700)
        except FileExistsError:
            raise AgyGuardError(f"{self.folder} exists already; SSSF reuses nothing there") from None
        self._made = True
        try:
            if len(os.fsencode(self.path)) > SUN_PATH_MAX:
                raise AgyGuardError(f"the socket path {self.path} is over the {SUN_PATH_MAX}-byte limit "
                                    "of a Unix socket path")
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._listener = listener
            listener.bind(self.path)
            os.chmod(self.path, 0o600)
            listener.listen(16)
            listener.settimeout(0.2)
            self._thread = threading.Thread(target=self._accept_loop, daemon=True)
            self._thread.start()
        except BaseException:
            self._undo()
            raise
        return self

    def _undo(self) -> None:
        if self._listener is not None:
            try:
                self._listener.close()
            except OSError:
                pass
        try:
            if stat.S_ISSOCK(os.lstat(self.path).st_mode):
                os.unlink(self.path)
        except OSError:
            pass
        try:
            os.rmdir(self.folder)
        except OSError:
            pass
        self._made = False

    def _accept_loop(self) -> None:
        listener = self._listener
        while not self._stop.is_set():
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            self._take(conn)

    def _take(self, conn: socket.socket) -> None:
        """Serve `conn` on its own thread, or deny it straight away when MAX_CONNECTIONS are active."""
        with self._lock:
            over = self._active >= MAX_CONNECTIONS
            if not over:
                self._active += 1
        if over:
            try:
                conn.settimeout(0.2)
                conn.sendall(agy_hook.deny().encode())
            except OSError:
                pass
            try:
                conn.close()
            except OSError:
                pass
            return
        try:
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()
        except BaseException:
            with self._lock:
                self._active -= 1
            try:
                conn.close()
            except OSError:
                pass

    def _serve(self, conn: socket.socket) -> None:
        try:
            with conn:
                deadline = time.monotonic() + agy_hook.GIVE_UP_SECONDS
                chunks, size = [], 0
                while size <= agy_hook.MAX_BYTES:
                    left = deadline - time.monotonic()
                    if left <= 0:
                        return
                    conn.settimeout(left)
                    chunk = conn.recv(65536)
                    if not chunk:
                        break
                    chunks.append(chunk)
                    size += len(chunk)
                conn.settimeout(max(deadline - time.monotonic(), 0.1))
                conn.sendall(self.answer(b"".join(chunks)))
        except Exception:
            pass
        finally:
            with self._lock:
                self._active -= 1

    def _record(self, source: str, conversation_id, name, args, verdict: Verdict) -> None:
        with self._lock:
            self._records.append(Record(source, conversation_id if isinstance(conversation_id, str) else "",
                                        name if isinstance(name, str) else "",
                                        args if isinstance(args, dict) else {}, verdict.allow, verdict.reason,
                                        verdict.builtin, verdict.stop))

    def answer(self, raw: bytes) -> bytes:
        """The reply bytes for one hook input. A pure function of the bytes and the rules."""
        payload = None
        if len(raw) <= agy_hook.MAX_BYTES:
            try:
                payload = json.loads(raw.decode("utf-8"))
            except ValueError:
                payload = None
        if not isinstance(payload, dict) or payload.get("rootConversationId") != self.session_id:
            verdict = _no_shape("tool")
            self._record("hook", "", "", {}, verdict)
        else:
            call = payload.get("toolCall")
            verdict = judge(call, self.rules)
            self._record("hook", payload.get("conversationId"), call.get("name") if isinstance(call, dict) else "",
                         call.get("args") if isinstance(call, dict) else {}, verdict)
        reply = {"decision": "allow"} if verdict.allow else {"decision": "deny", "reason": verdict.reason}
        return json.dumps(reply).encode()

    def permission(self, params: dict) -> str:
        option, verdict = permission_option(params, self.rules)
        call = params.get("toolCall") if isinstance(params, dict) else None
        raw = call.get("rawInput") if isinstance(call, dict) else {}
        kind = call.get("kind") if isinstance(call, dict) else ""
        self._record("permission", "", kind, raw, verdict)
        return option

    def records(self) -> list[Record]:
        with self._lock:
            return list(self._records)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._stop.set()
        if self._listener is not None:
            try:
                self._listener.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(1)
        if not self._made:
            return
        try:
            if stat.S_ISSOCK(os.lstat(self.path).st_mode):
                os.unlink(self.path)
        except OSError:
            pass
        try:
            os.rmdir(self.folder)
        except FileNotFoundError:
            pass
        except OSError as error:
            raise AgyGuardError(f"{self.folder} holds something SSSF didn't make ({error}); nothing there "
                                "is SSSF's, so stop and look at it") from None


# ── the files agy reads ──────────────────────────────────────────────────────

def _replace(path: str, data: bytes, mode: int) -> None:
    """A new file beside `path`, renamed into place. For folders agents can't write only: `hooks.json` in
    `.gemini/config/` and the relay in `agy-bin/`. `settings.json` goes through `replace_settings`."""
    folder, name = os.path.split(path)
    tmp = os.path.join(folder, f".{name}.{secrets.token_hex(8)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _open_under(base: str, *parts: str) -> int:
    """The fd of base/parts. `base` is opened as a folder; each part is opened with dir_fd and
    O_DIRECTORY|O_NOFOLLOW, so a link swapped in for a folder is refused, never followed."""
    shown = base
    try:
        fd = os.open(base, _DIR)
    except OSError as error:
        raise AgyGuardError(f"can't open {base} as a folder ({error.strerror})") from None
    try:
        for part in parts:
            shown = os.path.join(shown, part)
            try:
                nxt = os.open(part, _DIR, dir_fd=fd)
            except OSError as error:
                raise AgyGuardError(f"{shown} is missing, a link or not a folder ({error.strerror})") from None
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def replace_settings(profile_: str, data: bytes, mode: int = 0o600) -> None:
    """Install <profile>/.gemini/antigravity-cli/settings.json. Agents can write that folder, so the
    new file is made in .gemini/config/, which the policy keeps them from writing, and renamed across."""
    shown = os.path.join(profile_, ".gemini", "antigravity-cli", "settings.json")
    opened: list[int] = []
    tmp = None
    config = -1
    try:
        gemini = _open_under(profile_, ".gemini")
        opened.append(gemini)
        try:
            config = os.open("config", _DIR, dir_fd=gemini)
        except FileNotFoundError:
            os.mkdir("config", 0o700, dir_fd=gemini)
            config = os.open("config", _DIR, dir_fd=gemini)
        except OSError as error:
            raise AgyGuardError(f"{os.path.join(profile_, '.gemini', 'config')} is a link or a file, "
                                f"not a folder ({error.strerror})") from None
        opened.append(config)
        try:
            cli = os.open("antigravity-cli", _DIR, dir_fd=gemini)
        except OSError as error:
            raise AgyGuardError(f"{os.path.dirname(shown)} is missing, a link or not a folder "
                                f"({error.strerror})") from None
        opened.append(cli)
        if os.fstat(config).st_dev != os.fstat(cli).st_dev:
            raise AgyGuardError(f"{os.path.dirname(shown)} and .gemini/config are on different devices; "
                                "the rename couldn't be atomic")
        name = f".settings.json.{secrets.token_hex(8)}.tmp"
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, mode,
                     dir_fd=config)
        tmp = name
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
            wrote = os.fstat(handle.fileno())
        os.replace(name, "settings.json", src_dir_fd=config, dst_dir_fd=cli)
        tmp = None
        after = os.stat("settings.json", dir_fd=cli, follow_symlinks=False)
        if (not stat.S_ISREG(after.st_mode) or after.st_nlink != 1
                or (after.st_dev, after.st_ino) != (wrote.st_dev, wrote.st_ino)):
            what = ("a file with %d links" % after.st_nlink if stat.S_ISREG(after.st_mode)
                    and after.st_nlink != 1 else "a different file" if stat.S_ISREG(after.st_mode)
                    else "not a plain file")
            raise AgyGuardError(f"{shown} is not the file SSSF wrote: it is {what}; it was left as it is")
    except OSError as error:
        raise AgyGuardError(f"can't write {shown} ({error})") from None
    finally:
        if tmp is not None and config >= 0:
            try:
                os.unlink(tmp, dir_fd=config)
            except OSError:
                pass
        for fd_ in opened:
            os.close(fd_)


def _folder(path: str, mode: int) -> None:
    os.makedirs(path, mode=mode, exist_ok=True)
    if not stat.S_ISDIR(os.lstat(path).st_mode):
        raise AgyGuardError(f"{path} is a link or a file, not a folder")


def hook_command(hook: str, calls: str) -> str:
    for path in (hook, calls):
        if not os.path.isabs(path) or not _SAFE.fullmatch(path):
            raise AgyGuardError(f"{path} is not an absolute path of plain characters; agy's way of splitting "
                                "a hook command isn't recorded, so SSSF doesn't quote one")
    return f"{PYTHON} -I {hook} {calls}"


def _read_settings(path: str) -> dict:
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return {}
    except OSError as error:
        raise AgyGuardError(f"can't read {path} ({error}); it was left as it is") from None
    try:
        with os.fdopen(fd, "rb") as handle:
            data = json.loads(handle.read().decode("utf-8"))
    except (ValueError, OSError):
        raise AgyGuardError(f"{path} is not JSON; it was left as it is") from None
    if not isinstance(data, dict):
        raise AgyGuardError(f"{path} is not a JSON object; it was left as it is")
    return data


def write_profile(profile_: str, hook: str, calls: str) -> None:
    """hooks.json whole, and settings.json merged, in agy's profile. hooks.json is a new file renamed in beside
    itself; settings.json goes through `replace_settings`, because agents can write its folder."""
    command = hook_command(hook, calls)
    gemini = os.path.join(profile_, ".gemini")
    config = os.path.join(gemini, "config")
    cli = os.path.join(gemini, "antigravity-cli")
    for folder in (gemini, config, cli):
        _folder(folder, 0o700)
    settings_path = os.path.join(cli, "settings.json")
    settings = _read_settings(settings_path)
    settings.update({"telemetryEnabled": False, "enableTerminalSandbox": False,
                     "agentMode": "", "toolPermission": "request-review"})
    permissions_ = settings.get("permissions")
    permissions_ = dict(permissions_) if isinstance(permissions_, dict) else {}
    permissions_.update({"ask": list(ASK), "deny": [], "allow": []})
    settings["permissions"] = permissions_
    hooks = {HOOK_NAME: {"PreToolUse": [{"matcher": "*", "hooks": [
        {"type": "command", "command": command, "timeout": agy_hook.HOOK_TIMEOUT}]}]}}
    _replace(os.path.join(config, "hooks.json"), json.dumps(hooks, indent=2).encode(), 0o600)
    replace_settings(profile_, json.dumps(settings, indent=2).encode())


def _source() -> bytes:
    return Path(agy_hook.__file__).read_bytes()


def _is_current(dest: str) -> bool:
    try:
        info = os.lstat(dest)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            return False
        return Path(dest).read_bytes() == _source()
    except OSError:
        return False


def install_hook(dest: Optional[str] = None) -> str:
    dest = dest or hook_path()
    _folder(os.path.dirname(dest), 0o755)
    try:
        if stat.S_ISDIR(os.lstat(dest).st_mode):
            raise AgyGuardError(f"{dest} is a folder")
    except FileNotFoundError:
        pass
    if not _is_current(dest):
        _replace(dest, _source(), 0o444)
    return dest


def check_hook(dest: Optional[str] = None) -> None:
    dest = dest or hook_path()
    if not _is_current(dest):
        raise AgyGuardError(f"{dest} is not the relay SSSF installed (changed, linked or not a plain file)")
