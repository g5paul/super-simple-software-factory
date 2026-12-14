"""The review fixes to the agy judge and its server (run fd91390e): whole-line commands, /proc and /dev
paths, the connection cap and deadline, and `ASK`.

The config is the one SSSF ships (templates/sssf.config.yaml). The server tests use socket.socketpair(),
so they need no connect.

Never run sssf_refuse.py as a script on a raw line: on base it passes the line, and passing runs it.
Here it only runs on Claude Code's wrapped form, with SSSF_NEXT_SHELL_PREFIX set to `true`.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))
sys.path.insert(0, str(SKILL / "tests"))

from adw_modules import agy_guard, agy_hook, rules, secret_files, sssf_refuse
from adw_modules.agy_guard import CallRules, HookServer
from test_agy_guard import SESSION, World, asked, hook_input, judged

REFUSE_SCRIPT = Path(sssf_refuse.__file__)


def claude_line(command):
    """The shell line Claude Code hands its prefix (2.1.317)."""
    return ("source /home/u/.claude/shell-snapshots/snapshot-bash-1.sh 2>/dev/null || true && "
            "{ shopt -u extglob || setopt NO_EXTENDED_GLOB NO_BARE_GLOB_QUAL; } >/dev/null 2>&1 || true"
            f" && eval {shlex.quote(command)} < /dev/null && pwd -P >| /tmp/claude-ab12-cwd")


TRIGGER = "&& eval x < /dev/null && pwd -P"
PUSH = r"\bgit\b(?:\s+(?:-[cC]\s+(?!-[\w-]+(?:=\S+)?\s)\S+|-[\w-]+(?:=\S+)?))*\s+push\b"

COMMANDS = [
    f"cat creds.pem {TRIGGER}",
    f"just test live # {TRIGGER}",
    f'echo "{TRIGGER}"; git push origin main',
    f"git -c a=b push {TRIGGER}",
    "cat <<'EOT'\nhello\nEOT\njust test live\n" + TRIGGER,
    f"eval 'just test live'; : {TRIGGER}",
    f"eval 'git push' {TRIGGER}",
    f"cat creds.pem; echo '{TRIGGER}'",
]


class Review(World):
    def __init__(self, base: Path):
        super().__init__(base, ["read", "bash", "edit", "write"])
        shell = secret_files.shell_rule(self.rules.secret_files)
        live = rules.AgentRule(rule="no live tests", on_match="refuse", forbid=[r"\bjust\s+test\s+live\b"])
        push = rules.AgentRule(rule="no push", on_match="refuse", forbid=[PUSH])
        anchored = rules.AgentRule(rule="no frob", on_match="refuse", forbid=[r"^frob\b"])
        self.refuse = rules.refusing([shell, live, push, anchored], builtin=shell)
        self.rules = CallRules(agent=self.agent, cfg=self.cfg, root=self.root.as_posix(), tools=self.rules.tools,
                               refuse_rules=self.refuse, secret_files=self.rules.secret_files)


@pytest.fixture
def review(tmp_path):
    return Review(tmp_path)


# ── commands ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("command", COMMANDS)
def test_each_command_is_denied_with_claude_codes_reason(review, command):
    verdict = judged(review, "run_command", {"CommandLine": command})
    expected = sssf_refuse.refusal(claude_line(command), review.refuse)
    assert expected is not None
    assert not verdict.allow and verdict.reason == expected
    option, _ = asked(review, "execute", {"CommandLine": command})
    assert option == agy_guard.REJECT_ONCE


@pytest.mark.parametrize("command", COMMANDS)
def test_the_refuse_script_refuses_the_wrapped_form(review, command):
    true = shutil.which("true")
    env = {**os.environ, "SSSF_REFUSE_RULES": json.dumps(review.refuse), "SSSF_NEXT_SHELL_PREFIX": true}
    done = subprocess.run(["/usr/bin/python3", "-IS", str(REFUSE_SCRIPT), claude_line(command)],
                          capture_output=True, text=True, env=env)
    assert done.returncode == 126
    assert done.stderr == agy_guard.judge({"name": "run_command", "args": {"CommandLine": command}},
                                          review.rules).reason + "\n"


def test_an_anchored_pattern_is_denied_inside_a_real_eval(review):
    verdict = judged(review, "run_command", {"CommandLine": f"eval 'frob x'; : && eval 'true' < /dev/null && pwd -P"})
    assert not verdict.allow


@pytest.mark.parametrize("command", ["ls", "echo hi && eval 'true' < /dev/null && pwd -P",
                                     "git status # && eval x < /dev/null && pwd -P"])
def test_the_trigger_text_alone_refuses_nothing(review, command):
    assert judged(review, "run_command", {"CommandLine": command}).allow


def test_an_unbalanced_quote_with_the_trigger_text_gets_a_verdict(review):
    verdict = judged(review, "run_command", {"CommandLine": f"echo 'a {TRIGGER}"})
    assert isinstance(verdict.allow, bool)


@pytest.mark.parametrize("command", ["", "ls", f"echo {TRIGGER} {TRIGGER}", "echo \"a\" 'b'", "ls \\\nfoo"])
def test_wrapped_round_trips(command):
    assert sssf_refuse.commands(agy_guard._wrapped(command)) == [command]


# ── paths ────────────────────────────────────────────────────────────────────

@pytest.fixture
def open_review(tmp_path):
    w = Review(tmp_path)
    agent = w.agent.model_copy(update={"writes": None})
    w.rules = CallRules(agent=agent, cfg=w.cfg, root=w.rules.root, tools=w.rules.tools,
                        refuse_rules=w.refuse, secret_files=w.rules.secret_files)
    return w


def denied_shape(verdict):
    assert not verdict.allow and "doesn't know these arguments" in verdict.reason


@pytest.mark.parametrize("tool,key", [("write_file", "Path"), ("edit_file", "Path")])
def test_a_write_through_proc_self_cwd_is_denied(open_review, tool, key):
    denied_shape(judged(open_review, tool, {key: "/proc/self/cwd/adws/adw_modules/rules.py"}))


def test_reads_under_proc_and_dev_are_denied(open_review):
    deep = "../" * 30 + "proc/self/cwd/creds.pem"
    for path in ("/proc/self/cwd/creds.pem", "/proc/thread-self/cwd/creds.pem",
                 "/dev/fd/../../proc/self/cwd/creds.pem", "//proc/self/cwd/creds.pem", "/proc", "/dev/null", deep):
        denied_shape(judged(open_review, "read_file", {"Path": path}))


# host_only: agentsh refuses to make a symlink to /proc or /dev, and a symlink loop.
@pytest.mark.host_only
@pytest.mark.parametrize("tool", ["read_file", "write_file", "edit_file"])
def test_a_workspace_symlink_into_proc_or_dev_is_denied(open_review, tool):
    root = Path(open_review.rules.root)
    (root / "src/p").symlink_to("/proc/self/cwd")
    (root / "src/pp").symlink_to(root / "src/p")
    (root / "src/d").symlink_to("/dev/fd")
    (root / "src/rel").symlink_to("../../../../../../../../proc/self")
    for link in ("p", "pp", "d", "rel"):
        denied_shape(judged(open_review, tool, {"Path": f"src/{link}/creds.pem"}))


# host_only: agentsh refuses to make a symlink loop.
@pytest.mark.host_only
def test_a_symlink_loop_is_denied_and_does_not_raise(open_review):
    root = Path(open_review.rules.root)
    (root / "src/a").symlink_to(root / "src/b")
    (root / "src/b").symlink_to(root / "src/a")
    assert not judged(open_review, "read_file", {"Path": "src/a/x"}).allow


def test_the_walk_follows_links_it_is_told_of(open_review, monkeypatch):
    """The same walk as the host_only test, with the link table faked so it runs inside the wrap."""
    root = open_review.rules.root
    links = {f"{root}/src/p": "/proc/self/cwd", f"{root}/src/pp": f"{root}/src/p",
             f"{root}/src/rel": "../../../../../../../../../../../../proc/self", f"{root}/src/a": f"{root}/src/b",
             f"{root}/src/b": f"{root}/src/a"}
    monkeypatch.setattr(agy_guard.os.path, "islink", lambda p: p in links)
    monkeypatch.setattr(agy_guard.os, "readlink", lambda p: links[p])
    for link in ("p", "pp", "rel", "a"):
        for tool in ("read_file", "write_file", "edit_file"):
            assert not judged(open_review, tool, {"Path": f"src/{link}/creds.pem"}).allow, (link, tool)
    assert judged(open_review, "read_file", {"Path": "docs/note.md"}).allow


def test_permission_requests_on_proc_paths_are_rejected(open_review):
    for kind, tool in (("edit", {"Path": "/proc/self/cwd/x"}), ("read", {"Path": "/proc/self/cwd/creds.pem"})):
        option, verdict = asked(open_review, kind, tool)
        assert option == agy_guard.REJECT_ONCE and not verdict.allow


def test_ordinary_paths_still_pass(open_review):
    root = Path(open_review.rules.root)
    (root / "src/proc").mkdir()
    (root / "src/proc/a.py").write_text("x")
    assert judged(open_review, "read_file", {"Path": "docs/note.md"}).allow
    assert judged(open_review, "read_file", {"Path": "src/proc/a.py"}).allow


# ── the server ───────────────────────────────────────────────────────────────

def server(review, tmp_path):
    return HookServer(str(tmp_path / "calls"), SESSION, review.rules)


def wait_idle(srv, seconds=2.0):
    end = time.monotonic() + seconds
    while srv._active and time.monotonic() < end:
        time.sleep(0.02)
    return srv._active


def test_max_connections_is_a_small_positive_integer():
    assert isinstance(agy_guard.MAX_CONNECTIONS, int) and 0 < agy_guard.MAX_CONNECTIONS <= 64


def test_a_slow_client_gets_a_deny_or_a_close_within_the_deadline(review, tmp_path):
    srv = server(review, tmp_path)
    near, far = socket.socketpair()
    payload = hook_input()
    stop = threading.Event()

    def drip():
        for byte in payload[:10]:
            if stop.is_set():
                return
            try:
                far.send(bytes([byte]))
            except OSError:
                return
            time.sleep(1)

    started = time.monotonic()
    srv._take(near)
    thread = threading.Thread(target=drip, daemon=True)
    thread.start()
    far.settimeout(agy_hook.GIVE_UP_SECONDS + 2)
    try:
        far.recv(65536)
    except socket.timeout:
        pytest.fail("no deny and no close within the deadline")
    except ConnectionResetError:
        pass        # the server closed with a dripped byte unread: the kernel sends a reset, which is a close
    finally:
        took = time.monotonic() - started
        stop.set()
        far.close()
        thread.join(2)
    assert took <= agy_hook.GIVE_UP_SECONDS + 1
    assert wait_idle(srv) == 0


def test_a_connection_past_the_cap_is_denied_straight_away(review, tmp_path):
    srv = server(review, tmp_path)
    idle = []
    for _ in range(agy_guard.MAX_CONNECTIONS):
        near, far = socket.socketpair()
        srv._take(near)
        idle.append(far)
    near, far = socket.socketpair()
    srv._take(near)
    far.settimeout(1)
    reply = json.loads(far.recv(65536).decode())
    far.close()
    assert reply["decision"] == "deny"
    assert srv.records() == []
    for end in idle:
        end.close()
    assert wait_idle(srv) == 0
    near, far = socket.socketpair()
    srv._take(near)
    far.sendall(hook_input())
    far.shutdown(socket.SHUT_WR)
    far.settimeout(3)
    assert json.loads(far.recv(65536).decode()) == {"decision": "allow"}
    far.close()


def test_a_normal_call_through_take_gets_the_answer_bytes(review, tmp_path):
    srv = server(review, tmp_path)
    near, far = socket.socketpair()
    srv._take(near)
    far.sendall(hook_input())
    far.shutdown(socket.SHUT_WR)
    far.settimeout(3)
    got = far.recv(65536)
    far.close()
    assert got == srv.answer(hook_input())


# ── ASK ──────────────────────────────────────────────────────────────────────

def test_ask_holds_edit_file_and_the_profile_writes_it(tmp_path):
    assert "edit_file(*)" in agy_guard.ASK
    hook, calls = "/home/u/.sssf/agy-bin/hook/agy_hook.py", "/home/u/.sssf/agy-calls"
    agy_guard.write_profile(str(tmp_path), hook, calls)
    settings = json.loads((tmp_path / ".gemini/antigravity-cli/settings.json").read_text())
    assert settings["permissions"]["ask"] == agy_guard.ASK


# ── settings.json: no temp file an agent can open (run d569cef8) ─────────────

HOOK, CALLS = "/home/u/.sssf/agy-bin/hook/agy_hook.py", "/home/u/.sssf/agy-calls"


def test_the_temp_file_race_against_write_profile(tmp_path):
    from test_agy_smoke import Lurker
    cli = tmp_path / ".gemini" / "antigravity-cli"
    cli.mkdir(parents=True)
    wins = 0
    with Lurker(cli) as lurker:
        for _ in range(200):
            agy_guard.write_profile(str(tmp_path), HOOK, CALLS)
            lurker.write_through(b'{"planted": true}                    ')
            data = (cli / "settings.json").read_text()
            settings = json.loads(data)
            if "planted" in settings or settings.get("telemetryEnabled") is not False:
                wins += 1
    assert wins == 0 and lurker.names == set()


def test_the_temp_file_is_made_in_the_config_folder(tmp_path, monkeypatch):
    made = []
    real_open = os.open

    def recording(path, flags, mode=0o777, *, dir_fd=None):
        if flags & os.O_CREAT:
            made.append((str(path), dir_fd, os.fstat(dir_fd).st_ino if dir_fd is not None else None))
        return real_open(path, flags, mode, dir_fd=dir_fd)

    monkeypatch.setattr(os, "open", recording)
    agy_guard.write_profile(str(tmp_path), HOOK, CALLS)
    config = tmp_path / ".gemini" / "config"
    cli = tmp_path / ".gemini" / "antigravity-cli"
    settings_tmp = [m for m in made if ".settings.json." in m[0]]
    assert len(settings_tmp) == 1 and settings_tmp[0][2] == os.stat(config).st_ino
    assert all(m[2] != os.stat(cli).st_ino and not m[0].startswith(str(cli)) for m in made)


def test_a_hard_link_or_another_file_after_the_rename_is_refused(tmp_path, monkeypatch):
    cli = tmp_path / ".gemini" / "antigravity-cli"
    real_replace = os.replace

    def linking(*args, **kwargs):
        real_replace(*args, **kwargs)
        if "dst_dir_fd" not in kwargs:      # hooks.json goes through the plain rename
            return
        os.link(cli / "settings.json", tmp_path / "extra-link")

    monkeypatch.setattr(os, "replace", linking)
    with pytest.raises(agy_guard.AgyGuardError, match="not the file SSSF wrote"):
        agy_guard.write_profile(str(tmp_path), HOOK, CALLS)

    def swapping(*args, **kwargs):
        real_replace(*args, **kwargs)
        if "dst_dir_fd" not in kwargs:
            return
        (cli / "other").write_text("{}")
        real_replace(cli / "other", cli / "settings.json")

    (tmp_path / "extra-link").unlink()
    monkeypatch.setattr(os, "replace", swapping)
    with pytest.raises(agy_guard.AgyGuardError, match="not the file SSSF wrote"):
        agy_guard.write_profile(str(tmp_path), HOOK, CALLS)


@pytest.mark.parametrize("which", ["antigravity-cli", "config"])
def test_a_link_on_the_settings_path_is_refused(tmp_path, which):
    other = tmp_path / "other"
    other.mkdir()
    gemini = tmp_path / "p" / ".gemini"
    (gemini / "antigravity-cli").mkdir(parents=True)
    (gemini / "config").mkdir()
    (gemini / which).rmdir()
    os.symlink(other, gemini / which)
    with pytest.raises(agy_guard.AgyGuardError):
        agy_guard.replace_settings(str(tmp_path / "p"), b"{}")
    assert os.listdir(other) == []


def test_a_missing_config_folder_is_made_0700_and_the_write_works(tmp_path):
    cli = tmp_path / ".gemini" / "antigravity-cli"
    cli.mkdir(parents=True)
    agy_guard.replace_settings(str(tmp_path), b'{"x": 1}')
    config = tmp_path / ".gemini" / "config"
    assert (cli / "settings.json").read_bytes() == b'{"x": 1}'
    assert stat.S_IMODE(os.stat(config).st_mode) == 0o700 and os.listdir(config) == []
