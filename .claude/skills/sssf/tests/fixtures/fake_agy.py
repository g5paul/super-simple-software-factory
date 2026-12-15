#!/usr/bin/python3
"""A stand-in for `agy acp`, for tests/test_agent_agy.py. Standard library only.

It reads its scenario from the JSON file named by FAKE_AGY_SCENARIO and appends every message it
receives (and, with "log_env", its argv and environment) to the file named by FAKE_AGY_LOG.

Scenario keys: auth_error (true: code -32000, "not signed in"; a string: that message, code -32000;
an object: sent as the error itself), models, levels, session_id, hook (the relay's path), calls (the calls
root), log_env, turn (a list of steps). A step is one of:
  {"text": ...}  {"thought": ...}  {"usage_update": {"used": n, "size": n}}
  {"tool": {"name", "args", "skip_hook", "report_completed_anyway", "report", "output", "subagent", "ask_after_deny", "hook_delay",
            "frozen_relay", "relay_records_first", "status_after_run", "marker"}}
  {"client_request": "<method>"}  {"silent": seconds}
  {"ask_open": <rawInput>}  sends a permission request of kind `execute` with that rawInput and goes on
    without reading the answer, so the next step runs while the request is open
  {"end": {"stop", "usage", "error", "error_in": "rpc" | "result", "after": [steps]}}
  {"die": true}  exit at once with no output, the prompt's answer never sent
"after" in an end step: steps run after the prompt's answer is sent (silent and tool are enough).
Scenario keys also: by_prompt ({marker: [steps]}: the turn is the first entry whose marker occurs in
the prompt's text, else `turn`), session_per_process (the session id is sess-fake-<pid>, so two fakes
at once get two call folders).

A tool step reports the call in_progress first and then runs the relay as agy does
(`/usr/bin/python3 -I <hook> <calls>`, the hook input on stdin), as the spike's recordings (2026-12-10)
show real agy does. On a deny it reports the call failed with the reason. On an allow of a command, write
or edit it reports pending, asks the client for permission and follows the answer: in_progress then
completed, or failed with agy's denial text (for a command, `permission check failed for unsandboxed
"<command>": user denied permission to run command`; for a write or edit, no text). Any answer but the
`allow` option, selected, is a denial. The options are real agy's ids and kinds (OPTIONS). An allowed call that asks nothing is reported completed.
Optional tool keys:
  output: the rawOutput of a completed call, `ok` by default.
  hook_delay: seconds the fake sleeps just before it starts the relay (no effect with skip_hook).
  report: a list of statuses that replaces the fake's own sequence for the call, on every outcome (hook
    deny, permission reject, allow). The first goes out as a `tool_call` with the shown fields, the rest
    as `tool_call_update`. `completed` carries rawOutput "ok", `failed` the deny reason or the denial text.
    `[]` reports nothing. Without `report` the sequences above stay. With `report` the relay runs first, then the permission
    request, then the listed statuses.
  subagent: the hook input's conversationId is SESSION + "-sub" (rootConversationId stays SESSION), and
    the step reports nothing unless `report` says so.
  ask_after_deny: send the permission request even when the hook denied.
  frozen_relay: seconds. What real agy does with a relay that never answers: report the call in_progress,
    wait this long (agy's hook timeout), then run the call. The call's run appends "<name> RAN" to the file
    `marker` names, and the fake reports `status_after_run` (see below). Sends no permission request and
    ignores `report`, `subagent`, `skip_hook` and `hook_delay`. Meant for a call that asks nothing, such as read_url.
  relay_records_first: with frozen_relay, run the relay once first and log its reply, then ignore the
    verdict: the real relay recorded it and froze before it printed.
  status_after_run: with frozen_relay, the status reported after the call ran: "completed" (rawOutput "ok",
    the default) or "failed" (rawOutput "HTTP 500").
  marker: with frozen_relay, the file the call's run is written to.
After each relay run it logs {"hook_reply": <the relay's JSON>}.
It fails any set call whose method or params differ from what agent_agy sends.
"""

import json
import os
import subprocess
import sys
import time

