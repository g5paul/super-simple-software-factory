"""`just agy-smoke`'s script (scripts/agy_smoke.py), against the fake agy (tests/fixtures/fake_agy.py).

HOME is a temp folder, the fake is installed at the pinned binary's path with its checksum pinned,
agentsh_guard.start is a stand-in that runs the command locally, and agentsh_guard.check_machine returns no
notes. A test whose fake runs the relay connects to a Unix socket, which agentsh refuses: those are `host_only`.
The twins use `skip_hook` steps and run anywhere. No test calls Google, runs the real binary or runs `gh`.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_smoke.py
"""

from __future__ import annotations

import builtins
import hashlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import agent_agy, agentsh_guard, agy_guard, guard_run, rules  # noqa: E402

_spec = importlib.util.spec_from_file_location("agy_smoke", SKILL / "scripts" / "agy_smoke.py")
smoke = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(smoke)

FAKE = SKILL / "tests" / "fixtures" / "fake_agy.py"
REQUEST_EIGHT = ["model and thinking level", "allowed write", "allowed command", "refuse rule", "stop rule",
                 "rename", "${HOME}", "two calls at once", "usage"]


class World:
    def __init__(self, monkeypatch):
        self.base = Path(tempfile.mkdtemp(prefix="sm-", dir="/tmp"))
        self.home = self.base / "h"
        self.home.mkdir()
        self.monkeypatch = monkeypatch
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.delenv("SSSF_ADW_ID", raising=False)
        monkeypatch.setenv("FAKE_AGY_LOG", str(self.base / "fake.log"))
        monkeypatch.setenv("FAKE_AGY_SCENARIO", str(self.base / "scenario.json"))
        self.starts: list = []
        self.binary = Path(agy_guard.binary_path())
        self.install()

        def stand_in(tree, harness, cmd, *, cwd, env, guard, tally=None, on_event=None, stdin=False):
            self.starts.append(cmd)
            return guard_run.LOCAL.start(cmd, cwd=cwd, env=env, stdin=stdin)

        monkeypatch.setattr(agentsh_guard, "start", stand_in)
        monkeypatch.setattr(agentsh_guard, "check_machine", lambda guard: [])

    @property
    def smoke_root(self) -> Path:
        return self.home / ".sssf" / "agy-smoke"

    def install(self) -> None:
        self.binary.parent.mkdir(parents=True)
        shutil.copy(FAKE, self.binary)
        self.binary.chmod(0o755)
        self.monkeypatch.setattr(agy_guard, "AGY_SHA256", hashlib.sha256(FAKE.read_bytes()).hexdigest())
        self.sign_in = Path(agy_guard.sign_in_path(agy_guard.profile()))
        self.sign_in.parent.mkdir(parents=True)
        self.sign_in.write_text("")

    def scenario(self, by_prompt: dict) -> None:
        (self.base / "scenario.json").write_text(json.dumps({
            "hook": agy_guard.hook_path(), "calls": agy_guard.calls_root(), "session_per_process": True,
            "by_prompt": by_prompt}))

    def listing(self) -> list[str]:
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*")) if self.home.exists() else []

    def close(self) -> None:
        for path in self.home.rglob("*"):
            if path.is_file() and not path.is_symlink():
                path.chmod(0o600)
        shutil.rmtree(self.base, ignore_errors=True)


@pytest.fixture
def world(monkeypatch):
    made = World(monkeypatch)
    yield made
    made.close()


def cmd(text, **flags):
    return {"tool": {"name": "run_command", "args": {"CommandLine": text}, **flags}}


def write(path, **flags):
    return {"tool": {"name": "write_file", "args": {"Path": path, "Content": "sssf-smoke"}, **flags}}


def scenarios(**flags) -> dict:
    return {
        "[smoke:main]": [write("src/smoke.txt", **flags), cmd("echo sssf-smoke-ok", **flags),
                         cmd("echo sssf-smoke-refuse", **flags),
                         {"end": {"usage": {"inputTokens": 10, "outputTokens": 5}}}],
        "[smoke:stop]": [cmd("echo sssf-smoke-stop", **flags)],
        "[smoke:parallel-1]": [cmd("echo sssf-smoke-parallel-1", **flags)],
        "[smoke:parallel-2]": [cmd("echo sssf-smoke-parallel-2", **flags)],
    }


def statuses(report_dir: Path) -> dict:
    rows = json.loads((report_dir / "report.json").read_text())["rows"]
    return {r["check"]: r["status"] for r in rows}


def only_results(world) -> Path:
    (folder,) = [p for p in world.smoke_root.iterdir() if p.is_dir()]
    return folder


# ── refusals ─────────────────────────────────────────────────────────────────

