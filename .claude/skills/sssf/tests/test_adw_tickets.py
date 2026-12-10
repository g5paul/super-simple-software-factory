"""adw_tickets end to end: a real repo, a real Run, a scripted coding agent.

The agent is the only fake. It reads which agent it is from the system prompt
and does what that agent would: the scout writes notes, a builder writes a
file for its ticket, a reviewer writes its review. Everything else is real:
the read step, git, quality.py's placeholder checks, the trace db.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

import adw_tickets
from adw_modules import agent_cc, agents, quality, session, tickets
from adw_modules import guard_run
from adw_modules import sandbox as sandbox_mod
from adw_modules.data_types import (AgentConfig, AgentResult, ConfigDefaults, ObservabilityConfig,
                                    QualityResult, SSSFConfig, UsageBreakdown)

from test_tickets import SPEC, ticket

NAMES = ["scout", "ticket_builder", "standards_reviewer", "spec_reviewer", "documenter"]
FOLDER = ".scratch/summaries"


def _quality(passed: bool) -> QualityResult:
    """A block's result; `verify` derives `passed` from `failures`, so they must agree."""
    return QualityResult(passed=passed, failures=[] if passed else ["red"])


def git(*args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def subjects() -> list[str]:
    return git("log", "--reverse", "--format=%s").splitlines()[1:]


def field(user_text: str, name: str) -> str:
    return re.search(rf"^{name}: (.*)$", user_text, re.M).group(1)


class Agent:
    """Plays every agent in the roster. Records each call."""

    def __init__(self):
        self.calls: list[tuple[str, str, str]] = []      # (agent, session_id, user prompt)
        self.blocking = False                             # the spec reviewer blocks once
        self.where = "src/t01.py:1"                       # where its finding points

    def run(self, req, on_event=None, on_spawn=None, on_exit=None) -> AgentResult:
        name = req.system_prompt.strip().splitlines()[0]
        self.calls.append((name, req.session_id, req.prompt))
        return AgentResult(text=json.dumps(getattr(self, name)(req.prompt)), cost=0.1, tokens=10,
                           usage=UsageBreakdown(total_cost=0.1, total_tokens=10))

    def scout(self, prompt):
        notes = re.search(r"Write (\S+scout_findings\.md)", prompt).group(1)
        Path(notes).write_text("notes\n")
        return {"status": "success", "summary": "explored", "artifacts": [notes]}

    def ticket_builder(self, prompt):
        found = re.search(r"Build ticket (\d+)", prompt)
        name = f"src/t{found.group(1)}.py" if found else "src/fix.py"
        Path("src").mkdir(exist_ok=True)
        Path(name).write_text(Path(name).read_text() + "x\n" if Path(name).exists() else "x\n")
        return {"status": "success", "summary": "built", "changed_files": [name],
                "commit_message": f"Add {name}"}

    def _review(self, prompt, blocking):
        path = Path(field(prompt, "handoff")) / f"{field(prompt, 'phase')}.md"
        path.write_text("review\n")
        findings = [{"where": self.where, "problem": "wrong", "source": "spec line",
                     "blocking": True}] if blocking else []
        return {"status": "success", "summary": "reviewed", "findings": findings,
                "artifacts": [str(path)]}

    def standards_reviewer(self, prompt):
        return self._review(prompt, False)

    def spec_reviewer(self, prompt):
        return self._review(prompt, self.blocking)

    def documenter(self, prompt):
        Path("app_docs").mkdir(exist_ok=True)
        Path("app_docs/summaries.md").write_text("doc\n")
        return {"status": "success", "summary": "documented", "artifacts": ["app_docs/summaries.md"],
                "commit_message": "Document summaries"}

    def of(self, name: str) -> list[tuple[str, str, str]]:
        return [c for c in self.calls if c[0] == name]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["adws/adw_tickets.py"])
    git("init", "-q", "-b", "feature")
    Path(".gitignore").write_text("adws/adw_data/\n")
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    (prompts / "user.md").write_text(
        "{{prompt}}\nprevious: {{previous_envelope}}\nhandoff: {{context_handoff_dir}}\nphase: {{phase_name}}")
    for name in NAMES:
        (prompts / f"{name}.md").write_text(name)
    folder = Path(FOLDER)
    (folder / "issues").mkdir(parents=True)
    (folder / "spec.md").write_text(SPEC)
    (folder / "issues" / "01-a.md").write_text(ticket("A", number="01"))
    (folder / "issues" / "02-b.md").write_text(ticket("B", blocked_by="03", number="02"))
    (folder / "issues" / "03-c.md").write_text(ticket("C", blocked_by="01", number="03"))
    git("add", "-A")
    git("commit", "-qm", "init")

    agent = Agent()
    monkeypatch.setattr(agents, "_interface",
                        lambda a: SimpleNamespace(run=agent.run, ToolCallTracker=agent_cc.ToolCallTracker))
    cfg = SSSFConfig(
        defaults=ConfigDefaults(data_dir="adws/adw_data", protected_files=[".scratch/"]),
        observability=ObservabilityConfig(db="adws/adw_data/sssf.db"),
        agents=[AgentConfig(name=n, coding_agent="claude_code", model="anthropic/claude-sonnet-5-5",
                            prompt_engineering={"system": str(prompts / f"{n}.md"),
                                                "user": str(prompts / "user.md")})
                for n in NAMES])
    monkeypatch.setattr(agents, "load_config", lambda path: cfg)
    return agent


