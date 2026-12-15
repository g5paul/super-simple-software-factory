"""Antigravity (`agy`) coding agent interface.

Starts `agy acp` under agentsh and talks ACP (JSON-RPC lines) over its stdin and stdout: one process and
one session per call. SSSF is the client. It serves no file or terminal method, answers each
`session/request_permission` with the judge's verdict (agy_guard.HookServer.permission), and binds every
tool call agy reports as running or finished (in_progress, completed, failed) to a record the hook's judge
made. agy reports a call in_progress before it runs its hook, and runs the call anyway when the hook runs
past agy_hook.HOOK_TIMEOUT. So the driver waits VERDICT_WAIT (agy_hook.GIVE_UP_SECONDS plus one second,
always less than the hook's timeout) from the line's arrival for the verdict, and a call with no record by
then stops the run (AgyHookMissed). A call bound to a deny must be reported failed within the same time, or
a timer stops agy and the run (AgyDeniedCallNotEnded): agy may be waiting on a frozen relay. A reader thread
stamps each line when it arrives, so a line queued behind a wait is timed from its arrival. A hook record
binds to one tool run: a finished call reported again needs a record of its own. A record a stop rule made (Verdict.stop) ends the run with a rules.RuleBreach, raised in
records_check before any agy_refused is sent. The records are also read when agy's output ends and once
after the server closes, so a stop record read late still stops the run (it wins over an ordinary error;
the RuleBreach's message names the error it replaced, which otherwise survives only as __cause__).

What it trusts: the HookServer's records, which live in SSSF's memory. Never a line from agy's stdout
for a verdict, a refusal count or a trace of a refusal. Events handed to `on_event` are built here from
parsed fields, never passed through raw, so a command can't forge an `agy_refused` or an `agentsh_` event.

Cost is 0 for every call: agy reports tokens and no dollars, so `max_run_cost` doesn't count it.

Imports guard modules and `account`, `session_files`, `silence` only (tests/test_guard_imports.py).
"""

from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import stat
import subprocess
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from . import agentsh_guard, agy_guard, agy_hook, guard_env, guard_run, rules, session_files, silence
from .account import RateLimitStop
from .guard_types import AgentRequest, AgentResult


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


HARNESS = "agy"
GH = "gh"

AUTH_METHOD = "oauth-personal"
# ACP's session-config-option shape: {sessionId, configId, value}. The research note names the method;
# the params are assumed and unconfirmed until `just agy-smoke` runs against the real agy.
SET_OPTION = "session/set_config_option"
MODEL_OPTION = "model"
LEVEL_OPTION = "thought_level"
LEVELS = ("low", "medium", "high", "xhigh", "max")
AUTH_SECONDS = 60
# Real agy reports a call in_progress about 20 ms before it runs the PreToolUse hook, and runs the call
# anyway once the hook has run for agy_hook.HOOK_TIMEOUT. So the driver waits VERDICT_WAIT for the hook's
# record, counted from when the call's line arrived, and stops agy before agy gives up on the hook. A
# working relay answers or prints a deny within agy_hook.GIVE_UP_SECONDS, so its record lands in the wait.
VERDICT_WAIT = agy_hook.GIVE_UP_SECONDS + 1
VERDICT_POLL = 0.02
if not VERDICT_WAIT < agy_hook.HOOK_TIMEOUT:
    raise ImportError(f"agent_agy: VERDICT_WAIT ({VERDICT_WAIT}) must be less than agy_hook.HOOK_TIMEOUT "
                      f"({agy_hook.HOOK_TIMEOUT}), or agy runs a call before the driver stops waiting for its verdict")
EXIT_SECONDS = 5
GH_SECONDS = 30
KEY_PREFIXES = ("ANTHROPIC_", "OPENAI_", "GEMINI_", "GOOGLE_")
QUOTA = re.compile(r"429|RESOURCE_EXHAUSTED|quota", re.I)
_AUTH_FAILED = re.compile(r"unauthenticated|not authenticated|authentication|401", re.I)

# Pi's provider key names, copied: agent_pi can't be imported here (a guard module reads no other harness).
_PROVIDER_KEYS = (
    "AI_GATEWAY_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_OAUTH_TOKEN", "ANT_LING_API_KEY", "AZURE_OPENAI_API_KEY",
    "BASETEN_API_KEY", "CEREBRAS_API_KEY", "CLOUDFLARE_API_KEY",
    "COPILOT_GITHUB_TOKEN", "DEEPSEEK_API_KEY", "FIREWORKS_API_KEY",
    "GEMINI_API_KEY", "GOOGLE_CLOUD_API_KEY", "GROQ_API_KEY", "HF_TOKEN",
    "KIMI_API_KEY", "META_API_KEY", "MINIMAX_API_KEY", "MINIMAX_CN_API_KEY",
    "MISTRAL_API_KEY", "MOONSHOT_API_KEY", "NVIDIA_API_KEY", "OPENAI_API_KEY",
    "OPENCODE_API_KEY", "OPENROUTER_API_KEY", "QWEN_TOKEN_PLAN_API_KEY",
    "QWEN_TOKEN_PLAN_CN_API_KEY", "RADIUS_API_KEY", "TOGETHER_API_KEY",
    "TYPESAFE_API_KEY", "XAI_API_KEY", "XIAOMI_API_KEY",
    "XIAOMI_TOKEN_PLAN_AMS_API_KEY", "XIAOMI_TOKEN_PLAN_CN_API_KEY",
    "XIAOMI_TOKEN_PLAN_SGP_API_KEY", "ZAI_API_KEY", "ZAI_CODING_CN_API_KEY",
)