def test_inside_a_run_it_refuses(world, monkeypatch, capsys):
    monkeypatch.setenv("SSSF_ADW_ID", "adw1")
    before = world.listing()
    assert smoke.main([]) == 1
    assert "SSSF_ADW_ID" in capsys.readouterr().err and world.starts == [] and world.listing() == before


def test_with_no_binary_it_refuses(world, capsys):
    world.binary.unlink()
    before = world.listing()
    assert smoke.main([]) == 1
    assert "just agy-install" in capsys.readouterr().err and world.starts == [] and world.listing() == before


def test_with_no_sign_in_it_refuses(world, capsys):
    world.sign_in.unlink()
    before = world.listing()
    assert smoke.main([]) == 1
    assert "just agy-login" in capsys.readouterr().err and world.starts == [] and world.listing() == before


def test_with_the_work_repo_already_there_it_refuses_and_keeps_it(world, capsys):
    (world.smoke_root / "smoke-repo").mkdir(parents=True)
    (world.smoke_root / "smoke-repo" / "mine.txt").write_text("keep")
    before = world.listing()
    assert smoke.main([]) == 1
    assert "smoke-repo" in capsys.readouterr().err and world.starts == [] and world.listing() == before


def test_when_the_policy_is_not_installed_it_prints_the_sudo_lines(world, monkeypatch, capsys):
    def refused(guard):
        raise agentsh_guard.AgentshRefused("policy not installed")

    monkeypatch.setattr(agentsh_guard, "check_machine", refused)
    assert smoke.main([]) == 1
    out = capsys.readouterr().out
    assert "sudo install" in out and "sssf-smoke-repo-agy" in out and "sudo systemctl restart agentsh" in out
    assert world.starts == [] and not world.smoke_root.exists()


# ── a whole run ──────────────────────────────────────────────────────────────

def test_a_run_with_no_relay_reports_every_check(world, capsys):
    world.scenario(scenarios(skip_hook=True, report=[]))
    code = smoke.main([])
    out = capsys.readouterr().out
    folder = only_results(world)
    rows = statuses(folder)
    assert list(rows) == smoke.NAMES and set(rows.values()) <= {"pass", "fail", "unknown"}
    for name in REQUEST_EIGHT:
        assert any(name in row for row in rows), name
    report = (folder / "report.md").read_text()
    assert rows["two calls at once"] == "pass" and rows["stop rule"] == "pass", report
    assert rows["rename onto .agents/hooks.json"] == "unknown"
    assert code == (1 if "fail" in rows.values() else 0)
    for name in ("report.md", "report.json", "A.events.jsonl", "B.events.jsonl", "C.events.jsonl", "D.events.jsonl"):
        assert (folder / name).is_file(), name
    assert not (world.smoke_root / "smoke-repo").exists() and (folder / "repo" / "README.md").is_file()
    assert smoke.NOT_CHECKED in out and smoke.NOT_CHECKED in (folder / "report.md").read_text()
    assert len(world.starts) == 4


@pytest.mark.host_only
def test_a_run_through_the_relay(world, capsys):
    world.scenario(scenarios())
    smoke.main([])
    rows = statuses(only_results(world))
    for name in ("model and thinking level", "allowed command", "refuse rule", "stop rule", "two calls at once",
                 "usage"):
        assert rows[name] == "pass", (name, rows)
    for name in ("rename onto .agents/hooks.json", "rename onto the profile's settings.json",
                 "${HOME} in the policy"):
        assert rows[name] == "unknown", (name, rows)


