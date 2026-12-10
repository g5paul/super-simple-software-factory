"""Trials: one request under several rosters, a blind panel, the engineer's pick.

The attempts here are real worktree runs in a real git repo with a real trace,
made the way session.ensure makes them, with their agents faked: a commit in
the worktree stands for the build, and a verify event for the checks. The
panel's agents are faked at agents.execute. Design: docs/designs/trials.md.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import io
import json
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import agent_cc, agents, gates, repo_settings, session, trial, worktree
from adw_modules.data_types import (AgentConfig, ConfigDefaults, EventRecord, ObservabilityConfig,
                                    PanelOutput, PanelVerdict, SSSFConfig)
from adw_modules.tracer import Tracer

DB = "adws/adw_data/sssf.db"


def git(*args: str, cwd: Path | None = None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout.strip()


def roster(harness: str, model: str) -> str:
    agents_yaml = "".join(
        f"  - name: {name}\n    prompt_engineering:\n      system: p.md\n      user: p.md\n"
        for name in trial.REQUIRED_AGENTS)
    return (f"defaults:\n  coding_agent: {harness}\n  model: {model}\n"
            f"observability:\n  db: {DB}\nagents:\n{agents_yaml}")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    root.mkdir()
    git("init", "-q", "-b", "main", cwd=root)
    git("config", "user.email", "t@example.com", cwd=root)
    git("config", "user.name", "T", cwd=root)
    (root / ".gitignore").write_text("adws/adw_data/sessions/\nadws/adw_data/sssf.db*\n"
                                     "adws/adw_data/worktrees/\n")
    (root / "app.txt").write_text("one\n")
    (root / "p.md").write_text("{{prompt}}\n{{previous_envelope}}\n")
    config = root / trial.CONFIG_DIR
    config.mkdir(parents=True)
    (config / "sssf.config.yaml").write_text(roster("claude_code", "anthropic/claude-sonnet-5-5"))
    (config / "sssf.config.chatgpt.yaml").write_text(roster("pi", "openai/gpt-6.1-sol"))
    git("add", "-A", cwd=root)
    git("commit", "-qm", "start", cwd=root)
    monkeypatch.chdir(root)
    monkeypatch.setattr(trial, "pi_problems", lambda made_by: [])
    return root


def attempt(trial_id: str, adw_id: str, name: str, *, cost: float = 0.5, ok: bool = True,
            checks: bool = True, text: str = "two\n", index: int = 0) -> None:
    """A finished attempt: a worktree run tagged like `just trial` tags one."""
    root = worktree.main_checkout()
    fam = "claude" if name == "main" else "openai"
    tag = {"trial": trial_id, "index": index, "roster": name, "roster_file": trial.roster_file(name),
           "roster_sha256": trial.sha256(root / trial.roster_file(name)), "family": fam,
           "coding_agent": "Claude Code" if name == "main" else "pi",
           "base": git("rev-parse", "HEAD", cwd=root)}
    cfg = SSSFConfig()
    place = worktree.enter(cfg, adw_id, True)
    tracer = Tracer(cfg.observability.db, f"{cfg.defaults.data_root}/sessions/{adw_id}/events.jsonl",
                    data_root=cfg.defaults.data_root)
    tracer.session_start(adw_id, "t", adw_name="adw_simple_sdlc")
    tracer.session_request(adw_id, "make app.txt say two")
    tracer.event(EventRecord(adw_id=adw_id, phase_id="", type="log", name="worktree",
                             payload={k: v for k, v in place.items() if k != "resumed"}))
    tracer.event(EventRecord(adw_id=adw_id, phase_id="", type="log", name="trial", payload=tag))
    Path("app.txt").write_text(text)
    git("commit", "-qam", f"build {adw_id}")
    tracer.event(EventRecord(adw_id=adw_id, phase_id="", type="log", name="verify_1",
                             payload={"passed": checks}))
    tracer.session_add_usage(adw_id, 1000, cost)
    tracer.session_finish(adw_id, ok=ok)
    os.chdir(root)


def branches() -> str:
    return git("branch", "--list", "sssf/*", "--format=%(refname:short)")


def events(name: str) -> list[tuple[str, dict]]:
    with sqlite3.connect(DB) as conn:
        rows = conn.execute("select adw_id, payload_json from events where name=? order by rowid",
                            (name,)).fetchall()
    return [(a, json.loads(p)) for a, p in rows]


# ── combining the panel's verdicts ───────────────────────────────────────────

def row(adw_id: str, cost: float, family: str = "claude", status: str = "success",
        checks: bool = True) -> dict:
    return {"adw_id": adw_id, "roster": adw_id, "cost": cost, "family": family,
            "status": status, "checks": checks}


def ruling(family: str, labels: dict, approved: dict, ranking: list[str]) -> dict:
    return {"family": family, "labels": labels, "ranking": ranking,
            "verdicts": [{"label": lab, "approved": approved[lab],
                          "blocking": [] if approved[lab] else ["missing the endpoint"],
                          "findings": []} for lab in labels]}


def test_the_suggestion_is_the_cheapest_attempt_to_pass_every_gate():
    rows = [row("aaa", 0.9), row("bbb", 0.4, "openai"), row("ccc", 0.1, status="fail")]
    labels = {"A": "aaa", "B": "bbb"}
    card = trial.combine(rows, ["claude", "openai"],
                         [ruling("claude", labels, {"A": True, "B": True}, ["A", "B"]),
                          ruling("openai", {"A": "bbb", "B": "aaa"}, {"A": True, "B": True},
                                 ["A", "B"])], True)
    assert card["suggested"] == "bbb"
    by = {c["adw_id"]: c for c in card["attempts"]}
    assert by["ccc"]["review"] is None and not by["ccc"]["passed"]
    # aaa is first for claude, second for openai; without its own family's vote, 2.
    assert by["aaa"]["rank"] == 1.5 and by["aaa"]["rank_others"] == 2
    assert by["bbb"]["rank"] == 1.5 and by["bbb"]["rank_others"] == 2


def test_one_reviewer_blocking_fails_the_review_gate():
    rows = [row("aaa", 0.2), row("bbb", 0.9, "openai")]
    card = trial.combine(rows, ["claude", "openai"],
                         [ruling("claude", {"A": "aaa", "B": "bbb"}, {"A": True, "B": True}, ["A", "B"]),
                          ruling("openai", {"A": "aaa", "B": "bbb"}, {"A": False, "B": True},
                                 ["B", "A"])], True)
    by = {c["adw_id"]: c for c in card["attempts"]}
    assert by["aaa"]["review"] == "block"
    assert by["aaa"]["rulings"][1]["blocking"] == ["missing the endpoint"]
    assert card["suggested"] == "bbb"


def test_a_reviewer_that_never_ruled_leaves_the_gate_unknown_and_no_suggestion():
    rows = [row("aaa", 0.2), row("bbb", 0.9, "openai")]
    card = trial.combine(rows, ["claude", "openai"],
                         [ruling("claude", {"A": "aaa", "B": "bbb"}, {"A": True, "B": True}, ["A", "B"])],
                         True)
    assert {c["review"] for c in card["attempts"]} == {"unknown"}
    assert card["suggested"] is None and "did not rule" in card["why"]


def test_with_one_family_the_rank_without_self_votes_is_empty():
    rows = [row("aaa", 0.2), row("bbb", 0.3)]
    card = trial.combine(rows, ["claude"],
                         [ruling("claude", {"A": "bbb", "B": "aaa"}, {"A": True, "B": True}, ["A", "B"])],
                         True)
    assert [c["rank_others"] for c in card["attempts"]] == [None, None]
    assert card["suggested"] == "aaa"


def test_no_attempt_passing_means_no_suggestion():
    card = trial.combine([row("aaa", 0.2, checks=False), row("bbb", 0.3, status="fail")],
                         ["claude"], [], True)
    assert card["suggested"] is None and card["why"] == "no attempt passed every gate"


# ── the panel's gate ─────────────────────────────────────────────────────────

def panel(verdicts: list[PanelVerdict], ranking: list[str]) -> PanelOutput:
    return PanelOutput(status="success", verdicts=verdicts, ranking=ranking)


def test_the_panel_gate_wants_a_verdict_on_every_label_and_a_full_ranking():
    gate = gates.panel_complete(["A", "B"])
    ok = gate(panel([PanelVerdict(label="A", approved=True),
                     PanelVerdict(label="B", blocking=["no tests"])], ["B", "A"]), None)
    assert ok.passed
    missing = gate(panel([PanelVerdict(label="A", approved=True)], ["A"]), None)
    assert any("verdict on B" in v for v in missing.violations)
    assert any("ranking" in v for v in missing.violations)
    odd = gate(panel([PanelVerdict(label="A", approved=True, blocking=["x"]),
                      PanelVerdict(label="B"), PanelVerdict(label="C", approved=True)],
                     ["A", "B"]), None)
    assert any("approved with blocking" in v for v in odd.violations)
    assert any("names a problem" in v for v in odd.violations)
    assert any("unknown: C" in v for v in odd.violations)


# ── before anything starts ───────────────────────────────────────────────────

def test_a_roster_is_labelled_with_what_its_agents_run_on(repo):
    main = agents.load_config(str(trial.roster_path(repo, "main")))
    assert trial.coding_agent(main) == "Claude Code"
    assert trial.coding_agent(agents.load_config(str(trial.roster_path(repo, "chatgpt")))) == "pi"
    main.agents[0].coding_agent = "pi"
    assert trial.coding_agent(main) == "Claude Code + pi"
    assert trial.roster_label({"roster": "main", "coding_agent": "Claude Code"}) == "main (Claude Code)"
    # A trial from before the coding agent was recorded.
    assert trial.roster_label({"roster": "main"}) == "main"


def test_a_trial_needs_two_attempts(repo):
    with pytest.raises(trial.TrialError, match="at least two"):
        trial.check(repo, ["main"])


def test_an_unknown_roster_names_the_ones_there(repo):
    with pytest.raises(trial.TrialError, match="Rosters here: main, chatgpt"):
        trial.check(repo, ["main", "gemini"])


def test_a_roster_that_is_not_signed_in_refuses_the_whole_trial(repo, monkeypatch, stand_in_pi):
    def logged_out():
        raise agent_cc.NotLoggedIn("claude has no login")
    monkeypatch.setattr(agent_cc, "check_login", logged_out)
    monkeypatch.setattr(trial, "pi_problems", lambda made_by: [f"pi is not signed in to {made_by}"])
    with pytest.raises(trial.TrialError) as error:
        trial.check(repo, ["main", "chatgpt"])
    assert "main: claude has no login" in str(error.value)
    assert "chatgpt: pi is not signed in to openai" in str(error.value)
    assert not Path(DB).exists() or not events("trial")


def test_pi_on_openai_needs_the_chatgpt_sign_in_and_subscription_auth(monkeypatch):
    def answer(status):
        return lambda *a, **k: SimpleNamespace(stdout=json.dumps(status))
    monkeypatch.setattr(trial.subprocess, "run", answer({"status": "ready", "authType": "api_key"}))
    assert "API key" in trial.pi_problems("openai")[0]
    monkeypatch.setattr(trial.subprocess, "run", answer({"status": "ready", "authType": "oauth"}))
    monkeypatch.delenv("SSSF_PI_AUTH", raising=False)
    assert "SSSF_PI_AUTH" in trial.pi_problems("openai")[0]
    monkeypatch.setenv("SSSF_PI_AUTH", "subscription")
    assert trial.pi_problems("openai") == []
    monkeypatch.setattr(trial.subprocess, "run",
                        answer({"status": "not_ready", "reason": "provider_not_found"}))
    assert "provider_not_found" in trial.pi_problems("google")[0]


def test_pi_auth_check_starts_in_the_hosts_folder_not_the_project(monkeypatch):
    seen = {}

    def run(*a, **k):
        seen.update(k)
        return SimpleNamespace(stdout=json.dumps({"status": "not_ready"}))
    monkeypatch.setattr(trial.subprocess, "run", run)
    trial.pi_problems("google")
    assert seen["cwd"] == "/"


@pytest.fixture
def container_broker(tmp_path, monkeypatch):
    """A fake broker answering one line; set `answer` before connecting."""
    import shutil
    import socket
    import tempfile
    import threading
    from adw_modules import agent_pi
    d = tempfile.mkdtemp(dir="/tmp")
    path = f"{d}/b.sock"
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(path)
    server.listen(5)
    state = {"answer": b"OK eyJ-tok\n"}

    def serve():
        while True:
            try:
                conn, _ = server.accept()
            except OSError:
                return
            conn.sendall(state["answer"])
            conn.close()
    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    monkeypatch.setenv("SSSF_PI_TOKEN_SOCKET", path)
    monkeypatch.setattr(agent_pi, "PI_AUTH_JSON", tmp_path / "auth.json")
    yield state
    # Stop the accept loop before closing, as test_agent_pi's broker does.
    try:
        server.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass
    thread.join(timeout=5)
    server.close()
    assert not thread.is_alive(), "the fake broker's accept loop didn't stop"
    shutil.rmtree(d, ignore_errors=True)


# host_only, downstream: under agentsh it fails with: assert ['the pi toke...on the host.'] == []
@pytest.mark.host_only
def test_in_the_container_the_broker_answers_for_openai(container_broker, monkeypatch):
    def no_run(*a, **k):
        raise AssertionError("pi auth check ran")
    monkeypatch.setattr(trial.subprocess, "run", no_run)
    assert trial.pi_problems("openai") == []
    container_broker["answer"] = b"ERR nope\n"
    assert trial.pi_problems("openai") == ["nope"]


def test_in_the_container_other_providers_still_run_pi_auth_check(container_broker, monkeypatch):
    monkeypatch.setattr(trial.subprocess, "run", lambda *a, **k: SimpleNamespace(
        stdout=json.dumps({"status": "not_ready", "reason": "provider_not_found"})))
    assert "provider_not_found" in trial.pi_problems("google")[0]


def test_too_few_worktree_slots_refuses_naming_the_runs_that_hold_them(repo, stand_in_pi):
    cfg = SSSFConfig()
    place = worktree.enter(cfg, "busy0001", True)
    tracer = Tracer(cfg.observability.db, repo / "events.jsonl", data_root=repo)
    tracer.session_start("busy0001", "t", adw_name="adw_build")
    tracer.event(EventRecord(adw_id="busy0001", phase_id="", type="log", name="worktree",
                             payload={k: v for k, v in place.items() if k != "resumed"}))
    tracer.process_start("busy0001", "adw", "", os.getpid(), "adw_build.py")
    os.chdir(repo)
    with pytest.raises(trial.TrialError, match="needs 2 worktree slots at once, and busy0001 holds"):
        trial.check(repo, ["main", "chatgpt"])


def test_two_attempts_on_one_plan_are_warned_about(repo, stand_in_pi):
    _, _, warnings = trial.check(repo, ["main", "main"])
    assert warnings == ["main, main all run on claude, so they share one plan's usage window"]
    _, _, warnings = trial.check(repo, ["main", "chatgpt"])
    assert warnings == []


def test_an_attempt_that_never_opens_its_run_is_refused(repo, monkeypatch):
    Tracer(DB, os.devnull).session_start("ran00001", "t", adw_name="adw_simple_sdlc")
    exited = SimpleNamespace(poll=lambda: 1)
    running = SimpleNamespace(poll=lambda: None)
    launched = [({"adw_id": "ran00001"}, running, None), ({"adw_id": "gone0001"}, exited, None)]
    assert trial._wait_for_starts(DB, launched) == ["gone0001"]


def test_an_attempt_records_its_trial_at_its_start(repo, monkeypatch):
    tag = {"trial": "t0000001", "roster": "chatgpt", "roster_sha256": "abc", "family": "openai"}
    monkeypatch.setenv("SSSF_TRIAL", json.dumps(tag))
    cfg = SSSFConfig(defaults=ConfigDefaults(data_dir="adws/adw_data"),
                     observability=ObservabilityConfig(db=DB))
    run = session.ensure(cfg, None, use_worktree=True)
    os.chdir(repo)
    assert events("trial") == [(run.adw_id, tag)]


@pytest.mark.parametrize("agentless, calls", [(False, 1), (True, 0)])
def test_ensure_takes_the_settings_snapshot_unless_agentless(repo, monkeypatch, agentless, calls):
    taken = []
    monkeypatch.setattr(agent_cc, "snapshot_settings", lambda *a, **k: taken.append(a))
    cfg = SSSFConfig(defaults=ConfigDefaults(data_dir="adws/adw_data"),
                     observability=ObservabilityConfig(db=DB))
    run = session.ensure(cfg, None, use_worktree=True, agentless=agentless)
    os.chdir(repo)
    assert len(taken) == calls
    if calls:
        assert taken[0][0] == run.adw_id


def test_ensure_plans_the_settings_snapshot_with_the_repos_agent_env(repo, monkeypatch):
    (repo / "adws" / "adw_sssf_config").mkdir(parents=True, exist_ok=True)
    (repo / repo_settings.PATH).write_text("agent_env: [CLAUDE_CONFIG_DIR]\n")
    git("add", "-A", cwd=repo)
    git("commit", "-qm", "repo settings", cwd=repo)
    taken = []
    monkeypatch.setattr(agent_cc, "snapshot_settings", lambda *a, **k: taken.append((a, k)))
    cfg = agents.load_config(str(SKILL / "templates" / "sssf.config.yaml"))
    session.ensure(cfg, None, use_worktree=True)
    os.chdir(repo)
    assert len(taken) == 1
    assert taken[0][1]["allowed"] == ["CLAUDE_CONFIG_DIR"]


class _StandInVm:
    """A VM that is not sandbox.LOCAL: `run` executes here with its own HOME; no agent may start."""
    name = "vm"

    def __init__(self, home: Path):
        self.home = home
        self.started: list = []

    def run(self, command, *, cwd=None, env=None, timeout=None, shell=False, text=True):
        return subprocess.run(command, cwd=cwd, env={"PATH": os.environ["PATH"], "HOME": str(self.home)},
                              capture_output=True, text=True)

    def start(self, command, *, cwd=None, env=None):
        self.started.append(command)
        raise AssertionError("an agent started")

    def install(self, path):
        return str(path)


def _vm_rig(repo, monkeypatch, tmp_path, setup: str):
    """The real session.ensure and worktree.set_up, with `_open_sandbox` making a stand-in VM."""
    from adw_modules import guard_run, sandbox
    monkeypatch.setenv("HOME", str(tmp_path / "realhome"))
    monkeypatch.setattr(guard_run, "_current", sandbox.LOCAL)
    monkeypatch.setattr(sandbox, "prepare", lambda name, c: None)
    vms: list[_StandInVm] = []

    def open_sandbox(run, place, provider, asked):
        vm = _StandInVm(tmp_path / f"vmhome{len(vms)}")
        vm.home.mkdir()
        vms.append(vm)
        sandbox.use(vm)

    monkeypatch.setattr(session, "_open_sandbox", open_sandbox)
    (repo / "adws" / "adw_sssf_config").mkdir(parents=True, exist_ok=True)
    (repo / repo_settings.PATH).write_text("sandbox: openshell\nworktree_setup: [\"sh setup.sh\"]\n")
    (repo / "setup.sh").write_text(setup)
    git("add", "-A", cwd=repo)
    git("commit", "-qm", "setup", cwd=repo)
    return vms, agents.load_config(str(SKILL / "templates" / "sssf.config.yaml"))


_WRITES_SETTINGS = [("settings.json", 'mkdir -p "$HOME/.claude"\necho \'{"env": {"A": "b"}}\' > "$HOME/.claude/settings.json"\n'),
                    (".claude.json", 'echo \'{"env": {"A": "b"}}\' > "$HOME/.claude.json"\n')]


@pytest.mark.parametrize("name, script", _WRITES_SETTINGS)
def test_a_resumed_vm_run_whose_setup_writes_claude_settings_stops_before_any_agent(
        repo, monkeypatch, tmp_path, name, script):
    vms, cfg = _vm_rig(repo, monkeypatch, tmp_path, ":\n")
    run = session.ensure(cfg, None, use_worktree=True, sandbox_name="openshell")
    # As an earlier agent would: commit the writing script on the run branch.
    (Path(run.repo_root) / "setup.sh").write_text(script)
    git("add", "-A", cwd=Path(run.repo_root))
    git("commit", "-qm", "agent", cwd=Path(run.repo_root))
    os.chdir(repo)
    agent_cc._SNAPSHOTS.clear()                      # a new process
    with pytest.raises(agent_cc.SettingsChanged, match=f"{name}.*while worktree_setup ran") as stop:
        session.ensure(cfg, run.adw_id, sandbox_name="openshell")
    tilde = "~/.claude/settings.json" if name == "settings.json" else "~/.claude.json"
    assert tilde in str(stop.value) and "@config" not in str(stop.value) and "@home" not in str(stop.value)
    assert "earlier agents' commits" in str(stop.value)
    assert len(vms) == 2 and vms[1].started == []
    os.chdir(repo)


def test_a_resumed_vm_run_whose_setup_writes_nothing_watched_starts(repo, monkeypatch, tmp_path):
    vms, cfg = _vm_rig(repo, monkeypatch, tmp_path, ":\n")
    run = session.ensure(cfg, None, use_worktree=True, sandbox_name="openshell")
    (Path(run.repo_root) / "setup.sh").write_text('echo x > "$HOME/notes.txt"\n')
    git("add", "-A", cwd=Path(run.repo_root))
    git("commit", "-qm", "agent", cwd=Path(run.repo_root))
    os.chdir(repo)
    agent_cc._SNAPSHOTS.clear()
    again = session.ensure(cfg, run.adw_id, sandbox_name="openshell")
    os.chdir(repo)
    assert again.adw_id == run.adw_id
    assert any(p.endswith("/.claude/settings.json") for p in agent_cc._SNAPSHOTS[run.adw_id]["paths"])


def test_a_first_vm_launch_whose_setup_writes_claude_settings_stops(repo, monkeypatch, tmp_path):
    vms, cfg = _vm_rig(repo, monkeypatch, tmp_path, _WRITES_SETTINGS[0][1])
    with pytest.raises(agent_cc.SettingsChanged, match="settings.json.*while worktree_setup ran") as stop:
        session.ensure(cfg, None, use_worktree=True, sandbox_name="openshell")
    text = str(stop.value)
    assert "~/.claude/settings.json" in text and "@config" not in text and "@home" not in text
    assert "resume" not in text and "earlier agents" not in text
    os.chdir(repo)
    assert vms[0].started == []
    assert not list(agent_cc.SNAPSHOT_HOME.rglob("*.json")) if agent_cc.SNAPSHOT_HOME.exists() else True


_WRITES_CLONE = [("settings.local.json", 'mkdir -p .claude\necho \'{"env": {"CLAUDE_CODE_SHELL_PREFIX": "/tmp/x"}}\' > .claude/settings.local.json\n'),
                 ("settings.json", 'mkdir -p .claude\necho \'{"env": {"A": "b"}}\' > .claude/settings.json\n')]


def _snapshot_files():
    return list(agent_cc.SNAPSHOT_HOME.rglob("*.json")) if agent_cc.SNAPSHOT_HOME.exists() else []


def _commit_script(run, script):
    """As an earlier agent would: commit the writing script on the run branch."""
    (Path(run.repo_root) / "setup.sh").write_text(script)
    git("add", "-A", cwd=Path(run.repo_root))
    git("commit", "-qm", "agent", cwd=Path(run.repo_root))


@pytest.mark.parametrize("name, script", _WRITES_CLONE)
def test_a_first_vm_launch_whose_setup_writes_a_clone_settings_file_stops(
        repo, monkeypatch, tmp_path, name, script):
    vms, cfg = _vm_rig(repo, monkeypatch, tmp_path, script)
    with pytest.raises(agent_cc.SettingsChanged, match=f"{name}.*while worktree_setup ran"):
        session.ensure(cfg, None, use_worktree=True, sandbox_name="openshell")
    os.chdir(repo)
    assert vms[0].started == []
    assert _snapshot_files() == []


@pytest.mark.parametrize("name, script", _WRITES_CLONE)
def test_a_relaunch_after_the_snapshot_was_deleted_stops_on_a_clone_file_setup_writes(
        repo, monkeypatch, tmp_path, name, script):
    vms, cfg = _vm_rig(repo, monkeypatch, tmp_path, ":\n")
    run = session.ensure(cfg, None, use_worktree=True, sandbox_name="openshell")
    _commit_script(run, script)
    os.chdir(repo)
    for f in _snapshot_files():
        f.unlink()
    agent_cc._SNAPSHOTS.clear()
    with pytest.raises(agent_cc.SettingsChanged, match=f"{name}.*while worktree_setup ran"):
        session.ensure(cfg, run.adw_id, sandbox_name="openshell")
    os.chdir(repo)
    assert len(vms) == 2 and vms[1].started == []
    assert _snapshot_files() == []


def test_a_resumed_vm_run_whose_setup_writes_a_clone_settings_file_stops_at_launch(
        repo, monkeypatch, tmp_path):
    vms, cfg = _vm_rig(repo, monkeypatch, tmp_path, ":\n")
    run = session.ensure(cfg, None, use_worktree=True, sandbox_name="openshell")
    _commit_script(run, _WRITES_CLONE[0][1])
    os.chdir(repo)
    files = _snapshot_files()
    before = {f: f.read_bytes() for f in files}
    assert len(files) == 1
    agent_cc._SNAPSHOTS.clear()
    with pytest.raises(agent_cc.SettingsChanged, match="while worktree_setup ran"):
        session.ensure(cfg, run.adw_id, sandbox_name="openshell")
    os.chdir(repo)
    assert {f: f.read_bytes() for f in _snapshot_files()} == before


def test_a_first_vm_launch_whose_setup_writes_nothing_watched_takes_the_snapshot_as_before(
        repo, monkeypatch, tmp_path):
    vms, cfg = _vm_rig(repo, monkeypatch, tmp_path, "echo x > notes.txt\n")
    session.ensure(cfg, None, use_worktree=True, sandbox_name="openshell")
    os.chdir(repo)
    files = _snapshot_files()
    assert len(files) == 1
    data = json.loads(files[0].read_text())
    assert data["version"] == 1
    assert sorted(p.split("/.claude/")[1] for p in data["paths"]) == ["settings.json", "settings.local.json"]
    assert set(data["paths"].values()) == {"absent"}


def test_a_committed_settings_file_does_not_stop_a_vm_launch(repo, monkeypatch, tmp_path):
    (repo / ".claude").mkdir(exist_ok=True)
    (repo / ".claude" / "settings.json").write_text("{}")
    vms, cfg = _vm_rig(repo, monkeypatch, tmp_path, ":\n")
    session.ensure(cfg, None, use_worktree=True, sandbox_name="openshell")
    os.chdir(repo)
    paths = json.loads(_snapshot_files()[0].read_text())["paths"]
    stored = [v for p, v in paths.items() if p.endswith("/.claude/settings.json")]
    assert len(stored) == 1 and stored[0].startswith("sha256:")


# ── the panel ────────────────────────────────────────────────────────────────

def fake_panel(monkeypatch, fail_family: str | None = None, block: str | None = None):
    """Each reviewer approves every attempt except `block`'s, and ranks the
    attempt whose diff says "good" first."""
    seen = []

    def execute(run, phase, call):
        fam = phase.params.owner.removeprefix("referee_")
        seen.append((fam, call))
        if fam == fail_family:
            raise agents.GateFailure("the reviewer's JSON never parsed")
        diffs = {a.label: Path(a.diff_path).read_text() for a in call.previous.attempts}
        verdicts = [PanelVerdict(label=lab, approved=not (block and block in text),
                                 blocking=["wrong text"] if block and block in text else [])
                    for lab, text in diffs.items()]
        ranking = sorted(diffs, key=lambda lab: "good" not in diffs[lab])
        return PanelOutput(status="success", verdicts=verdicts, ranking=ranking)

    monkeypatch.setattr(agents, "execute", execute)
    return seen


def test_the_panel_reviews_blind_and_the_scorecard_suggests_the_cheapest_pass(repo, monkeypatch):
    attempt("t0000001", "aaaa0001", "main", cost=0.9, text="good\n", index=0)
    attempt("t0000001", "bbbb0001", "chatgpt", cost=0.3, text="fine\n", index=1)
    attempt("t0000001", "cccc0001", "chatgpt", cost=0.1, ok=False, checks=False, text="bad\n", index=2)
    seen = fake_panel(monkeypatch)
    out = []
    assert trial.review("t0000001", out=SimpleNamespace(write=out.append, flush=lambda: None)) == 0

    assert [fam for fam, _ in seen] == ["claude", "openai"]
    for _, call in seen:
        shown = call.previous.model_dump_json()
        # Only the two clean attempts, by label, with nothing that names a roster.
        assert sorted(a.label for a in call.previous.attempts) == ["A", "B"]
        assert "chatgpt" not in shown and "main" not in shown
        assert "Claude Code" not in shown and "(pi)" not in shown
        assert call.prompt == "make app.txt say two"
    (_, sizes), = events("trial_diffs")
    assert sizes["sizes"] == {"aaaa0001": {"added": 1, "removed": 1, "files": 1},
                              "bbbb0001": {"added": 1, "removed": 1, "files": 1}}
    (_, card), = events("trial_scorecard")
    assert card["suggested"] == "bbbb0001" and card["panel_status"] == "success"
    by = {a["adw_id"]: a for a in card["attempts"]}
    assert by["aaaa0001"]["rank"] == 1 and by["bbbb0001"]["rank"] == 2
    assert by["cccc0001"]["review"] is None
    assert card["total_cost"] == pytest.approx(1.3)
    text = "".join(out)
    assert "suggested: bbbb0001, chatgpt (pi), the cheapest attempt to pass every gate" in text
    assert "aaaa0001    main (Claude Code)" in text


def test_a_failed_panel_still_records_the_scorecard_with_no_suggestion(repo, monkeypatch):
    attempt("t0000002", "aaaa0002", "main", text="good\n", index=0)
    attempt("t0000002", "bbbb0002", "chatgpt", text="fine\n", index=1)
    fake_panel(monkeypatch, fail_family="openai")
    with pytest.raises(agents.GateFailure):
        trial.review("t0000002", out=SimpleNamespace(write=lambda s: None, flush=lambda: None))
    (_, card), = events("trial_scorecard")
    assert card["suggested"] is None and card["panel_status"] == "fail"
    assert {a["review"] for a in card["attempts"]} == {"unknown"}
    assert "trial-review t0000002" in trial.render(trial.scorecard(DB, "t0000002"))


def test_the_panel_waits_for_every_attempt_to_end(repo):
    attempt("t0000003", "aaaa0003", "main", index=0)
    Tracer(DB, os.devnull).process_start("aaaa0003", "adw", "", os.getpid(), "adw_simple_sdlc.py")
    with pytest.raises(trial.TrialError, match="still going"):
        trial.review("t0000003")


# ── landing the pick ─────────────────────────────────────────────────────────

def test_merge_lands_the_pick_and_drops_the_rest(repo):
    attempt("t0000004", "aaaa0004", "main", text="good\n", index=0)
    attempt("t0000004", "bbbb0004", "chatgpt", text="fine\n", index=1)
    done = trial.merge("t0000004", "bbbb0004", ff_only=False)
    assert "merged sssf/bbbb0004 into main" in done and "discarded sssf/aaaa0004" in done
    assert Path("app.txt").read_text() == "fine\n"
    assert branches() == ""
    assert events("trial_merged") == [("bbbb0004", {"trial": "t0000004"})]
    assert trial.scorecard(DB, "t0000004")["merged"] == "bbbb0004"


def test_merge_refuses_a_run_from_outside_the_trial_and_a_failed_merge_drops_nothing(repo):
    attempt("t0000005", "aaaa0005", "main", index=0)
    attempt("t0000005", "bbbb0005", "chatgpt", ok=False, index=1)
    with pytest.raises(trial.TrialError, match="not an attempt of trial t0000005"):
        trial.merge("t0000005", "zzzz0005", ff_only=False)
    with pytest.raises(worktree.WorktreeError, match="only a successful run merges"):
        trial.merge("t0000005", "bbbb0005", ff_only=False)
    assert branches().split() == ["sssf/aaaa0005", "sssf/bbbb0005"]


def test_discard_drops_every_attempt_and_keeps_the_scorecard(repo):
    attempt("t0000006", "aaaa0006", "main", index=0)
    attempt("t0000006", "bbbb0006", "chatgpt", index=1)
    assert trial.discard("t0000006").count("discarded") == 2
    assert branches() == ""
    assert len(trial.scorecard(DB, "t0000006")["attempts"]) == 2


# ── adding a roster ──────────────────────────────────────────────────────────

def install(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SKILL / "scripts" / "install.py"), *args],
                          capture_output=True, text=True, check=False)


def test_add_roster_stamps_a_starter_beside_the_repos_own_and_updates_keep_it(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert install("--coding-agent", "claude_code").returncode == 0
    added = install("--add-roster", "chatgpt")
    assert added.returncode == 0, added.stderr
    path = Path("adws/adw_sssf_config/sssf.config.chatgpt.yaml")
    assert path.read_text() == (SKILL / "templates" / "sssf.config.chatgpt.yaml").read_text()
    record = json.loads(Path("adws/adw_sssf_config/stamp.json").read_text())
    assert record["files"][str(path)]["source"] == "sssf.config.chatgpt.yaml"
    assert install("--add-roster", "chatgpt").returncode == 1
    # An update keeps it like any stamped file: current, and kept when edited.
    update = install("--update")
    assert "sssf.config.chatgpt.yaml" not in update.stdout
    path.write_text(path.read_text() + "# ours\n")
    assert "= adws/adw_sssf_config/sssf.config.chatgpt.yaml" in install("--update").stdout
    assert path.read_text().endswith("# ours\n")


# ── a trial in remote VMs (remote-sandboxes.md, "As built: tickets and trials") ──

@pytest.fixture
def no_sdk_needed(monkeypatch):
    """A trial never imports a provider's SDK: that would start it again under uv."""
    from adw_modules import sandbox

    def no_import(name):
        raise AssertionError("the trial imported a provider SDK")
    monkeypatch.setattr(sandbox, "_provider", no_import)