SCENARIO = json.load(open(os.environ["FAKE_AGY_SCENARIO"]))
LOG = os.environ["FAKE_AGY_LOG"]
SESSION = f"sess-fake-{os.getpid()}" if SCENARIO.get("session_per_process") else SCENARIO.get("session_id", "sess-fake-1")
KINDS = {"run_command": "execute", "write_file": "edit", "edit_file": "edit", "read_file": "read"}
_ids = [1000]
# The options real agy 1.5.28 offers: ids "allow" and "deny", kinds allow_once and reject_once.
OPTIONS = [{"optionId": "allow", "kind": "allow_once", "name": "Allow"},
           {"optionId": "deny", "kind": "reject_once", "name": "Deny"}]


def log(entry):
    with open(LOG, "a") as handle:
        handle.write(json.dumps(entry) + "\n")


def send(message):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}) + "\n")
    sys.stdout.flush()


def read():
    line = sys.stdin.readline()
    if not line:
        sys.exit(0)
    message = json.loads(line)
    log(message)
    return message


def update(body):
    send({"method": "session/update", "params": {"sessionId": SESSION, "update": body}})


def ask_client(method, params):
    _ids[0] += 1
    mine = _ids[0]
    send({"id": mine, "method": method, "params": params})
    while True:
        message = read()
        if message.get("id") == mine and "method" not in message:
            return message


def run_tool(step, number):
    tid = f"tool-{number}"
    name, args = step["name"], step["args"]
    shown = {"toolCallId": tid, "title": name, "kind": KINDS.get(name, "other"), "rawInput": args}
    sub = bool(step.get("subagent"))
    own = "report" not in step and not sub
    sent = [0]

    def send_status(status, failed_text):
        body = {"status": status}
        if status == "completed":
            body["rawOutput"] = "ran anyway" if step.get("report_completed_anyway") else step.get("output", "ok")
        elif status == "failed":
            body["rawOutput"] = failed_text
        if sent[0] == 0:
            update({"sessionUpdate": "tool_call", **body, **shown})
        else:
            update({"sessionUpdate": "tool_call_update", "toolCallId": tid, **body})
        sent[0] += 1

    def report(default, failed_text):
        """Send the statuses: the step's `report` when it has one, else `default` (nothing, for a subagent)."""
        statuses = step["report"] if "report" in step else ([] if sub else default)
        for status in statuses:
            send_status(status, failed_text)

    def ask():
        return ask_client("session/request_permission", {
            "sessionId": SESSION,
            "toolCall": {"toolCallId": tid, "kind": KINDS[name], "rawInput": args},
            "options": OPTIONS})

    def relay(delay):
        payload = {"conversationId": SESSION + "-sub" if sub else SESSION, "rootConversationId": SESSION,
                   "cwd": os.getcwd(), "hookEventName": "PreToolUse", "toolCall": {"name": name, "args": args}}
        if delay:
            time.sleep(delay)
        done = subprocess.run(["/usr/bin/python3", "-I", SCENARIO["hook"], SCENARIO["calls"]],
                              input=json.dumps(payload), capture_output=True, text=True)
        verdict = json.loads(done.stdout)
        log({"hook_reply": verdict})
        return verdict

    if step.get("frozen_relay"):
        # A relay that never answers: agy runs the call once its hook has run for the hook's timeout.
        send_status("in_progress", "")
        if step.get("relay_records_first"):
            relay(0)            # the real relay recorded the verdict, then froze before it printed
        time.sleep(step["frozen_relay"])
        with open(step["marker"], "a") as handle:
            handle.write(f"{name} RAN\n")
        send_status(step.get("status_after_run", "completed"), "HTTP 500")
        return

    asks = name in KINDS and KINDS[name] in ("execute", "edit")
    if own:
        # Real agy's order: the call is reported in_progress first, then the hook runs.
        send_status("in_progress", "")
    if not step.get("skip_hook"):
        verdict = relay(step.get("hook_delay"))
        if verdict.get("decision") != "allow":
            if step.get("ask_after_deny") and asks:
                ask()
            tail = "completed" if step.get("report_completed_anyway") else "failed"
            report([tail] if own else ["pending", tail], verdict.get("reason", ""))
            return
    if asks:
        if own:
            send_status("pending", "")
        answer = ask()
        outcome = (answer.get("result") or {}).get("outcome") or {}
        if not (outcome.get("outcome") == "selected" and outcome.get("optionId") == "allow"):
            denied = (f'permission check failed for unsandboxed "{args.get("CommandLine", "")}": '
                      "user denied permission to run command") if name == "run_command" else ""
            report(["failed"] if own else ["pending", "failed"], denied)
            return
        report(["in_progress", "completed"] if own else ["pending", "in_progress", "completed"], "")
        return
    report(["completed"] if own else ["pending", "in_progress", "completed"], "")


