"""The agy judge's cap on a command line, and the push pattern that can't backtrack (run b3336dfa).

Covers: the 4096-character cap in agy_guard.judge (at the hook, at the permission request, and in the
server's record), the documented push pattern against the old one on generated spellings, and the shipped
docs holding the new pattern.
The file also covers the permission answer's bounded wait for the judge's lock (run 91601db7).
The file also checks that the shipped push rules refuse and that config.md states the search after a deny is capped (run 76284b5c).

The config is the one SSSF ships (templates/sssf.config.yaml), and the push rule is the template's
repo.yaml (starter_push_rule). No socket is opened, so every test runs anywhere.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_judge_cap.py
"""

from __future__ import annotations

import itertools
import random
import re
import sys
import threading
import time
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))
sys.path.insert(0, str(SKILL / "tests"))

from adw_modules import agy_guard, agy_hook, rules, secret_files
from adw_modules.agy_guard import CallRules
from test_agy_guard import SESSION, World, asked, hook_input, judged, make_server
from test_rules import starter_push_rule

OLD = r"\bgit\b(\s+-[cC]\s+\S+|\s+--?[\w-]+(=\S+)?)*\s+push\b"
NEW = r"\bgit\b(?:\s+(?:-[cC]\s+(?!-[\w-]+(?:=\S+)?\s)\S+|-[\w-]+(?:=\S+)?))*\s+push\b"


class Capped(World):
    def __init__(self, base: Path):
        super().__init__(base, ["read", "bash", "edit", "write"])
        shell = secret_files.shell_rule(self.rules.secret_files)
        self.refuse = rules.refusing([shell, starter_push_rule()], builtin=shell)
        self.rules = CallRules(agent=self.agent, cfg=self.cfg, root=self.root.as_posix(), tools=self.rules.tools,
                               refuse_rules=self.refuse, secret_files=self.rules.secret_files)


@pytest.fixture
def capped(tmp_path):
    return Capped(tmp_path)


def rep(unit, size, tail="x", head=""):
    """`head`, `unit` repeated, spaces, then `tail`: exactly `size` characters."""
    n = (size - len(head) - len(tail)) // len(unit)
    line = head + unit * n
    return line + " " * (size - len(line) - len(tail)) + tail


def families(size):
    return {
        "--a": rep(" --a", size, " x", head="git"),
        "-c -c": rep(" -c -c", size, " x", head="git"),
        "--a=b=c": rep(" --a=b=c", size, " x", head="git"),
        "chain": rep("git -c ", size, "x"),
        "eval": rep("git -c ", size, "'", head="eval '"),
    }


def fastest(fn, runs=3, limit=1.0):
    best = None
    for _ in range(runs):
        start = time.monotonic()
        fn()
        took = time.monotonic() - start
        best = took if best is None else min(best, took)
        if best < limit:
            break
    return best


def run(capped, line):
    return judged(capped, "run_command", {"CommandLine": line})


def test_the_starter_rule_is_the_new_pattern():
    assert starter_push_rule().forbid == [NEW]


def test_twenty_four_flags_judge_in_under_a_second(capped):
    start = time.monotonic()
    verdict = run(capped, "git" + " --a" * 24 + " x")
    assert verdict.allow
    assert time.monotonic() - start < 1


@pytest.mark.parametrize("name", ["--a", "-c -c", "--a=b=c", "chain", "eval"])
def test_a_line_at_the_cap_judges_in_under_a_second(capped, name):
    line = families(agy_guard.MAX_COMMAND)[name]
    assert len(line) == agy_guard.MAX_COMMAND
    assert run(capped, line).allow
    assert fastest(lambda: run(capped, line)) < 1


def test_a_line_over_the_cap_is_denied_and_no_rule_runs(capped, monkeypatch):
    seen = []
    monkeypatch.setattr(agy_guard.sssf_refuse, "refusal", lambda *a, **k: seen.append(("refusal", a)))
    monkeypatch.setattr(agy_guard.rules, "breach", lambda *a, **k: seen.append(("breach", a)))
    capped.rules = CallRules(agent=capped.agent, cfg=capped.cfg, root=capped.rules.root, tools=capped.rules.tools,
                             refuse_rules=capped.refuse, secret_files=capped.rules.secret_files,
                             stop_rules=rules.stopping([rules.AgentRule(rule="no deploys", forbid=[r"\bdeploy\b"])]))
    verdict = run(capped, "echo " + "a" * agy_guard.MAX_COMMAND)
    assert not verdict.allow
    assert "longer than SSSF judges" in verdict.reason and "write_file" in verdict.reason
    assert verdict.builtin is False and verdict.stop is None
    assert seen == []


