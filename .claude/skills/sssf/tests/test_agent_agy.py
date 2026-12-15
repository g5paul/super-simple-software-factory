"""The agy driver, against a fake `agy acp` (tests/fixtures/fake_agy.py).

The config is the one SSSF ships (templates/sssf.config.yaml), with the builder switched to agy. The fake
is copied to the pinned binary's path and its checksum is pinned, so the real binary check runs. A test
whose fake runs the relay connects to a Unix socket, which agentsh refuses: those are `host_only`, the
end-to-end stop-rule and binding rows among them. Each has a twin that needs no relay (a skip_hook step or
`_Call` on a stand-in server), which runs anywhere, as do the permission requests. The pairing and binding rules are also tested
directly on `_Call` with a stand-in server, which needs no socket.

A stop record read late (when agy's output ends, or after the prompt's answer) still stops the run: two
tests through the relay are `host_only`, four twins add the record by calling the server's own answer()
and run anywhere.

The fake reports a call in_progress before it runs the relay, as real agy does, so the driver waits for the
hook's verdict (agent_agy.VERDICT_WAIT, six seconds' worth: agy_hook.GIVE_UP_SECONDS + 1, under the hook's
timeout). The tests that expect a miss patch the wait down to MISS_WAIT. A call bound to a deny has a
deadline too: it must be reported failed within the wait, or the driver stops agy (AgyDeniedCallNotEnded).
The frozen-relay tests (the fake's `frozen_relay`) patch the three constants down together (short_clock);
one B1 test runs at the real ones. The stalled-judge test runs the judge on a test thread through the
server's `answer()`, at the short clock.
The tests of the stop-rule search after a deny (run 76284b5c) call the forwarder directly, or add the denied line through the server's `answer()` while the fake is silent.

The flood test (run 91601db7) keeps the judge busy from sixteen test threads through the server's `answer()`, and leaves a permission request open with the fake's `ask_open` step.

No test runs a program named gh, and none reaches Google.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_agy.py
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import platform
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))
sys.path.insert(0, str(SKILL / "tests"))

from test_rules import starter_push_rule
from adw_modules import (account, agent_agy, agents, agentsh_guard, agy_guard, agy_hook, guard_run, rules,
                         secret_files, silence)
from adw_modules.data_types import AgentRequest, LocalGuard

SHIPPED = SKILL / "templates" / "sssf.config.yaml"
FAKE = SKILL / "tests" / "fixtures" / "fake_agy.py"
SESSION = "sess-fake-1"
MISS_WAIT = 0.2
REAL_WAIT = agent_agy.VERDICT_WAIT      # read at import, before the autouse fixture patches it
FOUR = {"GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"}


class World:
    def __init__(self, monkeypatch):
        self.base = Path(tempfile.mkdtemp(prefix="ag-", dir="/tmp"))
        self.home = self.base / "h"
        self.home.mkdir()
        self.root = self.base / "repo"
        self.root.mkdir()
        self.data = self.base / "data"
        (self.data / "sessions").mkdir(parents=True)
        self.monkeypatch = monkeypatch
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.setenv("FAKE_AGY_LOG", str(self.base / "fake.log"))
        monkeypatch.setenv("FAKE_AGY_SCENARIO", str(self.base / "scenario.json"))
        self.starts: list[dict] = []
        self.pids: list[int] = []
        self.events: list[dict] = []
        self.install()
        cfg = agents.load_config(str(SHIPPED))
        builder = next(a for a in cfg.agents if a.name == "builder")
        self.cfg = cfg
        self.agent = builder.model_copy(update={"coding_agent": "agy", "model": "gemini-4-neon",
                                                "thinking": "high", "writes": ["src/"], "tools": None,
                                                "harness_engineering": [], "max_call_cost": None})
        self.files = [str(self.root / ".env")]
        self.shell = secret_files.shell_rule(self.files)
        self.repo_rule = rules.AgentRule(rule="no force removal", on_match="refuse", forbid=[r"\brm\s+-rf\b"])
        self.stop_rule = rules.AgentRule(rule="no deploys", forbid=[r"\bdeploy\b"])
        real_start = agentsh_guard.start

        def stand_in(tree, harness, cmd, *, cwd, env, guard, tally=None, on_event=None, stdin=False):
            self.starts.append({"harness": harness, "cmd": cmd, "env": env, "stdin": stdin, "guard": guard})
            return guard_run.LOCAL.start(cmd, cwd=cwd, env=env, stdin=stdin)

        monkeypatch.setattr(agentsh_guard, "start", stand_in)
        self.real_start = real_start

    @property
    def binary(self) -> Path:
        return Path(agy_guard.binary_path())

    def install(self) -> None:
        self.binary.parent.mkdir(parents=True)
        shutil.copy(FAKE, self.binary)
        self.binary.chmod(0o755)
        self.monkeypatch.setattr(agy_guard, "AGY_SHA256", hashlib.sha256(FAKE.read_bytes()).hexdigest())
        sign_in = Path(agy_guard.sign_in_path(agy_guard.profile()))
        sign_in.parent.mkdir(parents=True)
        sign_in.write_text("")

    def scenario(self, turn, **extra) -> None:
        body = {"hook": agy_guard.hook_path(), "calls": agy_guard.calls_root(), "turn": turn, **extra}
        (self.base / "scenario.json").write_text(json.dumps(body))

    def request(self, enforced=None, **over) -> AgentRequest:
        enforced = enforced if enforced is not None else [self.shell, self.repo_rule, self.stop_rule]
        self.enforced = enforced
        self.tally = rules.RefusalTally()
        fields = dict(prompt="do it", system_prompt="be careful", agent_name="builder", adw_id="adw1",
                      model="gemini-4-neon", thinking="high", session_id="s1",
                      session_dir=str(self.data / "sessions" / "adw1" / "builder" / "agy_sessions"),
                      raw_output_path=str(self.data / "sessions" / "adw1" / "builder" / "raw_output.jsonl"),
                      data_root=str(self.data), cwd=str(self.root),
                      refuse_rules=rules.refusing(enforced, builtin=self.shell), secret_files=self.files,
                      local_guard=LocalGuard(mode="agentsh", root=str(self.root)), refusal_tally=self.tally,
                      agent=self.agent, cfg=self.cfg, stop_rules=rules.stopping(enforced))
        fields.update(over)
        return AgentRequest(**fields)

    def forwarder(self):
        self.traced: list[tuple[str, dict]] = []
        tracer = SimpleNamespace(event=lambda record: self.traced.append((record.name, record.payload)))
        run = SimpleNamespace(adw_id="adw1", tracer=tracer, console=SimpleNamespace(advise=lambda text: None))
        return agents._event_forwarder(run, SimpleNamespace(phase_id="p1"), "builder", agent_agy, self.enforced,
                                       uncounted=(self.shell,), tally=self.tally)

    def run(self, forward: bool = False, **over):
        request = self.request(**over)
        on_event = self.forwarder() if forward else self.events.append
        try:
            return agent_agy.run(request, on_event=on_event, on_spawn=self.pids.append)
        finally:
            self.check_gone()

    def check_gone(self) -> None:
        assert not os.path.exists(os.path.join(agy_guard.calls_root(), SESSION)), "the call folder is left"
        for pid in self.pids:
            with pytest.raises(ProcessLookupError):
                os.kill(pid, 0)

    def log(self) -> list[dict]:
        path = self.base / "fake.log"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def refused(self) -> list[dict]:
        return [payload for name, payload in self.traced if name == "rule_refused"]

    def close(self) -> None:
        shutil.rmtree(self.base, ignore_errors=True)


@pytest.fixture(autouse=True)
def short_verdict_wait(request, monkeypatch):
    """Tests that expect no verdict wait MISS_WAIT, not six seconds. A host_only test's fake runs the
    real relay, so it keeps the real wait unless it patches its own."""
    if request.node.get_closest_marker("host_only") is None:
        monkeypatch.setattr(agent_agy, "VERDICT_WAIT", MISS_WAIT)


@pytest.fixture
def world(monkeypatch):
    made = World(monkeypatch)
    yield made
    made.close()


def cmd(text, **flags):
    return {"tool": {"name": "run_command", "args": {"CommandLine": text}, "skip_hook": True, **flags}}


STOP_ONLY = [rules.AgentRule(rule="no deploys", forbid=[r"\bdeploy\b"])]
COMMANDS = ["deploy prod", "bash -c 'deploy prod'", "cat <<EOF | bash\ndeploy prod\nEOF"]


def end(**kw):
    return {"end": kw}


# ── a good turn ──────────────────────────────────────────────────────────────

def test_a_turn_gives_text_tokens_context_and_session_id(world):
    world.scenario([{"thought": "hm"}, {"text": "hello "}, {"text": "world"},
                    {"usage_update": {"used": 1200, "size": 1000000}},
                    end(usage={"inputTokens": 10, "outputTokens": 5, "cachedReadTokens": 3,
                               "cachedWriteTokens": 2, "thoughtTokens": 4, "totalTokens": 20})])
    result = world.run()
    assert result.text == "hello world" and result.tokens == 20 and result.cost == 0
    assert result.cost_reported and result.models == ["gemini-4-neon"]
    assert (result.context_tokens, result.context_window) == (1200, 1000000)
    assert result.session_id == SESSION
    usage = result.usage
    assert (usage.input_tokens, usage.output_tokens, usage.cache_read_tokens, usage.cache_write_tokens,
            usage.reasoning_tokens, usage.total_tokens) == (10, 5, 3, 2, 4, 20)


def test_total_is_the_sum_of_four_when_absent(world):
    world.scenario([end(usage={"inputTokens": 10, "outputTokens": 5, "cachedReadTokens": 3, "cachedWriteTokens": 2})])
    assert world.run().tokens == 20


def test_the_prompt_has_the_system_prompt_block_first(world):
    world.scenario([])
    world.run()
    prompt = next(m for m in world.log() if m.get("method") == "session/prompt")
    assert prompt["params"]["sessionId"] == SESSION
    assert prompt["params"]["prompt"] == [{"type": "text", "text": "# System prompt\n\nbe careful"},
                                          {"type": "text", "text": "do it"}]


def test_the_set_calls_name_the_model_and_level(world):
    world.scenario([])
    world.run()
    sets = [m["params"] for m in world.log() if m.get("method") == agent_agy.SET_OPTION]
    assert sets == [{"sessionId": SESSION, "configId": "model", "value": "gemini-4-neon"},
                    {"sessionId": SESSION, "configId": "thought_level", "value": "high"}]
    assert not any(m.get("method", "").startswith(("fs/", "terminal/")) for m in world.log())


def test_a_model_the_session_does_not_offer(world):
    world.scenario([], models=["other-model"])
    with pytest.raises(RuntimeError, match="other-model"):
        world.run()


def test_a_level_the_session_does_not_offer(world):
    world.scenario([], levels=["low", "high"])
    with pytest.raises(RuntimeError, match=r"\['low', 'high'\]"):
        world.run(thinking="max")


def test_a_level_agy_has_no_name_for(world):
    world.scenario([])
    with pytest.raises(RuntimeError, match="not one of agy's levels"):
        world.run(thinking="minimal")
    assert not world.starts


def test_the_command(world):
    world.scenario([])
    world.run()
    (start,) = world.starts
    assert start["harness"] == "agy" and start["stdin"] is True
    assert start["cmd"][:3] == [agy_guard.binary_path(), "acp", "--disable-telemetry"]
    assert start["cmd"][3] == "--log-file" and start["cmd"][4].endswith("agy_sessions/agy.log")


def test_the_environment(world, monkeypatch):
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS",
                "CLAUDE_CODE_OAUTH_TOKEN", "XDG_CONFIG_HOME", "GOOGLE_NAME"):
        monkeypatch.setenv(key, "secret")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(world.base / "gitconfig"))
    (world.base / "gitconfig").write_text("[user]\n\tname = Ada\n\temail = ada@example.com\n")
    world.scenario([], log_env=True)
    world.run(agent_env=["GOOGLE_NAME", "ANTHROPIC_API_KEY"])
    env = next(m["env"] for m in world.log() if "env" in m)
    assert env["HOME"] == agy_guard.profile()
    assert env["AGY_CLI_DISABLE_AUTO_UPDATE"] == "true" and env["AGY_ACP_FORCE_FILE_STORAGE"] == "1"
    assert FOUR <= set(env) and env["GIT_AUTHOR_NAME"] == "Ada" and env["GIT_COMMITTER_EMAIL"] == "ada@example.com"
    assert not [k for k in env if k.startswith(agent_agy.KEY_PREFIXES)]
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env and "XDG_CONFIG_HOME" not in env


# ── before the start ─────────────────────────────────────────────────────────

def test_no_binary(world):
    world.binary.unlink()
    with pytest.raises(agent_agy.AgyNotInstalled, match="run `just agy-install`"):
        world.run()
    assert not world.starts


def test_a_binary_with_the_wrong_checksum(world):
    world.binary.write_bytes(b"#!/bin/sh\n")
    with pytest.raises(agent_agy.AgyNotInstalled, match="just agy-install"):
        world.run()
    assert not world.starts


def test_a_link_in_place_of_the_binary(world):
    real = world.base / "real"
    shutil.copy(FAKE, real)
    world.binary.unlink()
    world.binary.symlink_to(real)
    with pytest.raises(agent_agy.AgyNotInstalled):
        world.run()


def test_no_sign_in_file(world):
    Path(agy_guard.sign_in_path(agy_guard.profile())).unlink()
    with pytest.raises(agent_agy.AgyNotSignedIn, match="run `just agy-login`"):
        world.run()
    assert not world.starts


def test_the_sign_in_file_is_never_opened(world):
    path = Path(agy_guard.sign_in_path(agy_guard.profile()))
    path.chmod(0o000)
    world.scenario([])
    world.run()
    assert len(world.starts) == 1


def test_a_guard_with_mode_none(world):
    world.scenario([])
    with pytest.raises(agent_agy.AgyRefused, match="agentsh"):
        world.run(local_guard=LocalGuard(mode="none"))
    with pytest.raises(agent_agy.AgyRefused):
        world.run(local_guard=None)
    assert not world.starts


def test_a_tree_that_is_not_local(world, monkeypatch):
    world.scenario([])
    monkeypatch.setattr(guard_run, "current", lambda: object())
    with pytest.raises(agent_agy.AgyRefused):
        world.run()
    assert not world.starts


def test_the_refusals_are_agentsh_refusals_so_the_run_ends_plainly():
    for error in (agent_agy.AgyNotInstalled, agent_agy.AgyNotSignedIn, agent_agy.AgyHookMissed,
                  agent_agy.AgyDeniedCallRan, agent_agy.AgyDeniedCallNotEnded):
        assert issubclass(error, agentsh_guard.AgentshRefused)
    assert issubclass(agent_agy.AgyQuotaStop, account.RateLimitStop)


def test_authenticate_errors(world):
    world.scenario([], auth_error="unauthenticated: the token was refused")
    with pytest.raises(agent_agy.AgyNotSignedIn, match="just agy-login"):
        world.run()


def test_a_start_failure_at_authenticate_is_not_a_lapsed_sign_in(world):
    world.scenario([], auth_error={"code": -32603, "message": (
        "Failed to start Antigravity: language server failed to start: open "
        "/home/u/.sssf/agy/.gemini/antigravity-cli/installation_id: permission denied")})
    with pytest.raises(Exception) as caught:
        world.run()
    assert not isinstance(caught.value, agent_agy.AgyNotSignedIn)
    assert "installation_id: permission denied" in str(caught.value)
    assert "agy-login" not in str(caught.value)


def test_authenticate_that_never_answers(world, monkeypatch):
    monkeypatch.setattr(agent_agy, "AUTH_SECONDS", 1)
    world.scenario([], auth_silent=True)
    with pytest.raises(agent_agy.AgyNotSignedIn):
        world.run()


# ── endings ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("where", ["rpc", "result"])
def test_quota(world, where):
    world.scenario([{"text": "partial"}, end(stop="refusal", error="RESOURCE_EXHAUSTED (code 429): resets at 9",
                                              error_in=where)])
    with pytest.raises(agent_agy.AgyQuotaStop, match="resets at 9") as caught:
        world.run()
    assert isinstance(caught.value, account.RateLimitStop)
    assert len(world.starts) == 1


def test_a_refusal_that_reads_as_a_lapsed_sign_in(world):
    world.scenario([end(stop="refusal", error="401 UNAUTHENTICATED", error_in="rpc")])
    with pytest.raises(agent_agy.AgyNotSignedIn):
        world.run()


def test_any_other_error(world):
    world.scenario([end(stop="refusal", error="the model fell over", error_in="rpc")])
    with pytest.raises(RuntimeError, match="the model fell over"):
        world.run()


def test_a_client_method_sssf_does_not_serve(world):
    world.scenario([{"client_request": "fs/read_text_file"}, {"text": "done"}])
    assert world.run().text == "done"
    answer = next(m for m in world.log() if m.get("error"))
    assert answer["error"]["code"] == -32601 and "fs/read_text_file" in answer["error"]["message"]


def test_the_fake_goes_silent(world):
    world.scenario([{"silent": 60}])
    with pytest.raises(silence.SilentStop):
        world.run(max_silence_seconds=1)


# ── permission requests, which need no relay ─────────────────────────────────

def test_a_permission_request_the_judge_allows_then_a_missing_verdict(world):
    world.scenario([cmd("echo hi", report=["pending", "in_progress", "completed"])])
    with pytest.raises(agent_agy.AgyHookMissed, match="run_command"):
        world.run()
    answers = [m for m in world.log() if m.get("result", {}).get("outcome")]
    assert answers[0]["result"]["outcome"] == {"outcome": "selected", "optionId": "allow"}


def test_a_permission_request_the_judge_rejects_counts_once(world):
    # skip_hook leaves no hook record, so these steps report `pending` only: a `failed` report would need
    # one. The hook-path twins below (host_only) are the real shape.
    world.scenario([cmd("rm -rf build", report=["pending"])])
    world.run(forward=True)
    answers = [m for m in world.log() if m.get("result", {}).get("outcome")]
    assert answers[0]["result"]["outcome"]["optionId"] == "deny"
    assert world.tally.total == 1
    (refused,) = world.refused()
    assert refused["refusals"] == 1 and refused["rule"] and refused["tool"] == "run_command"


def test_three_rejects_stop_the_run(world):
    world.scenario([cmd(f"rm -rf {n}", report=["pending"]) for n in "abc"] + [{"text": "never"}])
    with pytest.raises(rules.RuleBreach) as caught:
        world.run(forward=True)
    assert caught.value.refusals == 3 and not caught.value.builtin
    assert caught.value.partial is not None


def test_three_lines_over_the_cap_stop_the_run(world):
    world.scenario([cmd("echo " + c * agy_guard.MAX_COMMAND, report=["pending"]) for c in "abc"]
                   + [{"text": "never"}])
    with pytest.raises(rules.RuleBreach) as caught:
        world.run(forward=True)
    assert caught.value.refusals == 3 and not caught.value.builtin
    answers = [m for m in world.log() if m.get("result", {}).get("outcome")]
    assert len(answers) == 3
    assert all(m["result"]["outcome"]["optionId"] == "deny" for m in answers)


def test_a_secret_file_command_is_traced_and_not_counted(world):
    world.scenario([cmd("cat .env", report=["pending"]) for _ in range(4)] + [{"text": "ok"}])
    result = world.run(forward=True)
    assert result.text == "ok" and world.tally.total == 0
    assert len(world.refused()) == 4 and all(r["refusals"] == 0 for r in world.refused())


# ── what the relay does, so host only ────────────────────────────────────────

def hooked(name, args, **flags):
    return {"tool": {"name": name, "args": args, **flags}}


@pytest.mark.host_only
def test_an_allowed_call_is_announced_and_its_result_traced(world):
    world.scenario([hooked("run_command", {"CommandLine": "echo hi"}), {"text": "done"}])
    result = world.run(forward=True)
    assert result.text == "done"
    names = [name for name, _ in world.traced]
    assert names == ["run_command: echo hi"] and not world.refused()


@pytest.mark.host_only
def test_a_hook_deny_counts_once(world):
    world.scenario([hooked("run_command", {"CommandLine": "rm -rf x"})])
    world.run(forward=True)
    assert world.tally.total == 1 and len(world.refused()) == 1


@pytest.mark.host_only
def test_three_hook_denies_stop_the_run(world):
    world.scenario([hooked("run_command", {"CommandLine": f"rm -rf {n}"}) for n in "abc"])
    with pytest.raises(rules.RuleBreach) as caught:
        world.run(forward=True)
    assert caught.value.refusals == 3


@pytest.mark.host_only
def test_a_secret_read_is_traced_and_not_counted(world):
    world.scenario([hooked("read_file", {"Path": ".env"})])
    world.run(forward=True)
    assert world.tally.total == 0 and len(world.refused()) == 1


@pytest.mark.host_only
def test_a_denied_call_reported_completed(world):
    world.scenario([hooked("run_command", {"CommandLine": "rm -rf x"}, report_completed_anyway=True)])
    with pytest.raises(agent_agy.AgyDeniedCallRan):
        world.run()


@pytest.mark.host_only
def test_an_allowed_command_a_forbid_rule_matches(world):
    world.scenario([hooked("run_command", {"CommandLine": "make deploy"})])
    with pytest.raises(rules.RuleBreach, match="no deploys"):
        world.run(forward=True)


# ── the pairing and binding rules, on a stand-in server ──────────────────────

class Stub:
    def __init__(self):
        self.items: list[agy_guard.Record] = []

    def records(self):
        return list(self.items)


def rec(source, name, args, allow=True, reason="", builtin=False, stop=None, conversation_id=""):
    return agy_guard.Record(source, conversation_id, name, args, allow, reason, builtin, stop)


def talk():
    sent = []
    call = agent_agy._Call.__new__(agent_agy._Call)
    call.server, call.on_event, call.result = Stub(), sent.append, SimpleNamespace()
    call.request = SimpleNamespace(agent_name="builder")
    call.records, call.bound, call.unmatched, call.tools = [], set(), [], {}
    call.read_at = time.monotonic()
    call.lock = threading.Lock()
    call.deadlines = {}
    call.deny_expired = None
    call.stopped = stopped = []
    call.process = SimpleNamespace(stop_tree=lambda: stopped.append(1))
    return call, sent


def test_a_hook_deny_followed_by_a_reject_for_the_same_call_is_counted_once():
    call, sent = talk()
    call.server.items = [rec("hook", "run_command", {"CommandLine": "x"}, False, "no"),
                         rec("permission", "execute", {"CommandLine": "x"}, False, "no")]
    call.records_check()
    assert [e["type"] for e in sent] == ["agy_refused"] and sent[0]["counted"] is True


def test_a_reject_for_another_call_is_its_own_refusal():
    call, sent = talk()
    call.server.items = [rec("hook", "run_command", {"CommandLine": "x"}, False, "no"),
                         rec("permission", "execute", {"CommandLine": "y"}, False, "no", builtin=True)]
    call.records_check()
    assert [e["counted"] for e in sent] == [True, False]


def test_a_record_binds_to_one_call():
    call, sent = talk()
    call.server.items = [rec("hook", "run_command", {"CommandLine": "x"})]
    for call_id in ("a", "b"):
        update = {"toolCallId": call_id, "title": "run_command", "rawInput": {"CommandLine": "x"},
                  "status": "in_progress"}
        if call_id == "a":
            call._tool(update)
        else:
            with pytest.raises(agent_agy.AgyHookMissed, match="run_command"):
                call._tool(update)
    assert [e["type"] for e in sent] == ["agy_tool_call"]


def test_a_pending_call_needs_no_record_and_a_failed_one_the_judge_denied_is_traced_refused():
    call, sent = talk()
    call.server.items = [rec("hook", "run_command", {"CommandLine": "x"}, False, "no")]
    call._tool({"toolCallId": "a", "title": "run_command", "rawInput": {"CommandLine": "x"}, "status": "pending"})
    assert sent == []
    call._tool({"toolCallId": "a", "status": "failed", "rawOutput": "no"})
    assert [e["type"] for e in sent] == ["agy_refused", "agy_tool_result"]
    assert sent[1]["refused"] is True


def test_a_failed_call_with_no_record_stops_the_run():
    call, sent = talk()
    call._tool({"toolCallId": "a", "title": "run_command", "rawInput": {"CommandLine": "x"}, "status": "pending"})
    with pytest.raises(agent_agy.AgyHookMissed, match="failed"):
        call._tool({"toolCallId": "a", "status": "failed", "rawOutput": "no"})
    assert sent == []


def test_a_call_with_different_args_is_not_bound():
    call, _ = talk()
    call.server.items = [rec("hook", "run_command", {"CommandLine": "x"})]
    with pytest.raises(agent_agy.AgyHookMissed):
        call._tool({"toolCallId": "a", "title": "run_command", "rawInput": {"CommandLine": "x ; y"},
                    "status": "in_progress"})


def test_a_denied_call_reported_completed_stops():
    call, _ = talk()
    call.server.items = [rec("hook", "run_command", {"CommandLine": "x"}, False, "no")]
    with pytest.raises(agent_agy.AgyDeniedCallRan):
        call._tool({"toolCallId": "a", "title": "run_command", "rawInput": {"CommandLine": "x"},
                    "status": "completed"})


def test_agent_agy_imports_only_guard_modules_and_its_wiring():
    # The import test (test_guard_imports.py) can't list agent_agy until adws/tests/test_guard_paths.py does
    # (an engineer step), so this checks the same rule here.
    import ast
    tree = ast.parse(Path(agent_agy.__file__).read_text())
    found = {n.names[0].name if False else a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)
             and n.level == 1 and n.module is None for a in n.names}
    found |= {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.level == 1 and n.module}
    guard = {"rules", "agentsh_guard", "agy_guard", "agy_hook", "guard_env", "guard_run", "guard_types"}
    assert found <= guard | {"account", "session_files", "silence"}, found


# ── a reported call is bound again when it changes or comes back ─────────────

def upd(call_id, status, name=None, args=None):
    body = {"sessionUpdate": "tool_call_update", "status": status}
    if call_id is not None:
        body["toolCallId"] = call_id
    if name:
        body["name"] = name
    if args is not None:
        body["rawInput"] = args
    return body


README, DOTENV = {"Path": "README.md"}, {"Path": ".env"}


def test_a_bound_call_that_changes_its_args_needs_a_new_record():
    call, sent = talk()
    call.server.items = [rec("hook", "read_file", README)]
    call._update(upd("a", "in_progress", "read_file", README))
    with pytest.raises(agent_agy.AgyHookMissed):
        call._update(upd("a", "completed", "read_file", DOTENV))


def test_a_finished_id_reused_with_new_args_needs_a_new_record():
    call, sent = talk()
    call.server.items = [rec("hook", "read_file", README)]
    call._update(upd("a", "in_progress", "read_file", README))
    call._update(upd("a", "completed"))
    with pytest.raises(agent_agy.AgyHookMissed):
        call._update(upd("a", "in_progress", "read_file", DOTENV))


def test_a_finished_id_reused_with_the_same_args_needs_a_new_record():
    call, sent = talk()
    call.server.items = [rec("hook", "read_file", README)]
    call._update(upd("a", "in_progress", "read_file", README))
    call._update(upd("a", "completed"))
    with pytest.raises(agent_agy.AgyHookMissed):
        call._update(upd("a", "in_progress"))


def test_a_name_change_after_binding_needs_a_new_record():
    call, _ = talk()
    call.server.items = [rec("hook", "read_file", README)]
    call._update(upd("a", "in_progress", "read_file", README))
    with pytest.raises(agent_agy.AgyHookMissed):
        call._update(upd("a", "completed", "search_web", {"query": "x"}))


def test_a_changed_command_is_announced_again_with_its_new_args():
    call, sent = talk()
    ls, live = {"CommandLine": "ls"}, {"CommandLine": "just test live"}
    call.server.items = [rec("hook", "run_command", ls), rec("hook", "run_command", live)]
    call._update(upd("a", "in_progress", "run_command", ls))
    call._update(upd("a", "in_progress", "run_command", live))
    assert [e["args"] for e in sent if e["type"] == "agy_tool_call"] == [ls, live]


def test_a_call_with_no_id_stops_and_an_int_id_is_not_a_str_id():
    call, _ = talk()
    with pytest.raises(agent_agy.AgyHookMissed, match="toolCallId"):
        call._update(upd(None, "in_progress", "read_file", README))
    call.server.items = [rec("hook", "read_file", README)]
    call._update(upd(1, "in_progress", "read_file", README))
    with pytest.raises(agent_agy.AgyHookMissed):
        call._update(upd("1", "in_progress", "read_file", DOTENV))


def test_a_stop_rule_stops_the_run_even_on_a_refused_command(world):
    world.scenario([cmd("cat .env; make deploy", report=[]), {"text": "never"}])
    with pytest.raises(rules.RuleBreach, match="no deploys") as caught:
        world.run(forward=True)
    assert caught.value.refusals == 1 and "Nothing refused ran" in str(caught.value)
    assert world.tally.total == 0 and world.refused() == []


# ── a stop rule's match is denied before it runs, and the driver stops the run ──

def only_breach(world, scenario, **over):
    world.scenario(scenario)
    with pytest.raises(rules.RuleBreach) as caught:
        world.run(forward=True, enforced=STOP_ONLY, **over)
    stop = caught.value
    assert stop.rule == "no deploys" and stop.refusals == 1 and stop.partial is not None
    assert world.tally.total == 0 and world.refused() == []
    return stop


@pytest.mark.parametrize("command", COMMANDS)
def test_a_stop_rule_match_is_rejected_and_stops_the_run_whatever_agy_reports(world, command):
    stop = only_breach(world, [cmd(command, report=[]), {"text": "never"}])
    answers = [m for m in world.log() if m.get("result", {}).get("outcome")]
    assert answers[0]["result"]["outcome"]["optionId"] == "deny"
    assert "Nothing refused ran" in str(stop)


@pytest.mark.parametrize("report", [["pending"], ["failed"], ["pending", "failed"]])
def test_a_stop_rule_match_stops_the_run_for_each_reported_shape(world, report):
    only_breach(world, [cmd("deploy prod", report=report), {"text": "never"}])


@pytest.mark.parametrize("report", [["pending", "failed"], ["failed"], ["completed"]])
def test_a_read_reported_with_no_hook_verdict_stops_the_run(world, report):
    world.scenario([{"tool": {"name": "read_file", "args": {"Path": "README.md"}, "skip_hook": True,
                              "report": report}}])
    with pytest.raises(agent_agy.AgyHookMissed):
        world.run()


def test_a_request_with_no_stop_rules_is_refused(world):
    world.scenario([])
    with pytest.raises(agent_agy.AgyRefused, match="stop rules"):
        world.run(stop_rules=None)


# ── the same on the judge's own records, with no socket ──────────────────────

def test_a_hook_stop_record_from_a_subagent_stops_the_run_and_sends_nothing():
    rule = STOP_ONLY[0]
    call, sent = talk()
    call.server.items = [rec("hook", "run_command", {"CommandLine": "deploy prod"}, False, "no",
                             stop=(rule, r"\bdeploy\b"), conversation_id="sub-1")]
    with pytest.raises(rules.RuleBreach) as caught:
        call.records_check()
    assert caught.value.refusals == 1 and caught.value.rule == "no deploys" and sent == []
    call.records_check()            # the record isn't read again
    assert sent == []


def test_a_permission_stop_record_stops_the_run_and_sends_nothing():
    rule = STOP_ONLY[0]
    call, sent = talk()
    call.server.items = [rec("permission", "execute", {"CommandLine": "deploy prod"}, False, "no",
                             stop=(rule, r"\bdeploy\b"))]
    with pytest.raises(rules.RuleBreach) as caught:
        call.records_check()
    assert caught.value.refusals == 1 and sent == []


def test_a_stop_record_is_raised_once_and_not_read_again():
    rule = STOP_ONLY[0]
    call, sent = talk()
    line = {"CommandLine": "deploy prod"}
    call.server.items = [rec("hook", "run_command", line, False, "no", stop=(rule, "p"))]
    with pytest.raises(rules.RuleBreach):
        call.records_check()
    call.records_check()
    call.server.items.append(rec("permission", "execute", line, False, "no", stop=(rule, "p")))
    with pytest.raises(rules.RuleBreach):
        call.records_check()
    call.records_check()
    assert sent == []


def finished_call():
    call, sent = talk()
    call.server.items = [rec("hook", "read_file", README)]
    call._update(upd("a", "in_progress", "read_file", README))
    call._update(upd("a", "completed"))
    return call, sent


def test_a_finished_call_reported_completed_again_needs_a_second_record():
    call, sent = finished_call()
    with pytest.raises(agent_agy.AgyHookMissed):
        call._update(upd("a", "completed", "read_file", README))


def test_a_finished_call_reported_completed_again_binds_to_a_second_record():
    call, sent = finished_call()
    call.server.items.append(rec("hook", "read_file", README))
    call._update(upd("a", "completed", "read_file", README))
    assert [e["type"] for e in sent].count("agy_tool_call") == 2


@pytest.mark.parametrize("again", [[("failed", None)], [("pending", None), ("in_progress", None)],
                                   [("completed", "search_web")]])
def test_a_finished_call_reported_again_needs_a_record_at_the_first_status_that_needs_one(again):
    call, _ = finished_call()
    with pytest.raises(agent_agy.AgyHookMissed):
        for status, name in again:
            call._update(upd("a", status, name, {"query": "x"} if name else None))


def test_a_status_less_update_to_a_finished_call_changes_nothing():
    call, sent = finished_call()
    before = len(sent)
    call._update({"sessionUpdate": "tool_call_update", "toolCallId": "a", "rawInput": DOTENV, "title": "other"})
    assert len(sent) == before
    (stored,) = call.tools.values()
    assert stored["args"] == README and stored["name"] == "read_file"


def test_a_call_reported_only_failed_with_an_allow_record_is_announced_then_resulted():
    call, sent = talk()
    call.server.items = [rec("hook", "read_file", README)]
    call._update(upd("a", "failed", "read_file", README))
    assert [e["type"] for e in sent] == ["agy_tool_call", "agy_tool_result"]


def test_the_judge_and_the_server_stop_a_subagents_command_without_a_socket(world):
    rules_ = agy_guard.CallRules(agent=world.agent, cfg=world.cfg, root=str(world.root), tools=None,
                                 refuse_rules=[], secret_files=[], stop_rules=STOP_ONLY)
    server = agy_guard.HookServer(agy_guard.calls_root(), SESSION, rules_)
    line = {"CommandLine": "deploy prod"}
    payload = {"conversationId": "sub-1", "rootConversationId": SESSION, "cwd": str(world.root),
               "hookEventName": "PreToolUse", "toolCall": {"name": "run_command", "args": line}}
    assert json.loads(server.answer(json.dumps(payload).encode()))["decision"] == "deny"
    option = server.permission({"toolCall": {"kind": "execute", "rawInput": line},
                                "options": [{"optionId": "allow", "kind": "allow_once", "name": "Allow"},
                                            {"optionId": "deny", "kind": "reject_once", "name": "Deny"}]})
    assert option == "deny"
    call, sent = talk()
    call.server = server
    with pytest.raises(rules.RuleBreach) as caught:
        call.records_check()
    assert caught.value.refusals == 1 and sent == []


# ── a stop rule through the relay, so host only ──────────────────────────────

def reply_denies(world) -> None:
    replies = [m["hook_reply"] for m in world.log() if "hook_reply" in m]
    assert replies and all(r["decision"] == "deny" for r in replies)


@pytest.mark.host_only
@pytest.mark.parametrize("command", COMMANDS)
def test_a_subagents_stop_rule_match_stops_the_run(world, command):
    stop = only_breach(world, [hooked("run_command", {"CommandLine": command}, subagent=True,
                                      ask_after_deny=True), {"text": "never"}])
    reply_denies(world)
    answers = [m for m in world.log() if m.get("result", {}).get("outcome")]
    assert answers[0]["result"]["outcome"]["optionId"] == "deny"
    assert "no deploys" in str(stop)


@pytest.mark.host_only
def test_a_subagents_stop_rule_match_with_nothing_after_the_hook(world):
    only_breach(world, [hooked("run_command", {"CommandLine": "deploy prod"}, subagent=True)])


@pytest.mark.host_only
@pytest.mark.parametrize("report", [["pending", "failed"], ["failed"], ["pending"], []])
def test_a_parents_stop_rule_match_stops_the_run_whatever_agy_reports(world, report):
    only_breach(world, [hooked("run_command", {"CommandLine": "deploy prod"}, report=report)])
    reply_denies(world)


@pytest.mark.host_only
def test_a_parents_stop_rule_match_reported_running_stops_the_run(world):
    only_breach(world, [hooked("run_command", {"CommandLine": "deploy prod"},
                               report=["pending", "in_progress", "completed"])])


@pytest.mark.host_only
def test_the_forwarders_check_is_the_backstop_when_the_request_has_no_stop_rules(world):
    world.scenario([hooked("run_command", {"CommandLine": "deploy prod"},
                           report=["pending", "in_progress", "completed"])])
    with pytest.raises(rules.RuleBreach) as caught:
        world.run(forward=True, enforced=STOP_ONLY, stop_rules=[])
    assert caught.value.refusals == 0 and "may have run" in str(caught.value)


@pytest.mark.host_only
def test_a_call_reported_completed_twice_with_one_record_stops_the_run(world, monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", MISS_WAIT)
    world.scenario([hooked("run_command", {"CommandLine": "echo hi"},
                           report=["pending", "in_progress", "completed", "completed"])])
    with pytest.raises(agent_agy.AgyHookMissed):
        world.run()


# ── a stop record read late ──────────────────────────────────────────────────
# The record sits in the server when agy's output ends, or lands after the prompt's answer. The run
# must still stop. Through the relay the cases are host_only; the twins add the record by calling the
# server's own answer(), with the bytes a relay would send, and run anywhere.

def subagent_payload(world, command):
    return json.dumps({"conversationId": SESSION + "-sub", "rootConversationId": SESSION, "cwd": str(world.root),
                       "hookEventName": "PreToolUse",
                       "toolCall": {"name": "run_command", "args": {"CommandLine": command}}}).encode()


def parent_payload(world, command):
    return json.dumps({"conversationId": SESSION, "rootConversationId": SESSION, "cwd": str(world.root),
                       "hookEventName": "PreToolUse",
                       "toolCall": {"name": "run_command", "args": {"CommandLine": command}}}).encode()


def keep_servers(world, monkeypatch, on_close=None):
    """Patch HookServer with a subclass that keeps each instance; on_close(server) runs before the real close."""
    kept = []
    real = agy_guard.HookServer

    class Kept(real):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            kept.append(self)

        def close(self):
            if on_close is not None and not self._closed:
                on_close(self)
            super().close()

    monkeypatch.setattr(agy_guard, "HookServer", Kept)
    return kept


def answer_later(world, monkeypatch, payload: bytes, after: float):
    """Patch HookServer with a subclass whose start() also arms a timer that calls answer(payload):
    the record a relay would make, added `after` seconds into the call, with no socket."""
    real = agy_guard.HookServer
    timers = []

    class Later(real):
        def start(self):
            result = super().start()
            timer = threading.Timer(after, lambda: self.answer(payload))
            timer.daemon = True
            timers.append(timer)
            timer.start()
            return result

    monkeypatch.setattr(agy_guard, "HookServer", Later)
    return timers


def judge_once_reported(world, kept, payload: bytes, tool: str):
    """Start a thread that waits until the driver has written a line naming `tool` to the raw output,
    then calls the server's own answer(payload): the judge on its own thread, as a relay's connection
    runs it, started while that tool's call is in progress. No socket."""
    raw = world.data / "sessions" / "adw1" / "builder" / "raw_output.jsonl"

    def work():
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if kept and raw.exists() and tool in raw.read_text():
                kept[0].answer(payload)
                return
            time.sleep(0.01)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    return thread


