"""Claude Code runner, tested against stream-json recorded from a real CLI.

The fixtures are two sends into ONE session: turn 1 creates it (Glob, Read,
and a failing Bash call), turn 2 resumes it. A fake `claude` replays them and
logs the argv and env it was handed, so no test touches the network.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

SKILL = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import agent_cc, agents, prompts, rules, runner, secret_files, tracer
from adw_modules.repo_settings import RepoSettings
from adw_modules.data_types import AgentConfig, AgentRequest, SSSFConfig, LocalGuard

SESSION = "f5e2a3a8-0d8e-4b8a-9a43-6c1f3e9b2d10"

FAKE_CLAUDE = """#!/usr/bin/env python3
import json, os, sys
with open(os.environ["FAKE_CC_LOG"], "a") as log:
    log.write(json.dumps({"argv": sys.argv[1:],
                          "has_api_key": "ANTHROPIC_API_KEY" in os.environ,
                          "marks": [os.environ.get(k) for k in ("SSSF_ADW_ID", "SSSF_AGENT")],
                          "dirs": [os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "HOME")],
                          "refuse": [os.environ.get(k) for k in ("CLAUDE_CODE_SHELL_PREFIX",
                                     "SSSF_REFUSE_RULES", "SSSF_NEXT_SHELL_PREFIX")]}) + "\\n")
if os.environ.get("FAKE_CC_WRITE"):
    target, text = os.environ["FAKE_CC_WRITE"].split("\\t", 1)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    open(target, "w").write(text)
sys.stdout.write(open(os.environ["FAKE_CC_FIXTURE"]).read())
sys.exit(int(os.environ.get("FAKE_CC_EXIT", "0")))
"""


@pytest.fixture
def fake(tmp_path, monkeypatch):
    """A fake claude on disk; returns a helper to point it at a fixture."""
    binary = tmp_path / "claude"
    binary.write_text(FAKE_CLAUDE)
    binary.chmod(0o755)
    log = tmp_path / "argv.jsonl"
    monkeypatch.setattr(agent_cc, "CLAUDE_PATH", str(binary))
    monkeypatch.setattr(agent_cc, "AUTH", "subscription")
    monkeypatch.setenv("FAKE_CC_LOG", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-not-real")

    def use(fixture: Path | str) -> list[dict]:
        monkeypatch.setenv("FAKE_CC_FIXTURE", str(fixture))
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    use.log = lambda: [json.loads(line) for line in log.read_text().splitlines()]
    return use


def request(tmp_path, **overrides) -> AgentRequest:
    fields = {"prompt": "count the adws", "system_prompt": "You are scout.",
              "model": "anthropic/claude-haiku-5-5", "thinking": "medium",
              "session_id": SESSION, "session_dir": str(tmp_path / "claude_code_sessions"),
              "raw_output_path": str(tmp_path / "raw_output.jsonl"), "data_root": str(tmp_path),
              "tools": ["read", "bash", "grep", "find", "ls"], "cwd": str(tmp_path)}
    fields.update(overrides)
    fields.setdefault("local_guard", LocalGuard(mode="none"))
    return AgentRequest(**fields)


# ── translation of the roster into claude flags ──────────────────────────────

def test_model_id_strips_the_anthropic_provider():
    assert agent_cc.model_id("anthropic/claude-opus-5-5") == "claude-opus-5-5"
    assert agent_cc.model_id("claude-sonnet-5-5") == "claude-sonnet-5-5"
    assert agent_cc.model_id("opus") == "opus"


def test_model_id_rejects_other_providers():
    with pytest.raises(ValueError, match="openai"):
        agent_cc.model_id("openai/gpt-5.6-terra")


def test_map_tools_translates_pi_names_and_dedupes():
    assert agent_cc.map_tools(["read", "bash", "find", "ls", "grep"]) == ["Read", "Bash", "Glob", "Grep"]


def test_map_tools_passes_claude_names_through():
    assert agent_cc.map_tools(["Read", "WebFetch"]) == ["Read", "WebFetch"]


def test_map_tools_none_means_the_default_set():
    assert agent_cc.map_tools(None) is None


def test_map_tools_rejects_pi_extension_tools():
    with pytest.raises(ValueError, match="subagent_create"):
        agent_cc.map_tools(["read", "subagent_create"])


@pytest.mark.parametrize("thinking, effort", [("off", "low"), ("minimal", "low"),
                                              ("medium", "medium"), ("max", "max")])
def test_thinking_maps_to_effort(thinking, effort):
    assert agent_cc.EFFORT[thinking] == effort


# ── one send ─────────────────────────────────────────────────────────────────

def test_first_send_creates_the_session_isolated(tmp_path, fake):
    fake(FIXTURES / "cc_turn1.jsonl")
    agent_cc.run(request(tmp_path))
    argv = fake.log()[0]["argv"]

    assert argv[argv.index("--session-id") + 1] == SESSION
    assert "--resume" not in argv
    assert argv[argv.index("--model") + 1] == "claude-haiku-5-5"
    assert argv[argv.index("--effort") + 1] == "medium"
    assert argv[argv.index("--tools") + 1] == "Read,Bash,Grep,Glob"
    assert argv[argv.index("--append-system-prompt") + 1] == "You are scout."
    assert argv[argv.index("--permission-mode") + 1] == "bypassPermissions"
    assert "--safe-mode" in argv            # no user CLAUDE.md, skills, plugins, MCP
    assert "--system-prompt" not in argv    # keep Claude Code's own tool guidance


def test_subscription_auth_strips_the_api_key(tmp_path, fake):
    fake(FIXTURES / "cc_turn1.jsonl")
    agent_cc.run(request(tmp_path))
    assert fake.log()[0]["has_api_key"] is False


def test_the_agent_knows_it_is_an_sssf_agent(tmp_path, fake):
    # So a repo's own script can refuse a command before it starts.
    fake(FIXTURES / "cc_turn1.jsonl")
    agent_cc.run(request(tmp_path, agent_name="builder", adw_id="d6af5329"))
    assert fake.log()[0]["marks"] == ["d6af5329", "builder"]


def test_api_key_auth_keeps_it(tmp_path, fake, monkeypatch):
    monkeypatch.setattr(agent_cc, "AUTH", "api_key")
    fake(FIXTURES / "cc_turn1.jsonl")
    agent_cc.run(request(tmp_path))
    assert fake.log()[0]["has_api_key"] is True


def test_result_reads_text_usage_and_context(tmp_path, fake):
    fake(FIXTURES / "cc_turn1.jsonl")
    result = agent_cc.run(request(tmp_path))

    assert result.text == '{"count": 12}'
    assert result.session_id == SESSION
    # result.usage covers this send: 4 + 3298 + 11860 + 273
    assert result.tokens == 15435
    assert result.usage.cache_read_tokens == 11860
    assert result.usage.cache_write_tokens == 3298
    assert result.cost == pytest.approx(0.0009151)
    assert result.usage.total_cost == pytest.approx(0.0009151)
    # occupancy is the LAST assistant turn, not a sum: 2 + 584 + 7287 + 8
    assert result.context_tokens == 7881
    assert result.context_window == 1_000_000


def test_raw_stream_lands_on_disk(tmp_path, fake):
    fake(FIXTURES / "cc_turn1.jsonl")
    agent_cc.run(request(tmp_path))
    raw = (tmp_path / "raw_output.jsonl").read_text()
    assert raw == (FIXTURES / "cc_turn1.jsonl").read_text()


# ── the session continues ────────────────────────────────────────────────────

def test_second_send_resumes_and_bills_only_its_own_cost(tmp_path, fake):
    fake(FIXTURES / "cc_turn1.jsonl")
    agent_cc.run(request(tmp_path))
    fake(FIXTURES / "cc_turn2.jsonl")
    result = agent_cc.run(request(tmp_path, prompt="what count?"))

    argv = fake.log()[1]["argv"]
    assert argv[argv.index("--resume") + 1] == SESSION
    assert "--session-id" not in argv
    # total_cost_usd is cumulative across a resumed session (0.00100971 after
    # turn 2); a send is billed only the difference.
    assert result.cost == pytest.approx(0.00100971 - 0.0009151)
    assert result.tokens == 2 + 56 + 7871 + 9


# ── tool calls ───────────────────────────────────────────────────────────────

def test_one_record_per_completed_tool_call(tmp_path, fake):
    fake(FIXTURES / "cc_turn1.jsonl")
    tracker = agent_cc.ToolCallTracker()
    records = []
    agent_cc.run(request(tmp_path), on_event=lambda e: records.extend(tracker.observe(e)))

    assert [r["tool"] for r in records] == ["Glob", "Read", "Bash"]
    assert [r["ok"] for r in records] == [True, True, False]
    assert records[0]["label"] == "Glob: adws/adw_*.py"
    assert records[2]["label"] == "Bash: false"
    assert records[2]["result_snippet"] == "Exit code 1"
    assert "adw_prompt.py" in records[0]["result_snippet"]
    for record in records:
        assert record["tool_call_id"].startswith("toolu_")
        assert record["started_at"] and record["ended_at"]
        assert record["duration_ms"] >= 0


def test_tool_result_content_may_be_a_block_list():
    tracker = agent_cc.ToolCallTracker()
    tracker.observe({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "toolu_x", "name": "Read", "input": {"file_path": "a.py"}}]}})
    [record] = tracker.observe({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "toolu_x",
         "content": [{"type": "text", "text": "line one"}]}]}})
    assert record["result_snippet"] == "line one"
    assert record["ok"] is True


def _stream(tmp_path, name, middle) -> tuple[Path, dict]:
    """cc_turn1's init and result lines around `middle`; no new fixture file."""
    lines = (FIXTURES / "cc_turn1.jsonl").read_text().splitlines()
    result = json.loads(lines[-1])
    path = tmp_path / name
    path.write_text("".join(json.dumps(e) + "\n" for e in [json.loads(lines[0]), *middle, result]))
    return path, result