def test_a_line_exactly_at_the_cap_is_judged(capped):
    cap = agy_guard.MAX_COMMAND
    assert run(capped, "echo " + "a" * (cap - 5)).allow
    pushed = run(capped, "git push " + "a" * (cap - 9))
    assert not pushed.allow
    assert "by this repo's rule" in pushed.reason and "longer than SSSF judges" not in pushed.reason


def test_a_four_megabyte_line_is_denied_at_once(capped):
    line = rep(" --a", agy_hook.MAX_BYTES, " x", head="git")
    start = time.monotonic()
    verdict = run(capped, line)
    assert time.monotonic() - start < 1
    assert not verdict.allow and "longer than SSSF judges" in verdict.reason


def test_the_permission_request_meets_the_same_cap(capped):
    line = "echo " + "a" * agy_guard.MAX_COMMAND
    option, verdict = asked(capped, "execute", {"CommandLine": line})
    assert option == "deny"
    assert "longer than SSSF judges" in verdict.reason


def test_the_server_records_an_ordinary_deny_for_a_line_over_the_cap(capped, tmp_path):
    server = make_server(capped, tmp_path)
    line = "echo " + "a" * agy_guard.MAX_COMMAND
    import json
    answer = json.loads(server.answer(hook_input(args={"CommandLine": line})))
    assert answer["decision"] == "deny" and "longer than SSSF judges" in answer["reason"]
    [record] = server.records()
    assert record.allow is False and record.builtin is False and record.stop is None