def options(option_id, values):
    return {"id": option_id, "name": option_id, "type": "select", "currentValue": values[0],
            "options": [{"value": v, "name": v} for v in values]}


def turn(prompt_id, prompt_text=""):
    steps = SCENARIO.get("turn", [])
    for marker, marked in (SCENARIO.get("by_prompt") or {}).items():
        if marker in prompt_text:
            steps = marked
            break
    if run_steps(steps, prompt_id):
        return
    send({"id": prompt_id, "result": {"stopReason": "end_turn", "usage": {}}})


def run_steps(steps, prompt_id):
    """Run the steps; True once the prompt's answer has been sent."""
    count = 0
    for step in steps:
        if "text" in step:
            update({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": step["text"]}})
        elif "thought" in step:
            update({"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": step["thought"]}})
        elif "usage_update" in step:
            update({"sessionUpdate": "usage_update", **step["usage_update"]})
        elif "tool" in step:
            count += 1
            run_tool(step["tool"], count)
        elif "ask_open" in step:
            # A permission request the fake doesn't wait on: the next step starts while it is open.
            _ids[0] += 1
            send({"id": _ids[0], "method": "session/request_permission", "params": {
                "sessionId": SESSION,
                "toolCall": {"toolCallId": "open-1", "kind": "execute", "rawInput": step["ask_open"]},
                "options": OPTIONS}})
        elif "client_request" in step:
            ask_client(step["client_request"], {"sessionId": SESSION})
        elif "silent" in step:
            time.sleep(step["silent"])
        elif step.get("die"):
            sys.exit(0)
        elif "end" in step:
            end = step["end"]
            if end.get("error") and end.get("error_in", "rpc") == "rpc":
                send({"id": prompt_id, "error": {"code": -32000, "message": end["error"]}})
            else:
                result = {"stopReason": end.get("stop", "end_turn"), "usage": end.get("usage", {})}
                if end.get("error"):
                    result["message"] = end["error"]
                send({"id": prompt_id, "result": result})
            run_steps(end.get("after", []), prompt_id)
            return True
    return False


def main():
    if SCENARIO.get("log_env"):
        log({"argv": sys.argv, "env": dict(os.environ)})
    while True:
        message = read()
        method, mid, params = message.get("method"), message.get("id"), message.get("params") or {}
        if method == "initialize":
            send({"id": mid, "result": {"protocolVersion": 1, "agentInfo": {"name": "fake-agy", "version": "1"},
                                        "authMethods": [{"id": "oauth-personal", "name": "Google"}]}})
        elif method == "authenticate":
            if SCENARIO.get("auth_error"):
                said = SCENARIO["auth_error"]
                if said is True:
                    said = "not signed in"
                send({"id": mid, "error": said if isinstance(said, dict) else {"code": -32000, "message": said}})
            elif SCENARIO.get("auth_silent"):
                time.sleep(3600)
            else:
                send({"id": mid, "result": {}})
        elif method == "session/new":
            models = SCENARIO.get("models", ["gemini-4-neon", "claude-sonnet-5-5"])
            levels = SCENARIO.get("levels", ["low", "medium", "high", "xhigh"])
            send({"id": mid, "result": {
                "sessionId": SESSION,
                "models": {"currentModelId": models[0], "availableModels": [{"modelId": f"x/{m}"} for m in models]},
                "modes": {"currentModeId": "default", "availableModes": [{"id": "default"}]},
                "configOptions": [options("model", models), options("mode", ["default"]),
                                  options("thought_level", levels)]}})
        elif method == "session/set_config_option":
            if set(params) != {"sessionId", "configId", "value"} or params.get("sessionId") != SESSION:
                send({"id": mid, "error": {"code": -32602, "message": "bad params"}})
            else:
                send({"id": mid, "result": {"configOptions": []}})
        elif method == "session/prompt":
            texts = [part.get("text", "") for part in params.get("prompt", []) if isinstance(part, dict)]
            turn(mid, "\n".join(texts))
        elif mid is not None and "method" in message:
            send({"id": mid, "error": {"code": -32601, "message": "no such method"}})


main()