@pytest.mark.host_only
def test_a_stop_record_held_when_agys_output_ends_stops_the_run(world):
    stop = only_breach(world, [hooked("run_command", {"CommandLine": "deploy prod"}, subagent=True), {"die": True}])
    assert stop.refusals == 1


@pytest.mark.host_only
def test_a_stop_record_after_the_prompts_answer_stops_the_run(world):
    only_breach(world, [end(after=[{"silent": 0.3}, hooked("run_command", {"CommandLine": "deploy prod"},
                                                           subagent=True)])])


def test_a_stop_record_held_when_output_ends_stops_the_run_without_a_socket(world, monkeypatch):
    import threading
    import time
    kept = keep_servers(world, monkeypatch)
    world.scenario([{"silent": 1}, {"die": True}])

    def add_late():
        deadline = time.time() + 20
        while time.time() < deadline:
            if kept and any(m.get("method") == "session/prompt" for m in world.log()):
                kept[0].answer(subagent_payload(world, "deploy prod"))
                return
            time.sleep(0.02)

    thread = threading.Thread(target=add_late, daemon=True)
    thread.start()
    with pytest.raises(rules.RuleBreach) as caught:
        world.run(forward=True, enforced=STOP_ONLY)
    thread.join(5)
    assert caught.value.rule == "no deploys" and caught.value.refusals == 1 and caught.value.partial is not None