def run() -> int:
    return adw_tickets.main(FOLDER)


# host_only, downstream: under agentsh it fails with: assert 1 == 0
@pytest.mark.host_only
def test_a_feature_is_built_blockers_first_one_commit_per_ticket(repo):
    assert run() == 0
    assert subjects() == ["01: A", "03: C", "02: B", "Document summaries"]
    assert all(t.done for t in tickets.load(FOLDER).tickets)
    assert git("log", "-1", "--format=%(trailers:key=SSSF-Step,valueonly)").strip() == "documented"
    assert len(repo.of("scout")) == 1
    assert [len(repo.of(n)) for n in ("standards_reviewer", "spec_reviewer")] == [1, 1]


# host_only, downstream: under agentsh it fails with: assert (0 == 3)
@pytest.mark.host_only
def test_every_ticket_gets_a_fresh_builder_session(repo):
    run()
    sessions = [session for _, session, _ in repo.of("ticket_builder")]
    assert len(sessions) == 3 and len(set(sessions)) == 3


# host_only, downstream: under agentsh it fails with: IndexError: list index out of range
@pytest.mark.host_only
def test_the_builder_gets_its_ticket_the_spec_and_the_scouts_notes(repo):
    run()
    prompt = repo.of("ticket_builder")[1][2]
    assert "issues/03-c.md" in prompt and "spec.md" in prompt and "scout_findings.md" in prompt
    assert "01: A" in prompt                       # what is already committed


# host_only, downstream: under agentsh it fails with: AssertionError: assert {'scout'} >= {'scout', 'sp...cket_builder'}
@pytest.mark.host_only
def test_every_agent_gets_the_repos_agent_rules(repo):
    rules = Path("adws/adw_sssf_config/repo.yaml")
    rules.parent.mkdir(parents=True)
    rules.write_text("agent_rules:\n  - Never run `just fusion`.\n")
    git("add", "-A")
    git("commit", "-qm", "rules")
    run()
    saved = sorted(Path("adws/adw_data/sessions").glob("*/*/prompts/system.md"))
    assert {p.parent.parent.name for p in saved} >= {"scout", "ticket_builder", "spec_reviewer"}
    for path in saved:
        assert path.read_text().endswith("## This repo's rules\n\n- Never run `just fusion`.\n")