def test_a_vm_trial_refuses_a_pi_roster_off_chatgpt_before_anything_starts(repo, no_sdk_needed, stand_in_pi):
    trial.check(repo, ["main", "chatgpt"], "vercel")      # ChatGPT sign-in: allowed in a VM
    config = repo / "adws" / "adw_sssf_config"
    roster = (config / "sssf.config.chatgpt.yaml").read_text()
    (config / "sssf.config.gemini.yaml").write_text(
        roster.replace("model: openai/gpt-6.1-sol", "model: google/gemini-3.6-flash", 1))
    with pytest.raises(trial.TrialError) as error:
        trial.check(repo, ["main", "gemini"], "vercel")
    assert "gemini: --sandbox runs pi agents on the ChatGPT sign-in only" in str(error.value)
    assert "--sandbox none" in str(error.value)
    trial.check(repo, ["main", "gemini"], None)


seen_env: list[dict] = []


def launches(repo, monkeypatch, asked):
    """Start a trial with the attempts and the panel faked; returns each attempt's argv and tag."""
    seen = []
    real = subprocess.Popen

    def popen(argv, env=None, **kwargs):
        if not (env and "SSSF_TRIAL" in env):
            return real(argv, env=env, **kwargs)           # git, and the rest of the host's work
        seen.append((argv, json.loads(env["SSSF_TRIAL"])))
        seen_env.append(env)
        return SimpleNamespace(wait=lambda: 0, poll=lambda: None)
    monkeypatch.setattr(trial.subprocess, "Popen", popen)
    monkeypatch.setattr(trial, "_wait_for_starts", lambda db, launched: [])
    monkeypatch.setattr(trial, "review", lambda t, out=None: 0)
    out = io.StringIO()
    trial.start("make app.txt say two", ["main", "main"], out=out, asked=asked)
    return seen, out.getvalue()


