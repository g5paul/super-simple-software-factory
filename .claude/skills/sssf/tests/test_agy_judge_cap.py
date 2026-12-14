"""The agy judge's cap on a command line, and the push pattern that can't backtrack (run b3336dfa).

Covers: the 4096-character cap in agy_guard.judge (at the hook, at the permission request, and in the
server's record), the documented push pattern against the old one on generated spellings, and the shipped
docs holding the new pattern.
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
from test_agy_guard import World, asked, hook_input, judged, make_server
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
    assert option == agy_guard.REJECT_ONCE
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
    files = [SKILL / "references" / "config.md", SKILL / "templates" / "repo.yaml"]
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