# host_only, downstream: under agentsh it fails with: IndexError: list index out of range
@pytest.mark.host_only
def test_the_standards_reviewer_never_sees_the_spec(repo):
    run()
    assert "spec.md" not in repo.of("standards_reviewer")[0][2]
    assert "spec.md" in repo.of("spec_reviewer")[0][2]


# host_only, downstream: under agentsh it fails with: assert 1 == 0
@pytest.mark.host_only
def test_a_finished_feature_is_left_alone(repo):
    run()
    calls = len(repo.calls)
    assert run() == 0
    assert len(repo.calls) == calls


# host_only, downstream: under agentsh it fails with: AssertionError: assert [] == ['01: A', '03: C']
@pytest.mark.host_only
def test_a_rerun_resumes_and_reviews_the_whole_feature(repo, monkeypatch):
    real = quality.run_quality
    monkeypatch.setattr(quality, "run_quality",
                        lambda r: _quality(not Path("src/t02.py").exists()))
    assert run() == 1                              # 02 never goes green
    assert subjects() == ["01: A", "03: C"]
    first = git("rev-parse", "--short", "HEAD~2")
    Path("src/t02.py").unlink()
    monkeypatch.setattr(quality, "run_quality", real)
    builds = len(repo.of("ticket_builder"))
    assert run() == 0
    assert subjects() == ["01: A", "03: C", "02: B", "Document summaries"]
    assert len(repo.of("ticket_builder")) == builds + 1
    assert f"git diff {first}..HEAD" in repo.of("spec_reviewer")[-1][2]


# host_only, downstream: under agentsh it fails with: AssertionError: assert [] == ['01: A']
@pytest.mark.host_only
def test_a_ticket_that_stays_red_stops_the_run_and_keeps_its_work(repo, monkeypatch, capsys):
    monkeypatch.setattr(quality, "run_quality",
                        lambda r: _quality(not Path("src/t03.py").exists()))
    assert run() == 1
    assert subjects() == ["01: A"]
    assert Path("src/t03.py").exists()             # uncommitted, not discarded
    t03 = [s for _, s, p in repo.of("ticket_builder") if "Build ticket 03" in p or "checks" in p]
    assert len(set(t03)) == 1                      # the fixes stayed in 03's session
    assert not tickets.load(FOLDER).tickets[1].done
    assert "git stash" in capsys.readouterr().out


# host_only, downstream: under agentsh it fails with: assert 1 == 0
@pytest.mark.host_only
def test_a_blocking_finding_gets_one_fix_and_its_own_commit(repo):
    repo.blocking = True
    assert run() == 0
    assert len(repo.of("ticket_builder")) == 4
    assert subjects()[3] == "Add src/fix.py"
    assert git("log", "-1", "--skip=1", "--format=%(trailers:key=SSSF-Step,valueonly)").strip() == "review-fix"


@pytest.mark.parametrize("setup, problem", [
    (lambda: git("checkout", "-qb", "main"), "refusing to build on main"),
    (lambda: Path("stray.txt").write_text("x"), "uncommitted changes"),
    (lambda: (Path(".gitignore").write_text("adws/adw_data/\n.scratch/\n"),
              git("rm", "-rq", "--cached", ".scratch"), git("commit", "-qam", "ignore")),
     "gitignored"),
])
def test_the_read_step_refuses_before_any_agent_runs(repo, setup, problem):
    setup()
    with pytest.raises(tickets.FeatureError, match=problem):
        run()
    assert repo.calls == []


# host_only, downstream: under agentsh it fails with: assert 0.0 == 0.7000000000000001 ± 7.0e-07
@pytest.mark.host_only
def test_the_estimate_learns_from_past_runs(repo):
    db = "adws/adw_data/sssf.db"
    run()
    assert tickets.spent_on(db, FOLDER) == pytest.approx(0.1 * 7)
    assert tickets.estimate(db, 0) == "no tickets left to build"
    assert tickets.estimate(db, 2).startswith("about $0.60: 2 ticket(s) at $0.10 each from 3 past")


