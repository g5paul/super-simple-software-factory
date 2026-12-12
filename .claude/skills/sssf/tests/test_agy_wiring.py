"""`coding_agent: agy` in a roster: validation, the run-start checks, and the code that reads a roster.

The config is the one SSSF ships (templates/sssf.config.yaml) with agents switched to agy. The repo's
visibility is read through `agent_agy.GH`, which these tests point at a script named `fake-gh`. No test
runs a program named gh, stand-in or not: agentsh refuses each one, and the refusals stop the build.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_wiring.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import yaml

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import (agent_agy, agent_cc, agent_pi, agents, agentsh_guard, agy_guard, guard_run, kill,
                         repo_settings, sandbox, trial)
from adw_modules.data_types import LocalGuard

SHIPPED = SKILL / "templates" / "sssf.config.yaml"
PATHS = {"sessions": "/r/adws/adw_data/sessions", "refuse_script": "/r/adws/adw_modules/sssf_refuse.py"}


def config(*kinds):
    cfg = agents.load_config(str(SHIPPED))
    for agent, kind in zip(cfg.agents, kinds):
        agent.coding_agent = kind
        if kind == "agy":
            agent.model, agent.thinking = "gemini-4-neon", "high"
            agent.harness_engineering, agent.max_call_cost = [], None
            agent.tools = None
    return cfg


def agy_roster():
    cfg = config(*["agy"] * len(agents.load_config(str(SHIPPED)).agents))
    return cfg


def problems(cfg):
    names = [a.name for a in cfg.agents if a.coding_agent == "agy"]
    try:
        agents.validate(cfg, names)
    except SystemExit as stop:
        # The prompt files are relative to a repo root this test isn't in; only the roster is under test.
        return "\n".join(line for line in str(stop).splitlines() if "prompt not found" not in line
                         and line != "config validation failed:").strip()
    return ""


def test_a_roster_with_an_agy_agent_validates():
    assert problems(agy_roster()) == ""


@pytest.mark.parametrize("change, text", [
    ({"max_call_cost": 1.0}, "max_call_cost"),
    ({"harness_engineering": ["ext.ts"]}, "harness_engineering"),
    ({"thinking": "off"}, "thinking"),
    ({"thinking": "minimal"}, "thinking"),
    ({"tools": ["read", "teleport"]}, "teleport"),
    ({"model": " "}, "model"),
])
def test_validation_refuses_what_agy_cannot_run(change, text):
    cfg = agy_roster()
    for key, value in change.items():
        setattr(cfg.agents[0], key, value)
    found = problems(cfg)
    assert text in found and repr(cfg.agents[0].name) in found


def test_tools_that_map_to_no_agy_tool_are_fine():
    cfg = agy_roster()
    cfg.agents[0].tools = ["read", "bash", "grep", "find", "ls"]
    assert problems(cfg) == ""


# ── the run-start check ──────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["openshell", "vercel", "e2b"])
def test_check_run_and_check_roster_refuse_a_vm(name):
    guard = LocalGuard(mode="agentsh")
    with pytest.raises(SystemExit, match=f"--sandbox {name}"):
        agent_agy.check_run("/nowhere", guard, name)
    with pytest.raises(SystemExit, match=f"--sandbox {name}"):
        sandbox.check_roster(name, agy_roster())


def test_check_run_refuses_local_guard_none():
    with pytest.raises(SystemExit, match="local_guard: none"):
        agent_agy.check_run("/nowhere", LocalGuard(mode="none"), None)


def test_a_roster_without_agy_is_not_refused_by_check_roster():
    sandbox.check_roster("openshell", config(*["claude_code"] * 20))


def test_the_remote_sandbox_refuses_a_roster_with_agy_too():
    from adw_modules import sandbox_remote
    with pytest.raises(SystemExit, match="agy"):
        sandbox_remote.tools_needed(agy_roster())


@pytest.fixture
def origin(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "remote", "add", "origin", "https://example.test/o/r.git"],
                   check=True)
    return tmp_path


def fake_gh(tmp_path, monkeypatch, body: str):
    script = tmp_path / "fake-gh"
    log = tmp_path / "gh-ran"
    script.write_text(f"#!/bin/sh\necho ran >> {log}\n{body}\n")
    script.chmod(0o755)
    monkeypatch.setattr(agent_agy, "GH", str(script))
    return log


@pytest.mark.parametrize("body, text", [
    ("""echo '{"visibility": "PRIVATE"}'""", "private"),
    ("""echo '{"visibility": "INTERNAL"}'""", "internal"),
    ("echo 'no such repo' >&2; exit 1", "couldn't read"),
    ("echo 'not json'", "couldn't read"),
    ("""echo '{"visibility": "public"}'""", "public repos"),
])
def test_a_repo_that_is_not_public_stops_the_run(origin, monkeypatch, body, text):
    fake_gh(origin, monkeypatch, body)
    with pytest.raises(SystemExit, match=text):
        agent_agy.check_run(origin, LocalGuard(mode="agentsh"), None)


def test_a_public_repo_passes_and_gh_ran_once(origin, monkeypatch):
    log = fake_gh(origin, monkeypatch, """echo '{"visibility": "PUBLIC"}'""")
    agent_agy.check_run(origin, LocalGuard(mode="agentsh"), None)
    assert log.read_text().count("ran") == 1


def test_no_origin_stops_the_run(tmp_path, monkeypatch):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    fake_gh(tmp_path, monkeypatch, """echo '{"visibility": "PUBLIC"}'""")
    with pytest.raises(SystemExit, match="origin"):
        agent_agy.check_run(tmp_path, LocalGuard(mode="agentsh"), None)


def test_a_missing_gh_stops_the_run(origin, monkeypatch):
    monkeypatch.setattr(agent_agy, "GH", str(origin / "no-such-program"))
    with pytest.raises(SystemExit, match="couldn't read"):
        agent_agy.check_run(origin, LocalGuard(mode="agentsh"), None)


# ── the guard-change chain ───────────────────────────────────────────────────

def test_refuse_agy_names_the_agent_and_passes_a_roster_without_one():
    cfg = config("agy", "pi")
    names = [a.name for a in cfg.agents[:2]]
    with pytest.raises(SystemExit, match=repr(names[0])):
        agents.refuse_agy(cfg, names, "the guard-change chain")
    agents.refuse_agy(cfg, names[1:], "the guard-change chain")
    agents.refuse_agy(config("pi", "pi"), names, "the guard-change chain")


# ── what reads a roster ──────────────────────────────────────────────────────

def test_a_mixed_roster_gets_each_interface():
    cfg = config("pi", "claude_code", "agy")
    assert [agents._interface(a) for a in cfg.agents[:3]] == [agent_pi, agent_cc, agent_agy]


def test_trial_knows_agy():
    cfg = config("agy")
    assert trial.provider(cfg.agents[0]) == "google-antigravity"
    assert trial.family(cfg.agents[0]) == "google-antigravity"
    assert "Antigravity" in trial.coding_agent(config("agy", "pi"))
    assert trial.coding_agent(config(*["agy"] * len(cfg.agents))) == "Antigravity"


def test_kill_finds_the_agy_binary():
    assert kill.BINARIES["agy"] == "antigravity"


def test_agy_events_are_a_harness_of_their_own():
    assert agents.RULE_EVENT_TYPES["agy"] == {"agy_tool_call", "agy_tool_result", "agy_refused"}


@pytest.mark.parametrize("script", ["install.py", "make_config.py"])
def test_the_scripts_run_on_a_config_that_names_agy(tmp_path, monkeypatch, script):
    monkeypatch.chdir(tmp_path)
    text = SHIPPED.read_text().replace("coding_agent: pi", "coding_agent: agy")
    (tmp_path / "sssf.config.yaml").write_text(text)
    done = subprocess.run([sys.executable, str(SKILL / "scripts" / script)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert "agy" in yaml.safe_load((tmp_path / "sssf.config.yaml").read_text()).get("defaults", {}).get(
        "coding_agent", "agy")


def test_the_policy_text_reads_no_roster_so_an_agy_agent_cannot_change_it():
    import inspect
    assert list(inspect.signature(agentsh_guard.policy_text).parameters) == [
        "settings", "git_common_dir", "harness", "name", "sessions", "refuse_script"]
    settings = repo_settings.RepoSettings()
    for harness in ("claude_code", "pi"):
        text = agentsh_guard.policy_text(settings, "/m/proj/.git", harness, f"sssf-proj-{harness}", **PATHS)
        assert "antigravity" not in text.lower()


def test_local_start_gives_a_pipe_only_when_asked():
    done = guard_run.LOCAL.start([sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read() or 'eof')"])
    assert done.stdin is None
    assert done.stdout.read() == "eof" and done.wait() == 0
    piped = guard_run.LOCAL.start([sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read())"],
                                  stdin=True)
    piped.stdin.write("hello\n")
    piped.stdin.close()
    assert piped.stdout.read() == "hello\n" and piped.wait() == 0


def test_agentsh_start_passes_stdin_to_the_tree_only_when_true():
    seen = []

    class Tree(guard_run.Local):
        def start(self, command, *, cwd=None, env=None, **more):
            seen.append(more)
            return None

    tree = Tree()
    guard = LocalGuard(mode="none")
    agentsh_guard.start(tree, "pi", ["x"], cwd=".", env={}, guard=guard)
    agentsh_guard.start(tree, "agy", ["x"], cwd=".", env={}, guard=guard, stdin=True)
    assert seen == [{}, {"stdin": True}]


def test_stop_rules_go_to_an_agy_agent_only():
    from adw_modules import rules
    enforced = [rules.AgentRule(rule="no deploys", forbid=[r"\bdeploy\b"]),
                rules.AgentRule(rule="no rm", on_match="refuse", forbid=["rm"]), "plain"]
    cfg = config("pi", "claude_code", "agy")
    pi, claude, agy = cfg.agents[:3]
    assert agents._stop_rules(pi, enforced) is None and agents._stop_rules(claude, enforced) is None
    assert agents._stop_rules(agy, enforced) == rules.stopping(enforced) == [enforced[0]]


def test_the_stop_rules_stay_out_of_the_request_dump():
    from adw_modules.data_types import AgentRequest
    fields = dict(prompt="p", system_prompt="s", agent_name="a", adw_id="i", model="m", thinking="t",
                  session_id="s", session_dir="/d", raw_output_path="/r", data_root="/x", cwd="/c")
    given = AgentRequest(**fields, stop_rules=["x"])
    assert "stop_rules" not in given.model_dump() and "stop_rules" not in given.model_dump_json()
    assert AgentRequest(**fields).stop_rules is None


def test_claude_code_and_pi_never_read_stop_rules():
    for module in (agent_cc, agent_pi):
        assert "stop_rules" not in Path(module.__file__).read_text()