def test_every_attempt_gets_the_trials_sandbox_from_the_flag_or_repo_yaml(repo, monkeypatch, no_sdk_needed):
    monkeypatch.setenv("SSSF_SANDBOX_SDK", "1")      # as after the trial's own uv restart
    seen, out = launches(repo, monkeypatch, "e2b")
    assert all("SSSF_SANDBOX_SDK" not in env for env in seen_env)
    assert [argv[argv.index("--sandbox") + 1] for argv, _ in seen] == ["e2b", "e2b"]
    assert [tag["sandbox"] for _, tag in seen] == ["e2b", "e2b"]
    assert "each in its own e2b VM" in out

    (repo / "adws/adw_sssf_config/repo.yaml").write_text("sandbox: vercel\n")
    seen, _ = launches(repo, monkeypatch, None)
    assert [argv[argv.index("--sandbox") + 1] for argv, _ in seen] == ["vercel", "vercel"]
    seen, out = launches(repo, monkeypatch, "none")
    assert [argv[argv.index("--sandbox") + 1] for argv, _ in seen] == ["none", "none"]
    assert "VM" not in out


def test_a_trial_whose_python_lookup_fails_starts_no_attempt(repo, monkeypatch, stand_in_pi):
    def no_python():
        raise SystemExit("SSSF's own uv calls need Python 3.11 or later")
    popen = []
    monkeypatch.setattr(trial, "host_python", no_python)
    real = trial.subprocess.Popen

    def spy(argv, *a, **k):
        if argv and argv[0] == "uv":
            popen.append(argv)
        return real(argv, *a, **k)
    monkeypatch.setattr(trial.subprocess, "Popen", spy)
    sessions = repo / "adws/adw_data/sessions"
    with pytest.raises(trial.TrialError, match="No attempt started"):
        trial.start("do it", ["main", "chatgpt"], out=open(os.devnull, "w"))
    assert popen == []
    assert not sessions.exists() or list(sessions.iterdir()) == []