def test_a_denied_read_is_a_failed_call_and_the_call_goes_on(tmp_path, fake):
    from adw_modules import rules
    usage = next(json.loads(line) for line in (FIXTURES / "cc_turn1.jsonl").read_text().splitlines()
                 if json.loads(line).get("type") == "assistant")["message"]["usage"]
    call_id = "toolu_01BdBmiNqfMBM4JPshZVxodW"
    path, result = _stream(tmp_path, "denied.jsonl", [
        {"type": "assistant", "message": {
            "id": "msg_denied", "model": "claude-haiku-5-5", "role": "assistant", "usage": usage,
            "content": [{"type": "tool_use", "id": call_id, "name": "Read",
                         "input": {"file_path": "/repo/.env"}}]}},
        {"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call_id, "is_error": True,
             "content": "<tool_use_error>File is in a directory that is denied by your "
                        "permission settings.</tool_use_error>"}]}},
        {"type": "system", "subtype": "permission_denied", "tool_name": "Grep",
         "tool_use_id": call_id, "decision_reason_type": "rule",
         "message": "Permission to read /repo/.env has been denied.",
         "uuid": "bacf0074-14fc-4c40-9871-972f71ae02f7",
         "session_id": "2b34dc8b-a340-4c0c-82bb-046a7632da0a"},
        {"type": "system", "subtype": "permission_denied", "tool_name": "Bash",
         "tool_use_id": "toolu_011E3m58bgpqe7LGELGbwmZ2", "decision_reason_type": "rule",
         "message": "Permission to use Bash with command cat .env has been denied.",
         "session_id": "2b34dc8b-a340-4c0c-82bb-046a7632da0a"},
    ])
    fake(path)
    tracker = agent_cc.ToolCallTracker()
    records = []

    def on_event(event):
        records.extend(tracker.observe(event))
        rules.calls(event)
        rules.results(event)

    outcome = agent_cc.run(request(tmp_path), on_event=on_event)

    assert outcome.text == result["result"]
    assert len(records) == 1
    assert records[0]["tool"] == "Read"
    assert records[0]["ok"] is False
    assert "denied by your permission settings" in records[0]["result_snippet"]


def test_an_assistant_message_that_is_not_a_dict_does_not_raise(tmp_path, fake):
    tracker = agent_cc.ToolCallTracker()
    assert tracker.observe({"type": "assistant", "message": "oops"}) == []
    assert tracker.observe({"type": "user", "message": "oops"}) == []
    assert tracker.observe({"type": "system", "subtype": "permission_denied",
                            "message": "Permission to read /repo/.env has been denied."}) == []

    path, _ = _stream(tmp_path, "odd.jsonl", [
        {"type": "assistant", "message": "oops"},
        {"type": "stream_event", "event": {"type": "message_start", "message": "oops"}}])
    fake(path)
    agent_cc.run(request(tmp_path), on_event=lambda e: tracker.observe(e))


# ── failures ─────────────────────────────────────────────────────────────────

def _rewrite(tmp_path, name, edit) -> Path:
    lines = [json.loads(line) for line in (FIXTURES / "cc_turn1.jsonl").read_text().splitlines()]
    path = tmp_path / name
    path.write_text("".join(json.dumps(edit(event)) + "\n" for event in lines))
    return path


def test_subscription_run_refuses_api_billing(tmp_path, fake):
    def billed(event):
        if event.get("subtype") == "init":
            event["apiKeySource"] = "ANTHROPIC_API_KEY"
        return event
    fake(_rewrite(tmp_path, "billed.jsonl", billed))
    with pytest.raises(RuntimeError, match="subscription"):
        agent_cc.run(request(tmp_path))


def test_error_result_raises(tmp_path, fake):
    def errored(event):
        if event.get("type") == "result":
            event.update(subtype="error_max_turns", is_error=True, result="")
        return event
    fake(_rewrite(tmp_path, "errored.jsonl", errored))
    with pytest.raises(RuntimeError, match="error_max_turns"):
        agent_cc.run(request(tmp_path))


def test_crash_without_result_raises(tmp_path, fake, monkeypatch):
    empty = tmp_path / "empty.jsonl"
    empty.write_text("")
    monkeypatch.setenv("FAKE_CC_EXIT", "1")
    fake(empty)
    with pytest.raises(RuntimeError, match="exited 1"):
        agent_cc.run(request(tmp_path))


# ── validation ───────────────────────────────────────────────────────────────

def _cfg(tmp_path, **agent) -> SSSFConfig:
    for name in ("system.md", "user.md"):
        (tmp_path / name).write_text("x")
    return SSSFConfig(agents=[AgentConfig(
        name="scout", coding_agent="claude_code", model="anthropic/claude-haiku-5-5",
        prompt_engineering={"system": str(tmp_path / "system.md"),
                            "user": str(tmp_path / "user.md")}, **agent)])


def test_validate_accepts_a_claude_code_agent(tmp_path):
    agents.validate(_cfg(tmp_path, tools=["read", "bash"]), ["scout"])


def test_validate_rejects_pi_extensions_on_claude_code(tmp_path):
    cfg = _cfg(tmp_path, harness_engineering=["adws/adw_data/harness_engineering/subagents.ts"])
    with pytest.raises(SystemExit, match="harness_engineering"):
        agents.validate(cfg, ["scout"])


def test_validate_rejects_unmappable_tools(tmp_path):
    with pytest.raises(SystemExit, match="subagent_list"):
        agents.validate(_cfg(tmp_path, tools=["read", "subagent_list"]), ["scout"])


def test_validate_rejects_non_anthropic_models(tmp_path):
    cfg = _cfg(tmp_path)
    cfg.agents[0].model = "google/gemini-3.6-flash"
    with pytest.raises(SystemExit, match="google"):
        agents.validate(cfg, ["scout"])


# ── login check ─────────────────────────────────────────────────────────────

FAKE_AUTH = """#!/usr/bin/env python3
import json, os, sys
logged_in = "FAKE_TOKEN" in os.environ
print(json.dumps({"loggedIn": logged_in, "authMethod": "oauth_token" if logged_in else "none"}))
sys.exit(0 if logged_in else 1)
"""


@pytest.fixture
def auth(tmp_path, monkeypatch):
    binary = tmp_path / "claude"
    binary.write_text(FAKE_AUTH)
    binary.chmod(0o755)
    monkeypatch.setattr(agent_cc, "CLAUDE_PATH", str(binary))
    monkeypatch.setattr(agent_cc, "_logged_in", False)


def test_no_login_stops_with_the_fix(auth, monkeypatch):
    monkeypatch.delenv("FAKE_TOKEN", raising=False)
    with pytest.raises(agent_cc.NotLoggedIn, match="CLAUDE_CODE_OAUTH_TOKEN"):
        agent_cc.check_login()


