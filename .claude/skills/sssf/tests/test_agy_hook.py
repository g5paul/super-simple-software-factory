"""The agy relay: it prints the judge's verdict and a deny on every path where it has none.

A test that needs a successful Unix-socket connect is `host_only`: agentsh refuses the connect.
Sockets are bound in a short folder under /tmp, since the socket path limit is 107 bytes.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_hook.py
"""

from __future__ import annotations

import ast
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import agy_hook

RELAY = Path(agy_hook.__file__)


@pytest.fixture
def short():
    folder = tempfile.mkdtemp(dir="/tmp")
    yield Path(folder)
    shutil.rmtree(folder, ignore_errors=True)


def run(payload, root, relay=RELAY, cwd=None, args=None):
    """(parsed stdout, exit status, seconds) of the relay started as agy starts it."""
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
    argv = ["/usr/bin/python3", "-I", str(relay)] + ([str(root)] if args is None else args)
    start = time.monotonic()
    done = subprocess.run(argv, input=data, capture_output=True, timeout=20, cwd=cwd)
    return json.loads(done.stdout), done.returncode, time.monotonic() - start


def is_no_verdict(out):
    return out == {"decision": "deny", "reason": agy_hook.NO_VERDICT}


class Stand:
    """A stand-in server on <root>/<id>/hook.sock: one thread, bounded by timeouts."""

    def __init__(self, root: Path, session: str, behave):
        self.folder = root / session
        self.folder.mkdir(parents=True)
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(str(self.folder / agy_hook.SOCKET_NAME))
        self.sock.listen(4)
        self.sock.settimeout(8)
        self.behave = behave
        self.seen = []
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        try:
            while True:
                conn, _ = self.sock.accept()
                with conn:
                    conn.settimeout(8)
                    data = b""
                    while chunk := conn.recv(65536):
                        data += chunk
                    self.seen.append(data)
                    self.behave(conn)
        except OSError:
            return

    def close(self):
        self.sock.close()
        self.thread.join(2)


def reply(obj):
    def behave(conn):
        conn.sendall(obj if isinstance(obj, bytes) else json.dumps(obj).encode())
    return behave


def stand(short, behave, session="s1"):
    return Stand(short / "calls", session, behave)


def payload(session="s1"):
    return {"rootConversationId": session, "toolCall": {"name": "run_command", "args": {"CommandLine": "ls"}}}


# ── the relay's own denies, no socket needed ─────────────────────────────────

@pytest.mark.parametrize("bad", [None, "", "../x", "/abs/x", "a/b", "a\u0000b", 7, ["s1"], "-x", ".hidden"])
def test_a_bad_session_id_is_denied_with_exit_0(short, bad):
    body = {"toolCall": {}} if bad is None else {"rootConversationId": bad}
    out, status, _ = run(body, short / "calls")
    assert status == 0 and is_no_verdict(out)


@pytest.mark.parametrize("raw", [b"not json", b"[1, 2]", b"", b"\xff\xfe", b'"s1"'])
def test_input_that_is_not_a_json_object_is_denied(short, raw):
    out, status, _ = run(raw, short / "calls")
    assert status == 0 and is_no_verdict(out)


def test_no_socket_at_the_path_is_denied(short):
    (short / "calls" / "s1").mkdir(parents=True)
    out, status, _ = run(payload(), short / "calls")
    assert status == 0 and is_no_verdict(out)


def test_a_calls_root_that_is_not_absolute_and_no_argument_are_denied(short):
    assert is_no_verdict(run(payload(), "calls")[0])
    out, status, _ = run(payload(), "", args=[])
    assert status == 0 and is_no_verdict(out)


def test_planted_modules_are_never_imported(short):
    work = short / "work"
    beside = short / "beside"
    work.mkdir()
    beside.mkdir()
    copy = beside / "agy_hook.py"
    shutil.copy(RELAY, copy)
    marker = short / "marker"
    for folder in (work, beside):
        for name in ("json.py", "socket.py"):
            (folder / name).write_text(f"open({str(marker)!r}, 'w').write('ran')\n")
    out, status, _ = run(payload(), short / "calls", relay=copy, cwd=work)
    assert status == 0 and is_no_verdict(out)
    assert not marker.exists()