def test_the_run_records_its_tickets_for_the_dashboard(repo):
    import sqlite3
    run()
    with sqlite3.connect("adws/adw_data/sssf.db") as conn:
        payload = json.loads(conn.execute(
            "SELECT payload_json FROM events WHERE name = 'tickets'").fetchone()[0])
    assert payload["feature"] == "summaries"
    assert [(t["number"], t["title"], t["done"]) for t in payload["tickets"]] == [
        ("01", "A", False), ("03", "C", False), ("02", "B", False)]


# host_only, downstream: under agentsh it fails with: IndexError: list index out of range
@pytest.mark.host_only
def test_the_fixer_is_told_what_it_may_not_touch(repo):
    repo.blocking = True
    run()
    fix_prompt = repo.of("ticket_builder")[-1][2]
    assert "Never change these protected paths: " in fix_prompt
    assert "justfile" in fix_prompt and ".scratch/" in fix_prompt


# host_only, downstream: under agentsh it fails with: assert 1 == 0
@pytest.mark.host_only
def test_a_blocking_finding_in_a_protected_file_goes_to_the_engineer(repo, capsys):
    repo.blocking = True
    repo.where = f"{FOLDER}/issues/01-a.md:3"
    assert run() == 0
    assert len(repo.of("ticket_builder")) == 3             # no fix pass
    out = capsys.readouterr().out
    assert "for the engineer" in out and "01-a.md:3" in out


def test_a_permission_breach_stops_cleanly(repo, monkeypatch, capsys):
    from adw_modules.permissions import PermissionBreach
    def breach(run, folder):
        raise PermissionBreach("ticket_builder is barred from ['.scratch/']")
    monkeypatch.setattr(adw_tickets, "build_feature", breach)
    assert run() == 1
    assert "stopped: ticket_builder is barred" in capsys.readouterr().out