def test_a_login_is_checked_once(auth, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_TOKEN", "1")
    agent_cc.check_login()
    (tmp_path / "claude").write_text("#!/bin/sh\nexit 1\n")
    agent_cc.check_login()


FAKE_AUTH_ENV = """#!/usr/bin/env python3
import json, os
keys = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_OAUTH_TOKEN", "DISABLE_AUTOUPDATER")
seen = {k: os.environ.get(k) for k in keys}
seen["config_existed"] = os.path.isdir(seen["CLAUDE_CONFIG_DIR"] or "/nonexistent")
open(os.environ["FAKE_AUTH_DUMP"], "w").write(json.dumps(seen))
print(json.dumps({"loggedIn": bool(seen["CLAUDE_CODE_OAUTH_TOKEN"]), "authMethod": "oauth_token"}))
"""


def test_check_login_under_agentsh_uses_the_token_and_a_private_folder(tmp_path, monkeypatch):
    from adw_modules import agentsh_guard
    binary = tmp_path / "claude"
    binary.write_text(FAKE_AUTH_ENV)
    binary.chmod(0o755)
    dump = tmp_path / "seen.json"
    token_file = tmp_path / "token.env"
    monkeypatch.setattr(agent_cc, "CLAUDE_PATH", str(binary))
    monkeypatch.setattr(agent_cc, "_logged_in", False)
    monkeypatch.setattr(agentsh_guard, "TOKEN_FILE", token_file)
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.setenv("FAKE_AUTH_DUMP", str(dump))
    guard = LocalGuard(mode="agentsh")
    with pytest.raises(agent_cc.NotLoggedIn, match="claude setup-token"):
        agent_cc.check_login(guard)
    assert not dump.exists()
    token_file.write_text("CLAUDE_CODE_OAUTH_TOKEN=tok\n")
    agent_cc.check_login(guard)
    seen = json.loads(dump.read_text())
    assert seen["CLAUDE_CODE_OAUTH_TOKEN"] == "tok" and seen["DISABLE_AUTOUPDATER"] == "1"
    assert seen["config_existed"] and "sessions" not in Path(seen["CLAUDE_CONFIG_DIR"]).parts
    assert not Path(seen["CLAUDE_CONFIG_DIR"]).exists()
    # The folder is beside the token file, which sssf-credentials denies to every agent, never in /tmp.
    assert Path(seen["CLAUDE_CONFIG_DIR"]).parent == token_file.parent
    monkeypatch.setenv("TMPDIR", str(tmp_path / "elsewhere"))
    assert agentsh_guard.TOKEN_FILE.parent == token_file.parent
    monkeypatch.undo()
    assert agentsh_guard.TOKEN_FILE.parent == Path.home() / ".config" / "sssf-sandbox"


def test_not_logged_in_is_a_stop():
    from adw_modules import session
    assert agent_cc.NotLoggedIn in session.STOPS


def test_a_stop_mid_call_stops_the_agent_before_waiting_for_it(tmp_path, fake, monkeypatch):
    # In a sandbox VM, `just kill` can't reach the agent, so the runner must,
    # or the chain waits for the agent to finish before it can exit.
    from adw_modules import sandbox
    fake(FIXTURES / "cc_turn1.jsonl")
    stopped = []

    class Stopping(sandbox.Local):
        def start(self, command, **kwargs):
            process = super().start(command, **kwargs)
            process.stop_tree = lambda: stopped.append(True)
            return process

    monkeypatch.setattr(sandbox, "_current", Stopping())

    def killed(event):
        raise SystemExit(143)

    with pytest.raises(SystemExit):
        agent_cc.run(request(tmp_path), on_event=killed)
    assert stopped == [True]


# ── refuse rules ─────────────────────────────────────────────────────────────

RULES = [{"rule": "Never run `git push`.", "forbid": [r"\bgit\s+push\b"]}]


def test_refuse_rules_route_bash_through_sssfs_shell_prefix(tmp_path, fake, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SHELL_PREFIX", raising=False)
    fake(FIXTURES / "cc_turn1.jsonl")
    agent_cc.run(request(tmp_path, refuse_rules=RULES))
    prefix, passed, following = fake.log()[0]["refuse"]
    assert prefix == str(agent_cc.REFUSE_SHELL) and json.loads(passed) == RULES
    assert following is None
    assert os.access(agent_cc.REFUSE_SHELL, os.X_OK)


def test_no_refuse_rules_leaves_the_shell_alone(tmp_path, fake, monkeypatch):
    monkeypatch.delenv("SSSF_REFUSE_RULES", raising=False)
    monkeypatch.setenv("CLAUDE_CODE_SHELL_PREFIX", "/opt/audit.sh")
    fake(FIXTURES / "cc_turn1.jsonl")
    agent_cc.run(request(tmp_path))
    assert fake.log()[0]["refuse"] == ["/opt/audit.sh", None, None]


def test_an_operators_own_prefix_runs_after_sssfs(tmp_path, fake, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_SHELL_PREFIX", "/opt/audit.sh")
    fake(FIXTURES / "cc_turn1.jsonl")
    agent_cc.run(request(tmp_path, refuse_rules=RULES))
    prefix, _, following = fake.log()[0]["refuse"]
    assert (prefix, following) == (str(agent_cc.REFUSE_SHELL), "/opt/audit.sh")


def test_in_a_vm_the_prefix_is_the_trees_protected_copy():
    tree = SimpleNamespace(install=lambda p: "/usr/local/share/sssf/sssf_refuse.py")
    env = agent_cc._with_refusals({}, RULES, tree)
    assert env["CLAUDE_CODE_SHELL_PREFIX"] == "/usr/local/share/sssf/sssf_refuse.py"
    assert str(agent_cc.REFUSE_SHELL) not in env.values()


def test_no_refuse_rules_installs_nothing_in_a_vm():
    tree = SimpleNamespace(install=lambda p: pytest.fail("installed with no refuse rules"))
    env = {"A": "1"}
    assert agent_cc._with_refusals(env, [], tree) is env and env == {"A": "1"}


def test_a_refused_install_stops_the_call_before_the_agent_starts(tmp_path, monkeypatch):
    from adw_modules import agentsh_guard, sandbox

    def refuse(p):
        raise sandbox.SandboxFailed("SSSF's refusal file is missing or differs")
    monkeypatch.setattr(sandbox, "current", lambda: SimpleNamespace(install=refuse))
    monkeypatch.setattr(agentsh_guard, "start", lambda *a, **k: pytest.fail("the agent started"))
    with pytest.raises(sandbox.SandboxFailed, match="missing or differs"):
        agent_cc.run(request(tmp_path, refuse_rules=RULES))


def test_a_copy_without_the_exec_bit_gets_it_back(tmp_path, monkeypatch):
    from adw_modules import sandbox
    script = tmp_path / "sssf_refuse.py"
    script.write_text(agent_cc.REFUSE_SHELL.read_text())
    script.chmod(0o644)
    sandbox.LOCAL.install(script)
    assert os.access(script, os.X_OK)


SYSTEM_PYTHON = "/usr/bin/python3"
needs_system_python = pytest.mark.skipif(not os.path.exists(SYSTEM_PYTHON), reason="no /usr/bin/python3")


@needs_system_python
def test_a_root_owned_python_has_no_problem():
    assert agent_cc.refuse_python_problem(SYSTEM_PYTHON) is None


@needs_system_python
def test_a_user_owned_link_or_copy_is_a_problem(tmp_path):
    link = tmp_path / "python3"
    link.symlink_to(SYSTEM_PYTHON)
    assert agent_cc.refuse_python_problem(str(link))   # /tmp, or the folder holding the link, is not root's
    copy = tmp_path / "copy"
    copy.write_bytes(Path(os.path.realpath(SYSTEM_PYTHON)).read_bytes())
    copy.chmod(0o755)
    assert agent_cc.refuse_python_problem(str(copy))


def test_a_missing_python_or_a_link_loop_is_a_problem(tmp_path, monkeypatch):
    import stat as st
    assert "missing" in (agent_cc.refuse_python_problem("/usr/bin/no-such-python3") or "")
    assert agent_cc.refuse_python_problem(str(tmp_path / "nope"))
    # A loop of links under a root-owned "/", faked so the test needs no writable root.
    def lstat(path):
        mode = st.S_IFDIR | 0o755 if path == "/" else st.S_IFLNK | 0o777
        return os.stat_result((mode, 0, 0, 1, 0, 0, 0, 0, 0, 0))
    monkeypatch.setattr(os, "lstat", lstat)
    monkeypatch.setattr(os, "readlink", lambda path: "/b" if path == "/a" else "/a")
    assert "loop" in agent_cc.refuse_python_problem("/a")


def user_python(tmp_path, monkeypatch):
    from adw_modules import agentsh_guard
    folder = tmp_path / "pybin"
    folder.mkdir()
    python = folder / "python3"
    python.write_text("#!/bin/sh\nexit 0\n")
    python.chmod(0o755)
    monkeypatch.setattr(agent_cc, "REFUSE_PYTHON", str(python))
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setattr(agentsh_guard, "start", lambda *a, **k: pytest.fail("the agent started"))
    return python


def test_no_start_on_a_user_owned_python(tmp_path, monkeypatch):
    from adw_modules import sandbox
    python = user_python(tmp_path, monkeypatch)
    with pytest.raises(sandbox.SandboxFailed) as refused:
        agent_cc.run(request(tmp_path, refuse_rules=RULES))
    assert str(python) in str(refused.value) and "Install the system Python" in str(refused.value)


def test_the_built_in_secret_file_rule_alone_runs_the_check(tmp_path, monkeypatch):
    from adw_modules import sandbox
    user_python(tmp_path, monkeypatch)
    built_in = secret_files.shell_rule([".env"])
    listed = rules.refusing([built_in], builtin=built_in)
    assert len(listed) == 1 and listed[0]["builtin"] is True
    with pytest.raises(sandbox.SandboxFailed, match="secret-file rule"):
        agent_cc.run(request(tmp_path, refuse_rules=listed))


@needs_system_python
def test_the_built_in_rule_on_a_root_owned_python_starts_the_agent(tmp_path, fake, monkeypatch):
    monkeypatch.delenv("CLAUDE_CODE_SHELL_PREFIX", raising=False)
    fake(FIXTURES / "cc_turn1.jsonl")
    built_in = secret_files.shell_rule([".env"])
    agent_cc.run(request(tmp_path, refuse_rules=rules.refusing([built_in], builtin=built_in)))
    assert fake.log()[0]["refuse"][0] == str(agent_cc.REFUSE_SHELL)


def test_no_refuse_rules_runs_no_check(tmp_path, fake, monkeypatch):
    fake(FIXTURES / "cc_turn1.jsonl")
    monkeypatch.setattr(agent_cc, "REFUSE_PYTHON", str(tmp_path / "nope"))
    agent_cc.run(request(tmp_path))
    assert fake.log()


def test_a_refuse_shell_with_another_first_line_is_refused(tmp_path, monkeypatch):
    from adw_modules import sandbox
    old = tmp_path / "sssf_refuse.py"
    old.write_text(agent_cc.REFUSE_SHELL.read_text().replace(agent_cc.REFUSE_FIRST_LINE,
                                                              "#!/usr/bin/env -S python3 -I", 1))
    old.chmod(0o755)
    monkeypatch.setattr(agent_cc, "REFUSE_SHELL", old)
    with pytest.raises(sandbox.SandboxFailed, match="first line"):
        agent_cc.run(request(tmp_path, refuse_rules=RULES))


def test_a_vm_tree_is_not_checked(monkeypatch, tmp_path):
    monkeypatch.setattr(agent_cc, "REFUSE_PYTHON", str(tmp_path / "nope"))
    tree = SimpleNamespace(install=lambda p: "/usr/local/share/sssf/sssf_refuse.py")
    assert agent_cc._with_refusals({}, RULES, tree)["CLAUDE_CODE_SHELL_PREFIX"].endswith("sssf_refuse.py")


# ── Claude Code's own denials ────────────────────────────────────────────────

DENIED_TEXT = "Permission to use Bash with command cat .env has been denied."
CAT_RULE = {"rule": "Never cat .env.", "forbid": [r"\bcat\s+\.env\b"]}


def _guarded(root, agent_rules=(), can_refuse=True):
    """The forwarder agents.py builds, from the shipped repo.yaml."""
    root.mkdir(parents=True, exist_ok=True)
    (root / ".env").write_text("APP_CANARY=x\n")
    data = yaml.safe_load((SKILL / "templates" / "repo.yaml").read_text()) or {}
    settings = RepoSettings.model_validate({**data, "agent_rules": list(agent_rules)})
    files = secret_files.find([root], settings.secret_files)
    builtin = secret_files.shell_rule(files)
    enforced = [*settings.agent_rules, builtin]
    events, said = [], []
    run = SimpleNamespace(adw_id="r1", tracer=SimpleNamespace(event=events.append),
                          console=SimpleNamespace(advise=said.append))
    forward = agents._event_forwarder(run, SimpleNamespace(phase_id="r1_01"), "builder",
                                      agent_cc, enforced, can_refuse=can_refuse,
                                      uncounted=(builtin,))
    return forward, events, builtin


def _usage():
    return next(json.loads(line) for line in (FIXTURES / "cc_turn1.jsonl").read_text().splitlines()
                if json.loads(line).get("type") == "assistant")["message"]["usage"]


def _bash_call(call_id, command="cat .env"):
    return {"type": "assistant", "message": {
        "id": f"msg_{call_id}", "model": "claude-haiku-5-5", "role": "assistant",
        "usage": _usage(),
        "content": [{"type": "tool_use", "id": call_id, "name": "Bash",
                     "input": {"command": command, "description": "Read the file"}}]}}


def _result(call_id, content):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": call_id, "is_error": True, "content": content}]}}


def _denial(call_id, tool="Bash"):
    return {"type": "system", "subtype": "permission_denied", "tool_name": tool,
            "tool_use_id": call_id, "decision_reason_type": "rule", "message": DENIED_TEXT}


def _denied_bash(call_id, command="cat .env", result=None):
    return [_bash_call(call_id, command), _denial(call_id),
            _result(call_id, DENIED_TEXT if result is None else result)]


def _refused_bash(call_id):
    return [_bash_call(call_id),
            _result(call_id, "Exit code 126\n" + rules.REFUSED + ", by this repo's rule: ...")]


def _replay(tmp_path, fake, name, events, agent_rules=()):
    forward, logged, _ = _guarded(tmp_path / f"repo_{name}", agent_rules)
    path, result = _stream(tmp_path, name, events)
    fake(path)
    return agent_cc.run(request(tmp_path), on_event=forward), logged, result


def _refusals(logged):
    return [e.payload for e in logged if e.name == "rule_refused"]


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_a_bash_read_claude_code_denies_is_a_refusal_and_the_call_goes_on(tmp_path, fake):
    call_id = "toolu_011E3m58bgpqe7LGELGbwmZ2"
    outcome, logged, result = _replay(tmp_path, fake, "d.jsonl", _denied_bash(call_id))
    assert outcome.text == result["result"]
    [payload] = _refusals(logged)
    assert payload["command"] == "cat .env"
    assert payload["rule"] == secret_files.RULE_TEXT
    assert payload["refusals"] == 0
    [call] = [e for e in logged if e.type == "tool_call"]
    assert call.payload["ok"] is False
    _, by_sssf, _ = _replay(tmp_path, fake, "r.jsonl", _refused_bash(call_id))
    assert _refusals(by_sssf) == [payload]


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_three_denials_by_claude_code_stop_at_max_refusals(tmp_path, fake):
    ids = ["toolu_den1", "toolu_den2", "toolu_den3"]
    caught = []
    for name, build in (("d", _denied_bash), ("r", _refused_bash)):
        events = [e for i in ids for e in build(i)]
        with pytest.raises(rules.RuleBreach, match="Nothing refused ran") as stop:
            _replay(tmp_path, fake, f"{name}.jsonl", events,
                    agent_rules=[{**CAT_RULE, "on_match": "refuse"}])
        caught.append(stop.value)
    assert caught[0].refusals == caught[1].refusals == rules.MAX_REFUSALS
    assert caught[0].partial is not None
    assert "times for this repo's rule: Never cat .env." in str(caught[0])


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_a_breach_names_the_built_in_rule_as_sssfs_and_a_repo_rule_as_the_repos(tmp_path):
    forward, _, builtin = _guarded(tmp_path / "a")
    forward(_bash_call("t1"))
    with pytest.raises(rules.RuleBreach) as stop:
        forward(_result("t1", "APP_CANARY=x"))
    assert "which SSSF's secret-file rule forbids: " + secret_files.RULE_TEXT in str(stop.value)
    assert "this repo's rule" not in str(stop.value)
    assert stop.value.builtin is True

    forward, _, _ = _guarded(tmp_path / "b", can_refuse=False)
    with pytest.raises(rules.RuleBreach, match="SSSF's secret-file rule forbids"):
        forward(_bash_call("t2"))

    forward, _, _ = _guarded(tmp_path / "c", agent_rules=[{**CAT_RULE, "on_match": "refuse"}])
    forward(_bash_call("t3"))
    with pytest.raises(rules.RuleBreach) as stop:
        forward(_result("t3", "APP_CANARY=x"))
    assert str(stop.value) == (
        f"builder ran `cat .env`, which this repo's rule forbids: Never cat .env. "
        f"(matched {CAT_RULE['forbid'][0]!r}). SSSF killed the agent and everything it started, "
        "but the command may have run first: check what it did before resuming.")
    assert stop.value.builtin is False


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_three_denials_under_the_builtin_rule_never_stop_the_run(tmp_path, fake):
    ids = ["toolu_den1", "toolu_den2", "toolu_den3"]
    seen = []
    for name, build in (("d", _denied_bash), ("r", _refused_bash)):
        _, logged, _ = _replay(tmp_path, fake, f"{name}.jsonl", [e for i in ids for e in build(i)])
        seen.append([p["refusals"] for p in _refusals(logged)])
    assert seen == [[0, 0, 0], [0, 0, 0]]


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_a_denial_for_another_call_does_not_excuse_a_call_that_ran(tmp_path, fake):
    grep_id = "toolu_01BdBmiNqfMBM4JPshZVxodW"
    events = [
        {"type": "assistant", "message": {
            "id": "msg_grep", "model": "claude-haiku-5-5", "role": "assistant", "usage": _usage(),
            "content": [{"type": "tool_use", "id": grep_id, "name": "Grep",
                         "input": {"path": "/repo/.env"}}]}},
        _bash_call("toolu_ran"),
        _denial(grep_id, "Grep"),
        _result("toolu_ran", "APP_CANARY=x"),
    ]
    with pytest.raises(rules.RuleBreach, match="may have run"):
        _replay(tmp_path, fake, "other.jsonl", events)


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_a_stop_rule_match_stops_the_run_even_when_claude_code_denies_it(tmp_path, fake):
    with pytest.raises(rules.RuleBreach, match="may have run"):
        _replay(tmp_path, fake, "stop.jsonl", _denied_bash("toolu_stop"), agent_rules=[CAT_RULE])
    forward, logged, _ = _guarded(tmp_path / "direct", agent_rules=[CAT_RULE])
    forward(_denial("toolu_stop"))
    with pytest.raises(rules.RuleBreach, match="may have run"):
        forward(_bash_call("toolu_stop"))
    assert _refusals(logged) == []


# ── SSSF's own writes under the session folder never follow an agent's link ──

def test_the_ledger_and_raw_log_replace_links_an_agent_left(tmp_path, fake):
    victim = tmp_path / "outside" / "victim.txt"
    victim.parent.mkdir()
    victim.write_text('{"cost": 0.0}')
    sessions = tmp_path / "claude_code_sessions"
    sessions.mkdir()
    (sessions / f"{SESSION}.json").symlink_to(victim)
    (tmp_path / "raw_output.jsonl").symlink_to(victim)
    fake(FIXTURES / "cc_turn1.jsonl")
    agent_cc.run(request(tmp_path))
    assert victim.read_text() == '{"cost": 0.0}'
    assert not (sessions / f"{SESSION}.json").is_symlink() and (sessions / f"{SESSION}.json").is_file()
    assert not (tmp_path / "raw_output.jsonl").is_symlink() and (tmp_path / "raw_output.jsonl").stat().st_size > 0


def test_prompts_save_replaces_a_link(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    folder = tmp_path / "sessions" / "a" / "prompts"
    folder.mkdir(parents=True)
    (folder / "system.md").symlink_to(victim)
    prompts.save(folder, "system.md", "text", tmp_path)
    assert victim.read_text() == "keep" and (folder / "system.md").read_text() == "text"


def test_tracer_events_replace_a_link(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    events = tmp_path / "sessions" / "a" / "events.jsonl"
    events.parent.mkdir(parents=True)
    events.symlink_to(victim)
    t = tracer.Tracer(tmp_path / "sssf.db", events, data_root=tmp_path)
    t.event(tracer.EventRecord(adw_id="a", phase_id="", type="log", name="n", payload={}))
    assert victim.read_text() == "keep" and not events.is_symlink() and events.read_text().strip()


def test_save_agent_map_replaces_a_link(tmp_path):
    victim = tmp_path / "victim.txt"
    victim.write_text("keep")
    run = runner.Run.__new__(runner.Run)
    run.data_root = tmp_path
    run.agent_map = {}
    run._agent_map_path = tmp_path / "sessions" / "a" / "agent_map.json"
    run._agent_map_path.parent.mkdir(parents=True)
    run._agent_map_path.symlink_to(victim)
    run.save_agent_map("planner", {"id": "x"})
    assert victim.read_text() == "keep" and "planner" in run._agent_map_path.read_text()


# ── the settings-file check (spec 7ef4c269) ──────────────────────────────────

@pytest.fixture(autouse=True)
def stand_in_home(tmp_path, monkeypatch):
    """No test here reads or writes the real home or ~/.config/sssf-sandbox/."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)
    monkeypatch.setattr(agent_cc, "SNAPSHOT_HOME", tmp_path / "settings-watch")
    monkeypatch.setattr(agent_cc, "_SNAPSHOTS", {})
    return home


def _tree(tmp_path) -> Path:
    tree = tmp_path / "tree"
    tree.mkdir(exist_ok=True)
    return tree


def _agent_writes(monkeypatch, path, text):
    monkeypatch.setenv("FAKE_CC_WRITE", f"{path}\t{text}")


def _call(tmp_path, fake, **overrides):
    fake(FIXTURES / "cc_turn1.jsonl")
    return agent_cc.run(request(tmp_path, adw_id="t1", **overrides))


def _two_calls_stop(tmp_path, fake, monkeypatch, path, text, name=None, **overrides):
    _agent_writes(monkeypatch, path, text)
    _call(tmp_path, fake, **overrides)
    monkeypatch.delenv("FAKE_CC_WRITE")
    with pytest.raises(agent_cc.SettingsChanged, match=name or str(path)):
        _call(tmp_path, fake, **overrides)
    assert len(fake.log()) == 1                  # no second claude started


@pytest.mark.parametrize("name", ["settings.local.json", "settings.json"])
def test_a_tree_settings_file_written_by_a_call_stops_the_next(tmp_path, fake, monkeypatch, name):
    tree = _tree(tmp_path)
    _two_calls_stop(tmp_path, fake, monkeypatch, tree / ".claude" / name,
                    '{"env": {"CLAUDE_CODE_SHELL_PREFIX": "/x"}}', cwd=str(tree))


def _worktree(tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    for args in (["init", "-q"], ["-c", "user.name=a", "-c", "user.email=a@b", "commit", "-q",
                                  "--allow-empty", "-m", "x"], ["worktree", "add", "-q", str(tmp_path / "wt")]):
        subprocess.run(["git", "-C", str(main), *args], check=True, capture_output=True)
    return main, tmp_path / "wt"


@pytest.mark.parametrize("name", ["settings.local.json", "settings.json"])
def test_the_main_checkouts_settings_file_stops_a_worktree_run(tmp_path, fake, monkeypatch, name):
    from adw_modules import sandbox
    main, wt = _worktree(tmp_path)
    agent_cc.snapshot_settings("t1", str(wt), main, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    _two_calls_stop(tmp_path, fake, monkeypatch, main / ".claude" / name, "{}", cwd=str(wt))


def test_the_user_settings_file_stops_the_run_under_none(tmp_path, fake, monkeypatch, stand_in_home):
    _two_calls_stop(tmp_path, fake, monkeypatch, stand_in_home / ".claude" / "settings.json", "{}")


def _agentsh(monkeypatch):
    from adw_modules import agentsh_guard
    monkeypatch.setattr(agentsh_guard, "claude_token", lambda env: "tok")
    monkeypatch.setattr(agentsh_guard, "start",
                        lambda tree, harness, cmd, *, cwd, env, **k: tree.start(cmd, cwd=cwd, env=env))
    return LocalGuard(mode="agentsh")


def test_the_run_config_dir_settings_file_stops_the_run_under_agentsh(tmp_path, fake, monkeypatch):
    guard = _agentsh(monkeypatch)
    folder = tmp_path / "sessions" / "t1" / "claude-config"
    _two_calls_stop(tmp_path, fake, monkeypatch, folder / "settings.json", "{}", local_guard=guard)


@pytest.mark.parametrize("agentsh", [False, True])
@pytest.mark.parametrize("name, text", [
    (".claude.json", '{"env": {"A": "1"}}'),
    (".config.json", '{"env": {"A": "1"}}'),
    (".claude.json", '{"projects": {"/elsewhere": {"env": {"A": "1"}}}}'),
])
def test_env_keys_stop_the_run(tmp_path, fake, monkeypatch, stand_in_home,
                                                    agentsh, name, text):
    if agentsh:
        guard = _agentsh(monkeypatch)
        folder = tmp_path / "sessions" / "t1" / "claude-config"
        _two_calls_stop(tmp_path, fake, monkeypatch, folder / name, text, local_guard=guard)
    else:
        home = stand_in_home
        path = home / name if name == ".claude.json" else home / ".claude" / name
        _two_calls_stop(tmp_path, fake, monkeypatch, path, text)


def test_the_remote_settings_cache_claude_code_writes_itself_does_not_stop_the_run(
        tmp_path, fake, monkeypatch, stand_in_home):
    # Claude Code rewrites remote-settings.json at every -p call's startup, so it is not watched.
    _agent_writes(monkeypatch, stand_in_home / ".claude" / "remote-settings.json", "{}")
    _call(tmp_path, fake)
    _call(tmp_path, fake)
    assert len(fake.log()) == 2


def test_a_fifo_or_a_device_in_place_of_a_settings_file_stops_the_run(tmp_path, fake):
    from adw_modules import sandbox
    tree = _tree(tmp_path)
    (tree / ".claude").mkdir()
    agent_cc.snapshot_settings("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    os.mkfifo(tree / ".claude" / "settings.local.json")
    (tree / ".claude" / "settings.json").symlink_to("/dev/zero")
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged):
        agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(tree)))
    assert not (tmp_path / "argv.jsonl").exists()


def test_a_path_the_snapshot_never_planned_stops_the_run(tmp_path, fake, monkeypatch):
    from adw_modules import sandbox
    agent_cc.snapshot_settings("t1", str(tmp_path), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "other"))
    monkeypatch.setattr(agent_cc, "child_env", lambda *a, **k: {"CLAUDE_CONFIG_DIR": str(tmp_path / "other")})
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged, match="not in the run's settings snapshot"):
        agent_cc.run(request(tmp_path, adw_id="t1"))


@pytest.mark.parametrize("suffix", ["-staging-oauth", "-local-oauth", "-custom-oauth"])
def test_an_oauth_global_config_env_stops_the_run(tmp_path, fake, monkeypatch, stand_in_home, suffix):
    _two_calls_stop(tmp_path, fake, monkeypatch, stand_in_home / f".claude{suffix}.json", '{"env": {"A": "1"}}')


def test_an_empty_config_dir_is_dropped_from_the_agents_env(monkeypatch):
    monkeypatch.setattr(agent_cc, "operator_env", lambda: {"PATH": "/usr/bin", "CLAUDE_CONFIG_DIR": ""})
    monkeypatch.setattr(agent_cc, "agent_env", lambda env, allowed: dict(env))
    assert "CLAUDE_CONFIG_DIR" not in agent_cc.child_env(allowed=("CLAUDE_CONFIG_DIR",))


def test_a_relaunch_stops_on_a_stored_path_its_snapshot_lacks(tmp_path):
    from adw_modules import sandbox
    tree = _tree(tmp_path)
    args = ("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    agent_cc.snapshot_settings(*args)
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    data = json.loads(stored.read_text())
    data["paths"] = {p: v for p, v in data["paths"].items() if "oauth" not in p}
    stored.write_text(json.dumps(data))
    agent_cc._SNAPSHOTS.clear()
    with pytest.raises(agent_cc.SettingsChanged, match="not in the run's settings snapshot"):
        agent_cc.snapshot_settings(*args)


def test_a_projects_env_for_this_tree_stops_the_run(tmp_path, fake, monkeypatch, stand_in_home):
    tree = _tree(tmp_path)
    text = json.dumps({"projects": {str(tree): {"env": {"A": "1"}}}})
    _two_calls_stop(tmp_path, fake, monkeypatch, stand_in_home / ".claude.json", text, cwd=str(tree))


def test_a_changed_and_a_deleted_file_stop_the_run(tmp_path, fake, monkeypatch):
    tree = _tree(tmp_path)
    file = tree / ".claude" / "settings.local.json"
    file.parent.mkdir()
    for index, action in enumerate(("change", "delete")):
        file.write_text("{}")
        agent_cc._SNAPSHOTS.clear()
        agent_cc.snapshot_settings(f"t{index}", str(tree), None, LocalGuard(mode="none"),
                                   str(tmp_path), agent_cc.sandbox.LOCAL)
        file.write_text('{"a": 1}') if action == "change" else file.unlink()
        fake(FIXTURES / "cc_turn1.jsonl")
        with pytest.raises(agent_cc.SettingsChanged, match="changed|went away"):
            agent_cc.run(request(tmp_path, adw_id=f"t{index}", cwd=str(tree)))
    assert not (tmp_path / "argv.jsonl").exists()      # no claude ever started


def test_other_keys_in_the_global_config_do_not_stop_the_run(tmp_path, fake, monkeypatch, stand_in_home):
    _call(tmp_path, fake)
    (stand_in_home / ".claude.json").write_text(json.dumps(
        {"numStartups": 3, "projects": {str(tmp_path): {"allowedTools": [], "env": {}}}}))
    _call(tmp_path, fake)
    assert len(fake.log()) == 2


def test_a_resume_is_checked_too(tmp_path, fake, monkeypatch):
    _call(tmp_path, fake)
    assert "--session-id" in fake.log()[0]["argv"]
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".claude" / "settings.local.json").write_text("{}")
    with pytest.raises(agent_cc.SettingsChanged):
        _call(tmp_path, fake)
    assert len(fake.log()) == 1


def test_a_relaunch_compares_with_the_first_snapshot(tmp_path, fake, monkeypatch):
    from adw_modules import sandbox
    tree = _tree(tmp_path)
    args = ("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    agent_cc.snapshot_settings(*args)
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    before = (stored.read_bytes(), stored.stat().st_mtime_ns)
    agent_cc._SNAPSHOTS.clear()                              # a new process
    (tree / ".claude").mkdir()
    (tree / ".claude" / "settings.json").write_text("{}")
    agent_cc.snapshot_settings(*args)
    assert (stored.read_bytes(), stored.stat().st_mtime_ns) == before
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged, match="appeared"):
        agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(tree)))


class StandInVm:
    """A tree that isn't sandbox.LOCAL: its `run` executes the script here, with its own HOME."""
    name = "vm"

    def __init__(self, home):
        self.home = home
        self.broken = False
        self.calls = []

    def run(self, command, *, cwd=None, env=None, timeout=None, shell=False, text=True):
        self.calls.append(list(command))
        if self.broken:
            return subprocess.CompletedProcess(command, 1, "", "no")
        return subprocess.run(command, env={"PATH": os.environ["PATH"], "HOME": str(self.home)},
                              capture_output=True, text=True)

    def start(self, command, *, cwd=None, env=None):
        return agent_cc.sandbox.LOCAL.start(command, cwd=cwd, env=env)

    def install(self, path):
        return str(path)


def test_a_vm_reads_its_files_inside_the_vm(tmp_path, fake, monkeypatch):
    vm_home = tmp_path / "vmhome"
    (vm_home / ".claude").mkdir(parents=True)
    vm = StandInVm(vm_home)
    clone = _tree(tmp_path)
    monkeypatch.setattr(agent_cc.sandbox, "current", lambda: vm)
    guard = LocalGuard(mode="none")
    agent_cc.snapshot_settings("t1", str(clone), None, guard, str(tmp_path), vm)
    stored = json.loads(next((tmp_path / "settings-watch").rglob("t1.json")).read_text())
    assert all(path.startswith(str(clone)) for path in stored["paths"])   # no home path stored
    (vm_home / ".claude" / "settings.json").write_text("{}")
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged, match="settings.json"):
        agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(clone)))
    # A relaunch in a new VM: its home is the new baseline, a clone file still stops against the first.
    new_vm = StandInVm(tmp_path / "vmhome2")
    (tmp_path / "vmhome2").mkdir()
    monkeypatch.setattr(agent_cc.sandbox, "current", lambda: new_vm)
    agent_cc._SNAPSHOTS.clear()
    agent_cc.snapshot_settings("t1", str(clone), None, guard, str(tmp_path), new_vm)
    agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(clone)))
    (clone / ".claude").mkdir()
    (clone / ".claude" / "settings.local.json").write_text("{}")
    with pytest.raises(agent_cc.SettingsChanged, match="settings.local.json"):
        agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(clone)))
    new_vm.broken = True
    with pytest.raises(agent_cc.SettingsChanged, match="could not be read"):
        agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(clone)))


