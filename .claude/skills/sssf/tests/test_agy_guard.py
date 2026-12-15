"""The judge for an agy agent's tool calls, its per-call server, and the files agy reads.

The config is the one SSSF ships (templates/sssf.config.yaml). A test that needs a successful
Unix-socket connect is `host_only`: agentsh refuses the connect. Sockets are bound in a short
folder under /tmp, since the socket path limit is 107 bytes.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_guard.py
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import agents, agy_guard, agy_hook, permissions, rules, secret_files, sssf_refuse
from adw_modules.agy_guard import ARGS, WRITE_CONTENT_KEY, WRITE_PATH_KEY, CallRules, HookServer

SHIPPED = SKILL / "templates" / "sssf.config.yaml"
SESSION = "sess-1"


def write_call(path, content=True, **extra):
    args = {WRITE_PATH_KEY: path, **extra}
    if content:
        args[WRITE_CONTENT_KEY] = "x"
    return args


class World:
    def __init__(self, base: Path, tools):
        self.root = (base / "repo").resolve()
        for folder in ("src", ".claude", "adws/adw_modules", ".agents", "docs"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        (self.root / "creds.pem").write_text("SECRET=1")   # agentsh refuses to create a .env, so the .env is only named
        (self.root / "src/a.py").write_text("x = 1")
        (self.root / "docs/note.md").write_text("n")
        (self.root / "src/claude_link").symlink_to(self.root / ".claude")
        (self.root / "src/env_link").symlink_to(self.root / "creds.pem")
        cfg = agents.load_config(str(SHIPPED))
        self.cfg = cfg
        builder = next(a for a in cfg.agents if a.name == "builder")
        self.agent = builder.model_copy(update={"writes": ["src/"], "tools": tools})
        files = [str(self.root / ".env"), str(self.root / "creds.pem")]
        shell = secret_files.shell_rule(files)
        repo_rule = rules.AgentRule(rule="no force removal", on_match="refuse", forbid=[r"\brm\s+-rf\b"])
        self.refuse = rules.refusing([shell, repo_rule], builtin=shell)
        self.rules = CallRules(agent=self.agent, cfg=cfg, root=str(self.root), tools=tools,
                               refuse_rules=self.refuse, secret_files=files)

    def with_tools(self, tools) -> CallRules:
        return CallRules(agent=self.agent.model_copy(update={"tools": tools}), cfg=self.cfg, root=str(self.root),
                         tools=tools, refuse_rules=self.refuse, secret_files=self.rules.secret_files)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path, ["read", "bash", "edit", "write"])


def call(name, **args):
    return {"name": name, "args": args}


def judged(world, name, args, rules_=None):
    return agy_guard.judge({"name": name, "args": args}, rules_ or world.rules)


# ── the judge ────────────────────────────────────────────────────────────────

def test_a_refused_command_gets_the_refusal_texts_own_words(world):
    for command in ("rm -rf build", "cat .env", "cat <<EOF | bash\nrm -rf build\nEOF"):
        verdict = judged(world, "run_command", {"CommandLine": command, "toolSummary": "x"})
        assert not verdict.allow
        assert verdict.reason == sssf_refuse.refusal(command, world.refuse) is not None
        assert verdict.reason.startswith("SSSF refused this")


def test_the_builtin_rule_is_named_as_ssfs_own(world):
    reason = judged(world, "run_command", {"CommandLine": "cat .env"}).reason
    assert "secret-file rule" in reason


def test_an_ordinary_command_is_allowed(world):
    verdict = judged(world, "run_command", {"CommandLine": "ls -la", "WaitMsBeforeAsync": 500, "BypassSandbox": False})
    assert verdict.allow


def test_reading_a_secret_file_is_denied_by_every_spelling(world):
    for path in (".env", str(world.root / ".env"), "src/env_link", "./src/../.env", ".env.local", "creds.pem"):
        verdict = judged(world, "read_file", {"Path": path})
        assert not verdict.allow and verdict.reason.startswith("SSSF refused this read_file call"), path
        assert "secret files" in verdict.reason


def test_reading_an_ordinary_file_is_allowed(world):
    for path in ("src/a.py", str(world.root / "docs/note.md"), ".env.example"):
        assert judged(world, "read_file", {"Path": path, "toolSummary": "s"}).allow, path


@pytest.mark.parametrize("tool", ["write_file", "edit_file"])
def test_a_write_inside_writes_is_allowed_with_or_without_content(world, tool):
    assert judged(world, tool, write_call("src/new.py", content=False)).allow
    assert judged(world, tool, write_call("src/new.py")).allow
    assert judged(world, tool, write_call(str(world.root / "src/a.py"), toolSummary="s")).allow


@pytest.mark.parametrize("tool", ["write_file", "edit_file"])
def test_a_write_outside_writes_is_denied(world, tool):
    for path in ("docs/note.md", "README.md", "../outside.txt", "/etc/passwd", str(world.root / "docs/x")):
        verdict = judged(world, tool, write_call(path))
        assert not verdict.allow, path
        assert verdict.reason.startswith(f"SSSF refused this {tool} call")


@pytest.mark.parametrize("tool", ["write_file", "edit_file"])
def test_factory_files_are_denied_even_for_an_agent_that_may_write_everywhere(world, tool):
    open_agent = world.agent.model_copy(update={"writes": None})
    rules_ = CallRules(agent=open_agent, cfg=world.cfg, root=str(world.root), tools=world.rules.tools,
                       refuse_rules=world.refuse, secret_files=world.rules.secret_files)
    for path in (".agents/hooks.json", "adws/adw_modules/rules.py", ".claude/settings.json"):
        assert not judged(world, tool, write_call(path), rules_).allow, path
        assert not judged(world, tool, write_call(str(world.root / path)), rules_).allow, path
    assert judged(world, tool, write_call("docs/other.md"), rules_).allow


def test_a_write_through_a_symlink_into_a_protected_folder_is_denied(world):
    assert not judged(world, "write_file", write_call("src/claude_link/settings.json")).allow
    open_agent = world.agent.model_copy(update={"writes": None})
    rules_ = CallRules(agent=open_agent, cfg=world.cfg, root=str(world.root), tools=world.rules.tools,
                       refuse_rules=world.refuse, secret_files=world.rules.secret_files)
    assert not judged(world, "write_file", write_call("src/claude_link/settings.json"), rules_).allow


def test_the_root_itself_is_not_writable(world):
    open_agent = world.agent.model_copy(update={"writes": None})
    rules_ = CallRules(agent=open_agent, cfg=world.cfg, root=str(world.root), tools=world.rules.tools,
                       refuse_rules=world.refuse, secret_files=world.rules.secret_files)
    assert not judged(world, "write_file", write_call("."), rules_).allow
    assert not judged(world, "write_file", write_call(str(world.root)), rules_).allow


def test_a_write_verdict_equals_permitted_on_the_relative_spelling(world):
    for path in ("src/a.py", "src/deep/new.py", "docs/note.md", ".claude/x", "adws/adw_modules/rules.py",
                 "../outside", "../../etc/passwd", "src/../docs/y", str(world.root / "src/z"), "/tmp/zzz"):
        absolute = path if os.path.isabs(path) else os.path.join(world.root, path)
        rel = os.path.relpath(os.path.normpath(absolute), world.root)
        expected = permissions.permitted(rel, world.agent, world.cfg)
        assert judged(world, "write_file", write_call(path)).allow == expected, path


def test_call_mcp_tool_is_denied_even_with_no_tools_list(world):
    for tools in (["read"], None):
        verdict = judged(world, "call_mcp_tool", {"x": 1}, world.with_tools(tools))
        assert not verdict.allow and "may not use that tool" in verdict.reason


@pytest.mark.parametrize("name", ["schedule", "generate_image", "manage_task", "made_up", "", "x" * 500])
def test_other_tools_are_denied(world, name):
    verdict = judged(world, name, {}, world.with_tools(None))
    assert not verdict.allow and verdict.reason.startswith("SSSF refused this")
    assert len(verdict.reason) < 600


def test_a_tool_the_roster_leaves_out_is_denied(world):
    rules_ = world.with_tools(["read"])
    assert not judged(world, "run_command", {"CommandLine": "ls"}, rules_).allow
    assert not judged(world, "write_file", write_call("src/a.py"), rules_).allow
    assert judged(world, "read_file", {"Path": "src/a.py"}, rules_).allow


@pytest.mark.parametrize("name,args", [
    ("run_command", {}),
    ("run_command", {"CommandLine": "ls", "Cwd": "/"}),
    ("run_command", {"CommandLine": ["ls"]}),
    ("run_command", {"CommandLine": 5}),
    ("read_file", {"Path": "src/a.py", "Extra": 1}),
    ("read_file", {"Path": ""}),
    ("read_file", {"Path": 3}),
    ("write_file", {WRITE_PATH_KEY: "src/a.py", "TargetFile": "src/a.py"}),
    ("write_file", {WRITE_PATH_KEY: "src/a.py", "OldText": "a"}),
    ("edit_file", {WRITE_PATH_KEY: "src/a.py", "OldText": "a", WRITE_CONTENT_KEY: "b"}),
    ("edit_file", {WRITE_PATH_KEY: "src/a.py", "NewText": "b"}),
    ("write_file", {WRITE_CONTENT_KEY: "x"}),
    ("write_file", {"TargetFile": "src/a.py", WRITE_CONTENT_KEY: "x"}),
    ("write_file", {WRITE_PATH_KEY: ""}),
    ("write_file", {"Path": "src/a.py", "Overwrite": True, "Append": True}),
    ("read_file", {"Path": "src/a.py", "Overwrite": True}),
    ("run_command", {"CommandLine": "ls", "Overwrite": True}),
    ("search_web", {"query": "x", "Extra": 1}),
    ("search_web", {}),
    ("send_message", {"Message": "m"}),
    ("invoke_subagent", {"Prompt": "p", "Cwd": "/"}),
])
def test_an_unknown_shape_is_denied(world, name, args):
    verdict = judged(world, name, args, world.with_tools(None))
    assert not verdict.allow
    assert "doesn't know these arguments" in verdict.reason


def test_args_that_are_not_a_dict_and_a_call_that_is_not_a_dict_are_denied(world):
    for bad in ({"name": "run_command", "args": ["ls"]}, "run_command", None, 5, {"args": {}},
                {"name": 5, "args": {}}, {"name": "run_command"}):
        verdict = agy_guard.judge(bad, world.rules)
        assert not verdict.allow and verdict.reason.startswith("SSSF refused this")


def test_a_path_with_a_nul_is_denied_and_the_judge_never_raises(world):
    assert not judged(world, "read_file", {"Path": "a\x00b"}).allow
    assert not judged(world, "write_file", write_call("src/a\x00b")).allow
    broken = CallRules(agent=None, cfg=None, root=str(world.root), tools=None, refuse_rules=None, secret_files=None)
    assert not agy_guard.judge(call("run_command", CommandLine="ls"), broken).allow


def test_search_web_follows_the_roster(world):
    args = {"query": "q", "toolSummary": "s"}
    assert not judged(world, "search_web", args, world.with_tools(["read", "bash"])).allow
    assert judged(world, "search_web", args, world.with_tools(["read", "WebSearch"])).allow
    assert judged(world, "search_web", args, world.with_tools(None)).allow


def test_url_tools_are_denied_whatever_the_roster_says(world):
    assert "read_url" not in ARGS and "execute_url" not in ARGS
    for name in ("read_url", "execute_url"):
        left_out = judged(world, name, {}, world.with_tools(["read"]))
        assert not left_out.allow and "may not use that tool" in left_out.reason
        for tools in (["read", "WebFetch"], None):
            for args in ({}, {"Url": "https://example.com"}):
                verdict = judged(world, name, args, world.with_tools(tools))
                assert not verdict.allow and "doesn't know these arguments" in verdict.reason, (name, tools, args)


def test_args_is_a_closed_table_of_frozenset_pairs():
    for name, pair in ARGS.items():
        required, optional = pair
        assert isinstance(required, frozenset) and isinstance(optional, frozenset), name
        assert required and not (required & optional)
    assert set(ARGS) >= {"run_command", "read_file", "write_file", "edit_file", "search_web"}
    assert ARGS["write_file"][1] == ARGS["edit_file"][1] == {WRITE_CONTENT_KEY, "Overwrite", "toolSummary"}


def test_always_allowed_tools_need_no_roster_entry(world):
    rules_ = world.with_tools(["read"])
    assert judged(world, "invoke_subagent", {"Prompt": "p", "Role": "r", "TypeName": "t"}, rules_).allow
    assert judged(world, "send_message", {"Message": "m", "Recipient": "r"}, rules_).allow
    assert judged(world, "update_steps", {"steps": []}, rules_).allow


def test_allowed_tools():
    assert agy_guard.allowed_tools(["read"]) == agy_guard.ALWAYS | {"read_file"}
    assert agy_guard.allowed_tools(["grep", "find", "ls", "nonsense", 5]) == agy_guard.ALWAYS
    assert "call_mcp_tool" not in agy_guard.allowed_tools(None)
    assert {"read_url", "execute_url", "search_web", "run_command"} <= agy_guard.allowed_tools(None)


def test_the_module_spells_no_agy_folder_name():
    text = Path(agy_guard.__file__).read_text()
    for literal in (".sssf/agy", ".sssf/agy-calls", ".sssf/agy-bin"):
        assert literal not in text


# ── permission requests ──────────────────────────────────────────────────────

OPTIONS = [{"optionId": "allow", "kind": "allow_once", "name": "Allow"},
           {"optionId": "deny", "kind": "reject_once", "name": "Deny"}]
ALLOW, DENY = "allow", "deny"


def asked(world, kind, raw, options=OPTIONS, rules_=None):
    params = {"toolCall": {"kind": kind, "rawInput": raw, "title": "t"}, "options": options}
    return agy_guard.permission_option(params, rules_ or world.rules)


@pytest.mark.parametrize("kind,name,args", [
    ("execute", "run_command", {"CommandLine": "ls", "toolSummary": "s"}),
    ("execute", "run_command", {"CommandLine": "rm -rf x"}),
    ("execute", "run_command", {"CommandLine": "cat .env"}),
    ("edit", "write_file", None),
    ("edit", "edit_file", None),
    ("read", "read_file", {"Path": ".env"}),
    ("read", "read_file", {"Path": "src/a.py"}),
])
def test_permission_option_follows_the_judge(world, kind, name, args):
    for path in ("src/a.py", "docs/note.md", ".claude/x"):
        raw = args if args is not None else write_call(path)
        option, verdict = asked(world, kind, raw)
        expected = any(judged(world, n, raw).allow for n in agy_guard.KINDS[kind])
        assert verdict.allow == expected
        assert option == (ALLOW if expected else DENY)


def test_permission_option_rejects_what_it_does_not_know(world):
    assert asked(world, "fetch", {"Url": "x"})[0] == DENY
    assert asked(world, "execute", None)[0] == DENY
    assert asked(world, "execute", ["ls"])[0] == DENY
    assert asked(world, "edit", {WRITE_PATH_KEY: "src/a.py", "TargetFile": "src/a.py"})[0] == DENY
    assert asked(world, "execute", {"CommandLine": "ls"},
                 options=[{"optionId": "deny", "kind": "reject_once"}])[0] == DENY
    assert asked(world, "execute", {"CommandLine": "ls"}, options="x")[0] == "reject_once"
    assert agy_guard.permission_option({}, world.rules)[0] == "reject_once"
    assert agy_guard.permission_option(None, world.rules)[0] == "reject_once"
    assert asked(world, "execute", {"CommandLine": "ls"})[0] == ALLOW


def test_a_permission_request_for_a_tool_the_roster_leaves_out_is_rejected(world):
    rules_ = world.with_tools(["read"])
    assert asked(world, "execute", {"CommandLine": "ls"}, rules_=rules_)[0] == DENY
    assert asked(world, "read", {"Path": "src/a.py"}, rules_=rules_)[0] == ALLOW


def test_the_real_options_get_allow_for_an_allowed_command(world):
    raw = {"CommandLine": "ls", "WaitMsBeforeAsync": 500, "toolSummary": "s"}
    assert asked(world, "execute", raw)[0] == "allow"


def test_the_real_options_get_deny_for_a_refused_command(world):
    assert asked(world, "execute", {"CommandLine": "rm -rf build"})[0] == "deny"


@pytest.mark.parametrize("options", [
    [{"optionId": "always", "kind": "allow_always"}, {"optionId": "deny", "kind": "reject_once"}],
    [{"optionId": "a", "kind": "allow_once"}, {"optionId": "a", "kind": "allow_always"},
     {"optionId": "deny", "kind": "reject_once"}],
    [{"optionId": "allow_once", "kind": "allow_always"}, {"optionId": "deny", "kind": "reject_once"}],
    [{"optionId": "allow", "kind": "Allow_Once"}, {"optionId": "deny", "kind": "reject_once"}],
    [{"optionId": "allow", "kind": ["allow_once"]}, {"optionId": "deny", "kind": "reject_once"}],
    [{"optionId": 5, "kind": "allow_once"}, {"optionId": "", "kind": "allow_once"}, {"kind": "allow_once"},
     {"optionId": "deny", "kind": "reject_once"}],
])
def test_an_allow_always_option_is_never_chosen(world, options):
    assert asked(world, "execute", {"CommandLine": "ls"}, options=options)[0] == "deny"


@pytest.mark.parametrize("options,refused,allowed", [
    ([{"optionId": "allow", "kind": "allow_once"}], "reject_once", "allow"),
    ([{"optionId": "reject_once", "kind": "allow_once"}], "sssf-reject_once", None),
    ([{"optionId": "reject_once", "kind": "allow_always"}, {"optionId": "sssf-reject_once", "kind": "allow_once"}],
     "sssf-sssf-reject_once", None),
    ([{"optionId": "x", "kind": "allow_once"}, {"optionId": "x", "kind": "reject_once"}],
     "reject_once", "reject_once"),
    ([{"optionId": "allow_once"}, {"optionId": "reject_once"}], None, "sssf-reject_once"),
    ([], "reject_once", None),
    ([5, "x", None], "reject_once", None),
    ({"optionId": "allow"}, "reject_once", None),
])
def test_a_request_with_no_reject_option_gets_an_id_it_does_not_offer(world, options, refused, allowed):
    offered = options if isinstance(options, list) else []
    held = {o["optionId"] for o in offered if isinstance(o, dict) and isinstance(o.get("optionId"), str)}
    if refused is not None:
        got = asked(world, "execute", {"CommandLine": "rm -rf build"}, options=options)[0]
        assert isinstance(got, str) and got and got == refused and got not in held
    if allowed is not None:
        got = asked(world, "execute", {"CommandLine": "ls"}, options=options)[0]
        assert isinstance(got, str) and got and got == allowed


def test_a_write_with_overwrite_is_judged_by_its_path(world, tmp_path):
    first = {"Path": str(world.root / "src/a.txt"), "Content": "x", "Overwrite": True}
    assert judged(world, "write_file", first).allow
    assert judged(world, "write_file", {**first, "Overwrite": False}).allow
    assert judged(world, "write_file", {**first, "Path": "src/a.txt"}).allow
    assert judged(world, "write_file", {**first, "toolSummary": "s"}).allow
    assert judged(world, "edit_file", first).allow
    assert asked(world, "edit", first)[0] == "allow"
    assert json.loads(make_server(world, tmp_path).answer(hook_input("write_file", first))) == {"decision": "allow"}
    for path in (".claude/x", "docs/note.md", "src/claude_link/x"):
        for extra in ({"Overwrite": True}, {"Overwrite": False}, {}):
            verdict = judged(world, "write_file", {"Path": path, "Content": "x", **extra})
            assert not verdict.allow and "may not write" in verdict.reason, (path, extra)
    assert not judged(world, "write_file", {**first, "Path": "/proc/self/cwd/src/a.txt"}).allow


@pytest.mark.parametrize("name", ["write_file", "edit_file"])
@pytest.mark.parametrize("overwrite", ["yes", "true", 1, 0, None, [], {}])
def test_an_overwrite_that_is_not_a_boolean_is_an_unknown_shape(world, name, overwrite):
    args = {"Path": "src/a.txt", "Content": "x", "Overwrite": overwrite}
    verdict = judged(world, name, args)
    assert not verdict.allow and "doesn't know these arguments" in verdict.reason
    assert asked(world, "edit", args)[0] == "deny"


# ── answer(): no socket ──────────────────────────────────────────────────────

def make_server(world, tmp_path):
    return HookServer(str(tmp_path / "calls"), SESSION, world.rules)


def hook_input(name="run_command", args=None, conversation=SESSION, root=SESSION):
    return json.dumps({"conversationId": conversation, "rootConversationId": root,
                       "toolCall": {"name": name, "args": args if args is not None else {"CommandLine": "ls"}}}).encode()


def test_answer_gives_the_judges_verdict_in_the_wire_format(world, tmp_path):
    server = make_server(world, tmp_path)
    assert json.loads(server.answer(hook_input())) == {"decision": "allow"}
    denied = json.loads(server.answer(hook_input(args={"CommandLine": "rm -rf x"})))
    assert denied["decision"] == "deny" and set(denied) == {"decision", "reason"}
    assert denied["reason"] == sssf_refuse.refusal("rm -rf x", world.refuse)


def test_a_subagent_call_lands_on_the_roots_rules(world, tmp_path):
    server = make_server(world, tmp_path)
    reply = json.loads(server.answer(hook_input(args={"CommandLine": "rm -rf x"}, conversation="sub-9")))
    assert reply["decision"] == "deny"
    assert server.records()[-1].conversation_id == "sub-9"


def test_another_sessions_input_is_denied(world, tmp_path):
    server = make_server(world, tmp_path)
    for root in ("other", "", None, 5):
        assert json.loads(server.answer(hook_input(root=root)))["decision"] == "deny"
    assert json.loads(server.answer(json.dumps({"toolCall": {}}).encode()))["decision"] == "deny"


def test_bad_bytes_are_denied(world, tmp_path):
    server = make_server(world, tmp_path)
    big = b" " * (agy_hook.MAX_BYTES + 1)
    for raw in (big, b"nope", b"[1]", b"\xff", b"", b'"s"', b"null"):
        reply = json.loads(server.answer(raw))
        assert reply["decision"] == "deny" and "doesn't know these arguments" in reply["reason"]
    assert all(r.name == "" and r.args == {} and not r.allow for r in server.records())


def test_records_are_in_order_and_permission_adds_one(world, tmp_path):
    server = make_server(world, tmp_path)
    server.answer(hook_input())
    server.answer(hook_input(args={"CommandLine": "rm -rf x"}))
    params = {"toolCall": {"kind": "execute", "rawInput": {"CommandLine": "ls"}}, "options": OPTIONS}
    assert server.permission(params) == ALLOW
    got = server.records()
    assert [(r.source, r.allow) for r in got] == [("hook", True), ("hook", False), ("permission", True)]
    assert got[0].name == "run_command" and got[0].args == {"CommandLine": "ls"}
    got.clear()
    assert len(server.records()) == 3


# ── the server, on real sockets ──────────────────────────────────────────────

@pytest.fixture
def short():
    folder = tempfile.mkdtemp(dir="/tmp")
    yield Path(folder)
    shutil.rmtree(folder, ignore_errors=True)


def test_start_and_close_leave_nothing(world, short):
    server = HookServer(str(short / "calls"), SESSION, world.rules).start()
    path = short / "calls" / SESSION / "hook.sock"
    assert path.is_socket() and (path.stat().st_mode & 0o777) == 0o600
    assert ((short / "calls" / SESSION).stat().st_mode & 0o777) == 0o700
    server.close()
    server.close()
    assert not (short / "calls" / SESSION).exists()
    assert server.records() == []


def test_the_context_manager_starts_and_closes(world, short):
    with HookServer(str(short / "calls"), SESSION, world.rules) as server:
        assert (short / "calls" / SESSION / "hook.sock").is_socket()
    assert not (short / "calls" / SESSION).exists()
    assert server.records() == []


def test_start_refuses_a_call_folder_that_exists(world, short):
    (short / "calls" / SESSION).mkdir(parents=True)
    marker = short / "calls" / SESSION / "marker"
    marker.write_text("mine")
    with pytest.raises(agy_guard.AgyGuardError, match="exists already"):
        HookServer(str(short / "calls"), SESSION, world.rules).start()
    assert marker.read_text() == "mine"


def test_start_refuses_a_call_folder_that_is_a_symlink(world, short):
    real = short / "real"
    real.mkdir()
    (short / "calls").mkdir()
    (short / "calls" / SESSION).symlink_to(real)
    with pytest.raises(agy_guard.AgyGuardError):
        HookServer(str(short / "calls"), SESSION, world.rules).start()
    assert list(real.iterdir()) == []


def test_start_refuses_a_calls_root_that_is_a_symlink(world, short):
    real = short / "real"
    real.mkdir()
    (short / "calls").symlink_to(real)
    with pytest.raises(agy_guard.AgyGuardError):
        HookServer(str(short / "calls"), SESSION, world.rules).start()
    assert list(real.iterdir()) == []


@pytest.mark.parametrize("bad", ["", "../x", "a/b", "-x", "a" * 129])
def test_start_refuses_a_bad_session_id(world, short, bad):
    with pytest.raises(agy_guard.AgyGuardError):
        HookServer(str(short / "calls"), bad, world.rules).start()
    assert not (short / "calls").exists()


def test_start_refuses_a_relative_calls_root(world):
    with pytest.raises(agy_guard.AgyGuardError):
        HookServer("calls", SESSION, world.rules).start()


def test_close_raises_and_leaves_a_stray_file(world, short):
    server = HookServer(str(short / "calls"), SESSION, world.rules).start()
    stray = short / "calls" / SESSION / "stray.txt"
    stray.write_text("agent")
    with pytest.raises(agy_guard.AgyGuardError, match="stray|holds something"):
        server.close()
    assert stray.read_text() == "agent"
    assert not (short / "calls" / SESSION / "hook.sock").exists()
    server.close()      # quiet the second time


def test_a_socket_path_over_107_bytes_raises_before_bind_and_leaves_no_folder(world, short):
    session = "s" * 100
    assert len(os.fsencode(str(short / "calls" / session / "hook.sock"))) > 107
    with pytest.raises(agy_guard.AgyGuardError, match="107"):
        HookServer(str(short / "calls"), session, world.rules).start()
    assert not (short / "calls" / session).exists()


# host_only: both clients connect to a Unix socket, and agentsh refuses the connect.
@pytest.mark.host_only
def test_two_clients_at_once_get_their_own_answers(world, short):
    got = {}

    def client(name, raw):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            conn.settimeout(8)
            conn.connect(str(short / "calls" / SESSION / "hook.sock"))
            conn.sendall(raw)
            conn.shutdown(socket.SHUT_WR)
            data = b""
            while chunk := conn.recv(65536):
                data += chunk
        got[name] = json.loads(data)

    with HookServer(str(short / "calls"), SESSION, world.rules) as server:
        threads = [threading.Thread(target=client, args=(n, r), daemon=True) for n, r in (
            ("ok", hook_input()), ("no", hook_input(args={"CommandLine": "rm -rf x"})))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
    assert got["ok"] == {"decision": "allow"} and got["no"]["decision"] == "deny"
    assert len(server.records()) == 2


# host_only: the relay connects to a Unix socket, and agentsh refuses the connect.
@pytest.mark.host_only
def test_the_relay_against_a_real_server_prints_the_judges_verdict(world, short):
    relay = Path(agy_hook.__file__)

    def through(raw):
        done = subprocess.run(["/usr/bin/python3", "-I", str(relay), str(short / "calls")], input=raw,
                              capture_output=True, timeout=20)
        assert done.returncode == 0
        return json.loads(done.stdout)

    with HookServer(str(short / "calls"), SESSION, world.rules):
        assert through(hook_input()) == {"decision": "allow"}
        denied = through(hook_input(args={"CommandLine": "rm -rf x"}))
    assert denied == {"decision": "deny", "reason": sssf_refuse.refusal("rm -rf x", world.refuse)}


# ── the profile writer ───────────────────────────────────────────────────────

def paths(base: Path):
    profile = base / "profile"
    return profile, profile / ".gemini/antigravity-cli/settings.json", profile / ".gemini/config/hooks.json"


def write(base: Path):
    profile, settings, hooks = paths(base)
    agy_guard.write_profile(str(profile), "/h/agy-bin/hook/agy_hook.py", "/h/agy-calls")
    return settings, hooks


def test_settings_json_is_merged_not_replaced(tmp_path):
    profile, settings, hooks = paths(tmp_path)
    settings.parent.mkdir(parents=True)
    settings.write_text(json.dumps({"telemetryEnabled": True, "theme": "dark",
                                    "permissions": {"deny": ["x"], "extra": 1}}))
    write(tmp_path)
    got = json.loads(settings.read_text())
    assert got["telemetryEnabled"] is False and got["theme"] == "dark"
    assert got["enableTerminalSandbox"] is False and got["agentMode"] == "" and got["toolPermission"] == "request-review"
    assert got["permissions"]["extra"] == 1
    assert got["permissions"]["ask"] == ["command(*)", "write_file(*)", "edit_file(*)", "read_url(*)", "execute_url(*)", "mcp(*)"]
    assert got["permissions"]["deny"] == [] and got["permissions"]["allow"] == []
    assert (settings.stat().st_mode & 0o777) == 0o600


def test_a_missing_settings_json_is_created(tmp_path):
    settings, hooks = write(tmp_path)
    assert json.loads(settings.read_text())["permissions"]["deny"] == []
    assert hooks.is_file()


@pytest.mark.parametrize("text", ["not json", "[1]", ""])
def test_a_settings_json_that_cannot_be_merged_stops_and_keeps_its_bytes(tmp_path, text):
    profile, settings, hooks = paths(tmp_path)
    settings.parent.mkdir(parents=True)
    settings.write_text(text)
    with pytest.raises(agy_guard.AgyGuardError):
        write(tmp_path)
    assert settings.read_text() == text
    assert not hooks.exists()


def test_hooks_json_is_replaced_whole(tmp_path):
    profile, settings, hooks = paths(tmp_path)
    hooks.parent.mkdir(parents=True)
    hooks.write_text(json.dumps({"a": {}, "b": {}}))
    write(tmp_path)
    assert json.loads(hooks.read_text()) == {"sssf": {"PreToolUse": [{"matcher": "*", "hooks": [{
        "type": "command", "command": agy_guard.hook_command("/h/agy-bin/hook/agy_hook.py", "/h/agy-calls"),
        "timeout": agy_hook.HOOK_TIMEOUT}]}]}}
    assert agy_guard.hook_command("/h/a.py", "/h/c") == "/usr/bin/python3 -I /h/a.py /h/c"
    assert (hooks.stat().st_mode & 0o777) == 0o600


def test_a_hard_link_to_an_old_file_keeps_its_old_bytes(tmp_path):
    profile, settings, hooks = paths(tmp_path)
    settings.parent.mkdir(parents=True)
    hooks.parent.mkdir(parents=True)
    settings.write_text('{"theme": "old"}')
    hooks.write_text("{}")
    links = {tmp_path / "settings.link": settings, tmp_path / "hooks.link": hooks}
    for link, target in links.items():
        os.link(target, link)
    write(tmp_path)
    assert (tmp_path / "settings.link").read_text() == '{"theme": "old"}'
    assert (tmp_path / "hooks.link").read_text() == "{}"
    assert json.loads(settings.read_text())["theme"] == "old"


def test_a_symlinked_settings_json_is_refused(tmp_path):
    profile, settings, hooks = paths(tmp_path)
    settings.parent.mkdir(parents=True)
    target = tmp_path / "target.json"
    target.write_text("{}")
    settings.symlink_to(target)
    with pytest.raises(agy_guard.AgyGuardError):
        write(tmp_path)
    assert target.read_text() == "{}"


def test_a_symlinked_profile_folder_is_refused(tmp_path):
    profile, settings, hooks = paths(tmp_path)
    (tmp_path / "elsewhere").mkdir()
    profile.mkdir()
    (profile / ".gemini").symlink_to(tmp_path / "elsewhere")
    with pytest.raises(agy_guard.AgyGuardError):
        write(tmp_path)
    assert list((tmp_path / "elsewhere").iterdir()) == []


@pytest.mark.parametrize("hook,calls", [("/h x/a.py", "/c"), ("/h/a.py", "/c d"), ("rel/a.py", "/c"),
                                        ("/h/a.py", "c"), ("/h/'a.py", "/c"), ("/h/a.py", "/c;x")])
def test_hook_command_refuses_a_path_that_needs_quoting(hook, calls):
    with pytest.raises(agy_guard.AgyGuardError):
        agy_guard.hook_command(hook, calls)


# ── the hook installer ───────────────────────────────────────────────────────

SOURCE = Path(agy_hook.__file__).read_bytes()


def test_install_hook_installs_when_missing(tmp_path):
    dest = str(tmp_path / "bin/hook/agy_hook.py")
    assert agy_guard.install_hook(dest) == dest
    assert Path(dest).read_bytes() == SOURCE
    assert (os.stat(dest).st_mode & 0o777) == 0o444
    agy_guard.check_hook(dest)
    inode = os.stat(dest).st_ino
    agy_guard.install_hook(dest)
    assert os.stat(dest).st_ino == inode


def test_a_hard_link_to_an_old_relay_keeps_its_bytes(tmp_path):
    dest = tmp_path / "hook/agy_hook.py"
    dest.parent.mkdir()
    dest.write_text("old relay")
    link = tmp_path / "old-link"
    os.link(dest, link)
    agy_guard.install_hook(str(dest))
    assert link.read_text() == "old relay"
    assert dest.read_bytes() == SOURCE and os.stat(dest).st_nlink == 1


def test_a_right_file_with_two_links_is_replaced(tmp_path):
    dest = tmp_path / "hook/agy_hook.py"
    dest.parent.mkdir()
    dest.write_bytes(SOURCE)
    link = tmp_path / "other"
    os.link(dest, link)
    old = os.stat(link).st_ino
    agy_guard.install_hook(str(dest))
    assert os.stat(link).st_ino == old and os.stat(dest).st_ino != old
    assert os.stat(dest).st_nlink == 1


def test_a_symlink_at_the_path_is_replaced_by_a_file(tmp_path):
    dest = tmp_path / "hook/agy_hook.py"
    dest.parent.mkdir()
    target = tmp_path / "target.py"
    target.write_text("keep")
    dest.symlink_to(target)
    agy_guard.install_hook(str(dest))
    assert not dest.is_symlink() and dest.read_bytes() == SOURCE
    assert target.read_text() == "keep"


def test_a_folder_at_the_path_is_refused(tmp_path):
    dest = tmp_path / "hook/agy_hook.py"
    dest.mkdir(parents=True)
    with pytest.raises(agy_guard.AgyGuardError):
        agy_guard.install_hook(str(dest))


def test_check_hook_catches_a_rewrite_and_a_second_link(tmp_path):
    dest = str(tmp_path / "hook/agy_hook.py")
    agy_guard.install_hook(dest)
    agy_guard.check_hook(dest)
    os.link(dest, tmp_path / "second")
    with pytest.raises(agy_guard.AgyGuardError):
        agy_guard.check_hook(dest)
    agy_guard.install_hook(dest)
    agy_guard.check_hook(dest)
    os.chmod(dest, 0o644)
    Path(dest).write_text("changed")
    with pytest.raises(agy_guard.AgyGuardError):
        agy_guard.check_hook(dest)
    with pytest.raises(agy_guard.AgyGuardError):
        agy_guard.check_hook(str(tmp_path / "missing"))


def test_default_paths_come_from_agentsh_guard(tmp_path):
    from adw_modules import agentsh_guard
    home = str(tmp_path)
    assert agy_guard.calls_root(home) == f"{home}/{agentsh_guard.AGY_CALLS}"
    assert agy_guard.profile(home) == f"{home}/{agentsh_guard.AGY_PROFILE}"
    assert agy_guard.hook_path(home) == f"{home}/{agentsh_guard.AGY_BIN}/hook/agy_hook.py"


# tests/test_guard_imports.py's GUARD can't name these two until adws/tests/test_guard_paths.py's
# PY_GUARDS does (the engineer's step), so the same rule is checked here.
def test_agy_guard_imports_guard_modules_only_and_agy_hook_imports_no_package_module():
    import ast
    allowed = {"rules", "sssf_refuse", "secret_files", "permissions", "agentsh_guard", "agy_hook", "guard_types"}
    for module, names in ((agy_guard, allowed), (agy_hook, set())):
        for node in ast.walk(ast.parse(Path(module.__file__).read_text())):
            if isinstance(node, ast.ImportFrom) and node.level:
                found = {a.name for a in node.names} if node.module is None else {node.module.split(".")[0]}
                assert found <= names, (module.__name__, found)


# ── Verdict.builtin and tool_problems (the driver counts refusals by them) ───

def test_a_secret_read_is_a_builtin_deny(world):
    verdict = judged(world, "read_file", {"Path": ".env"})
    assert not verdict.allow and verdict.builtin


def test_a_command_only_the_builtin_rule_refuses_is_a_builtin_deny(world):
    verdict = judged(world, "run_command", {"CommandLine": "cat .env"})
    assert not verdict.allow and verdict.builtin


def test_a_command_a_repo_rule_refuses_is_not_builtin(world):
    verdict = judged(world, "run_command", {"CommandLine": "rm -rf build"})
    assert not verdict.allow and not verdict.builtin


def test_a_command_both_rules_refuse_is_not_builtin(world):
    verdict = judged(world, "run_command", {"CommandLine": "rm -rf build; cat .env"})
    assert not verdict.allow and not verdict.builtin


def test_other_denies_and_allows_are_not_builtin(world):
    assert not judged(world, "call_mcp_tool", {}).builtin
    assert not judged(world, "run_command", {"CommandLine": "ls"}).builtin


def test_the_record_carries_builtin(world):
    server = HookServer(str(world.root / "calls"), SESSION, world.rules)
    reply = server.answer(json.dumps({"rootConversationId": SESSION, "conversationId": SESSION,
                                      "toolCall": {"name": "read_file", "args": {"Path": ".env"}}}).encode())
    assert json.loads(reply)["decision"] == "deny"
    assert [r.builtin for r in server.records()] == [True]


def test_tool_problems():
    assert agy_guard.tool_problems(None) == []
    assert agy_guard.tool_problems(["read", "bash", "grep", "find", "ls"]) == []
    found = agy_guard.tool_problems(["read", "teleport"])
    assert len(found) == 1 and "teleport" in found[0]


def test_agy_agents_and_refuse_roster(world):
    assert agy_guard.agy_agents(world.cfg) == []
    agy_guard.refuse_roster(world.cfg, "--sandbox e2b")
    world.cfg.agents[0].coding_agent = "agy"
    assert agy_guard.agy_agents(world.cfg) == [world.cfg.agents[0].name]
    with pytest.raises(SystemExit, match="--sandbox e2b"):
        agy_guard.refuse_roster(world.cfg, "--sandbox e2b")


# ── stop rules ───────────────────────────────────────────────────────────────

STOP = rules.AgentRule(rule="no deploys", forbid=[r"\bdeploy\b"])
DEPLOYS = ["deploy prod", "bash -c 'deploy prod'", "cat <<EOF | bash\ndeploy prod\nEOF"]


def with_stop(world, stop_rules=(STOP,)) -> CallRules:
    base = world.rules
    return CallRules(agent=base.agent, cfg=base.cfg, root=base.root, tools=base.tools,
                     refuse_rules=base.refuse_rules, secret_files=base.secret_files,
                     stop_rules=list(stop_rules) if isinstance(stop_rules, (list, tuple)) else stop_rules)


@pytest.mark.parametrize("command", DEPLOYS)
def test_a_stop_rule_match_is_denied_and_marked(world, command):
    verdict = judged(world, "run_command", {"CommandLine": command}, with_stop(world))
    assert not verdict.allow and not verdict.builtin
    assert verdict.stop == (STOP, r"\bdeploy\b")
    assert verdict.reason.startswith(sssf_refuse.REFUSED) and "Nothing ran" in verdict.reason


def test_a_command_no_stop_rule_matches_is_allowed_unmarked(world):
    verdict = judged(world, "run_command", {"CommandLine": "echo hi"}, with_stop(world))
    assert verdict.allow and verdict.stop is None


def test_a_command_matching_a_stop_rule_and_a_refuse_rule_is_a_stop(world):
    verdict = judged(world, "run_command", {"CommandLine": "rm -rf build; deploy"}, with_stop(world))
    assert not verdict.allow and verdict.stop == (STOP, r"\bdeploy\b")


def test_a_refuse_match_alone_is_unmarked_and_reads_as_before(world):
    command = {"CommandLine": "rm -rf build"}
    with_rule = judged(world, "run_command", command, with_stop(world))
    without = judged(world, "run_command", command)
    assert not with_rule.allow and with_rule.stop is None and with_rule.reason == without.reason


def test_a_backslash_newline_split_is_read_joined(world):
    joined = rules.AgentRule(rule="no deploy", forbid=[r"deploy\s+prod"])
    verdict = judged(world, "run_command", {"CommandLine": "dep\\\nloy prod"}, with_stop(world, [joined]))
    assert not verdict.allow and verdict.stop is not None


@pytest.mark.parametrize("stop_rules", [None, ()])
def test_a_call_rules_without_stop_rules_behaves_as_before(world, stop_rules):
    plain = with_stop(world, [])
    plain = CallRules(agent=plain.agent, cfg=plain.cfg, root=plain.root, tools=plain.tools,
                      refuse_rules=plain.refuse_rules, secret_files=plain.secret_files, stop_rules=stop_rules)
    assert judged(world, "run_command", {"CommandLine": "deploy prod"}, plain).allow
    assert CallRules(agent=plain.agent, cfg=plain.cfg, root=plain.root, tools=plain.tools,
                     refuse_rules=plain.refuse_rules, secret_files=plain.secret_files).stop_rules == ()


def test_a_broken_stop_rules_list_denies_and_never_raises(world):
    verdict = judged(world, "run_command", {"CommandLine": "deploy prod"}, with_stop(world, 5))
    assert not verdict.allow and verdict.stop is None


def test_permission_option_rejects_a_stop_match_and_carries_the_mark(world):
    params = {"toolCall": {"kind": "execute", "rawInput": {"CommandLine": "deploy prod"}},
              "options": OPTIONS}
    option, verdict = agy_guard.permission_option(params, with_stop(world))
    assert option == DENY and verdict.stop == (STOP, r"\bdeploy\b")


def test_the_record_carries_stop_and_the_subagents_conversation_id(world):
    server = HookServer(str(world.root / "calls"), SESSION, with_stop(world))
    reply = server.answer(json.dumps({"rootConversationId": SESSION, "conversationId": "sub-1",
                                      "toolCall": {"name": "run_command",
                                                   "args": {"CommandLine": "deploy prod"}}}).encode())
    assert json.loads(reply)["decision"] == "deny"
    (record,) = server.records()
    assert record.stop == (STOP, r"\bdeploy\b") and record.conversation_id == "sub-1"


def test_stopping_keeps_stop_rules_in_order_and_by_identity():
    refuse = rules.AgentRule(rule="r", on_match="refuse", forbid=["x"])
    other = rules.AgentRule(rule="o", forbid=["y"])
    empty = rules.AgentRule(rule="e")
    assert rules.stopping([refuse, STOP, "plain", empty, other]) == [STOP, other]
    assert all(a is b for a, b in zip(rules.stopping([other, STOP]), [other, STOP]))


def test_a_breach_with_one_refusal_says_1_time_and_three_say_what_they_said():
    one = str(rules.RuleBreach("builder", STOP, "p", "deploy", refusals=1))
    assert one.startswith("SSSF refused builder 1 time for this repo's rule: no deploys")
    three = str(rules.RuleBreach("builder", STOP, "p", "deploy", refusals=3))
    assert three == ("SSSF refused builder 3 times for this repo's rule: no deploys (matched 'p'; last "
                     "`deploy`). Nothing refused ran. SSSF stopped the agent so it doesn't keep trying: "
                     "give it another way, or do that step yourself.")