def test_a_stop_record_added_before_the_server_closes_stops_the_run(world, monkeypatch):
    keep_servers(world, monkeypatch, lambda server: server.answer(subagent_payload(world, "deploy prod")))
    world.scenario([end()])
    with pytest.raises(rules.RuleBreach) as caught:
        world.run(forward=True, enforced=STOP_ONLY)
    assert caught.value.rule == "no deploys" and caught.value.partial is not None
    assert "This stop replaced" not in str(caught.value)


def test_a_late_stop_names_the_hook_miss_it_replaced(world, monkeypatch):
    keep_servers(world, monkeypatch, lambda server: server.answer(subagent_payload(world, "deploy prod")))
    world.scenario([{"tool": {"name": "run_command", "args": {"CommandLine": "echo hi"}, "skip_hook": True}}])
    with pytest.raises(rules.RuleBreach) as caught:
        world.run(forward=True, enforced=STOP_ONLY)
    assert isinstance(caught.value.__cause__, agent_agy.AgyHookMissed)
    assert "This stop replaced AgyHookMissed" in str(caught.value) and caught.value.rule == "no deploys"


def test_a_stop_held_when_output_ends_names_the_failure_it_replaced(world, monkeypatch):
    import threading
    import time
    kept = keep_servers(world, monkeypatch)
    world.scenario([{"silent": 1}, {"die": True}])

    def add_late():
        deadline = time.time() + 20
        while time.time() < deadline:
            if kept and any(m.get("method") == "session/prompt" for m in world.log()):
                kept[0].answer(subagent_payload(world, "deploy prod"))
                return
            time.sleep(0.02)

    thread = threading.Thread(target=add_late, daemon=True)
    thread.start()
    with pytest.raises(rules.RuleBreach) as caught:
        world.run(forward=True, enforced=STOP_ONLY)
    thread.join(5)
    assert "This stop replaced RuntimeError" in str(caught.value)
    assert isinstance(caught.value.__cause__, RuntimeError)