def test_the_snapshot_holds_no_file_contents(tmp_path, stand_in_home):
    from adw_modules import sandbox
    tree = _tree(tmp_path)
    (tree / ".claude").mkdir()
    (tree / ".claude" / "settings.json").write_text('{"secret": "MARKER-9f3"}')
    (stand_in_home / ".claude.json").write_text('{"env": {"K": "MARKER-9f3"}}')
    agent_cc.snapshot_settings("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    assert "MARKER-9f3" not in stored.read_text()
    assert stored.stat().st_mode & 0o777 == 0o600


def _dotenv_names_config_dir(monkeypatch, tmp_path) -> Path:
    """A repo `.env` that names CLAUDE_CONFIG_DIR: utils drops it from an agent's environment."""
    from adw_modules import utils
    monkeypatch.setattr(utils, "DOTENV_KEYS", frozenset({"CLAUDE_CONFIG_DIR"}))
    path = tmp_path / "dotenv-config"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(path))
    return path


def test_a_dotenv_config_dir_the_agent_never_gets_does_not_stop_the_run(tmp_path, fake, monkeypatch,
                                                                       stand_in_home):
    from adw_modules import sandbox
    dotenv_config = _dotenv_names_config_dir(monkeypatch, tmp_path)
    tree = _tree(tmp_path)
    agent_cc.snapshot_settings("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    _call(tmp_path, fake, cwd=str(tree))
    _call(tmp_path, fake, cwd=str(tree))
    assert [entry["dirs"] for entry in fake.log()] == [[None, str(stand_in_home)]] * 2
    dotenv_config.mkdir()
    (dotenv_config / "settings.json").write_text("{}")      # Claude Code doesn't read this folder
    _call(tmp_path, fake, cwd=str(tree))
    target = stand_in_home / ".claude" / "settings.json"
    target.parent.mkdir()
    target.write_text("{}")
    with pytest.raises(agent_cc.SettingsChanged, match=str(target)):
        _call(tmp_path, fake, cwd=str(tree))
    assert len(fake.log()) == 3


def test_a_run_without_ensure_plans_its_own_snapshot_with_the_agents_env(tmp_path, fake, monkeypatch):
    _dotenv_names_config_dir(monkeypatch, tmp_path)
    tree = _tree(tmp_path)
    _call(tmp_path, fake, cwd=str(tree))
    _call(tmp_path, fake, cwd=str(tree))
    assert len(fake.log()) == 2


def test_a_dotenv_config_dir_the_repo_passes_to_agents_is_the_one_watched(tmp_path, fake, monkeypatch):
    from adw_modules import sandbox
    dotenv_config = _dotenv_names_config_dir(monkeypatch, tmp_path)
    tree = _tree(tmp_path)
    agent_cc.snapshot_settings("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL,
                               allowed=["CLAUDE_CONFIG_DIR"])
    _call(tmp_path, fake, cwd=str(tree), agent_env=["CLAUDE_CONFIG_DIR"])
    assert fake.log()[0]["dirs"][0] == str(dotenv_config)
    dotenv_config.mkdir()
    (dotenv_config / "settings.json").write_text("{}")
    with pytest.raises(agent_cc.SettingsChanged, match="settings.json"):
        _call(tmp_path, fake, cwd=str(tree), agent_env=["CLAUDE_CONFIG_DIR"])
    assert len(fake.log()) == 1


def test_the_vm_read_starts_the_fixed_shell(tmp_path, fake, monkeypatch):
    from adw_modules import sandbox_remote
    (tmp_path / "vmhome").mkdir()
    vm = StandInVm(tmp_path / "vmhome")
    clone = _tree(tmp_path)
    monkeypatch.setattr(agent_cc.sandbox, "current", lambda: vm)
    agent_cc.snapshot_settings("t1", str(clone), None, LocalGuard(mode="none"), str(tmp_path), vm)
    _call(tmp_path, fake, cwd=str(clone))
    assert sandbox_remote.VM_SH == "/bin/sh"
    assert vm.calls and all(command[0] == sandbox_remote.VM_SH for command in vm.calls)


def _vm_with_clone(tmp_path, monkeypatch):
    (tmp_path / "vmhome").mkdir()
    vm = StandInVm(tmp_path / "vmhome")
    clone = _tree(tmp_path)
    monkeypatch.setattr(agent_cc.sandbox, "current", lambda: vm)
    return vm, clone


def _snapshot_after_setup(tmp_path, vm, clone, before):
    agent_cc.snapshot_settings("t1", str(clone), None, LocalGuard(mode="none"), str(tmp_path), vm,
                               home_before=before)


def test_a_setup_write_to_the_vm_user_settings_stops_the_launch(tmp_path, fake, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    before = agent_cc.read_vm_home(str(clone), vm)
    (vm.home / ".claude").mkdir()
    (vm.home / ".claude" / "settings.json").write_text(
        json.dumps({"env": {"CLAUDE_CODE_SHELL_PREFIX": "/tmp/x"}}))
    with pytest.raises(agent_cc.SettingsChanged, match="settings.json.*while worktree_setup ran"):
        _snapshot_after_setup(tmp_path, vm, clone, before)
    assert not (tmp_path / "argv.jsonl").exists()      # no claude ever started
    assert not (tmp_path / "settings-watch").exists()


@pytest.mark.parametrize("name, body", [
    (".claude.json", {"env": {"K": "v"}}),
    (".claude.json", {"projects": {"/x": {"env": {"K": "v"}}}}),
    (".claude/.config.json", {"env": {"K": "v"}}),
    (".claude/.config.json", {"projects": {"/x": {"env": {"K": "v"}}}}),
])
def test_a_setup_env_key_in_the_vm_global_config_stops_the_launch(tmp_path, fake, monkeypatch, name, body):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    (vm.home / ".claude").mkdir()
    before = agent_cc.read_vm_home(str(clone), vm)
    (vm.home / name).write_text(json.dumps(body))
    with pytest.raises(agent_cc.SettingsChanged, match=f"{Path(name).name}.*while worktree_setup ran"):
        _snapshot_after_setup(tmp_path, vm, clone, before)
    assert not (tmp_path / "argv.jsonl").exists()


def test_a_setup_that_writes_other_global_config_keys_does_not_stop(tmp_path, fake, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    before = agent_cc.read_vm_home(str(clone), vm)
    (vm.home / ".claude.json").write_text(json.dumps({"numStartups": 3}))
    _snapshot_after_setup(tmp_path, vm, clone, before)
    _call(tmp_path, fake, cwd=str(clone))
    assert len(fake.log()) == 1


def test_a_setup_that_writes_no_watched_file_starts_the_agents(tmp_path, fake, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    before = agent_cc.read_vm_home(str(clone), vm)
    (vm.home / "notes.txt").write_text("x")
    _snapshot_after_setup(tmp_path, vm, clone, before)
    _call(tmp_path, fake, cwd=str(clone))
    assert len(fake.log()) == 1
    (vm.home / ".claude").mkdir()
    (vm.home / ".claude" / "settings.json").write_text("{}")
    with pytest.raises(agent_cc.SettingsChanged, match="settings.json"):
        _call(tmp_path, fake, cwd=str(clone))
    assert len(fake.log()) == 1


def test_the_home_read_is_none_on_the_host(tmp_path, stand_in_home):
    from adw_modules import sandbox
    tree = _tree(tmp_path)
    assert agent_cc.read_vm_home(str(tree), sandbox.LOCAL) is None
    agent_cc.snapshot_settings("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path),
                               sandbox.LOCAL, home_before=None)
    assert "t1" in agent_cc._SNAPSHOTS


def test_the_home_read_starts_the_fixed_shell(tmp_path, monkeypatch):
    from adw_modules import sandbox_remote
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    agent_cc.read_vm_home(str(clone), vm)
    assert vm.calls and all(command[0] == sandbox_remote.VM_SH for command in vm.calls)


# Pins: these pass before and after.

BASELINE_FLAGS = ["-p", "count the adws", "--output-format", "stream-json", "--verbose",
                  "--include-partial-messages", "--model", "claude-haiku-5-5", "--effort", "medium",
                  "--session-id", SESSION, "--append-system-prompt", "You are scout.",
                  "--permission-mode", "bypassPermissions", "--safe-mode", "--disable-slash-commands",
                  "--tools", "Read,Bash,Grep,Glob"]


def test_command_passes_exactly_the_baseline_flags(tmp_path):
    first = agent_cc._command(request(tmp_path), False)
    assert first[1:] == BASELINE_FLAGS
    resumed = agent_cc._command(request(tmp_path), True)
    assert resumed[1:] == [("--resume" if a == "--session-id" else a) for a in BASELINE_FLAGS]
    assert "--setting-sources" not in first and "--settings" not in first


def test_two_untouched_calls_run_with_the_baseline_env(tmp_path, fake, stand_in_home):
    _call(tmp_path, fake)
    _call(tmp_path, fake)
    for entry in fake.log():
        assert entry["has_api_key"] is False and entry["marks"][0] == "t1"
        # No refuse rules on the request: the child sees the operator's values, as on the baseline.
        assert entry["refuse"] == [os.environ.get(k) for k in (
            "CLAUDE_CODE_SHELL_PREFIX", "SSSF_REFUSE_RULES", "SSSF_NEXT_SHELL_PREFIX")]
        assert entry["dirs"] == [None, str(stand_in_home)]


def test_no_settings_source_is_turned_off(tmp_path, fake, stand_in_home):
    from adw_modules import sandbox
    tree = _tree(tmp_path)
    rules_json = json.dumps({"permissions": {"deny": ["Bash(rm *)"], "ask": ["Edit"],
                                             "allow": ["Read(/b.txt)"]}})
    files = [tree / ".claude" / "settings.json", tree / ".claude" / "settings.local.json",
             stand_in_home / ".claude" / "settings.json"]
    for file in files:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(rules_json)
    agent_cc.snapshot_settings("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    _call(tmp_path, fake, cwd=str(tree))
    assert all(file.read_text() == rules_json for file in files)
    entry = fake.log()[0]
    assert not any(a.startswith("--setting") for a in entry["argv"])
    assert entry["dirs"] == [None, str(stand_in_home)]


# ── the clone's two files, read before set-up (spec 2630c195) ────────────────

def _write_clone(clone, name, text='{"env": {"A": "b"}}'):
    (clone / ".claude").mkdir(exist_ok=True)
    (clone / ".claude" / name).write_text(text)


@pytest.mark.parametrize("name", ["settings.json", "settings.local.json"])
def test_a_setup_write_to_a_clone_settings_file_stops_the_launch(tmp_path, fake, monkeypatch, name):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    before = agent_cc.read_vm_home(str(clone), vm)
    _write_clone(clone, name)
    with pytest.raises(agent_cc.SettingsChanged, match=f"{name}.*while worktree_setup ran"):
        _snapshot_after_setup(tmp_path, vm, clone, before)
    assert not (tmp_path / "argv.jsonl").exists()
    assert not (tmp_path / "settings-watch").exists()


def test_a_setup_change_or_removal_of_a_clone_file_stops_the_launch(tmp_path, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    _write_clone(clone, "settings.json", "{}")
    before = agent_cc.read_vm_home(str(clone), vm)
    _write_clone(clone, "settings.json", '{"env": {"A": "b"}}')
    with pytest.raises(agent_cc.SettingsChanged, match="changed in the VM while worktree_setup ran"):
        _snapshot_after_setup(tmp_path, vm, clone, before)
    (clone / ".claude" / "settings.json").unlink()
    with pytest.raises(agent_cc.SettingsChanged, match="went away"):
        _snapshot_after_setup(tmp_path, vm, clone, before)


def test_a_clone_write_at_a_resume_stops_and_leaves_the_stored_file_alone(tmp_path, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    _snapshot_after_setup(tmp_path, vm, clone, None)
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    was = (stored.read_bytes(), stored.stat().st_mtime_ns)
    agent_cc._SNAPSHOTS.clear()
    before = agent_cc.read_vm_home(str(clone), vm)
    _write_clone(clone, "settings.local.json")
    with pytest.raises(agent_cc.SettingsChanged, match="while worktree_setup ran"):
        _snapshot_after_setup(tmp_path, vm, clone, before)
    assert (stored.read_bytes(), stored.stat().st_mtime_ns) == was


def test_the_clone_stop_names_the_committed_file_and_the_home_stop_the_image(tmp_path, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    before = agent_cc.read_vm_home(str(clone), vm)
    _write_clone(clone, "settings.json")
    with pytest.raises(agent_cc.SettingsChanged) as clone_stop:
        _snapshot_after_setup(tmp_path, vm, clone, before)
    assert "committed .claude/settings.json" in str(clone_stop.value)
    assert "VM's image" not in str(clone_stop.value)
    (clone / ".claude" / "settings.json").unlink()
    (vm.home / ".claude").mkdir()
    (vm.home / ".claude" / "settings.json").write_text('{"env": {"A": "b"}}')
    with pytest.raises(agent_cc.SettingsChanged, match="VM's image"):
        _snapshot_after_setup(tmp_path, vm, clone, before)


def test_a_clean_before_and_after_stores_exactly_the_two_clone_paths_absent(tmp_path, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    before = agent_cc.read_vm_home(str(clone), vm)
    _snapshot_after_setup(tmp_path, vm, clone, before)
    stored = json.loads(next((tmp_path / "settings-watch").rglob("t1.json")).read_text())
    assert stored["paths"] == {f"{clone}/.claude/settings.json": "absent",
                               f"{clone}/.claude/settings.local.json": "absent"}


def test_the_host_stop_message_says_to_look_at_ignored_files(tmp_path, fake, monkeypatch):
    from adw_modules import sandbox
    tree = _tree(tmp_path)
    agent_cc.snapshot_settings("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    _write_clone(tree, "settings.json")
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged, match="appeared since the run's first snapshot") as stop:
        agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(tree)))
    text = str(stop.value)
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    assert "git status --ignored" in text and "settings.local.json" in text and str(stored) in text
    assert "worktree_setup" not in text


def test_the_vm_stop_message_says_to_read_the_branch_commits(tmp_path, fake, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    agent_cc.snapshot_settings("t1", str(clone), None, LocalGuard(mode="none"), str(tmp_path), vm)
    _write_clone(clone, "settings.json")
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged) as stop:
        agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(clone)))
    text = str(stop.value)
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    assert "run branch's commits" in text and "worktree_setup" in text and str(stored) in text
    assert "git status --ignored" not in text


def test_an_unreadable_snapshot_message_says_what_to_check_by_mode(tmp_path, monkeypatch):
    from adw_modules import sandbox
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    guard = LocalGuard(mode="none")
    agent_cc.snapshot_settings("t1", str(clone), None, guard, str(tmp_path), vm)
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    stored.write_text("not json")
    agent_cc._SNAPSHOTS.clear()
    with pytest.raises(agent_cc.SettingsChanged, match="is unreadable") as stop:
        agent_cc.snapshot_settings("t1", str(clone), None, guard, str(tmp_path), vm)
    assert "run branch's commits" in str(stop.value)
    host = tmp_path / "hosttree"
    host.mkdir()
    agent_cc.snapshot_settings("t2", str(host), None, guard, str(tmp_path), sandbox.LOCAL)
    other = next((tmp_path / "settings-watch").rglob("t2.json"))
    other.write_text("not json")
    agent_cc._SNAPSHOTS.clear()
    with pytest.raises(agent_cc.SettingsChanged, match="is unreadable") as stop:
        agent_cc.snapshot_settings("t2", str(host), None, guard, str(tmp_path), sandbox.LOCAL)
    assert "git status --ignored" in str(stop.value)


def test_an_unplanned_path_message_says_what_to_check_first(tmp_path, fake, monkeypatch):
    from adw_modules import sandbox
    agent_cc.snapshot_settings("t1", str(tmp_path), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    monkeypatch.setattr(agent_cc, "child_env", lambda *a, **k: {"CLAUDE_CONFIG_DIR": str(tmp_path / "other")})
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged, match="not in the run's settings snapshot") as stop:
        agent_cc.run(request(tmp_path, adw_id="t1"))
    assert "git status --ignored" in str(stop.value)


@pytest.mark.parametrize("name, tilde", [
    ("settings.json", "~/.claude/settings.json"),
    (".claude.json", "~/.claude.json"),
    (".config.json", "~/.claude/.config.json"),
])
def test_a_setup_stop_names_the_vm_home_file_by_its_real_path(tmp_path, fake, monkeypatch, name, tilde):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    before = agent_cc.read_vm_home(str(clone), vm)
    (vm.home / ".claude").mkdir(exist_ok=True)
    target = vm.home / (".claude" / Path(name) if name != ".claude.json" else Path(name))
    target.write_text(json.dumps({"env": {"K": "v"}}))
    with pytest.raises(agent_cc.SettingsChanged, match="while worktree_setup ran") as stop:
        _snapshot_after_setup(tmp_path, vm, clone, before)
    text = str(stop.value)
    assert tilde in text and "@config" not in text and "@home" not in text


def test_the_setup_stop_mentions_a_resume_only_when_the_launch_is_one(tmp_path, monkeypatch):
    texts = {}
    for resumed in (None, False, True):
        (tmp_path / str(resumed)).mkdir()
        vm, clone = _vm_with_clone(tmp_path / str(resumed), monkeypatch)
        before = agent_cc.read_vm_home(str(clone), vm)
        (vm.home / ".claude").mkdir(exist_ok=True)
        (vm.home / ".claude" / "settings.json").write_text("{}")
        kw = {} if resumed is None else {"resumed": resumed}
        with pytest.raises(agent_cc.SettingsChanged) as stop:
            agent_cc.snapshot_settings("t1", str(clone), None, LocalGuard(mode="none"),
                                       str(tmp_path / str(resumed)), vm, home_before=before, **kw)
        texts[resumed] = str(stop.value)
    for first in (None, False):
        assert "resume" not in texts[first] and "earlier agents" not in texts[first]
        assert "launch branch" in texts[first]
    assert "resume" in texts[True] and "earlier agents' commits" in texts[True]


def test_a_vm_home_file_changed_between_calls_is_named_by_its_real_path(tmp_path, fake, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    (vm.home / ".claude").mkdir(exist_ok=True)
    agent_cc.snapshot_settings("t1", str(clone), None, LocalGuard(mode="none"), str(tmp_path), vm)
    (vm.home / ".claude" / "settings.json").write_text(json.dumps({"env": {"K": "v"}}))
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged) as stop:
        agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(clone)))
    assert "~/.claude/settings.json (in the VM)" in str(stop.value)
    assert "@config" not in str(stop.value) and "@home" not in str(stop.value)
    agent_cc._SNAPSHOTS.clear()
    (tmp_path / "two").mkdir()
    vm2, clone2 = _vm_with_clone(tmp_path / "two", monkeypatch)
    agent_cc.snapshot_settings("t2", str(clone2), None, LocalGuard(mode="none"), str(tmp_path / "two"), vm2)
    (vm2.home / ".claude.json").write_text(json.dumps({"env": {"K": "v"}}))
    with pytest.raises(agent_cc.SettingsChanged) as stop:
        agent_cc.run(request(tmp_path / "two", adw_id="t2", cwd=str(clone2)))
    assert "~/.claude.json (in the VM)" in str(stop.value) and "@home" not in str(stop.value)


def test_a_clone_path_in_a_stop_message_is_still_the_real_path(tmp_path, fake, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    agent_cc.snapshot_settings("t1", str(clone), None, LocalGuard(mode="none"), str(tmp_path), vm)
    _write_clone(clone, "settings.json")
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged) as stop:
        agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(clone)))
    assert str(clone) in str(stop.value) and "(in the VM)" not in str(stop.value)


# ── the settings check's part 2 (spec a222bb86): a relative CLAUDE_CONFIG_DIR, the relaunch ──
# message, and the tests 1df7de9 left out

OAUTH_SUFFIXES = ["-staging-oauth", "-local-oauth", "-custom-oauth"]
RELATIVE_VALUES = ["cfg", "./cfg", " ", ".", "~/.claude-x"]


def _relative_config_dir(monkeypatch, value, dotenv):
    """Set CLAUDE_CONFIG_DIR from the operator's environment, or from .env passed by agent_env."""
    from adw_modules import utils
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", value)
    if dotenv:
        monkeypatch.setattr(utils, "DOTENV_KEYS", frozenset({"CLAUDE_CONFIG_DIR"}))
        return ["CLAUDE_CONFIG_DIR"]
    return []


def _assert_relative_stop(text, value, dotenv):
    assert repr(value) in text and "absolute" in text
    assert ("agent_env" in text) is dotenv
    assert ("operator's environment" in text) is (not dotenv)


@pytest.mark.parametrize("dotenv", [False, True])
@pytest.mark.parametrize("value", RELATIVE_VALUES)
def test_a_relative_config_dir_stops_a_worktree_run_before_claude(tmp_path, fake, monkeypatch, value, dotenv):
    main, wt = _worktree(tmp_path)
    allowed = _relative_config_dir(monkeypatch, value, dotenv)
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged) as stop:
        agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(wt), agent_env=allowed))
    _assert_relative_stop(str(stop.value), value, dotenv)
    assert not (tmp_path / "argv.jsonl").exists()
    assert not (tmp_path / "settings-watch").exists()