def test_only_one_command_line_is_matched_at_a_time(capped, monkeypatch):
    state = {"now": 0, "most": 0}
    guard = threading.Lock()
    real = agy_guard.rules.breach

    def counting(*args, **kwargs):
        with guard:
            state["now"] += 1
            state["most"] = max(state["most"], state["now"])
        time.sleep(0.02)
        with guard:
            state["now"] -= 1
        return real(*args, **kwargs)

    monkeypatch.setattr(agy_guard.rules, "breach", counting)
    threads = [threading.Thread(target=run, args=(capped, "echo hi")) for _ in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert state["most"] == 1


REFUSED = ["git push", "git -c a=b push --force", "git --no-pager push", "cd x && git push",
           "cd app && git -C . push origin main", "git -C . push origin main", "git push origin main",
           "git -c user.name=x push", "git -C - push", "git -C -/.. push", "git -C -a= push", "git -c -c push",
           "git -c push push", "git -c push", "git --a=b=c push", "git\tpush", "git -c\na=b push"]
ALLOWED = ["git status", "git stash push -m wip", "git log --grep push", "git commit -m 'no push here'",
           "git pusher", "git-push", "git -c a=b status", "git -C . stash push"]


def test_the_new_pattern_refuses_what_the_tests_show_refused_and_allows_what_they_show_allowed():
    rule = rules.AgentRule(rule="no push", forbid=[NEW])
    assert [c for c in REFUSED if not rules.breach([rule], c)] == []
    assert [c for c in ALLOWED if rules.breach([rule], c)] == []


WORDS = ["git", "push", "-c", "-C", "a=b", "--no-pager", "-p", "--a=b", "stash", "-", "--", "-c-x", "x", "-cfoo",
         "--=x", "-=x", "-a=", "-/x", "push;", "-a.b", "pusher", "-c=", "-é"]
PIECES = ["git", "push", "-", "c", "C", "=", " ", "  ", "\n", "\t", "a", ".", "/", ";", "'", "_"]


def test_the_new_pattern_agrees_with_the_old_on_generated_spellings():
    old, new = re.compile(OLD, re.M), re.compile(NEW, re.M)
    differ = []
    for n in range(1, 5):
        for words in itertools.product(WORDS, repeat=n):
            s = " ".join(words)
            if bool(old.search(s)) != bool(new.search(s)):
                differ.append(s)
    rng = random.Random(1)
    for _ in range(50000):
        s = "git " + "".join(rng.choice(PIECES) for _ in range(rng.randint(1, 14)))
        if bool(old.search(s)) != bool(new.search(s)):
            differ.append(s)
    assert differ == []


def test_no_shipped_file_holds_the_old_pattern():
    files = [SKILL / "templates" / "repo.yaml", SKILL / "references" / "config.md"]
    custom = SKILL.parents[2] / "docs" / "guide" / "customize.md"
    if custom.exists():
        files.append(custom)
    for path in files:
        text = path.read_text()
        assert NEW in text, path
        assert OLD not in text, path


def test_every_shipped_push_rule_refuses():
    # config.md's example is a stop rule on purpose since eddc0df, so it is not listed here.
    files = [SKILL / "templates" / "repo.yaml"]
    custom = SKILL.parents[2] / "docs" / "guide" / "customize.md"
    if custom.exists():
        files.append(custom)
    for path in files:
        lines = path.read_text().splitlines()
        found = [i for i, line in enumerate(lines) if "forbid:" in line and NEW in line.split("forbid:", 1)[1]]
        assert found, path
        for i in found:
            assert lines[i + 1].lstrip("# ").strip() == "on_match: refuse", (path, i)


def test_config_md_says_the_cap_bounds_the_search_after_a_deny():
    config = (SKILL / "references" / "config.md").read_text()
    assert "about 0.4 s" not in config
    assert "up to 4 MB and the over-cap deny included" not in config
    assert "0.57 s" in config and "`over_cap: true`" in config
    guard = (SKILL / "templates" / "adws" / "adw_modules" / "agy_guard.py").read_text()
    assert "about 0.4 s" not in guard and "0.57 s" in guard
    assert len("eval 'git" + " -git" * 817 + " '") == agy_guard.MAX_COMMAND


@pytest.mark.parametrize("mode", ["refuse", "stop"])
def test_the_new_pattern_is_portable(mode):
    assert rules._python_only(NEW) is None
    rules.AgentRule(rule="x", forbid=[NEW], on_match=mode)


# ── the permission answer behind the judge's lock (run 91601db7) ──

FLOOD_LINE = "eval 'git" + " -git" * 817 + " '"      # 4,096 characters: 0.57 s to judge
ECHO = {"toolCall": {"kind": "execute", "rawInput": {"CommandLine": "echo hi"}},
        "options": [{"optionId": "allow", "kind": "allow_once", "name": "Allow"},
                    {"optionId": "deny", "kind": "reject_once", "name": "Deny"}]}


def flooding(server, refuse, count=16):
    """`count` threads that call the server's own answer() with the worst-case line until end() is
    called: what sixteen connections' _serve threads do, with no socket. end() empties `refuse` in
    place first, so the judges still queued finish at once, then joins the threads."""
    stop = threading.Event()
    payload = hook_input(args={"CommandLine": FLOOD_LINE})

    def work():
        while not stop.is_set():
            server.answer(payload)

    threads = [threading.Thread(target=work, daemon=True) for _ in range(count)]
    for thread in threads:
        thread.start()

    def end():
        stop.set()
        refuse.clear()
        for thread in threads:
            thread.join(30)
        assert not any(thread.is_alive() for thread in threads)

    return end


def test_a_flood_does_not_hold_the_permission_answer(capped, tmp_path):
    server = make_server(capped, tmp_path)
    end = flooding(server, capped.refuse)
    took = []
    try:
        time.sleep(1.5)
        for _ in range(2):
            start = time.monotonic()
            option = server.permission(ECHO)
            took.append(time.monotonic() - start)
            assert option in ("deny", "allow")
    finally:
        end()
    assert all(t < 2 for t in took), took
    for record in server.records():
        if record.source == "permission" and not record.allow:
            assert "judge was busy" in record.reason
            assert record.builtin is False and record.stop is None


def test_a_held_lock_rejects_within_the_wait_and_a_free_one_allows(capped):
    held, release = threading.Event(), threading.Event()

    def hold():
        with agy_guard._MATCHING:
            held.set()
            release.wait(30)

    holder = threading.Thread(target=hold, daemon=True)
    holder.start()
    assert held.wait(5)
    out = []

    def ask():
        start = time.monotonic()
        out.append((asked(capped, "execute", {"CommandLine": "echo hi"}), time.monotonic() - start))

    try:
        caller = threading.Thread(target=ask, daemon=True)
        caller.start()
        caller.join(5)
        assert not caller.is_alive(), "permission_option never returned"
    finally:
        release.set()
        holder.join(10)
    (option, verdict), took = out[0]
    assert option == "deny" and "judge was busy" in verdict.reason
    assert 0.8 * agy_guard.PERMISSION_WAIT <= took < 2
    assert asked(capped, "execute", {"CommandLine": "echo hi"})[0] == "allow"


def test_permission_option_judges_each_held_name_once(capped, monkeypatch):
    names = []
    real = agy_guard.judge

    def counting(call, rules_):
        names.append(call["name"])
        return real(call, rules_)

    monkeypatch.setattr(agy_guard, "judge", counting)

    def seen(kind, raw):
        names.clear()
        option, verdict = asked(capped, kind, raw)
        return list(names), option, verdict

    got, option, _ = seen("execute", {"CommandLine": "cat .env"})
    assert got == ["run_command"] and option == "deny"
    got, option, _ = seen("execute", {"CommandLine": "ls"})
    assert got == ["run_command"] and option == "allow"
    got, option, verdict = seen("edit", {"Path": ".claude/x"})
    assert got == ["write_file", "edit_file"] and option == "deny"
    assert "write_file" in verdict.reason
    got, option, _ = seen("edit", {"Path": "src/a.py"})
    assert got == ["write_file"] and option == "allow"


def test_the_permission_wait_is_short_against_the_hooks_timeout():
    from adw_modules import agent_agy
    assert 0 < agy_guard.PERMISSION_WAIT <= 1
    assert agy_guard.PERMISSION_WAIT + agent_agy.VERDICT_WAIT < agy_hook.HOOK_TIMEOUT


def test_the_docs_say_what_the_permission_answer_does_under_a_flood():
    config = (SKILL / "references" / "config.md").read_text()
    assert "gives the driver the GIL after each match" not in config
    [limits] = [l for l in config.splitlines() if l.startswith("- **Known limits.**") and "hook timeout" in l]
    assert "answers Reject" in limits and "0.5 s" in limits
    guard = (SKILL / "templates" / "adws" / "adw_modules" / "agy_guard.py").read_text()
    assert "the driver gets the GIL after each match" not in guard
    above = guard.split("_MATCHING = ")[0].rsplit("\n\n", 1)[-1]
    assert "PERMISSION_WAIT" in above
    design = SKILL.parents[2] / "docs" / "designs" / "agy-driver.md"
    if design.exists():
        assert "run 91601db7" in design.read_text()


CLIENT = '''
import socket, sys, threading
raw = sys.stdin.buffer.read()
def loop():
    while True:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            try:
                c.connect(sys.argv[1]); c.sendall(raw); c.shutdown(socket.SHUT_WR)
                while c.recv(65536):
                    pass
            except OSError:
                pass
for _ in range(16):
    threading.Thread(target=loop, daemon=True).start()
threading.Event().wait()
'''


# host_only: the clients connect to a Unix socket, and agentsh refuses the connect.
@pytest.mark.host_only
def test_through_real_connections_a_flood_does_not_hold_the_permission_answer(capped):
    import shutil
    import subprocess
    import tempfile
    folder = tempfile.mkdtemp(dir="/tmp")
    server = agy_guard.HookServer(str(Path(folder) / "calls"), SESSION, capped.rules).start()
    child = subprocess.Popen([sys.executable, "-c", CLIENT, server.path], stdin=subprocess.PIPE)
    try:
        child.stdin.write(hook_input(args={"CommandLine": FLOOD_LINE}))
        child.stdin.close()
        time.sleep(1.5)
        start = time.monotonic()
        server.permission(ECHO)
        assert time.monotonic() - start < 2
    finally:
        child.kill()
        child.wait()
        capped.refuse.clear()
        server.close()
        shutil.rmtree(folder, ignore_errors=True)