def test_a_refuse_record_read_late_is_sent_and_counted(world, monkeypatch):
    keep_servers(world, monkeypatch, lambda server: server.answer(parent_payload(world, "rm -rf x")))
    world.scenario([end()])
    world.run(forward=True)
    assert len(world.refused()) == 1 and world.tally.total == 1


def test_a_stop_record_read_late_wins_over_an_ordinary_error(world, monkeypatch):
    keep_servers(world, monkeypatch, lambda server: server.answer(subagent_payload(world, "deploy prod")))
    world.scenario([end(error="boom")])
    with pytest.raises(rules.RuleBreach) as caught:
        world.run(forward=True, enforced=STOP_ONLY)
    assert isinstance(caught.value.__cause__, RuntimeError) and "boom" in str(caught.value.__cause__)


# ── the wait for the hook's verdict ──────────────────────────────────────────
# Real agy reports a call in_progress about 20 ms before it runs the hook, so _bind waits for the record.

def later(delay, fn):
    timer = threading.Timer(delay, fn)
    timer.daemon = True
    timer.start()
    return timer


def run_command(command):
    return {"CommandLine": command}


def test_a_call_in_progress_waits_for_its_record(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 10)
    call, sent = talk()
    timer = later(0.1, lambda: call.server.items.append(rec("hook", "run_command", run_command("x"))))
    call._tool(upd("a", "in_progress", "run_command", run_command("x")))
    timer.join()
    assert call.bound == {0}
    assert [m["type"] for m in sent] == ["agy_tool_call"]
    call._tool(upd("a", "completed"))
    results = [m for m in sent if m["type"] == "agy_tool_result"]
    assert len(results) == 1 and results[0]["refused"] is False