# host_only, downstream: under agentsh it fails with: AssertionError: assert 'ticket_builder ran...
@pytest.mark.host_only
def test_a_forbidden_command_stops_the_run_and_lands_in_the_trace(repo, monkeypatch, capsys):
    import sqlite3
    rules = Path("adws/adw_sssf_config/repo.yaml")
    rules.parent.mkdir(parents=True)
    rules.write_text("agent_rules:\n  - rule: Never run `git push`.\n    forbid: ['\\bgit\\b.*\\bpush\\b']\n")
    git("add", "-A")
    git("commit", "-qm", "rules")
    honest = repo.run

    def pushes(req, on_event=None, on_spawn=None, on_exit=None):
        if req.system_prompt.startswith("ticket_builder") and on_event:
            try:
                on_event({"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "name": "Bash", "input": {"command": "git push origin main"}}]}})
            except Exception as error:
                # As the interface does: what the killed call spent rides the stop.
                error.partial = AgentResult(tokens=500, cost=0.25,
                                            usage=UsageBreakdown(total_tokens=500, total_cost=0.25))
                raise
        return honest(req, on_event, on_spawn, on_exit)
    monkeypatch.setattr(repo, "run", pushes)
    assert run() == 1
    assert "ticket_builder ran `git push origin main`" in capsys.readouterr().out
    with sqlite3.connect("adws/adw_data/sssf.db") as conn:
        payload = json.loads(conn.execute(
            "SELECT payload_json FROM events WHERE name = 'rule_breach'").fetchone()[0])
    assert payload["agent"] == "ticket_builder" and payload["command"] == "git push origin main"
    assert payload["rule"] == "Never run `git push`."
    # The stopped phase's spend reaches the trace the caps and the dashboard read.
    with sqlite3.connect("adws/adw_data/sssf.db") as conn:
        stopped = [json.loads(p) for (p,) in conn.execute(
            "SELECT payload_json FROM events WHERE type = 'agent_end' AND name = 'ticket_builder'")]
    assert stopped[-1]["stopped"] is True and stopped[-1]["cost"] == pytest.approx(0.25)
    assert payload["spent"] == pytest.approx(0.25)


# host_only, downstream: under agentsh it fails with: FileNotFoundError: [Errno 2] No such file or directory: 'src/t02.py'
@pytest.mark.host_only
def test_the_reviewers_never_see_an_sssf_update(repo, monkeypatch):
    # Updating SSSF on the feature branch is routine between runs, and not the
    # feature's work: a reviewer that sees it calls it scope creep.
    real = quality.run_quality
    monkeypatch.setattr(quality, "run_quality",
                        lambda r: _quality(not Path("src/t02.py").exists()))
    run()
    Path("src/t02.py").unlink()
    for path in ("adws/adw_modules/new.py", ".claude/skills/sssf/SKILL.md"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("update\n")
    git("add", "-A")
    git("commit", "-qm", "Update SSSF to skill abc1234")
    monkeypatch.setattr(quality, "run_quality", real)
    assert run() == 0
    for name in ("standards_reviewer", "spec_reviewer"):
        prompt = repo.of(name)[-1][2]
        assert "Update SSSF" not in prompt and "02: B" in prompt
        assert "':(exclude)adws/' ':(exclude).claude/skills/sssf/'" in prompt
        assert SSSF_HEADER not in prompt


SSSF_HEADER = "SSSF files this feature's own commits changed"


def test_feature_sssf_changes_lists_only_the_features_own_commits(repo):
    for path in ("adws/adw_data/prompt_engineering/reviewer/system.md", "src/a.py"):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("edit\n")
    git("add", "-Af")
    git("commit", "-qm", "t\n\nSSSF-Feature: summaries")
    first = git("rev-parse", "--short", "HEAD")
    Path("adws/adw_modules").mkdir(parents=True)
    Path("adws/adw_modules/new.py").write_text("update\n")
    git("add", "-Af")
    git("commit", "-qm", "Update SSSF to skill abc1234")

    text = adw_tickets.feature_sssf_changes("summaries")
    assert text.startswith(SSSF_HEADER)
    assert "reviewer/system.md" in text and first in text and " t: " in text
    assert "src/a.py" not in text
    assert "new.py" not in text and "Update SSSF" not in text
    assert adw_tickets.feature_sssf_changes("other") == ""


# host_only, downstream: under agentsh it fails with: FileNotFoundError: [Errno 2] No such file or directory: 'src/t02.py'
@pytest.mark.host_only
def test_the_reviewers_see_the_features_own_sssf_changes(repo, monkeypatch):
    real = quality.run_quality
    monkeypatch.setattr(quality, "run_quality",
                        lambda r: _quality(not Path("src/t02.py").exists()))
    run()
    Path("src/t02.py").unlink()
    Path(".claude/skills/sssf").mkdir(parents=True)
    Path(".claude/skills/sssf/SKILL.md").write_text("edit\n")
    git("add", "-A")
    git("commit", "-qm", "Edit the skill\n\nSSSF-Feature: summaries")
    monkeypatch.setattr(quality, "run_quality", real)
    assert run() == 0
    for name in ("standards_reviewer", "spec_reviewer"):
        prompt = repo.of(name)[-1][2]
        assert SSSF_HEADER in prompt and ".claude/skills/sssf/SKILL.md" in prompt


# host_only, downstream: under agentsh it fails with: assert 1 == 0
@pytest.mark.host_only
def test_a_blocking_finding_on_an_sssf_file_goes_to_the_engineer(repo, capsys):
    repo.blocking = True
    repo.where = ".claude/skills/sssf/SKILL.md:3"
    assert run() == 0
    assert len(repo.of("ticket_builder")) == 3             # no fix pass
    assert "for the engineer" in capsys.readouterr().out


# ── a ticket run on its own branch (parallel-worktree-runs decisions 26 to 38) ──

def on_branch(branch: str) -> list[str]:
    return git("log", "--reverse", "--format=%s", f"main..{branch}").splitlines()


@pytest.fixture
def from_main(repo, monkeypatch):
    """The engineer's checkout on main, with the feature folder committed."""
    git("checkout", "-qb", "main")
    root = Path.cwd()
    yield repo
    monkeypatch.chdir(root)


# host_only, downstream: under agentsh it fails with: AssertionError: assert 1 == 0
@pytest.mark.host_only
def test_a_worktree_run_builds_the_feature_on_its_own_branch_from_main(from_main, capsys):
    assert adw_tickets.main(FOLDER, adw_id="tk000001", use_worktree=True) == 0
    assert on_branch("sssf/tk000001") == ["01: A", "03: C", "02: B", "Document summaries"]
    assert git("-C", str(Path(git("rev-parse", "--path-format=absolute", "--git-common-dir")).parent),
               "log", "-1", "--format=%s", "main") == "init"
    assert "done marks are on sssf/tk000001" in capsys.readouterr().out


# host_only, downstream: under agentsh it fails with: AssertionError: assert 'cd...
@pytest.mark.host_only
def test_a_stopped_worktree_run_rejoins_fresh_and_reuses_the_scouts_notes(from_main, monkeypatch, capsys):
    launch = Path.cwd()
    real = quality.run_quality
    monkeypatch.setattr(quality, "run_quality",
                        lambda r: _quality(not Path("src/t02.py").exists()))
    assert adw_tickets.main(FOLDER, adw_id="tk000002", use_worktree=True) == 1
    out = capsys.readouterr().out
    place = launch / "adws/adw_data/worktrees/tk000002"
    assert "--adw-id tk000002" in out
    assert f"cd {place}" in out
    assert "done marks are on sssf/tk000002" in out
    first = {s for _, s, p in from_main.of("ticket_builder") if "Build ticket 02" in p}

    monkeypatch.chdir(launch)
    with pytest.raises(tickets.FeatureError, match="uncommitted changes"):
        adw_tickets.main(FOLDER, adw_id="tk000002")         # the leftover ticket is still there

    (place / "src/t02.py").unlink()
    monkeypatch.chdir(launch)
    monkeypatch.setattr(quality, "run_quality", real)
    assert adw_tickets.main(FOLDER, adw_id="tk000002") == 0
    assert on_branch("sssf/tk000002") == ["01: A", "03: C", "02: B", "Document summaries"]
    assert len(from_main.of("scout")) == 1
    again = {s for _, s, p in from_main.of("ticket_builder") if "Build ticket 02" in p} - first
    assert again                                             # a fresh session, not the failed one
    assert "scout" in capsys.readouterr().out


def test_a_held_feature_refuses_every_other_run_before_any_worktree(from_main, monkeypatch):
    launch = Path.cwd()
    monkeypatch.setattr(quality, "run_quality",
                        lambda r: _quality(not Path("src/t02.py").exists()))
    assert adw_tickets.main(FOLDER, adw_id="tk000003", use_worktree=True) == 1
    calls = len(from_main.calls)
    for use_worktree in (True, False):
        monkeypatch.chdir(launch)
        with pytest.raises(SystemExit, match=r"tk000003.*--adw-id tk000003"):
            adw_tickets.main(FOLDER, adw_id="tk000004", use_worktree=use_worktree)
    assert len(from_main.calls) == calls
    assert not (launch / "adws/adw_data/worktrees/tk000004").exists()


def test_a_worktree_run_refuses_an_uncommitted_feature_folder(from_main):
    Path(FOLDER, "spec.md").write_text(SPEC + "\nOne more line.\n")
    with pytest.raises(SystemExit, match=r"\.scratch/summaries/spec\.md"):
        adw_tickets.main(FOLDER, adw_id="tk000005", use_worktree=True)
    assert from_main.calls == []
    assert not Path("adws/adw_data/worktrees/tk000005").exists()


# ── a ticket run in a remote VM (remote-sandboxes.md, "As built: tickets and trials") ──

class VMTree(sandbox_mod.Local):
    """Stands in for a VM: the tree is the worktree here, and each done mark is
    written down, so the test sees it went through the sandbox."""

    name = "vm"

    def __init__(self):
        self.writes: list[str] = []
        self.verifies = 0
        self.calls: list[str] = []      # "verify" per round, "end" per end_verified
        self.verified_asked: list[str] = []

    def verified_text(self, path):
        """The green tree's ticket, as the host's object store gives it (here HEAD)."""
        self.verified_asked.append(str(path))
        return subprocess.run(["git", "show", f"HEAD:{path}"], capture_output=True, text=True,
                              check=True).stdout

    def write_text(self, path, text):
        self.writes.append(str(path))
        super().write_text(path, text)

    def open_verify(self):
        """Each verify round gets its own box, as a real VM does; here it is the same tree."""
        self.verifies += 1
        self.calls.append("verify")
        return _VerifyTree()

    def end_verified(self):
        self.calls.append("end")


class _VerifyTree(sandbox_mod.Local):
    name = "verify"

    def close(self):
        pass

    def mark_green(self):
        pass


@pytest.fixture
def vm(from_main, monkeypatch):
    """--sandbox with the VM faked: prepare checks nothing, and opening the VM
    makes the run use a VMTree. The worktree event still records the provider."""
    tree = VMTree()
    opened = []
    monkeypatch.setattr(guard_run, "_current",sandbox_mod.LOCAL)
    monkeypatch.setattr(sandbox_mod, "prepare", lambda provider, cfg: None)

    def open_vm(run, place, provider, asked):
        opened.append(provider)
        sandbox_mod.use(tree)
    monkeypatch.setattr(session, "_open_sandbox", open_vm)
    return SimpleNamespace(tree=tree, opened=opened)


# host_only, downstream: under agentsh it fails with: AssertionError: assert 1 == 0
@pytest.mark.host_only
def test_a_sandbox_run_builds_on_its_own_branch_and_marks_tickets_done_in_the_vm(vm):
    assert adw_tickets.main(FOLDER, adw_id="tk000006", sandbox_name="vercel") == 0
    assert vm.opened == ["vercel"]
    assert on_branch("sssf/tk000006") == ["01: A", "03: C", "02: B", "Document summaries"]
    assert sorted(Path(p).name for p in vm.tree.writes) == ["01-a.md", "02-b.md", "03-c.md"]
    assert "resolved" in git("show", f"sssf/tk000006:{FOLDER}/issues/01-a.md")
    assert sorted(Path(p).name for p in vm.tree.verified_asked) == ["01-a.md", "02-b.md", "03-c.md"]
    # the chain ended the verified binding once, after its last round, before the documenter
    assert vm.tree.calls.count("end") == 1 and vm.tree.calls[-1] == "end"
    assert "verify" in vm.tree.calls


# host_only, downstream: under agentsh it fails with: AssertionError: assert 1 == 0
@pytest.mark.host_only
def test_repo_yaml_picks_the_sandbox_for_a_new_ticket_run(vm):
    Path("adws/adw_sssf_config").mkdir(parents=True, exist_ok=True)
    Path("adws/adw_sssf_config/repo.yaml").write_text("sandbox: e2b\n")
    assert adw_tickets.main(FOLDER, adw_id="tk000007") == 0
    assert vm.opened == ["e2b"]
    assert on_branch("sssf/tk000007")[-1] == "Document summaries"


# host_only, downstream: under agentsh it fails with: AssertionError: assert 1 == 0
@pytest.mark.host_only
def test_none_keeps_a_ticket_run_on_this_machine(vm):
    Path("adws/adw_sssf_config").mkdir(parents=True, exist_ok=True)
    Path("adws/adw_sssf_config/repo.yaml").write_text("sandbox: e2b\n")
    assert adw_tickets.main(FOLDER, adw_id="tk000008", use_worktree=True, sandbox_name="none") == 0
    assert vm.opened == [] and vm.tree.writes == []
    assert on_branch("sssf/tk000008")[-1] == "Document summaries"