# The clip limits of agent_pi's tracker, by value.
RESULT_SNIPPET_CHARS = 20_000
ARG_VALUE_CHARS = 20_000
LABEL_CHARS = 80
PRIMARY_ARGS = ("CommandLine", "Path", "query", "Prompt")


class AgyRefused(agentsh_guard.AgentshRefused):
    """agy is not started, or the run stops, because its guard can't be trusted. No retry."""


class AgyNotInstalled(AgyRefused):
    pass


class AgyNotSignedIn(AgyRefused):
    pass


class AgyHookMissed(AgyRefused):
    """A tool call agy reported as running or finished (in_progress, completed or failed) has no hook
    verdict, or a finished call was reported again and no second record covers it. The driver waited
    VERDICT_WAIT seconds from the report's arrival for the verdict first, which ends before agy gives up
    on its hook (agy_hook.HOOK_TIMEOUT)."""


class AgyDeniedCallRan(AgyRefused):
    """A call the hook denied was reported completed."""


class AgyDeniedCallNotEnded(AgyRefused):
    """A call the hook denied was not reported failed within VERDICT_WAIT of its report. agy may be
    waiting on a relay that will never print the deny, and agy runs the call when its hook times out."""


class AgyQuotaStop(RateLimitStop):
    """Antigravity's quota ran out (HTTP 429 / RESOURCE_EXHAUSTED). The run ends on its message."""


# ── before the start ─────────────────────────────────────────────────────────

_NOT_INSTALLED = ("agy {version} is not installed under {folder} (missing, not a plain file, or not the "
                  "pinned checksum): run `just agy-install`")
_NOT_SIGNED_IN = "agy has no sign-in at {path}: run `just agy-login`"


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _install_problem() -> str:
    binary = agy_guard.binary_path()
    message = _NOT_INSTALLED.format(version=agy_guard.AGY_VERSION, folder=os.path.dirname(binary))
    try:
        _, pinned = agy_guard.pin()
    except agy_guard.AgyGuardError as error:
        return str(error)
    try:
        info = os.lstat(binary)
        if not stat.S_ISREG(info.st_mode) or _sha256(binary) != pinned:
            return message
    except OSError:
        return message
    return ""


def _sign_in_problem() -> str:
    path = agy_guard.sign_in_path(agy_guard.profile())
    try:
        if stat.S_ISREG(os.lstat(path).st_mode):     # lstat only: the file is never opened
            return ""
    except OSError:
        pass
    return _NOT_SIGNED_IN.format(path=path)


def check_install() -> None:
    """The pinned binary is there and the sign-in file exists. Neither is opened but the binary, to hash it."""
    problem = _install_problem()
    if problem:
        raise AgyNotInstalled(problem)
    problem = _sign_in_problem()
    if problem:
        raise AgyNotSignedIn(problem)


def problems() -> list[str]:
    """check_install's messages, without raising."""
    return [p for p in (_install_problem(), _sign_in_problem()) if p]


def check_run(root, guard, sandbox_name) -> None:
    """Run start, for a roster with an agy agent: the host, agentsh, and a public repo (decision 1)."""
    if sandbox_name:
        raise SystemExit(agy_guard.HOST_ONLY.format(setting=f"--sandbox {sandbox_name}"))
    if guard is None or getattr(guard, "mode", None) != "agentsh":
        raise SystemExit(agy_guard.HOST_ONLY.format(setting="`local_guard: none` in repo.yaml"))
    env = guard_env.operator_env()
    unreadable = "couldn't read the repo's visibility on GitHub, so SSSF can't tell it is public"
    try:
        url = subprocess.run(["git", "-C", str(root), "remote", "get-url", "origin"], capture_output=True,
                             text=True, env=env, timeout=GH_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        raise SystemExit(f"agy agents need a public repo, and {unreadable} (git failed)") from None
    origin = url.stdout.strip()
    if url.returncode != 0 or not origin:
        raise SystemExit(f"agy agents need a public repo, and {unreadable}: the repo has no `origin` remote. "
                         f"{url.stderr.strip()[:300]}")
    try:
        done = subprocess.run([GH, "repo", "view", origin, "--json", "visibility"], capture_output=True,
                              text=True, env=env, cwd=str(root), timeout=GH_SECONDS)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"agy agents need a public repo, and {unreadable}: `{GH} repo view` timed out") from None
    except OSError as error:
        raise SystemExit(f"agy agents need a public repo, and {unreadable}: can't run `{GH}` "
                         f"({type(error).__name__})") from None
    if done.returncode != 0:
        raise SystemExit(f"agy agents need a public repo, and {unreadable}: `{GH}` exited {done.returncode}. "
                         f"{done.stderr.strip()[:300]}")
    try:
        data = json.loads(done.stdout)
        visibility = data.get("visibility") if isinstance(data, dict) else None
    except ValueError:
        raise SystemExit(f"agy agents need a public repo, and {unreadable}: `{GH}` printed no JSON. "
                         f"{done.stderr.strip()[:300]}") from None
    if visibility != "PUBLIC":
        raise SystemExit(f"this repo is {str(visibility).lower() if isinstance(visibility, str) else 'not public'} "
                         "on GitHub, and Google's terms keep Antigravity's `agy` to public repos (design "
                         "decision 1), since it sends prompts and code to Google. Move the agy agents to "
                         "pi or claude_code, or make the repo public.")