def test_two_calls_in_progress_each_bind_their_own_record(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 10)
    call, sent = talk()
    timers = [later(0.1, lambda: call.server.items.append(rec("hook", "run_command", run_command("b")))),
              later(0.2, lambda: call.server.items.append(rec("hook", "run_command", run_command("a"))))]
    call._tool(upd("a", "in_progress", "run_command", run_command("a")))
    call._tool(upd("b", "in_progress", "run_command", run_command("b")))
    for timer in timers:
        timer.join()
    assert call.bound == {0, 1}
    assert call.tools["str:a"]["record"].args == run_command("a")
    assert call.tools["str:b"]["record"].args == run_command("b")


def test_a_finished_call_waits_for_its_record(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 10)
    call, sent = talk()
    timer = later(0.1, lambda: call.server.items.append(rec("hook", "run_command", run_command("x"))))
    call._tool(upd("a", "completed", "run_command", run_command("x")))
    timer.join()
    assert [m["type"] for m in sent] == ["agy_tool_call", "agy_tool_result"]


def test_a_denied_record_that_arrives_late_still_stops_a_completed_call(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 10)
    call, sent = talk()
    timer = later(0.1, lambda: call.server.items.append(
        rec("hook", "run_command", run_command("x"), allow=False, reason="no")))
    with pytest.raises(agent_agy.AgyDeniedCallRan):
        call._tool(upd("a", "completed", "run_command", run_command("x")))
    timer.join()