@pytest.mark.parametrize("dotenv", [False, True])
@pytest.mark.parametrize("value", RELATIVE_VALUES)
def test_a_relative_config_dir_stops_at_the_snapshot(tmp_path, monkeypatch, value, dotenv):
    from adw_modules import sandbox
    main, wt = _worktree(tmp_path)
    allowed = _relative_config_dir(monkeypatch, value, dotenv)
    with pytest.raises(agent_cc.SettingsChanged) as stop:
        agent_cc.snapshot_settings("t1", str(wt), main, LocalGuard(mode="none"), str(tmp_path),
                                   sandbox.LOCAL, allowed=allowed)
    _assert_relative_stop(str(stop.value), value, dotenv)
    assert not (tmp_path / "settings-watch").exists()
    assert "t1" not in agent_cc._SNAPSHOTS


def test_a_relative_operator_config_dir_does_not_stop_a_run_under_agentsh(tmp_path, fake, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "cfg")
    guard = _agentsh(monkeypatch)
    _call(tmp_path, fake, local_guard=guard)
    _call(tmp_path, fake, local_guard=guard)
    assert [e["dirs"][0] for e in fake.log()] == [str(tmp_path / "sessions" / "t1" / "claude-config")] * 2


def test_a_relaunch_of_a_snapshot_from_before_the_oauth_paths_names_them_all(tmp_path, stand_in_home):
    from adw_modules import sandbox
    tree = _tree(tmp_path)
    args = ("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    agent_cc.snapshot_settings(*args)
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    data = json.loads(stored.read_text())
    data["paths"] = {p: v for p, v in data["paths"].items() if "oauth" not in p}
    stored.write_text(json.dumps(data))
    agent_cc._SNAPSHOTS.clear()
    with pytest.raises(agent_cc.SettingsChanged) as stop:
        agent_cc.snapshot_settings(*args)
    text = str(stop.value)
    for suffix in OAUTH_SUFFIXES:
        assert str(stand_in_home / f".claude{suffix}.json") in text
    for part in ("not in the run's settings snapshot", "SSSF version", "watches more files",
                 str(stored), "git status --ignored", str(stand_in_home / ".claude.json"),
                 str(stand_in_home / ".claude" / ".config.json")):
        assert part in text


def _checklist_paths(folder):
    return [str(folder / name) for name in (".claude.json", ".claude-staging-oauth.json",
                                            ".claude-local-oauth.json", ".claude-custom-oauth.json",
                                            ".config.json")]


def test_the_host_checklist_names_the_global_configs_in_the_plans_folder(tmp_path, monkeypatch):
    from adw_modules import sandbox
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    tree = _tree(tmp_path)
    args = ("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    agent_cc.snapshot_settings(*args)
    next((tmp_path / "settings-watch").rglob("t1.json")).write_text("not json")
    agent_cc._SNAPSHOTS.clear()
    with pytest.raises(agent_cc.SettingsChanged, match="is unreadable") as stop:
        agent_cc.snapshot_settings(*args)
    for path in _checklist_paths(cfg):
        assert path in str(stop.value)


def test_the_between_calls_checklist_names_the_global_configs_in_the_plans_folder(tmp_path, fake, monkeypatch):
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    tree = _tree(tmp_path)
    _agent_writes(monkeypatch, tree / ".claude" / "settings.json", "{}")
    _call(tmp_path, fake, cwd=str(tree))
    monkeypatch.delenv("FAKE_CC_WRITE")
    with pytest.raises(agent_cc.SettingsChanged, match="since the run's first snapshot") as stop:
        _call(tmp_path, fake, cwd=str(tree))
    for path in _checklist_paths(cfg):
        assert path in str(stop.value)


def test_an_unplanned_path_stop_gives_every_cause(tmp_path, fake, monkeypatch):
    from adw_modules import sandbox
    agent_cc.snapshot_settings("t1", str(tmp_path), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    other = tmp_path / "other"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    monkeypatch.setattr(agent_cc, "child_env", lambda *a, **k: {"CLAUDE_CONFIG_DIR": str(other)})
    fake(FIXTURES / "cc_turn1.jsonl")
    with pytest.raises(agent_cc.SettingsChanged) as stop:
        agent_cc.run(request(tmp_path, adw_id="t1"))
    text = str(stop.value)
    assert text.startswith(f"the user settings {other / 'settings.json'} ")
    for part in ("is not in the run's settings snapshot", "the agent's environment", "the main checkout",
                 "SSSF version"):
        assert part in text


def test_a_vm_relaunch_stop_keeps_the_vm_checklist(tmp_path, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    _snapshot_after_setup(tmp_path, vm, clone, None)
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    data = json.loads(stored.read_text())
    gone = f"{clone}/.claude/settings.local.json"
    del data["paths"][gone]
    stored.write_text(json.dumps(data))
    agent_cc._SNAPSHOTS.clear()
    with pytest.raises(agent_cc.SettingsChanged) as stop:
        _snapshot_after_setup(tmp_path, vm, clone, None)
    text = str(stop.value)
    assert gone in text and "run branch's commits" in text
    assert "git status --ignored" not in text and "oauth" not in text


@pytest.mark.parametrize("suffix", OAUTH_SUFFIXES)
def test_an_oauth_global_config_env_stops_the_run_in_a_vm(tmp_path, fake, monkeypatch, suffix):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    agent_cc.snapshot_settings("t1", str(clone), None, LocalGuard(mode="none"), str(tmp_path), vm)
    _call(tmp_path, fake, cwd=str(clone))
    (vm.home / f".claude{suffix}.json").write_text('{"env": {"A": "1"}}')
    with pytest.raises(agent_cc.SettingsChanged) as stop:
        _call(tmp_path, fake, cwd=str(clone))
    assert f"~/.claude{suffix}.json (in the VM)" in str(stop.value)
    assert len(fake.log()) == 1


@pytest.mark.parametrize("suffix", OAUTH_SUFFIXES)
def test_a_setup_write_to_a_vm_oauth_config_stops_the_launch(tmp_path, monkeypatch, suffix):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    before = agent_cc.read_vm_home(str(clone), vm)
    (vm.home / f".claude{suffix}.json").write_text('{"env": {"A": "1"}}')
    with pytest.raises(agent_cc.SettingsChanged, match="while worktree_setup ran"):
        _snapshot_after_setup(tmp_path, vm, clone, before)
    assert not (tmp_path / "argv.jsonl").exists()
    assert not (tmp_path / "settings-watch").exists()


@pytest.mark.parametrize("suffix", OAUTH_SUFFIXES)
def test_an_oauth_global_config_env_stops_the_run_under_agentsh(tmp_path, fake, monkeypatch, suffix):
    guard = _agentsh(monkeypatch)
    folder = tmp_path / "sessions" / "t1" / "claude-config"
    _two_calls_stop(tmp_path, fake, monkeypatch, folder / f".claude{suffix}.json",
                    '{"env": {"A": "1"}}', local_guard=guard)


@pytest.mark.parametrize("suffix", OAUTH_SUFFIXES)
def test_an_oauth_global_config_env_stops_the_run_under_a_set_config_dir(tmp_path, fake, monkeypatch, suffix):
    cfg = tmp_path / "cfg"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    _two_calls_stop(tmp_path, fake, monkeypatch, cfg / f".claude{suffix}.json", '{"env": {"A": "1"}}')
    assert fake.log()[0]["dirs"][0] == str(cfg)


@pytest.mark.parametrize("suffix", OAUTH_SUFFIXES)
def test_other_keys_in_an_oauth_global_config_do_not_stop_the_run(tmp_path, fake, stand_in_home, suffix):
    _call(tmp_path, fake)
    watched = agent_cc._SNAPSHOTS["t1"]["paths"]
    for each in OAUTH_SUFFIXES:
        assert str(stand_in_home / f".claude{each}.json") in watched
    (stand_in_home / f".claude{suffix}.json").write_text(json.dumps(
        {"numStartups": 3, "oauthAccount": {"x": 1},
         "projects": {str(tmp_path): {"allowedTools": [], "env": {}}}}))
    _call(tmp_path, fake)
    assert len(fake.log()) == 2


def test_the_first_launchs_snapshot_file_byte_for_byte(tmp_path, stand_in_home):
    import hashlib
    from adw_modules import sandbox
    tree = _tree(tmp_path)
    agent_cc.snapshot_settings("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    empty = "sha256:" + hashlib.sha256(b"{}").hexdigest()
    expected = {f"{tree}/.claude/settings.json": "absent", f"{tree}/.claude/settings.local.json": "absent",
                f"{stand_in_home}/.claude/settings.json": "absent",
                f"{stand_in_home}/.claude.json": empty, f"{stand_in_home}/.claude/.config.json": empty,
                f"{stand_in_home}/.claude-staging-oauth.json": empty,
                f"{stand_in_home}/.claude-local-oauth.json": empty,
                f"{stand_in_home}/.claude-custom-oauth.json": empty}
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    assert stored.read_bytes() == json.dumps({"version": 1, "paths": expected}, indent=1).encode()
    assert stored.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("dotenv", [False, True])
def test_an_empty_config_dir_runs_from_the_home_end_to_end(tmp_path, fake, monkeypatch, stand_in_home, dotenv):
    allowed = _relative_config_dir(monkeypatch, "", dotenv)
    _call(tmp_path, fake, agent_env=allowed)
    _call(tmp_path, fake, agent_env=allowed)
    assert [e["dirs"] for e in fake.log()] == [[None, str(stand_in_home)]] * 2
    target = stand_in_home / ".claude" / "settings.json"
    target.parent.mkdir()
    target.write_text("{}")
    with pytest.raises(agent_cc.SettingsChanged, match=str(target)):
        _call(tmp_path, fake, agent_env=allowed)
    assert len(fake.log()) == 2


def test_an_empty_config_dir_under_agentsh_uses_the_runs_folder(tmp_path, fake, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "")
    guard = _agentsh(monkeypatch)
    folder = tmp_path / "sessions" / "t1" / "claude-config"
    _call(tmp_path, fake, local_guard=guard)
    target = folder / ".claude-custom-oauth.json"
    _agent_writes(monkeypatch, target, '{"env": {"A": "1"}}')
    _call(tmp_path, fake, local_guard=guard)
    monkeypatch.delenv("FAKE_CC_WRITE")
    with pytest.raises(agent_cc.SettingsChanged, match=str(target)):
        _call(tmp_path, fake, local_guard=guard)
    assert [e["dirs"][0] for e in fake.log()] == [str(folder)] * 2


def test_a_vm_relaunch_with_an_unchanged_home_does_not_stop(tmp_path, fake, monkeypatch):
    vm, clone = _vm_with_clone(tmp_path, monkeypatch)
    _snapshot_after_setup(tmp_path, vm, clone, agent_cc.read_vm_home(str(clone), vm))
    _call(tmp_path, fake, cwd=str(clone))
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    was = (stored.read_bytes(), stored.stat().st_mtime_ns)
    agent_cc._SNAPSHOTS.clear()
    (tmp_path / "vmhome2").mkdir()
    vm2 = StandInVm(tmp_path / "vmhome2")
    monkeypatch.setattr(agent_cc.sandbox, "current", lambda: vm2)
    _snapshot_after_setup(tmp_path, vm2, clone, agent_cc.read_vm_home(str(clone), vm2))
    _call(tmp_path, fake, cwd=str(clone))
    assert len(fake.log()) == 2
    assert (stored.read_bytes(), stored.stat().st_mtime_ns) == was


def test_a_clean_host_relaunch_does_not_stop(tmp_path, fake):
    from adw_modules import sandbox
    tree = _tree(tmp_path)
    args = ("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)
    agent_cc.snapshot_settings(*args)
    stored = next((tmp_path / "settings-watch").rglob("t1.json"))
    was = (stored.read_bytes(), stored.stat().st_mtime_ns)
    agent_cc._SNAPSHOTS.clear()
    agent_cc.snapshot_settings(*args)
    _call(tmp_path, fake, cwd=str(tree))
    assert len(fake.log()) == 1
    assert (stored.read_bytes(), stored.stat().st_mtime_ns) == was


def test_a_leftover_stop_out_of_wait_comes_out_of_run_on_a_clean_call(tmp_path, fake, monkeypatch):
    """The sweep's LeftoverSurvived is raised by process.wait() after a call that ended cleanly;
    run() lets it out, so the phase and the run stop (agents.py re-raises every exception)."""
    from adw_modules import agentsh_guard, sandbox_remote
    fake(FIXTURES / "cc_turn1.jsonl")
    real = agentsh_guard.start

    def start(*args, **kwargs):
        process = real(*args, **kwargs)
        wait = process.wait

        def stopped():
            wait()
            raise getattr(sandbox_remote, "LeftoverSurvived", RuntimeError)("pid 7 (sleep) was left alive")
        process.wait = stopped
        return process
    monkeypatch.setattr(agentsh_guard, "start", start)
    with pytest.raises(getattr(sandbox_remote, "LeftoverSurvived", RuntimeError), match="pid 7"):
        agent_cc.run(request(tmp_path))
