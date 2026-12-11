"""The relay agy runs before each tool call (a PreToolUse hook), and its wire constants.

It is started as `/usr/bin/python3 -I <this file> <calls root>`, with the hook's input on stdin.
It sends that input, unchanged, to the judge in SSSF's process, over the Unix socket
`<calls root>/<session id>/hook.sock`, and prints the verdict it gets back. It never allows a call
on its own judgment: every path that has no verdict prints a deny. It always exits 0.

It must stay standard-library only (json, os, re, signal, socket, sys): it runs inside the wrap,
and `-I` keeps a planted module in the working folder from being imported. agy_guard imports the
constants from here, so each is defined once.

Wire format, one connection per tool call: the relay sends the input and shuts down its write
side; the server reads to end of file, judges, writes one JSON object and closes. The reply is
{"decision": "allow"} or {"decision": "deny", "reason": "<text>"}.
"""

import json
import os
import re
import signal
import socket
import sys

SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
SOCKET_NAME = "hook.sock"
MAX_BYTES = 4 * 1024 * 1024
MAX_REPLY = 64 * 1024
GIVE_UP_SECONDS = 5
HOOK_TIMEOUT = 10
NO_VERDICT = ("SSSF refused this tool call: SSSF's hook got no verdict for it. Nothing ran. "
              "Don't try it another way: say in your report that SSSF's agy hook failed.")


def deny(reason=NO_VERDICT):
    return json.dumps({"decision": "deny", "reason": reason})


def socket_path(calls_root, session_id):
    """The call's socket, or None when either part is not a plain absolute root and a plain id."""
    if not isinstance(calls_root, str) or not os.path.isabs(calls_root):
        return None
    if not isinstance(session_id, str) or not SESSION_ID.match(session_id):
        return None
    return os.path.join(calls_root, session_id, SOCKET_NAME)


def _read_all(stream, limit):
    chunks, size = [], 0
    while size <= limit:
        chunk = stream.recv(65536)
        if not chunk:
            break
        chunks.append(chunk)
        size += len(chunk)
    return b"".join(chunks)


def ask(path, payload):
    """The text to print for `payload`, from the server at `path`, or None."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(GIVE_UP_SECONDS)
            conn.connect(path)
            conn.sendall(payload)
            conn.shutdown(socket.SHUT_WR)
            raw = _read_all(conn, MAX_REPLY)
        if len(raw) > MAX_REPLY:
            return None
        reply = json.loads(raw.decode("utf-8"))
        if not isinstance(reply, dict):
            return None
        if reply.get("decision") == "allow":
            return json.dumps({"decision": "allow"})
        if reply.get("decision") == "deny" and isinstance(reply.get("reason"), str):
            return json.dumps({"decision": "deny", "reason": reply["reason"]})
    except Exception:
        return None
    return None


def _on_alarm(signum, frame):
    os.write(1, (deny() + "\n").encode())
    os._exit(0)


def main(argv):
    try:
        signal.signal(signal.SIGALRM, _on_alarm)
        signal.setitimer(signal.ITIMER_REAL, GIVE_UP_SECONDS)
        raw = sys.stdin.buffer.read(MAX_BYTES + 1)
        text = deny()
        if len(raw) <= MAX_BYTES:
            try:
                data = json.loads(raw.decode("utf-8"))
            except ValueError:
                data = None
            if isinstance(data, dict) and len(argv) > 1:
                path = socket_path(argv[1], data.get("rootConversationId"))
                if path is not None:
                    text = ask(path, raw) or text
        signal.setitimer(signal.ITIMER_REAL, 0)
        print(text)
        sys.stdout.flush()
    except BaseException:
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
        except BaseException:
            pass
        print(deny())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