@pytest.mark.parametrize("status", ["in_progress", "completed", "failed"])
def test_a_miss_is_raised_after_the_wait_not_before(monkeypatch, status):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    call, _ = talk()
    start = call.read_at = time.monotonic()
    with pytest.raises(agent_agy.AgyHookMissed):
        call._tool(upd("a", status, "run_command", run_command("x")))
    assert 0.3 <= time.monotonic() - start < 3


def test_a_stop_record_ends_the_wait_at_once(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 10)
    call, sent = talk()
    rule = rules.AgentRule(rule="no deploys", forbid=[r"\bdeploy\b"])
    timer = later(0.1, lambda: call.server.items.append(
        rec("hook", "run_command", run_command("deploy prod"), allow=False, stop=(rule, r"\bdeploy\b"))))
    start = time.monotonic()
    with pytest.raises(rules.RuleBreach):
        call._tool(upd("a", "in_progress", "run_command", run_command("echo hi")))
    timer.join()
    assert time.monotonic() - start < 3
    assert not [m for m in sent if m["type"] == "agy_refused"]


def test_a_record_with_other_args_does_not_end_the_wait(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    call, _ = talk()
    timer = later(0.1, lambda: call.server.items.append(rec("hook", "run_command", run_command("other"))))
    start = call.read_at = time.monotonic()
    with pytest.raises(agent_agy.AgyHookMissed):
        call._tool(upd("a", "in_progress", "run_command", run_command("x")))
    timer.join()
    assert time.monotonic() - start >= 0.3
    assert call.bound == set()


def statuses(world, tid="tool-1"):
    """The statuses the fake reported for one call, from the raw output, in order, with the first's kind."""
    lines = [json.loads(line) for line in (world.data / "sessions" / "adw1" / "builder" / "raw_output.jsonl").read_text().splitlines()]
    found = []
    for line in lines:
        update = (line.get("params") or {}).get("update") or {}
        if update.get("toolCallId") == tid and "status" in update:
            found.append((update["sessionUpdate"], update["status"]))
    return found


def test_an_allowed_command_reported_in_progress_first_completes(world, monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 10)
    timers = answer_later(world, monkeypatch, parent_payload(world, "echo hi"), 0.3)
    world.scenario([cmd("echo hi"), {"text": "done"}])
    result = world.run(forward=True)
    assert result.text == "done"
    assert any("run_command: echo hi" in name for name, _ in world.traced), world.traced
    assert world.refused() == []
    found = statuses(world)
    assert found[0] == ("tool_call", "in_progress")
    assert [status for _, status in found] == ["in_progress", "pending", "in_progress", "completed"]


def test_an_allowed_command_runs_against_real_agys_options(world, monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 10)
    answer_later(world, monkeypatch, parent_payload(world, "echo hi"), 0.3)
    world.scenario([cmd("echo hi"), {"text": "done"}])
    assert world.run().text == "done"
    answers = [m for m in world.log() if m.get("result", {}).get("outcome")]
    assert answers[0]["result"]["outcome"] == {"outcome": "selected", "optionId": "allow"}
    (result,) = [e for e in world.events if e.get("type") == "agy_tool_result"]
    assert result["isError"] is False and result["refused"] is False and result["text"] == "ok"


def test_a_skip_hook_step_misses_after_the_wait(world, monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.5)
    world.scenario([cmd("echo hi")])
    start = time.monotonic()
    with pytest.raises(agent_agy.AgyHookMissed, match="run_command") as caught:
        world.run()
    assert time.monotonic() - start >= 0.5
    assert "in_progress" in str(caught.value)
    assert not [m for m in world.log() if m.get("result", {}).get("outcome")]


def test_a_relay_delayed_past_the_wait_misses(world, monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    world.scenario([hooked("run_command", {"CommandLine": "echo hi"}, hook_delay=5)])
    with pytest.raises(agent_agy.AgyHookMissed):
        world.run()
    assert not [m for m in world.log() if "hook_reply" in m]


@pytest.mark.host_only
def test_an_allowed_command_completes_with_the_hook_after_in_progress(world):
    world.scenario([hooked("run_command", {"CommandLine": "echo hi"}), {"text": "done"}])
    result = world.run()
    assert result.text == "done"
    assert [e["type"] for e in world.events if e["type"] in ("agy_tool_call", "agy_tool_result")] == \
        ["agy_tool_call", "agy_tool_result"]
    replies = [m["hook_reply"] for m in world.log() if "hook_reply" in m]
    assert len(replies) == 1 and replies[0]["decision"] == "allow"
    assert [status for _, status in statuses(world)] == ["in_progress", "pending", "in_progress", "completed"]


@pytest.mark.host_only
def test_the_same_with_a_relay_half_a_second_late(world):
    world.scenario([hooked("run_command", {"CommandLine": "echo hi"}, hook_delay=0.5), {"text": "done"}])
    result = world.run()
    assert result.text == "done"
    replies = [m["hook_reply"] for m in world.log() if "hook_reply" in m]
    assert len(replies) == 1 and replies[0]["decision"] == "allow"
    assert [status for _, status in statuses(world)] == ["in_progress", "pending", "in_progress", "completed"]


@pytest.mark.host_only
def test_two_calls_in_one_turn_bind_their_own_records(world):
    world.scenario([hooked("run_command", {"CommandLine": "echo one"}),
                    hooked("run_command", {"CommandLine": "echo two"}), {"text": "done"}])
    world.run()
    calls = [e for e in world.events if e["type"] == "agy_tool_call"]
    results = [e for e in world.events if e["type"] == "agy_tool_result"]
    assert [c["args"]["CommandLine"] for c in calls] == ["echo one", "echo two"]
    assert len(results) == 2 and not any(r["refused"] for r in results)


@pytest.mark.host_only
def test_a_denied_call_reported_in_progress_first_is_refused_once(world):
    world.scenario([hooked("run_command", {"CommandLine": "rm -rf x"}), {"text": "done"}])
    world.run(forward=True)
    assert world.tally.total == 1
    assert len(world.refused()) == 1
    assert [status for _, status in statuses(world)] == ["in_progress", "failed"]


# ── a frozen relay: stop agy before it gives up on the hook ──────────────────
# agy runs a call once its hook has run for agy_hook.HOOK_TIMEOUT. The fake's `frozen_relay` plays that.

URL = {"Url": "https://example.com/"}


def url_payload(world):
    """The hook input for read_url, which the judge always denies."""
    return json.dumps({"conversationId": SESSION, "rootConversationId": SESSION, "cwd": str(world.root),
                       "hookEventName": "PreToolUse", "toolCall": {"name": "read_url", "args": URL}}).encode()


def frozen(world, seconds, **flags):
    return {"tool": {"name": "read_url", "args": URL, "frozen_relay": seconds,
                     "marker": str(world.base / "ran.txt"), **flags}}


def ran(world) -> str:
    path = world.base / "ran.txt"
    return path.read_text() if path.exists() else ""


@pytest.fixture
def short_clock(monkeypatch):
    """The three constants patched down together, in order: GIVE_UP < VERDICT_WAIT < HOOK_TIMEOUT."""
    monkeypatch.setattr(agy_hook, "GIVE_UP_SECONDS", 0.3)
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.5)
    monkeypatch.setattr(agy_hook, "HOOK_TIMEOUT", 3)
    return 3


def test_b1_a_relay_frozen_before_the_judge_stops_before_agy_gives_up(world, monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", REAL_WAIT)
    assert REAL_WAIT == agy_hook.GIVE_UP_SECONDS + 1 < agy_hook.HOOK_TIMEOUT
    world.scenario([frozen(world, agy_hook.HOOK_TIMEOUT), {"text": "never"}])
    start = time.monotonic()
    with pytest.raises(agent_agy.AgyHookMissed):
        world.run()
    assert time.monotonic() - start < agy_hook.HOOK_TIMEOUT
    assert ran(world) == ""


def test_a_command_that_stalls_the_judge_does_not_let_a_frozen_relays_read_run(world, monkeypatch, short_clock):
    line = "git" + " --a" * 24 + " x"
    kept = keep_servers(world, monkeypatch)
    thread = judge_once_reported(world, kept, parent_payload(world, line), "read_url")
    world.scenario([frozen(world, agy_hook.HOOK_TIMEOUT), {"text": "never"}])
    start = time.monotonic()
    with pytest.raises(agent_agy.AgyRefused):
        world.run(enforced=[world.shell, starter_push_rule()])
    elapsed = time.monotonic() - start
    assert ran(world) == ""
    assert elapsed < 3
    thread.join(60)
    assert not thread.is_alive()


# ── the stop-rule search after a deny (run 76284b5c) ──

LONG = ("git -c " * 14043)[:98303] + "x"      # 98,302 characters: the bypass review's line


def push_stop():
    """The documented push pattern as a stop rule: the template's rule without `on_match: refuse`."""
    return rules.AgentRule(rule="Never run `git push`.", forbid=list(starter_push_rule().forbid))


def refused_event(line, reason="denied", counted=True):
    return {"type": "agy_refused", "tool": "run_command", "args": {"CommandLine": line},
            "reason": reason, "counted": counted}


def push_forwarder(world):
    world.request(enforced=[world.shell, push_stop()])     # sets world.enforced and world.tally
    return world.forwarder()


def test_refused_does_not_search_a_line_over_the_cap(world):
    forward = push_forwarder(world)
    start = time.monotonic()
    forward(refused_event(LONG, agy_guard._too_long().reason))
    assert time.monotonic() - start < 2
    assert world.tally.total == 1
    (row,) = world.refused()
    assert row["refusals"] == 1 and row["over_cap"] is True and row["tool"] == "run_command"
    assert "longer than SSSF judges" in row["rule"]
    assert len(row["command"]) < 300


@pytest.mark.parametrize("line", ["git push", "cd app && git push", "echo hi; git push origin main",
                                  "echo hi\ngit push", "cat <<EOF | bash\ngit push\nEOF"])
def test_refused_still_stops_on_a_stop_rule_match_under_the_cap(world, line):
    forward = push_forwarder(world)
    with pytest.raises(rules.RuleBreach):
        forward(refused_event(line))
    assert world.tally.total == 0
    assert world.refused() == []


def test_the_search_stops_exactly_at_the_cap(world):
    line = "git push " + "a" * (agy_guard.MAX_COMMAND - 9)
    assert len(line) == agy_guard.MAX_COMMAND
    forward = push_forwarder(world)
    with pytest.raises(rules.RuleBreach):
        forward(refused_event(line))
    forward = push_forwarder(world)
    forward(refused_event(line + "a"))
    assert world.tally.total == 1
    (row,) = world.refused()
    assert row["over_cap"] is True


def test_a_row_for_a_line_under_the_cap_has_no_over_cap_key(world):
    forward = push_forwarder(world)
    forward(refused_event("echo hi"))
    (row,) = world.refused()
    assert "over_cap" not in row


def test_three_refused_lines_over_the_cap_stop_the_run(world):
    forward = push_forwarder(world)
    lines = ["echo " + c * agy_guard.MAX_COMMAND for c in "abc"]
    forward(refused_event(lines[0]))
    forward(refused_event(lines[1]))
    with pytest.raises(rules.RuleBreach) as caught:
        forward(refused_event(lines[2]))
    assert caught.value.refusals == 3 and not caught.value.builtin


def test_an_uncounted_refusal_over_the_cap_is_traced_and_not_counted(world):
    forward = push_forwarder(world)
    start = time.monotonic()
    for _ in range(4):
        forward(refused_event(LONG, counted=False))
    assert time.monotonic() - start < 2
    assert world.tally.total == 0
    rows = world.refused()
    assert len(rows) == 4
    assert all(r["refusals"] == 0 and r["over_cap"] is True for r in rows)


def test_a_long_denied_line_does_not_let_a_frozen_relays_read_run(world, monkeypatch, short_clock):
    kept = keep_servers(world, monkeypatch)
    thread = judge_once_reported(world, kept, parent_payload(world, LONG), "started")
    world.scenario([{"text": "started"}, {"silent": 0.5}, frozen(world, agy_hook.HOOK_TIMEOUT), {"text": "never"}])
    with pytest.raises(agent_agy.AgyHookMissed, match="read_url"):
        world.run(forward=True, enforced=[world.shell, push_stop()])
    thread.join(5)
    assert not thread.is_alive()
    assert ran(world) == ""
    assert world.tally.total == 1
    (row,) = world.refused()
    assert row["over_cap"] is True and row["tool"] == "run_command"


def test_the_same_with_a_deny_already_recorded_for_the_read(world, monkeypatch, short_clock):
    answer_later(world, monkeypatch, url_payload(world), 0)
    kept = keep_servers(world, monkeypatch)
    thread = judge_once_reported(world, kept, parent_payload(world, LONG), "started")
    world.scenario([{"text": "started"}, {"silent": 0.5}, frozen(world, agy_hook.HOOK_TIMEOUT), {"text": "never"}])
    with pytest.raises(agent_agy.AgyDeniedCallNotEnded, match="read_url"):
        world.run(forward=True, enforced=[world.shell, push_stop()])
    thread.join(5)
    assert not thread.is_alive()
    assert ran(world) == ""
    assert world.tally.total == 2
    rows = [r for r in world.refused() if r.get("over_cap")]
    assert len(rows) == 1


@pytest.mark.host_only
def test_through_the_relay_a_long_denied_line_does_not_let_a_frozen_relays_read_run(world, short_clock):
    world.scenario([hooked("run_command", {"CommandLine": LONG}), frozen(world, agy_hook.HOOK_TIMEOUT),
                    {"text": "never"}])
    with pytest.raises(agent_agy.AgyHookMissed):
        world.run(forward=True, enforced=[world.shell, push_stop()])
    assert ran(world) == ""
    assert any(r.get("over_cap") for r in world.refused())


def test_b2_a_deny_recorded_then_a_frozen_relay_stops_the_run(world, monkeypatch, short_clock):
    answer_later(world, monkeypatch, url_payload(world), 0)
    world.scenario([frozen(world, 3), {"text": "never"}])
    start = time.monotonic()
    with pytest.raises(agent_agy.AgyDeniedCallNotEnded, match="read_url") as caught:
        world.run()
    assert "may run" in str(caught.value)
    assert time.monotonic() - start < 3
    assert ran(world) == ""


def test_b2_the_same_reported_failed_stops_the_run(world, monkeypatch, short_clock):
    answer_later(world, monkeypatch, url_payload(world), 0)
    world.scenario([frozen(world, 3, status_after_run="failed"), {"text": "never"}])
    start = time.monotonic()
    with pytest.raises(agent_agy.AgyDeniedCallNotEnded, match="read_url") as caught:
        world.run()
    assert "may run" in str(caught.value)
    assert time.monotonic() - start < 3
    assert ran(world) == ""


@pytest.mark.host_only
@pytest.mark.parametrize("after", ["completed", "failed"])
def test_b2_through_the_relay_a_frozen_relay_stops_the_run(world, short_clock, after):
    world.scenario([frozen(world, 3, relay_records_first=True, status_after_run=after), {"text": "never"}])
    start = time.monotonic()
    with pytest.raises(agent_agy.AgyRefused):
        world.run()
    assert time.monotonic() - start < 3
    assert ran(world) == ""
    replies = [m["hook_reply"] for m in world.log() if "hook_reply" in m]
    assert len(replies) == 1 and replies[0]["decision"] == "deny"


def test_a_call_queued_behind_a_slow_verdict_is_timed_from_its_arrival(world, monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 1.0)
    first = json.dumps({"conversationId": SESSION, "rootConversationId": SESSION, "cwd": str(world.root),
                        "hookEventName": "PreToolUse",
                        "toolCall": {"name": "read_file", "args": {"Path": "README.md"}}}).encode()
    answer_later(world, monkeypatch, first, 0.8)
    # read_file asks for nothing, so the fake goes on to the next step while the driver waits for the record.
    world.scenario([{"tool": {"name": "read_file", "args": {"Path": "README.md"}, "skip_hook": True,
                              "report": ["in_progress"]}},
                    frozen(world, 1.6), {"text": "never"}])
    with pytest.raises(agent_agy.AgyHookMissed, match="read_url"):
        world.run()
    assert ran(world) == ""


def test_a_wait_counts_from_the_lines_arrival(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    call, _ = talk()
    call.read_at = time.monotonic() - 10
    start = time.monotonic()
    with pytest.raises(agent_agy.AgyHookMissed):
        call._tool(upd("a", "in_progress", "run_command", run_command("x")))
    assert time.monotonic() - start < 0.2
    call, _ = talk()
    call.read_at = time.monotonic() - 10
    call.server.items = [rec("hook", "run_command", run_command("x"), False, "no")]
    call._tool(upd("a", "in_progress", "run_command", run_command("x")))
    deadline = time.monotonic() + 0.5
    while not call.stopped and time.monotonic() < deadline:
        time.sleep(0.01)
    assert call.stopped == [1]
    call.cancel_deadlines()


def denied(call, name="x"):
    call.server.items.append(rec("hook", "run_command", run_command(name), False, "no"))


def test_a_denied_call_left_in_progress_stops_the_tree(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    call, _ = talk()
    denied(call)
    call._tool(upd("a", "in_progress", "run_command", run_command("x")))
    time.sleep(1)
    assert call.stopped == [1]
    assert call.deny_expired[0] == "run_command"
    error = call.deny_error()
    assert isinstance(error, agent_agy.AgyRefused)
    assert all(text in str(error) for text in ("run_command", "CommandLine", "denied", "may run"))
    call.cancel_deadlines()


def test_a_denied_call_reported_failed_in_time_cancels_the_deadline(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    call, sent = talk()
    denied(call)
    call._tool(upd("a", "in_progress", "run_command", run_command("x")))
    call._tool(upd("a", "failed"))
    time.sleep(0.7)
    assert call.stopped == [] and call.deadlines == {}
    assert [e["type"] for e in sent] == ["agy_refused", "agy_tool_result"] and sent[1]["refused"] is True
    call.cancel_deadlines()


def test_cancel_deadlines_stops_every_pending_one(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    call, _ = talk()
    denied(call, "x")
    denied(call, "y")
    call._tool(upd("a", "in_progress", "run_command", run_command("x")))
    call._tool(upd("b", "in_progress", "run_command", run_command("y")))
    assert len(call.deadlines) == 2
    call.cancel_deadlines()
    time.sleep(0.7)
    assert call.stopped == [] and call.deadlines == {}


def test_a_denied_call_that_changes_its_args_keeps_its_deadline(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    call, _ = talk()
    denied(call, "x")
    call.server.items.append(rec("hook", "run_command", run_command("y")))
    call._tool(upd("a", "in_progress", "run_command", run_command("x")))
    call._tool(upd("a", "in_progress", "run_command", run_command("y")))
    call._tool(upd("a", "failed"))
    time.sleep(1)
    assert call.stopped == [1]
    call.cancel_deadlines()


def test_an_allowed_call_has_no_deadline(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    call, _ = talk()
    call.server.items = [rec("hook", "run_command", run_command("x"))]
    call._tool(upd("a", "in_progress", "run_command", run_command("x")))
    assert call.deadlines == {}


def test_the_message_cuts_the_arguments_to_200_characters():
    call, _ = talk()
    call.deny_expired = ("run_command", {"CommandLine": "x" * 1000}, "no" * 500)
    assert len(str(call.deny_error())) < 700


def test_a_denied_call_reported_completed_still_raises_denied_call_ran(monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    call, _ = talk()
    denied(call)
    call._tool(upd("a", "in_progress", "run_command", run_command("x")))
    with pytest.raises(agent_agy.AgyDeniedCallRan):
        call._tool(upd("a", "completed"))
    call.cancel_deadlines()


def test_an_ordinary_deny_reported_failed_does_not_trip_the_deadline(world, monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.3)
    answer_later(world, monkeypatch, url_payload(world), 0)
    world.scenario([{"tool": {"name": "read_url", "args": URL, "skip_hook": True,
                              "report": ["in_progress", "failed"]}},
                    {"silent": 0.8}, {"text": "done"}])
    assert world.run().text == "done"
    assert len([e for e in world.events if e["type"] == "agy_refused"]) == 1
    results = [e for e in world.events if e["type"] == "agy_tool_result"]
    assert len(results) == 1 and results[0]["refused"] is True


def test_a_denied_call_still_open_when_the_turn_ends_stops_the_run(world, monkeypatch, short_clock):
    answer_later(world, monkeypatch, url_payload(world), 0)
    world.scenario([{"tool": {"name": "read_url", "args": URL, "skip_hook": True, "report": ["in_progress"]}},
                    end(after=[{"silent": 2}])])
    start = time.monotonic()
    with pytest.raises(agent_agy.AgyDeniedCallNotEnded):
        world.run()
    assert time.monotonic() - start < 2


def test_the_module_refuses_to_load_when_the_wait_is_not_under_the_hooks_timeout(monkeypatch):
    monkeypatch.setattr(agy_hook, "HOOK_TIMEOUT", agy_hook.GIVE_UP_SECONDS + 1)
    spec = importlib.util.spec_from_file_location("adw_modules.agent_agy_check", agent_agy.__file__)
    module = importlib.util.module_from_spec(spec)
    with pytest.raises(ImportError, match="VERDICT_WAIT"):
        spec.loader.exec_module(module)


# ── a flood on the judge while a permission request is open (run 91601db7) ──

FLOOD_LINE = "eval 'git" + " -git" * 817 + " '"


def flood(world, kept, count=16):
    """`count` threads that wait for the run's server, then call its answer() with the worst-case line
    until the returned end() is called. end() empties the server's refuse rules in place, so the queued
    judges finish at once, then joins the threads."""
    stop = threading.Event()
    payload = parent_payload(world, FLOOD_LINE)

    def work():
        while not kept and not stop.is_set():
            time.sleep(0.01)
        while not stop.is_set():
            kept[0].answer(payload)

    threads = [threading.Thread(target=work, daemon=True) for _ in range(count)]
    for thread in threads:
        thread.start()

    def end():
        stop.set()
        if kept:
            kept[0].rules.refuse_rules.clear()
        for thread in threads:
            thread.join(30)
        assert not any(thread.is_alive() for thread in threads)

    return end


def test_a_flood_with_a_permission_request_open_does_not_let_a_frozen_relays_read_run(world, monkeypatch, short_clock):
    kept = keep_servers(world, monkeypatch)
    end_flood = flood(world, kept)
    world.scenario([{"silent": 1.5}, {"ask_open": {"CommandLine": "echo hi"}}, frozen(world, 6), {"text": "never"}])
    try:
        with pytest.raises(agent_agy.AgyRefused):
            world.run(enforced=[world.shell, starter_push_rule()])
    finally:
        end_flood()
    assert ran(world) == ""
    asked_ = [r for r in kept[0].records() if r.source == "permission"]
    assert len(asked_) == 1 and asked_[0].args == {"CommandLine": "echo hi"}


def test_queued_busy_rejects_paired_with_uncounted_hook_denies_still_stop_the_run(world, monkeypatch, short_clock):
    """A busy Reject judged nothing, so an earlier hook deny of the same args (an uncounted secret-file
    deny) must not absorb it: three of them stop the run before a frozen relay's read runs."""
    kept = keep_servers(world, monkeypatch)
    payload = parent_payload(world, "cat .env")
    ends = []

    def deny_then_flood():
        while not kept:
            time.sleep(0.01)
        for _ in range(8):                      # the denies are recorded before the flood starts
            kept[0].answer(payload)
        ends.append(flood(world, kept))

    denier = threading.Thread(target=deny_then_flood, daemon=True)
    denier.start()
    world.scenario([{"silent": 1.5}] + [{"ask_open": {"CommandLine": "cat .env"}} for _ in range(8)]
                   + [frozen(world, short_clock), {"text": "never"}])
    try:
        with pytest.raises(rules.RuleBreach) as caught:
            world.run(forward=True, enforced=[world.shell, starter_push_rule()])
        assert caught.value.refusals == 3 and not caught.value.builtin
    finally:
        denier.join(30)
        for end_flood in ends:
            end_flood()
    assert ran(world) == ""


# ── the pin by machine (run da35f082) ────────────────────────────────────────

def test_on_aarch64_the_install_check_uses_the_arm64_sha256(world, monkeypatch):
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    # the world's binary matches AGY_SHA256 only
    with pytest.raises(agent_agy.AgyNotInstalled, match="just agy-install"):
        agent_agy.check_install()
    monkeypatch.setattr(agy_guard, "AGY_SHA256_ARM64", hashlib.sha256(FAKE.read_bytes()).hexdigest())
    monkeypatch.setattr(agy_guard, "AGY_SHA256", "0" * 64)
    agent_agy.check_install()


def test_on_riscv64_the_install_check_refuses(world, monkeypatch):
    monkeypatch.setattr(platform, "machine", lambda: "riscv64")
    with pytest.raises(agent_agy.AgyNotInstalled, match="riscv64"):
        agent_agy.check_install()