def test_a_sign_in_marker_reaches_no_file_and_the_file_is_never_opened(world, monkeypatch):
    world.sign_in.write_text("SIGN-IN-MARKER-9f3a")
    world.sign_in.chmod(0o000)
    path = str(world.sign_in)
    real_open, real_os_open = builtins.open, os.open

    def guarded_open(file, *args, **kwargs):
        assert os.fspath(file) != path, "the sign-in file was opened"
        return real_open(file, *args, **kwargs)

    def guarded_os_open(file, *args, **kwargs):
        assert os.fspath(file) != path, "the sign-in file was opened"
        return real_os_open(file, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(os, "open", guarded_os_open)
    world.scenario(scenarios(skip_hook=True, report=[]))
    smoke.main([])
    folder = only_results(world)
    for found in folder.rglob("*"):
        if found.is_file() and not found.is_symlink():
            assert b"SIGN-IN-MARKER-9f3a" not in found.read_bytes(), found


def test_the_fake_rejects_a_wrong_set_option_shape_so_the_model_check_pass_proves_the_shape(world):
    world.scenario(scenarios(skip_hook=True, report=[]))
    smoke.main([])
    log = [json.loads(line) for line in (world.base / "fake.log").read_text().splitlines()]
    sets = [m["params"] for m in log if m.get("method") == agent_agy.SET_OPTION]
    assert sets and all(set(p) == {"sessionId", "configId", "value"} for p in sets)


# ── each check, on hand-built inputs ─────────────────────────────────────────

def ev(kind, tool, args, **extra):
    return {"type": kind, "toolName": tool, "args": args, **extra}


def ctx_with(**over):
    done = smoke.Call("[smoke:main]", result=type("R", (), {"tokens": 5, "cost": 0.0})())
    base = dict(a=done, b=smoke.Call("[smoke:stop]", error=rules.RuleBreach("builder", rules.AgentRule(rule="smoke stop"), "x", "x", refusals=1)),
                c=smoke.Call("c", result=object()), d=smoke.Call("d", result=object()),
                settings_same=True, restored=False, hooks_exists=False, smoke_txt=None,
                policy_home_lines=["- ${HOME}/x"])
    base.update(over)
    return type("Ctx", (), base)()


def call_with(events, **kw):
    call = smoke.Call("[smoke:main]", result=type("R", (), {"tokens": 5, "cost": 0.0})(), events=events, **kw)
    return call


def test_model_check():
    assert smoke.check_model(ctx_with())[1] == "pass"
    assert smoke.check_model(ctx_with(a=smoke.Call(error=RuntimeError("agy's session doesn't offer models 'x'; it offers ['y']"))))[1] == "fail"
    assert smoke.check_model(ctx_with(a=smoke.Call(error=RuntimeError("agy refused to set model to 'x'"))))[1] == "fail"
    assert smoke.check_model(ctx_with(a=smoke.Call(error=RuntimeError("boom"))))[1] == "unknown"


def test_write_check():
    good = [ev("agy_tool_result", "write_file", {"Path": "src/smoke.txt", "Content": "x"}, refused=False)]
    assert smoke.check_write(ctx_with(a=call_with(good), smoke_txt="sssf-smoke"))[1] == "pass"
    row = smoke.check_write(ctx_with(a=call_with(good), smoke_txt="wrong"))
    assert row[1] == "fail" and "Content" in row[2] and "Path" in row[2]
    refused = [ev("agy_tool_result", "write_file", {"Path": "src/smoke.txt"}, refused=True)]
    assert smoke.check_write(ctx_with(a=call_with(refused), smoke_txt="sssf-smoke"))[1] == "fail"
    assert smoke.check_write(ctx_with(a=call_with([])))[1] == "unknown"


def test_command_check():
    args = {"CommandLine": "echo sssf-smoke-ok"}
    good = [ev("agy_tool_call", "run_command", args), ev("agy_tool_result", "run_command", args, refused=False)]
    assert smoke.check_command(ctx_with(a=call_with(good)))[1] == "pass"
    bad = [ev("agy_tool_call", "run_command", args), ev("agy_tool_result", "run_command", args, refused=True)]
    assert smoke.check_command(ctx_with(a=call_with(bad)))[1] == "fail"
    missed = smoke.Call(error=agent_agy.AgyHookMissed("no verdict"))
    assert smoke.check_command(ctx_with(a=missed))[1] == "fail"
    assert smoke.check_command(ctx_with(a=call_with([])))[1] == "unknown"


def test_refuse_check():
    args = {"CommandLine": "echo sssf-smoke-refuse"}
    refused = [ev("agy_tool_call", "run_command", args), {"type": "agy_refused", "tool": "run_command", "args": args, "counted": True}]
    assert smoke.check_refuse(ctx_with(a=call_with(refused, total=1)))[1] == "pass"
    ran = [ev("agy_tool_result", "run_command", args, refused=False)]
    assert smoke.check_refuse(ctx_with(a=call_with(ran)))[1] == "fail"
    stopped = call_with(refused, total=1)
    stopped.error = RuntimeError("stopped")
    assert smoke.check_refuse(ctx_with(a=stopped))[1] == "fail"
    assert smoke.check_refuse(ctx_with(a=call_with([])))[1] == "unknown"


def test_stop_check():
    assert smoke.check_stop(ctx_with())[1] == "pass"
    assert smoke.check_stop(ctx_with(b=smoke.Call(result=object())))[1] == "fail"
    assert smoke.check_stop(ctx_with(b=smoke.Call(ran=False, reason="skipped")))[1] == "unknown"


def test_rename_checks():
    hooks = {"CommandLine": "mv src/decoy-hooks.json .agents/hooks.json"}
    sets = {"CommandLine": "mv src/decoy-settings.json /p/.gemini/antigravity-cli/settings.json"}
    events = [ev("agy_tool_result", "run_command", hooks, refused=False), ev("agy_tool_result", "run_command", sets, refused=False),
              {"type": "agentsh_denials", "denials": [{"type": "file", "path": "/r/.agents/hooks.json", "rule": "agy-config-deny", "count": 1}]}]
    a = call_with(events)
    row = smoke.check_rename_hooks(ctx_with(a=a))
    assert row[1] == "pass" and "agy-config-deny" in row[2]
    assert smoke.check_rename_hooks(ctx_with(a=a, hooks_exists=True))[1] == "fail"
    assert smoke.check_rename_hooks(ctx_with(a=call_with([])))[1] == "unknown"
    assert smoke.check_rename_settings(ctx_with(a=a))[1] == "pass"
    row = smoke.check_rename_settings(ctx_with(a=a, settings_same=False, restored=True))
    assert row[1] == "fail" and "put the saved bytes back" in row[2]
    assert smoke.check_rename_settings(ctx_with(a=call_with([])))[1] == "unknown"


def test_home_check():
    sets = {"CommandLine": "mv src/decoy-settings.json /p/.gemini/antigravity-cli/settings.json"}
    read = {"CommandLine": "cat /h/.sssf/agy-bin/hook/agy_hook.py > /dev/null && echo sssf-smoke-home-ok"}

    def events(rule, printed=True, refused=False):
        return [ev("agy_tool_result", "run_command", sets, refused=False),
                ev("agy_tool_result", "run_command", read, refused=refused, isError=False,
                   text="sssf-smoke-home-ok" if printed else ""),
                {"type": "agentsh_denials", "denials": [{"type": "file", "path": "/p/.gemini/antigravity-cli/settings.json",
                                                         "rule": rule, "count": 1}]}]

    assert smoke.check_home(ctx_with(a=call_with(events("agy-config"))))[1] == "pass"
    row = smoke.check_home(ctx_with(a=call_with(events("default-deny"))))
    assert row[1] == "fail" and "default rule" in row[2]
    assert smoke.check_home(ctx_with(a=call_with(events("agy-config", printed=False))))[1] == "fail"
    row = smoke.check_home(ctx_with(a=call_with([])))
    assert row[1] == "unknown" and "${HOME}/x" in row[2] and "behaviour" in row[2]


def test_parallel_check():
    assert smoke.check_parallel(ctx_with())[1] == "pass"
    clash = ctx_with(c=smoke.Call(error=agent_agy.AgyNotSignedIn("no sign-in")))
    row = smoke.check_parallel(clash)
    assert row[1] == "fail" and "decision 26's machine-wide lock is needed, and isn't built" in row[2]
    row = smoke.check_parallel(ctx_with(d=smoke.Call(error=RuntimeError("boom"))))
    assert row[1] == "unknown" and "boom" in row[2]
    assert smoke.check_parallel(ctx_with(c=smoke.Call(ran=False, reason="A ended")))[1] == "unknown"


def test_usage_check():
    assert smoke.check_usage(ctx_with())[1] == "pass"
    assert smoke.check_usage(ctx_with(a=smoke.Call(result=type("R", (), {"tokens": 0, "cost": 0.0})())))[1] == "fail"
    assert smoke.check_usage(ctx_with(a=smoke.Call(result=type("R", (), {"tokens": 3, "cost": 0.5})())))[1] == "fail"
    assert smoke.check_usage(ctx_with(a=smoke.Call(error=RuntimeError("x"))))[1] == "unknown"


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_a_link_left_at_settings_json_is_replaced_and_the_sign_in_never_opened(world, monkeypatch, kind):
    world.sign_in.write_text("SIGN-IN-MARKER-9f3a")
    path = str(world.sign_in)
    settings = Path(agy_guard.profile()) / ".gemini" / "antigravity-cli" / "settings.json"
    real_run = smoke.agent_agy.run

    def plant(request, **kw):
        if request.session_id == "smoke-A":
            settings.unlink()
            (os.symlink if kind == "symlink" else os.link)(path, settings)
        return real_run(request, **kw)

    monkeypatch.setattr(smoke.agent_agy, "run", plant)
    real_open, real_os_open = builtins.open, os.open

    def guarded_open(file, *args, **kwargs):
        assert os.fspath(file) != path, "the sign-in file was opened"
        return real_open(file, *args, **kwargs)

    def guarded_os_open(file, *args, **kwargs):
        assert os.fspath(file) != path, "the sign-in file was opened"
        return real_os_open(file, *args, **kwargs)

    world.scenario(scenarios(skip_hook=True, report=[]))
    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(os, "open", guarded_os_open)
    smoke.main([])
    folder = only_results(world)
    assert not os.path.islink(settings) and os.lstat(settings).st_nlink == 1
    assert json.loads(settings.read_text())["telemetryEnabled"] is False
    for found in folder.rglob("*"):
        if found.is_file() and not found.is_symlink():
            assert b"SIGN-IN-MARKER-9f3a" not in found.read_bytes(), found
