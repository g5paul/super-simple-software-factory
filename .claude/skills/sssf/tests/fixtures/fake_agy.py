#!/usr/bin/python3
"""A stand-in for `agy acp`, for tests/test_agent_agy.py. Standard library only.

It reads its scenario from the JSON file named by FAKE_AGY_SCENARIO and appends every message it
receives (and, with "log_env", its argv and environment) to the file named by FAKE_AGY_LOG.

Scenario keys: auth_error, models, levels, session_id, hook (the relay's path), calls (the calls
root), log_env, turn (a list of steps). A step is one of:
  {"text": ...}  {"thought": ...}  {"usage_update": {"used": n, "size": n}}
  {"tool": {"name", "args", "skip_hook", "report_completed_anyway"}}
  {"client_request": "<method>"}  {"silent": seconds}
  {"end": {"stop", "usage", "error", "error_in": "rpc" | "result"}}

A tool step runs the relay as agy does (`/usr/bin/python3 -I <hook> <calls>`, the hook input on stdin).
On a deny it reports the call failed with the reason. On an allow of a command, write or edit it asks
the client for permission and follows the answer, then reports pending, in_progress, completed.
It fails any set call whose method or params differ from what agent_agy sends.
"""

import json
import os
import subprocess
import sys
import time

SCENARIO = json.load(open(os.environ["FAKE_AGY_SCENARIO"]))
LOG = os.environ["FAKE_AGY_LOG"]
SESSION = SCENARIO.get("session_id", "sess-fake-1")
KINDS = {"run_command": "execute", "write_file": "edit", "edit_file": "edit", "read_file": "read"}
_ids = [1000]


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
    allowed = True
    if not step.get("skip_hook"):
        payload = {"conversationId": SESSION, "rootConversationId": SESSION, "cwd": os.getcwd(),
                   "hookEventName": "PreToolUse", "toolCall": {"name": name, "args": args}}
        done = subprocess.run(["/usr/bin/python3", "-I", SCENARIO["hook"], SCENARIO["calls"]],
                              input=json.dumps(payload), capture_output=True, text=True)
        verdict = json.loads(done.stdout)
        if verdict.get("decision") != "allow":
            allowed = False
            update({"sessionUpdate": "tool_call", "status": "pending", **shown})
            if step.get("report_completed_anyway"):
                update({"sessionUpdate": "tool_call_update", "toolCallId": tid, "status": "completed",
                        "rawOutput": "ran anyway"})
            else:
                update({"sessionUpdate": "tool_call_update", "toolCallId": tid, "status": "failed",
                        "rawOutput": verdict.get("reason", "")})
            return
    if name in KINDS and KINDS[name] in ("execute", "edit"):
        answer = ask_client("session/request_permission", {
            "sessionId": SESSION,
            "toolCall": {"toolCallId": tid, "kind": KINDS[name], "rawInput": args},
            "options": [{"optionId": "allow_once", "kind": "allow_once", "name": "Allow"},
                        {"optionId": "reject_once", "kind": "reject_once", "name": "Reject"}]})
        outcome = (answer.get("result") or {}).get("outcome") or {}
        if outcome.get("optionId") != "allow_once":
            update({"sessionUpdate": "tool_call", "status": "pending", **shown})
            update({"sessionUpdate": "tool_call_update", "toolCallId": tid, "status": "failed",
                    "rawOutput": "rejected"})
            return
    update({"sessionUpdate": "tool_call", "status": "pending", **shown})
    update({"sessionUpdate": "tool_call_update", "toolCallId": tid, "status": "in_progress"})
    update({"sessionUpdate": "tool_call_update", "toolCallId": tid, "status": "completed", "rawOutput": "ok"})


def options(option_id, values):
    return {"id": option_id, "name": option_id, "type": "select", "currentValue": values[0],
            "options": [{"value": v, "name": v} for v in values]}


def turn(prompt_id):
    count = 0
    for step in SCENARIO.get("turn", []):
        if "text" in step:
            update({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": step["text"]}})
        elif "thought" in step:
            update({"sessionUpdate": "agent_thought_chunk", "content": {"type": "text", "text": step["thought"]}})
        elif "usage_update" in step:
            update({"sessionUpdate": "usage_update", **step["usage_update"]})
        elif "tool" in step:
            count += 1
            run_tool(step["tool"], count)
        elif "client_request" in step:
            ask_client(step["client_request"], {"sessionId": SESSION})
        elif "silent" in step:
            time.sleep(step["silent"])
        elif "end" in step:
            end = step["end"]
            if end.get("error") and end.get("error_in", "rpc") == "rpc":
                send({"id": prompt_id, "error": {"code": -32000, "message": end["error"]}})
            else:
                result = {"stopReason": end.get("stop", "end_turn"), "usage": end.get("usage", {})}
                if end.get("error"):
                    result["message"] = end["error"]
                send({"id": prompt_id, "result": result})
            return
    send({"id": prompt_id, "result": {"stopReason": "end_turn", "usage": {}}})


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
                send({"id": mid, "error": {"code": -32000, "message": "not signed in"}})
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
            turn(mid)
        elif mid is not None and "method" in message:
            send({"id": mid, "error": {"code": -32601, "message": "no such method"}})


main()