# ── the environment ──────────────────────────────────────────────────────────

def _git_identity(cwd: str, env: dict) -> dict:
    found = {}
    for key, names in (("user.name", ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME")),
                       ("user.email", ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"))):
        try:
            done = subprocess.run(["git", "config", key], cwd=cwd, env=env, capture_output=True, text=True,
                                  timeout=GH_SECONDS)
        except (OSError, subprocess.TimeoutExpired):
            continue
        value = done.stdout.strip()
        if done.returncode == 0 and value:
            found.update({name: value for name in names})
    return found


def child_env(request: AgentRequest, profile: str) -> dict[str, str]:
    """pi's base environment without pi's provider keys, and without any key agy could bill an API with.
    HOME is agy's profile, so it keeps its files there."""
    operator = guard_env.operator_env()
    env = agy_env(operator, profile, allowed=request.agent_env, agent_name=request.agent_name,
                  adw_id=request.adw_id)
    env.update(_git_identity(request.cwd, operator))
    return env


def agy_env(operator: dict, profile: str, *, allowed=(), agent_name: str = "", adw_id: str = "") -> dict:
    """What agy gets: agent_env's cut of `operator`, the run's marks, then profile_env. The driver and
    `just agy-login` both call it, so they can't drift."""
    return profile_env(guard_env.mark_agent(guard_env.agent_env(operator, allowed), agent_name, adw_id), profile)


def profile_env(env: dict, profile: str) -> dict:
    """`env` without any key agy could bill an API with, and with agy's four settings. `agy_env` calls it."""
    env = dict(env)
    for key in list(env):
        if (key.startswith(KEY_PREFIXES) or key == "CLAUDE_CODE_OAUTH_TOKEN" or key in _PROVIDER_KEYS
                or key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME")):
            del env[key]
    env.update({"HOME": profile, "SSH_CONNECTION": "127.0.0.1 1 127.0.0.1 22",
                "AGY_ACP_FORCE_FILE_STORAGE": "1", "AGY_CLI_DISABLE_AUTO_UPDATE": "true"})
    return env


# ── the trace ────────────────────────────────────────────────────────────────

def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit].rstrip() + "…"


def label(tool: str, args: dict, keys: tuple[str, ...] = PRIMARY_ARGS) -> str:
    """One-line human name for a tool call: `run_command: ls -la src`."""
    args = args if isinstance(args, dict) else {}
    value = next((args[key] for key in keys if isinstance(args.get(key), str) and args[key].strip()), "")
    if not value:
        value = next((v for v in args.values() if isinstance(v, str) and v.strip()), "")
    value = " ".join(str(value).split())
    return f"{tool}: {_clip(value, LABEL_CHARS)}" if value else tool


class ToolCallTracker:
    """Folds the driver's agy_tool_call and agy_tool_result events into one record per finished call,
    in the shape agent_pi's tracker makes (tool, tool_call_id, args, ok, label, result_snippet,
    started_at, ended_at, duration_ms)."""

    primary_args = PRIMARY_ARGS

    def __init__(self) -> None:
        self._open: dict[str, dict] = {}

    def observe(self, event: dict) -> list[dict]:
        etype = event.get("type", "")
        if etype == "agy_tool_call":
            self._announce(event.get("toolCallId"), event.get("toolName"), event.get("args"))
            return []
        if etype != "agy_tool_result":
            return []
        call_id = str(event.get("toolCallId") or "")
        opened = self._open.pop(call_id, {})
        tool = str(event.get("toolName") or opened.get("tool") or "tool")
        args = event.get("args") if isinstance(event.get("args"), dict) else opened.get("args") or {}
        record = {
            "tool": tool,
            "tool_call_id": call_id,
            "args": {k: _clip(v, ARG_VALUE_CHARS) if isinstance(v, str) else v for k, v in args.items()},
            "ok": not event.get("isError", False),
            "label": label(tool, args, self.primary_args),
        }
        text = event.get("text")
        if isinstance(text, str) and text:
            record["result_snippet"] = _clip(text, RESULT_SNIPPET_CHARS)
        record["ended_at"] = _now_iso()
        if opened.get("clock"):
            record["duration_ms"] = int((time.monotonic() - opened["clock"]) * 1000)
        if opened.get("started_at"):
            record["started_at"] = opened["started_at"]
        return [record]

    def running(self) -> dict:
        if not self._open:
            return {}
        opened = max(self._open.values(), key=lambda call: call.get("clock") or 0)
        return {"label": label(str(opened.get("tool") or "tool"), opened.get("args") or {}, self.primary_args),
                "started_at": opened.get("started_at")}

    def _announce(self, call_id, tool, args) -> None:
        if not call_id:
            return
        known = self._open.get(str(call_id), {})
        self._open[str(call_id)] = {
            "tool": tool or known.get("tool", ""),
            "args": args if isinstance(args, dict) and args else known.get("args", {}),
            "started_at": known.get("started_at") or _now_iso(),
            "clock": known.get("clock") or time.monotonic(),
        }


# ── the conversation ─────────────────────────────────────────────────────────

class _Eof(Exception):
    """agy's stdout ended."""


def _offered(options, option_id: str) -> Optional[list]:
    """The values an ACP config option offers (flat, or one level of groups), or None when it has none."""
    if not isinstance(options, list):
        return None
    for option in options:
        if isinstance(option, dict) and option.get("id") == option_id:
            values, listed = [], option.get("options")
            for item in listed if isinstance(listed, list) else []:
                if isinstance(item, dict) and isinstance(item.get("options"), list):
                    values += [i.get("value") for i in item["options"] if isinstance(i, dict)]
                elif isinstance(item, dict):
                    values.append(item.get("value"))
            return values
    return None


def _text_fields(value, depth: int = 0) -> list[str]:
    if isinstance(value, str):
        return [value]
    if depth > 4:
        return []
    if isinstance(value, dict):
        return [t for v in value.values() for t in _text_fields(v, depth + 1)]
    if isinstance(value, list):
        return [t for v in value for t in _text_fields(v, depth + 1)]
    return []


def _result_text(update: dict) -> str:
    out = update.get("rawOutput")
    if isinstance(out, str):
        return out
    if out is not None:
        return "\n".join(_text_fields(out))
    return "\n".join(_text_fields(update.get("content")))


class _Call:
    """One agy call's conversation: what is sent, what is read, and what the judge's records say."""

    def __init__(self, request: AgentRequest, process, raw, dog, on_event, result: AgentResult):
        self.request, self.process, self.raw, self.dog = request, process, raw, dog
        self.on_event, self.result = on_event, result
        self.arrivals: queue.Queue = queue.Queue()      # no size limit, on purpose: see _pump
        self.read_at = time.monotonic()                 # when the line being handled arrived
        self.lock = threading.Lock()
        self.deadlines: dict[int, threading.Timer] = {}     # a bound deny's index in self.records -> its timer
        self.deny_expired: Optional[tuple[str, dict, str]] = None   # name, args, reason of the first to fire
        self.pump = threading.Thread(target=self._pump, daemon=True)
        self.pump.start()
        self.next_id = 0
        self.server: Optional[agy_guard.HookServer] = None
        self.text = ""
        self.tools: dict[str, dict] = {}
        self.records: list[agy_guard.Record] = []
        self.bound: set[int] = set()
        self.unmatched: list[agy_guard.Record] = []      # hook denies no permission reject has claimed
        self.prompt_open = False
        self.session_id = ""
        self.auth_expired = False

    # reading and writing
    def _pump(self) -> None:
        """The only reader of agy's stdout: stamps each line when it arrives. The queue has no size limit,
        because a full queue would block this thread and leave lines in the pipe unstamped."""
        try:
            for line in self.process.stdout:
                self.arrivals.put((time.monotonic(), line))
        except (OSError, ValueError):
            pass
        self.arrivals.put(None)

    def _next(self) -> dict:
        while True:
            item = self.arrivals.get()
            if item is None:
                self.arrivals.put(None)
                raise _Eof
            self.read_at, line = item
            self.dog.touch()
            self.raw.write(line)
            self.raw.flush()
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                continue
            except (ValueError, RecursionError):
                if line.startswith("{"):
                    raise
                continue
            if isinstance(message, dict):
                return message

    def send(self, message: dict) -> None:
        try:
            self.process.stdin.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
            self.process.stdin.flush()
        except (OSError, ValueError, AttributeError):
            raise _Eof from None

    def request_(self, method: str, params: dict) -> dict:
        """Send one request and read until its answer arrives, serving everything else on the way."""
        self.next_id += 1
        mine = self.next_id
        self.send({"id": mine, "method": method, "params": params})
        while True:
            message = self._next()
            if message.get("id") == mine and "method" not in message \
                    and ("result" in message or "error" in message):
                self.records_check()
                return message
            self.handle(message)

    def handle(self, message: dict) -> None:
        method = message.get("method")
        if "id" in message and isinstance(method, str):
            self._client_request(message)
        elif method == "session/update" and isinstance(message.get("params"), dict):
            self._update(message["params"].get("update"))
        self.records_check()

    def _client_request(self, message: dict) -> None:
        method, params = message.get("method"), message.get("params")
        if method == "session/request_permission" and self.server is not None and isinstance(params, dict):
            option = self.server.permission(params)
            if self.server.records()[-1].reason == agy_guard.busy_reason():
                self.records_check()    # a busy Reject is counted now, so queued ones reach the stop in turn
            self.send({"id": message["id"], "result": {"outcome": {"outcome": "selected", "optionId": option}}})
        else:
            self.send({"id": message["id"], "error": {"code": -32601,
                                                      "message": f"SSSF doesn't serve {str(method)[:80]}"}})

    # updates
    def _update(self, update) -> None:
        if not isinstance(update, dict):
            return
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            content = update.get("content")
            if isinstance(content, dict) and isinstance(content.get("text"), str):
                self.text += content["text"]
        elif kind == "usage_update":
            used, size = update.get("used"), update.get("size")
            if isinstance(used, int) and not isinstance(used, bool):
                self.result.context_tokens = used
            if isinstance(size, int) and not isinstance(size, bool):
                self.result.context_window = size
        elif kind in ("tool_call", "tool_call_update"):
            self._tool(update)

    def emit(self, event: dict) -> None:
        if not self.on_event:
            return
        try:
            self.on_event(event)
        except rules.RuleBreach as error:
            error.partial = self.result
            raise

    def _tool(self, update: dict) -> None:
        raw_id = update.get("toolCallId")
        if raw_id is None or raw_id == "" or isinstance(raw_id, (bool, dict, list)):
            raise AgyHookMissed("agy reported a tool call with no usable toolCallId, so SSSF can't tie it to a "
                                "hook verdict. The run is stopped.")
        call_id = f"{type(raw_id).__name__}:{raw_id}"      # an int 1 and a str "1" are different calls
        call = self.tools.setdefault(call_id, {"name": "", "args": None, "status": "", "text": "",
                                               "record": None, "bound": False, "finished": False})
        name = next((update[k] for k in ("name", "toolName", "title") if isinstance(update.get(k), str)), None)
        args = update.get("rawInput") if isinstance(update.get("rawInput"), dict) else update.get("args")
        new_status = update.get("status") if isinstance(update.get("status"), str) else None
        if call["finished"] and new_status is None:
            return          # nothing to say about a finished call: no name, args or text is merged
        record = call["record"]
        # A hook record binds to one tool run. A finished call reported again with any status, or a bound
        # call that changes its name or args, is a new run: it needs a hook record of its own. A finished
        # call keeps its name and args unless the update gives new ones.
        if call["finished"]:
            call.update({"status": "", "text": "", "record": None, "bound": False, "finished": False})
        elif call["bound"] and ((name and name != record.name) or (isinstance(args, dict) and args != record.args)):
            call.update({"args": None, "status": "", "text": "", "record": None, "bound": False,
                         "finished": False})
        if name:
            call["name"] = name
        if isinstance(args, dict):
            call["args"] = args
        if new_status:
            call["status"] = new_status
        text = _result_text(update)
        if text:
            call["text"] = text
        status = call["status"]
        if status in ("in_progress", "completed", "failed") and not call["bound"]:
            self._bind(call_id, call)
            record = call["record"]
            if record is not None and not record.allow and status == "in_progress":
                self._start_deadline(call["index"], record, call["name"], call["args"] or {})
        if status == "completed" and call["record"] is not None and not call["record"].allow:
            raise AgyDeniedCallRan(
                f"agy reported {call['name']!r} completed, but SSSF's judge denied it ({call['record'].reason[:200]}); "
                "the run is stopped. Check what the call did before resuming.")
        if status in ("completed", "failed") and not call["finished"]:
            call["finished"] = True
            record = call["record"]
            if status == "failed" and record is not None and not record.allow:
                with self.lock:
                    timer = self.deadlines.pop(call["index"], None)
                if timer is not None:
                    timer.cancel()
            self.emit({"type": "agy_tool_result", "toolCallId": str(raw_id), "toolName": call["name"],
                       "args": call["args"] or {}, "isError": status == "failed", "text": call["text"],
                       "refused": record is None or not record.allow})

    def _bind(self, call_id: str, call: dict) -> None:
        name, args = call["name"], call["args"] or {}
        deadline = self.read_at + VERDICT_WAIT
        while True:
            self.records_check()
            for index, record in enumerate(self.records):
                if index not in self.bound and record.source == "hook" and record.name == name and record.args == args:
                    self.bound.add(index)
                    call["record"], call["bound"], call["index"] = record, True, index
                    if record.allow:
                        self.emit({"type": "agy_tool_call", "toolCallId": call_id.split(":", 1)[1], "toolName": name, "args": args})
                    return
            left = deadline - time.monotonic()
            if left <= 0:
                break
            time.sleep(min(VERDICT_POLL, left))
        status = call["status"]
        shown = json.dumps(args, default=str)[:200]
        if status == "failed":
            raise AgyHookMissed(
                f"agy reported {name!r} {status} ({shown}) with no verdict from SSSF's hook, so the relay "
                "didn't run or didn't answer, and SSSF can't tell what ran. The run is stopped.")
        raise AgyHookMissed(
            f"agy reported {name!r} {status} ({shown}) with no verdict from SSSF's "
            "hook, so the relay didn't run or didn't answer. The run is stopped: the call has already started.")

    # the deny deadline
    def _start_deadline(self, index: int, record, name: str, args: dict) -> None:
        """A call bound to a deny must be reported failed within VERDICT_WAIT of its arrival, or the tree stops."""
        delay = max(0.0, self.read_at + VERDICT_WAIT - time.monotonic())
        timer = threading.Timer(delay, self._deny_expired, (index, name, args, record.reason))
        timer.daemon = True
        with self.lock:
            self.deadlines[index] = timer
        timer.start()

    def _deny_expired(self, index: int, name: str, args: dict, reason: str) -> None:
        with self.lock:
            if self.deadlines.pop(index, None) is None:
                return                      # cancelled first
            if self.deny_expired is None:
                self.deny_expired = (name, args, reason)
        self.process.stop_tree()

    def cancel_deadlines(self) -> None:
        with self.lock:
            timers = list(self.deadlines.values())
            self.deadlines.clear()
        for timer in timers:
            timer.cancel()

    def deny_error(self) -> AgyDeniedCallNotEnded:
        name, args, reason = self.deny_expired or ("", {}, "")
        shown = json.dumps(args, default=str)[:200]
        return AgyDeniedCallNotEnded(
            f"agy didn't end {name!r} ({shown}), a call SSSF's hook denied ({reason[:200]}): {VERDICT_WAIT} s "
            "after agy reported it, agy hasn't reported it failed. The run is stopped because the call may run.")

    # the judge's records
    def records_check(self) -> None:
        """Read the records the server added since the last look; each refusal is announced once."""
        if self.server is None:
            return
        fresh = self.server.records()[len(self.records):]
        for record in fresh:
            self.records.append(record)
            if record.allow:
                continue
            if record.stop is not None:
                # A stop rule's deny: the command didn't run. Stop the run here, before any agy_refused,
                # so the forwarder never counts, traces or re-checks this record.
                rule, pattern = record.stop
                line = record.args.get("CommandLine")
                stop = rules.RuleBreach(self.request.agent_name, rule, pattern,
                                        line if isinstance(line, str) else "", refusals=1)
                stop.partial = self.result
                raise stop
            if record.source == "hook":
                self.unmatched.append(record)
            elif record.source == "permission":
                # A busy Reject judged nothing, so it is its own refusal: an earlier hook deny of the same
                # args must not absorb it, or queued busy rejects would never reach the three-refusal stop.
                paired = None if record.reason == agy_guard.busy_reason() else next(
                    (u for u in self.unmatched if u.name in agy_guard.KINDS.get(record.name, ())
                     and u.args == record.args), None)
                if paired is not None:
                    self.unmatched.remove(paired)
                    continue
            else:
                continue
            tool = agy_guard.KINDS.get(record.name, (record.name,))[0] if record.source == "permission" else record.name
            self.emit({"type": "agy_refused", "tool": tool, "args": record.args,
                       "reason": record.reason, "counted": not record.builtin})


def _usage(raw) -> tuple[dict, int]:
    """The usage object of a `session/prompt` result as UsageBreakdown fields, and its total."""
    raw = raw if isinstance(raw, dict) else {}

    def number(key: str) -> int:
        value = raw.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0

    fields = {"input_tokens": number("inputTokens"), "output_tokens": number("outputTokens"),
              "cache_read_tokens": number("cachedReadTokens"), "cache_write_tokens": number("cachedWriteTokens"),
              "reasoning_tokens": number("thoughtTokens")}
    total = number("totalTokens") or (fields["input_tokens"] + fields["output_tokens"]
                                      + fields["cache_read_tokens"] + fields["cache_write_tokens"])
    fields["total_tokens"] = total
    return fields, total


def _end_error(sources: list[str], text: str, result: AgentResult) -> Exception:
    """The stop for a turn agy ended with an error: quota, a lapsed sign-in, or an ordinary failure."""
    said = "\n".join(s for s in sources if s).strip()
    both = f"{said}\n{text}".strip()
    if QUOTA.search(both):
        stop = AgyQuotaStop(f"Antigravity's quota is used up (429 / RESOURCE_EXHAUSTED). agy said: "
                            f"{both[-800:]}")
    elif _AUTH_FAILED.search(both):
        stop = AgyNotSignedIn(f"agy's sign-in was refused ({both[-300:]}): run `just agy-login`")
    else:
        stop = RuntimeError(f"agy ended with an error: {(said or text or 'no message')[-800:]}")
    stop.partial = result
    return stop


def _replacing(stop: rules.RuleBreach, first: Optional[BaseException]) -> rules.RuleBreach:
    """Name in `stop`'s message the error it replaces, which otherwise survives only as __cause__."""
    if first is not None:
        stop.args = (f"{stop.args[0]} This stop replaced {type(first).__name__}: {_clip(str(first), 300)}",)
    return stop


def _converse(call: _Call, process, result: AgentResult) -> None:
    request = call.request
    answer = call.request_("initialize", {"protocolVersion": 1, "clientCapabilities": {},
                                          "clientInfo": {"name": "sssf", "version": "1"}})
    if "error" in answer:
        raise RuntimeError(f"agy refused to initialize: {json.dumps(answer['error'])[:300]}")

    def expire() -> None:
        call.auth_expired = True
        process.stop_tree()

    timer = threading.Timer(AUTH_SECONDS, expire)
    timer.daemon = True
    timer.start()
    try:
        answer = call.request_("authenticate", {"methodId": AUTH_METHOD})
    except _Eof:
        if call.auth_expired:
            raise AgyNotSignedIn(f"agy didn't answer authenticate in {AUTH_SECONDS} s: run `just agy-login`") from None
        raise
    finally:
        timer.cancel()
    if "error" in answer:
        said = json.dumps(answer["error"])
        if _AUTH_FAILED.search(said):
            raise AgyNotSignedIn(f"agy refused its sign-in ({said[:300]}): run `just agy-login`")
        raise RuntimeError(f"agy failed at authenticate: {said[:800]} (if agentsh denied agy its own "
                           "files, the call's `agentsh_denials` record names them)")
    answer = call.request_("session/new", {"cwd": request.cwd, "mcpServers": []})
    made = answer.get("result") if isinstance(answer.get("result"), dict) else {}
    session_id = made.get("sessionId")
    if "error" in answer or not isinstance(session_id, str):
        raise RuntimeError(f"agy made no session: {json.dumps(answer.get('error', answer))[:300]}")
    call.session_id = result.session_id = session_id
    if request.agent is None or request.cfg is None:
        raise AgyRefused("the request carries no agent and no config, so SSSF can't judge agy's calls; "
                         "this is a bug in the caller")
    if request.stop_rules is None:
        raise AgyRefused("the request carries no stop rules (not even an empty list), so SSSF can't judge "
                         "agy's calls against them; this is a bug in the caller")
    rules_ = agy_guard.CallRules(agent=request.agent, cfg=request.cfg, root=os.path.abspath(request.cwd),
                                 tools=request.tools, refuse_rules=request.refuse_rules,
                                 secret_files=request.secret_files, stop_rules=list(request.stop_rules))
    try:
        call.server = agy_guard.HookServer(agy_guard.calls_root(), session_id, rules_).start()
    except agy_guard.AgyGuardError as error:
        raise AgyRefused(str(error)) from None
    options = made.get("configOptions")
    for option_id, wanted, what in ((MODEL_OPTION, request.model, "models"), (LEVEL_OPTION, request.thinking, "levels")):
        offered = _offered(options, option_id)
        if offered is None or wanted not in offered:
            raise RuntimeError(f"agy's session doesn't offer {what[:-1]} {wanted!r}; it offers "
                               f"{[v for v in (offered or []) if isinstance(v, str)]}")
    for option_id, wanted in ((MODEL_OPTION, request.model), (LEVEL_OPTION, request.thinking)):
        answer = call.request_(SET_OPTION, {"sessionId": session_id, "configId": option_id, "value": wanted})
        if "error" in answer:
            raise RuntimeError(f"agy refused to set {option_id} to {wanted!r}: {json.dumps(answer['error'])[:300]}")
    call.prompt_open = True
    answer = call.request_("session/prompt", {"sessionId": session_id, "prompt": [
        {"type": "text", "text": "# System prompt\n\n" + request.system_prompt},
        {"type": "text", "text": request.prompt}]})
    call.prompt_open = False
    call.dog.finished()
    call.records_check()
    result.text = call.text
    done = answer.get("result") if isinstance(answer.get("result"), dict) else {}
    fields, total = _usage(done.get("usage"))
    for key, value in fields.items():
        setattr(result.usage, key, value)
    result.tokens = total
    if "error" in answer:
        err = answer["error"]
        raise _end_error(_text_fields(err), call.text, result)
    if done.get("stopReason") == "refusal":
        raise _end_error(_text_fields(done), call.text, result)


def _stderr_tail(process) -> str:
    try:
        return (process.stderr.read() if process.stderr else "").strip()[-800:]
    except Exception:
        return ""


def run(request: AgentRequest, on_event: Optional[Callable[[dict], None]] = None,
        on_spawn: Optional[Callable[[int], None]] = None,
        on_exit: Optional[Callable[[int], None]] = None) -> AgentResult:
    """Run one agy call: one `agy acp` process, one session, one prompt turn.

    The call is refused before any process starts unless the run is on the host under agentsh, the
    pinned binary and the sign-in are there, and the hook's relay is the one SSSF installed. Every ending
    leaves no process, call folder or socket behind.
    """
    tree = guard_run.current()
    guard = request.local_guard
    if tree is not guard_run.LOCAL or guard is None or guard.mode != "agentsh":
        raise AgyRefused(agy_guard.HOST_ONLY.format(
            setting="a tree that isn't the host" if tree is not guard_run.LOCAL else "no agentsh guard"))
    if request.thinking not in LEVELS:
        raise RuntimeError(f"thinking {request.thinking!r} is not one of agy's levels: {', '.join(LEVELS)}")
    check_install()
    try:
        hook = agy_guard.install_hook()
        agy_guard.check_hook(hook)
        profile = agy_guard.profile()
        agy_guard.write_profile(profile, hook, agy_guard.calls_root())
    except agy_guard.AgyGuardError as error:
        raise AgyRefused(str(error)) from None
    os.makedirs(request.session_dir, exist_ok=True)
    raw_path = Path(request.raw_output_path)
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [agy_guard.binary_path(), "acp", "--disable-telemetry", "--log-file",
           os.path.join(request.session_dir, "agy.log")]
    result = AgentResult(session_id=request.session_id, cost=0.0, cost_reported=True, models=[request.model])
    process = agentsh_guard.start(tree, HARNESS, cmd, cwd=request.cwd, env=child_env(request, profile),
                                  guard=guard, tally=request.refusal_tally, on_event=on_event, stdin=True)
    if on_spawn:
        on_spawn(process.pid)
    call: Optional[_Call] = None
    left_by: Optional[BaseException] = None
    clean = False
    dog = None
    try:
        with silence.watch(process, request.max_silence_seconds) as dog:
            try:
                with session_files.open_append(raw_path, request.data_root) as raw:
                    call = _Call(request, process, raw, dog, on_event, result)
                    try:
                        _converse(call, process, result)
                        clean = True
                    except _Eof:
                        if call.deny_expired is not None or not dog.hung:
                            process.stop_tree()
                            tail = _stderr_tail(process)
                            if call.deny_expired is not None:
                                ended = call.deny_error()
                            else:
                                ended = _end_error([tail or "agy's output ended before its answer to the prompt"],
                                                   call.text, result)
                            try:
                                call.records_check()     # a stop record the server holds ends the run first
                            except rules.RuleBreach as stop:
                                raise _replacing(stop, ended) from ended
                            raise ended from None
            except BaseException as error:
                left_by = error
                process.stop_tree()
                raise
    except BaseException as error:
        if left_by is None:
            left_by = error
        raise
    finally:
        closing: Optional[BaseException] = None
        late: Optional[rules.RuleBreach] = None
        try:
            if call is not None and call.prompt_open and call.session_id:
                try:
                    call.send({"method": "session/cancel", "params": {"sessionId": call.session_id}})
                except BaseException:
                    pass
            try:
                if process.stdin is not None:
                    process.stdin.close()
            except Exception:
                pass
            if clean and call is not None:
                call.pump.join(EXIT_SECONDS)    # only the pump reads stdout: it drains what agy still writes
            process.stop_tree()         # always, before wait(): the pid is still the call's
            if call is not None:
                call.cancel_deadlines()
            result.returncode = process.wait()
        finally:
            agentsh_guard.close(process, on_event)
            if on_exit:
                on_exit(process.pid)
            if call is not None and call.server is not None:
                try:
                    call.server.close()
                except agy_guard.AgyGuardError as error:
                    closing = AgyRefused(str(error))
            if call is not None and call.server is not None:
                try:
                    call.records_check()    # a record added after the last read still stops the run
                except rules.RuleBreach as stop:
                    late = stop
        if late is not None and (left_by is None or (isinstance(left_by, Exception)
                                                     and not isinstance(left_by, rules.RuleBreach))):
            raise _replacing(late, left_by or closing) from (left_by or closing)
        if call is not None and call.deny_expired is not None and left_by is None:
            raise call.deny_error()
        if closing is not None and left_by is None:
            raise closing
        if isinstance(left_by, Exception) and not isinstance(left_by, rules.RuleBreach):
            stop = agentsh_guard.breach(process, request.agent_name)
            if stop:
                stop.partial = result
                raise stop from left_by
    try:
        agentsh_guard.check_stopped(process, request.agent_name)
    except (rules.RuleBreach, agentsh_guard.AgentshRefused) as stop:
        stop.partial = result
        raise
    if dog is not None and dog.hung:
        stop = silence.SilentStop(request.agent_name, request.max_silence_seconds / 60, request.adw_id)
        stop.partial = result
        raise stop
    result.leftovers_stopped = dog.fired if dog is not None else False
    return result