def test_the_relay_gives_up_before_agys_timeout():
    assert agy_hook.GIVE_UP_SECONDS < agy_hook.HOOK_TIMEOUT


def test_the_relay_imports_only_six_standard_library_modules():
    found = set()
    for node in ast.walk(ast.parse(RELAY.read_text())):
        if isinstance(node, ast.Import):
            found |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            found.add((node.module or "").split(".")[0] or "?")
    assert found == {"json", "os", "re", "signal", "socket", "sys"}


def test_socket_path():
    root = "/tmp/calls"
    assert agy_hook.socket_path(root, "abc-123_X") == "/tmp/calls/abc-123_X/hook.sock"
    for bad in ("", "..", "../x", "a/b", "/x", "a\x00b", "a\n", "-a", "_a", "a" * 129, 5, None, ["a"]):
        assert agy_hook.socket_path(root, bad) is None, bad
    for bad_root in ("calls", "", None, 5):
        assert agy_hook.socket_path(bad_root, "a") is None
    assert agy_hook.socket_path(root, "a" * 128) is not None


# ── the paths that need a connect ────────────────────────────────────────────

# host_only: the relay connects to a Unix socket, and agentsh refuses the connect.
@pytest.mark.host_only
def test_it_prints_the_servers_allow(short):
    s = stand(short, reply({"decision": "allow", "extra": 1}))
    try:
        out, status, _ = run(payload(), short / "calls")
    finally:
        s.close()
    assert status == 0 and out == {"decision": "allow"}
    assert json.loads(s.seen[0]) == payload()


# host_only: the relay connects to a Unix socket, and agentsh refuses the connect.
@pytest.mark.host_only
def test_it_prints_the_servers_deny_and_drops_extra_keys(short):
    s = stand(short, reply({"decision": "deny", "reason": "SSSF refused this x", "extra": 1}))
    try:
        out, status, _ = run(payload(), short / "calls")
    finally:
        s.close()
    assert status == 0 and out == {"decision": "deny", "reason": "SSSF refused this x"}


# host_only: the relay connects to a Unix socket, and agentsh refuses the connect.
@pytest.mark.host_only
def test_a_bad_id_never_reaches_a_listener_beside_the_calls_root(short):
    (short / "calls").mkdir()
    s = Stand(short, "x", reply({"decision": "allow"}))      # <tmp>/x/hook.sock
    try:
        out, status, _ = run({"rootConversationId": "../x"}, short / "calls")
    finally:
        s.close()
    assert status == 0 and is_no_verdict(out)
    assert s.seen == []


# host_only: the relay connects to a Unix socket, and agentsh refuses the connect.
@pytest.mark.host_only
def test_a_server_that_closes_without_answering_is_denied(short):
    s = stand(short, lambda conn: None)
    try:
        out, status, _ = run(payload(), short / "calls")
    finally:
        s.close()
    assert status == 0 and is_no_verdict(out)


# host_only: the relay connects to a Unix socket, and agentsh refuses the connect.
@pytest.mark.host_only
@pytest.mark.parametrize("bad", [{"decision": "maybe"}, {"decision": "deny"}, {"decision": "deny", "reason": 3},
                                 ["allow"], b"allow", b"", {"decision": "ALLOW"}])
def test_a_server_that_answers_badly_is_denied(short, bad):
    s = stand(short, reply(bad))
    try:
        out, status, _ = run(payload(), short / "calls")
    finally:
        s.close()
    assert status == 0 and is_no_verdict(out)


# host_only: the relay connects to a Unix socket, and agentsh refuses the connect.
@pytest.mark.host_only
def test_a_server_that_never_answers_is_denied_before_the_hook_timeout(short):
    gate = threading.Event()
    s = stand(short, lambda conn: gate.wait(9))
    try:
        out, status, seconds = run(payload(), short / "calls")
    finally:
        gate.set()
        s.close()
    assert status == 0 and is_no_verdict(out)
    assert seconds < agy_hook.HOOK_TIMEOUT
