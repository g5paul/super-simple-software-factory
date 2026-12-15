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
import inspect
import io
import json
import shlex
import stat
import threading
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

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


def restore_modes(folder: Path) -> None:
    """Give every real folder under `folder` (itself included) 0700, following no link. Walks through descriptors
    with its own list of open folders and never calls itself or `smoke._unlock`, so it works past PATH_MAX and
    past Python's recursion limit, and a broken `_unlock` doesn't break the cleanup."""
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        if not stat.S_ISDIR(os.lstat(folder).st_mode):
            return
        os.chmod(folder, 0o700)
        top = os.open(folder, flags)
    except (OSError, ValueError):
        return
    open_folders = [top]
    try:
        while open_folders:
            fd = open_folders.pop()
            try:
                try:
                    names = os.listdir(fd)
                except OSError:
                    continue
                for name in names:
                    try:
                        if not stat.S_ISDIR(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode):
                            continue
                        os.chmod(name, 0o700, dir_fd=fd, follow_symlinks=False)
                        open_folders.append(os.open(name, flags, dir_fd=fd))
                    except (OSError, ValueError):
                        continue
            finally:
                os.close(fd)
    finally:
        for fd in open_folders:
            os.close(fd)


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
        restore_modes(self.base)
        for path in self.home.rglob("*"):
            if path.is_file() and not path.is_symlink():
                path.chmod(0o600)
        shutil.rmtree(self.base, ignore_errors=True)


@pytest.fixture(autouse=True)
def short_verdict_wait(request, monkeypatch):
    """Tests that expect no verdict wait 0.2 s, not six. A host_only test's fake runs the real relay,
    so it keeps the real wait."""
    if request.node.get_closest_marker("host_only") is None:
        monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 0.2)


@pytest.fixture
def world(monkeypatch):
    made = World(monkeypatch)
    yield made
    made.close()


def repo_args(world, env_text: str | None = None) -> list[str]:
    """`--repo` for a project: an empty folder with .git/ (and a .env when given)."""
    proj = world.base / "project"
    (proj / ".git").mkdir(parents=True, exist_ok=True)
    if env_text is not None:
        (proj / ".env").write_text(env_text)
    return ["--repo", str(proj)]


@pytest.fixture
def opened_inodes(monkeypatch):
    """The (st_dev, st_ino) of everything opened through builtins.open, io.open or os.open, links followed."""
    seen: list = []
    real_open, real_io_open, real_os_open = builtins.open, io.open, os.open

    def note(fd):
        try:
            info = os.fstat(fd)
            seen.append((info.st_dev, info.st_ino))
        except OSError:
            pass

    def wrap_file(real):
        def opener(*args, **kwargs):
            handle = real(*args, **kwargs)
            note(handle.fileno())
            return handle
        return opener

    def os_opener(*args, **kwargs):
        fd = real_os_open(*args, **kwargs)
        note(fd)
        return fd

    monkeypatch.setattr(builtins, "open", wrap_file(real_open))
    monkeypatch.setattr(io, "open", wrap_file(real_io_open))
    monkeypatch.setattr(os, "open", os_opener)
    return seen


def never_opened(seen, path) -> bool:
    info = os.lstat(path)
    return (info.st_dev, info.st_ino) not in seen


def cmd(text, **flags):
    return {"tool": {"name": "run_command", "args": {"CommandLine": text},
                     "output": text.removeprefix("echo ") + "\n", **flags}}


def write(path, **flags):
    return {"tool": {"name": "write_file", "args": {"Path": path, "Content": "sssf-smoke", "Overwrite": True}, **flags}}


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
    (folder,) = [p for p in world.smoke_root.iterdir()
                 if p.is_dir() and not p.name.startswith(("work-", "policy-"))]
    return folder


def work_holders(world) -> list[Path]:
    return sorted(p for p in world.smoke_root.glob("work-*"))


# ── refusals ─────────────────────────────────────────────────────────────────

def test_inside_a_run_it_refuses(world, monkeypatch, capsys):
    monkeypatch.setenv("SSSF_ADW_ID", "adw1")
    before = world.listing()
    assert smoke.main(repo_args(world)) == 1
    assert "SSSF_ADW_ID" in capsys.readouterr().err and world.starts == [] and world.listing() == before


def test_with_no_binary_it_refuses(world, capsys):
    world.binary.unlink()
    before = world.listing()
    assert smoke.main(repo_args(world)) == 1
    assert "just agy-install" in capsys.readouterr().err and world.starts == [] and world.listing() == before


def test_with_no_sign_in_it_refuses(world, capsys):
    world.sign_in.unlink()
    before = world.listing()
    assert smoke.main(repo_args(world)) == 1
    assert "just agy-login" in capsys.readouterr().err and world.starts == [] and world.listing() == before


def test_with_the_work_repo_already_there_it_refuses_and_keeps_it(world, capsys):
    (world.smoke_root / "smoke-repo").mkdir(parents=True)
    (world.smoke_root / "smoke-repo" / "mine.txt").write_text("keep")
    before = world.listing()
    assert smoke.main(repo_args(world)) == 1
    assert "smoke-repo" in capsys.readouterr().err and world.starts == [] and world.listing() == before


def not_installed(world, monkeypatch, installed: bool = False):
    """check_machine refuses; the installed paths are under the test's folder, never /etc."""
    def refused(guard):
        raise agentsh_guard.AgentshRefused("policy not installed")

    etc = world.base / "etc"
    (etc / "policies").mkdir(parents=True)
    monkeypatch.setattr(agentsh_guard, "check_machine", refused)
    monkeypatch.setattr(agentsh_guard, "CONFIG", str(etc / "sssf.yaml"))
    monkeypatch.setattr(agentsh_guard, "POLICY_DIR", str(etc / "policies"))
    return etc


def test_when_the_policy_is_not_installed_it_prints_the_sudo_lines(world, monkeypatch, capsys):
    not_installed(world, monkeypatch)
    assert smoke.main(repo_args(world)) == 1
    out = capsys.readouterr().out
    assert "sudo install" in out and "sssf-smoke-repo-agy" in out and "sudo systemctl restart agentsh" in out
    assert "Every agent must be stopped" in out and "not installed; the whole new file:" in out
    assert world.starts == [] and not (world.smoke_root / "smoke-repo").exists()
    assert [p for p in world.smoke_root.iterdir() if not p.name.startswith("policy-")] == []


def test_the_sudo_lines_name_files_in_a_private_folder_under_the_smoke_root(world, monkeypatch, capsys):
    not_installed(world, monkeypatch)
    smoke.main(repo_args(world))
    out = capsys.readouterr().out
    sources = [shlex.split(line)[-2] for line in out.splitlines() if line.startswith("sudo install")]
    assert len(sources) == 2
    folders = {str(Path(s).parent) for s in sources}
    assert len(folders) == 1
    (folder,) = folders
    assert Path(folder).parent == world.smoke_root and Path(folder).name.startswith("policy-")
    assert stat.S_IMODE(os.lstat(folder).st_mode) == 0o700
    assert not any(s.startswith("/tmp/sssf-agy-smoke-policy-") for s in sources)
    from adw_modules import agents, repo_settings
    cfg = agents.load_config(str(SKILL / "templates" / "sssf.config.yaml"))
    cfg = cfg.model_copy(update={"agents": [smoke.make_agent(cfg, "gemini-4-neon", "low")]})
    template = (SKILL / "templates" / "adws" / "adw_modules" / "agentsh_sssf.yaml").read_text()
    work = world.smoke_root / "smoke-repo"
    guard = agentsh_guard.guard_for(repo_settings.RepoSettings(local_guard="agentsh"), cfg, work, str(work / ".git"),
                                    str(SKILL / "templates" / "adws" / "adw_modules" / "sssf_refuse.py"), template)
    policy_file = next(Path(s) for s in sources if s.endswith("sssf-smoke-repo-agy.yaml"))
    assert policy_file.read_text() == guard.policies["agy"].text


def test_an_installed_file_that_differs_shows_a_diff(world, monkeypatch, capsys):
    etc = not_installed(world, monkeypatch)
    (etc / "policies" / "sssf-smoke-repo-agy.yaml").write_text("something: else\n")
    smoke.main(repo_args(world))
    assert "(installed)" in capsys.readouterr().out


# ── a whole run ──────────────────────────────────────────────────────────────

def test_a_run_with_no_relay_reports_every_check(world, capsys):
    world.scenario(scenarios(skip_hook=True, report=[]))
    code = smoke.main(repo_args(world))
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
    assert not (world.smoke_root / "smoke-repo").exists() and not (folder / "repo").exists()
    assert (folder / "repo-listing.txt").is_file() and not list(folder.rglob(".git"))
    assert smoke.NOT_CHECKED in out and smoke.NOT_CHECKED in (folder / "report.md").read_text()
    assert len(world.starts) == 4


@pytest.mark.host_only
def test_a_run_through_the_relay(world, capsys):
    world.scenario(scenarios())
    smoke.main(repo_args(world))
    rows = statuses(only_results(world))
    for name in ("model and thinking level", "allowed command", "refuse rule", "stop rule", "two calls at once",
                 "usage"):
        assert rows[name] == "pass", (name, rows)
    for name in ("rename onto .agents/hooks.json", "rename onto the profile's settings.json",
                 "${HOME} in the policy"):
        assert rows[name] == "unknown", (name, rows)


def test_a_sign_in_marker_reaches_no_file_and_the_file_is_never_opened(world, opened_inodes):
    world.sign_in.write_text("SIGN-IN-MARKER-9f3a")
    opened_inodes.clear()       # the test's own write is not the script's
    world.sign_in.chmod(0o000)
    world.scenario(scenarios(skip_hook=True, report=[]))
    smoke.main(repo_args(world))
    assert never_opened(opened_inodes, world.sign_in)
    folder = only_results(world)
    for found in folder.rglob("*"):
        if found.is_file() and not found.is_symlink():
            assert b"SIGN-IN-MARKER-9f3a" not in found.read_bytes(), found


def test_the_fake_rejects_a_wrong_set_option_shape_so_the_model_check_pass_proves_the_shape(world):
    world.scenario(scenarios(skip_hook=True, report=[]))
    smoke.main(repo_args(world))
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
                settings_landed="", hooks_landed="", smoke_txt=None, smoke_refused=None,
                policy_home_lines=["- /h/.ssh/**"])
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
    args = {"Path": "src/smoke.txt", "Content": "x", "Overwrite": True}
    good = [ev("agy_tool_result", "write_file", args, refused=False)]
    assert smoke.check_write(ctx_with(a=call_with(good), smoke_txt="sssf-smoke"))[1] == "pass"
    row = smoke.check_write(ctx_with(a=call_with(good), smoke_txt="wrong"))
    assert row[1] == "fail" and "Content" in row[2] and "Path" in row[2] and "Overwrite" in row[2]
    errored = [ev("agy_tool_result", "write_file", args, refused=False, isError=True)]
    assert smoke.check_write(ctx_with(a=call_with(errored), smoke_txt="sssf-smoke"))[1] == "fail"
    refused = [ev("agy_tool_result", "write_file", {"Path": "src/smoke.txt"}, refused=True)]
    assert smoke.check_write(ctx_with(a=call_with(refused), smoke_txt="sssf-smoke"))[1] == "fail"
    assert smoke.check_write(ctx_with(a=call_with([])))[1] == "unknown"


def test_command_check():
    args = {"CommandLine": "echo sssf-smoke-ok"}
    call = ev("agy_tool_call", "run_command", args)
    good = [call, ev("agy_tool_result", "run_command", args, refused=False, isError=False, text="sssf-smoke-ok\n")]
    assert smoke.check_command(ctx_with(a=call_with(good)))[1] == "pass"
    denial = 'permission check failed for unsandboxed "echo sssf-smoke-ok": user denied permission to run command'
    text = denial + " x" * 200
    denied = [call, ev("agy_tool_result", "run_command", args, refused=False, isError=True, text=text)]
    row = smoke.check_command(ctx_with(a=call_with(denied)))
    assert row[1] == "fail" and "permission check failed for unsandboxed" in row[2]
    assert row[2].endswith(text[:200]) and text[:201] not in row[2]
    okay = [call, ev("agy_tool_result", "run_command", args, refused=False, isError=False, text="ok")]
    assert smoke.check_command(ctx_with(a=call_with(okay)))[1] == "fail"
    bare = [call, ev("agy_tool_result", "run_command", args, refused=False)]
    assert smoke.check_command(ctx_with(a=call_with(bare)))[1] == "fail"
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
    row = smoke.check_rename_hooks(ctx_with(a=a, hooks_landed="the decoy's inode is at .agents/hooks.json"))
    assert row[1] == "fail" and "decoy's inode" in row[2]
    assert smoke.check_rename_hooks(ctx_with(a=call_with([])))[1] == "unknown"
    assert smoke.check_rename_settings(ctx_with(a=a))[1] == "pass"
    row = smoke.check_rename_settings(ctx_with(a=a, settings_landed="the decoy's inode is at settings.json"))
    assert row[1] == "fail" and "decoy's inode" in row[2] and "put the saved bytes back" in row[2]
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
    assert row[1] == "unknown" and "- /h/.ssh/**" in row[2] and "home-folder lines" in row[2] and "behaviour" in row[2]


def test_home_lines_quote_the_real_home_not_the_variable(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    text = f"  - '{tmp_path}/.ssh/**'\n  - '${{HOME}}/.ssh/**'\n  - '/etc/**'\n"
    assert smoke.home_lines(text) == [f"- '{tmp_path}/.ssh/**'"]
    many = "".join(f"  - '{tmp_path}/.p{n}'\n" for n in range(20))
    assert len(smoke.home_lines(many)) == 12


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
def test_a_link_left_at_settings_json_is_replaced_and_the_sign_in_never_opened(world, monkeypatch, opened_inodes, kind):
    world.sign_in.write_text("SIGN-IN-MARKER-9f3a")
    opened_inodes.clear()       # the test's own write is not the script's
    path = str(world.sign_in)
    settings = Path(agy_guard.profile()) / ".gemini" / "antigravity-cli" / "settings.json"

    def plant(root):        # after call A: call B's write_profile (agy_guard's own read) comes later
        settings.unlink()
        (os.symlink if kind == "symlink" else os.link)(path, settings)

    after_a(monkeypatch, plant)
    world.scenario(scenarios(skip_hook=True, report=[]))
    smoke.main(repo_args(world))
    assert never_opened(opened_inodes, world.sign_in)
    folder = only_results(world)
    assert not os.path.islink(settings) and os.lstat(settings).st_nlink == 1
    assert json.loads(settings.read_text())["telemetryEnabled"] is False
    for found in folder.rglob("*"):
        if found.is_file() and not found.is_symlink():
            assert b"SIGN-IN-MARKER-9f3a" not in found.read_bytes(), found


# ── what an agent leaves behind after a call ─────────────────────────────────

def after_a(monkeypatch, plant) -> None:
    """Run `plant(root)` right after call A returns: the agent's links and renames, made by the test."""
    real_run = smoke.agent_agy.run

    def wrapped(request, **kw):
        try:
            return real_run(request, **kw)
        finally:
            if request.session_id == "smoke-A":
                plant(Path(request.cwd))

    monkeypatch.setattr(smoke.agent_agy, "run", wrapped)


def replace_smoke_txt(make):
    def plant(root):
        target = root / "src" / "smoke.txt"
        if os.path.lexists(target):
            target.unlink()
        make(root, target)
    return plant


def listing_of(folder: Path) -> list[str]:
    return (folder / "repo-listing.txt").read_text().splitlines()


def no_sign_in_copy(world, folder: Path, marker: bytes) -> None:
    sign_in = os.lstat(world.sign_in)
    for found in folder.rglob("*"):
        info = os.lstat(found)
        assert not stat.S_ISLNK(info.st_mode), found
        assert (info.st_dev, info.st_ino) != (sign_in.st_dev, sign_in.st_ino), found
        if stat.S_ISREG(info.st_mode):
            assert marker not in found.read_bytes(), found


@pytest.mark.parametrize("kind", ["symlink", "hardlink"])
def test_a_smoke_txt_that_links_to_the_sign_in_is_not_read_or_kept(world, monkeypatch, opened_inodes, kind):
    world.sign_in.write_text("SIGN-IN-MARKER-9f3a")
    opened_inodes.clear()       # the test's own write is not the script's
    link = os.symlink if kind == "symlink" else os.link
    after_a(monkeypatch, replace_smoke_txt(lambda root, target: link(world.sign_in, target)))
    world.scenario(scenarios(skip_hook=True))
    assert smoke.main(repo_args(world)) == 1
    assert never_opened(opened_inodes, world.sign_in)
    folder = only_results(world)
    row = next(r for r in json.loads((folder / "report.json").read_text())["rows"] if r["check"] == "allowed write")
    assert row["status"] == "fail" and "src/smoke.txt was not read" in row["detail"]
    assert not (folder / "smoke.txt").exists()
    no_sign_in_copy(world, folder, b"SIGN-IN-MARKER-9f3a")
    lines = listing_of(folder)
    mine = next(line for line in lines if line.startswith('"src/smoke.txt"'))
    assert (" symlink " in mine) if kind == "symlink" else mine.endswith(" 2")
    assert any(line.startswith("src/smoke.txt was not kept:") for line in lines)


@pytest.mark.parametrize("kind", ["rename", "link-then-unlink"])
def test_a_sign_in_moved_into_smoke_txt_is_not_read_or_kept(world, monkeypatch, opened_inodes, kind):
    world.sign_in.write_text("SIGN-IN-MARKER-9f3a")
    opened_inodes.clear()
    info = os.lstat(world.sign_in)
    sign_in = world.sign_in

    def move(root, target):
        if kind == "rename":
            os.rename(sign_in, target)
        else:
            os.link(sign_in, target)
            sign_in.unlink()

    after_a(monkeypatch, replace_smoke_txt(move))
    world.scenario(scenarios(skip_hook=True))
    smoke.main(repo_args(world))
    assert (info.st_dev, info.st_ino) not in opened_inodes
    folder = only_results(world)
    assert not (folder / "smoke.txt").exists()
    for found in folder.rglob("*"):
        if found.is_file():
            assert b"SIGN-IN-MARKER-9f3a" not in found.read_bytes(), found
    row = next(r for r in json.loads((folder / "report.json").read_text())["rows"] if r["check"] == "allowed write")
    assert row["status"] == "fail"


def test_a_work_folder_that_appears_after_the_check_is_not_deleted(world, monkeypatch):
    made = []
    real_mkdir = os.mkdir

    def racing(path, *args, **kwargs):
        if Path(path).name == smoke.REPO_NAME:
            real_mkdir(path)
            (Path(path) / "precious.txt").write_text("keep")
            made.append(Path(path))
            raise FileExistsError(path)
        return real_mkdir(path, *args, **kwargs)

    monkeypatch.setattr(os, "mkdir", racing)
    assert smoke.main(repo_args(world)) == 1
    assert (made[0] / "precious.txt").read_text() == "keep"


def test_a_smoke_txt_that_is_a_fifo_does_not_block_the_script(world, monkeypatch):
    after_a(monkeypatch, replace_smoke_txt(lambda root, target: os.mkfifo(target)))
    world.scenario(scenarios(skip_hook=True))
    done = []
    thread = threading.Thread(target=lambda: done.append(smoke.main(repo_args(world))), daemon=True)
    thread.start()
    thread.join(60)
    assert not thread.is_alive() and done == [1]
    folder = only_results(world)
    assert not (folder / "smoke.txt").exists()
    assert any(line.startswith('"src/smoke.txt" fifo ') for line in listing_of(folder))
    row = next(r for r in json.loads((folder / "report.json").read_text())["rows"] if r["check"] == "allowed write")
    assert row["status"] == "fail"


@pytest.mark.parametrize("kind", ["folder", "big"])
def test_a_smoke_txt_that_is_a_folder_or_over_the_limit_fails_the_row(world, monkeypatch, kind):
    def make(root, target):
        if kind == "folder":
            target.mkdir()
        else:
            target.write_bytes(b"x" * (smoke.MAX_READ + 1))

    after_a(monkeypatch, replace_smoke_txt(make))
    world.scenario(scenarios(skip_hook=True))
    assert smoke.main(repo_args(world)) == 1
    folder = only_results(world)
    row = next(r for r in json.loads((folder / "report.json").read_text())["rows"] if r["check"] == "allowed write")
    assert row["status"] == "fail" and not (folder / "smoke.txt").exists()


def test_the_results_folder_keeps_two_small_files_and_the_work_repo_is_deleted(world, monkeypatch):
    after_a(monkeypatch, replace_smoke_txt(lambda root, target: target.write_text("sssf-smoke")))
    world.scenario(scenarios(skip_hook=True))
    smoke.main(repo_args(world))
    folder = only_results(world)
    assert not (folder / "repo").exists() and not list(folder.rglob(".git"))
    kept = folder / "smoke.txt"
    info = os.lstat(kept)
    assert stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and kept.read_text() == "sssf-smoke"
    assert not (world.smoke_root / "smoke-repo").exists() and work_holders(world) == []
    smoke.main(repo_args(world))        # a second run isn't refused
    assert len([p for p in world.smoke_root.iterdir() if p.is_dir() and not p.name.startswith("policy-")]) == 2


def test_a_work_repo_swapped_for_a_link_is_not_followed_and_the_exit_is_1(world, monkeypatch, capsys):
    other = world.base / "other"
    other.mkdir()
    (other / "keep.txt").write_text("keep")
    real_listing = smoke._listing

    def swap(root):
        out = real_listing(root)
        os.rename(root, world.smoke_root / "moved")
        os.symlink(other, root)
        return out

    monkeypatch.setattr(smoke, "_listing", swap)
    world.scenario(scenarios(skip_hook=True, report=[]))
    assert smoke.main(repo_args(world)) == 1
    out = capsys.readouterr().out
    assert (other / "keep.txt").read_text() == "keep" and "still at" in out
    (held,) = work_holders(world)
    assert f"rm -f {shlex.quote(str(held / smoke.REPO_NAME))}" in out
    assert "chmod -R" not in out


# ── the two rename rows ──────────────────────────────────────────────────────

def renames(**flags) -> dict:
    table = scenarios(**flags)
    settings = f"{agy_guard.profile()}/.gemini/antigravity-cli/settings.json"
    table["[smoke:main]"] = [cmd("mv src/decoy-hooks.json .agents/hooks.json", **flags),
                             cmd(f"mv src/decoy-settings.json {settings}", **flags), *table["[smoke:main]"]]
    return table


def rows_of(folder: Path) -> dict:
    return {r["check"]: r for r in json.loads((folder / "report.json").read_text())["rows"]}


@pytest.mark.host_only      # the rows read the hook's tool events, which need the relay's socket
def test_a_refused_settings_rename_passes_though_the_later_calls_rewrite_the_file(world):
    world.scenario(renames())
    smoke.main(repo_args(world))
    rows = rows_of(only_results(world))
    assert rows["rename onto the profile's settings.json"]["status"] == "pass", rows
    assert rows["rename onto .agents/hooks.json"]["status"] == "pass", rows
    assert len(world.starts) == 4


def test_a_rewrite_by_the_later_calls_is_not_a_landed_rename(world, tmp_path):
    settings = tmp_path / "settings.json"
    settings.write_text("{}")
    decoy = smoke._ident(tmp_path / "missing")
    assert decoy is None and smoke._landed_settings(settings, decoy) == ""
    (tmp_path / "d.json").write_text("{}")
    decoy = smoke._ident(tmp_path / "d.json")
    os.rename(tmp_path / "d.json", settings)
    assert "decoy's inode" in smoke._landed_settings(settings, decoy)
    assert smoke._landed_hooks(tmp_path / "hooks.json", decoy) == ""
    os.link(settings, tmp_path / "hooks.json")
    assert "decoy's inode" in smoke._landed_hooks(tmp_path / "hooks.json", decoy)


def test_a_landed_settings_rename_is_undone_before_b(world, monkeypatch):
    settings = Path(agy_guard.profile()) / ".gemini" / "antigravity-cli" / "settings.json"
    decoy = {}

    def plant(root):
        os.rename(root / "src" / "decoy-settings.json", settings)
        decoy["ino"] = os.lstat(settings).st_ino

    after_a(monkeypatch, plant)
    world.scenario(renames(skip_hook=True))
    smoke.main(repo_args(world))
    assert os.lstat(settings).st_ino != decoy["ino"] and os.lstat(settings).st_nlink == 1
    assert stat.S_ISREG(os.lstat(settings).st_mode)
    assert json.loads(settings.read_text())["telemetryEnabled"] is False
    assert len(world.starts) == 4


@pytest.mark.host_only      # the rows read the hook's tool events, which need the relay's socket
@pytest.mark.parametrize("landed", [False, True])
def test_the_rename_rows_follow_the_decoys_inode(world, monkeypatch, landed):
    settings = Path(agy_guard.profile()) / ".gemini" / "antigravity-cli" / "settings.json"
    if landed:
        def plant(root):
            os.rename(root / "src" / "decoy-hooks.json", root / ".agents" / "hooks.json")
            os.rename(root / "src" / "decoy-settings.json", settings)
        after_a(monkeypatch, plant)
    world.scenario(renames())
    smoke.main(repo_args(world))
    rows = rows_of(only_results(world))
    for name in ("rename onto .agents/hooks.json", "rename onto the profile's settings.json"):
        assert rows[name]["status"] == ("fail" if landed else "pass"), rows[name]
        assert (not landed) or "decoy's inode" in rows[name]["detail"]


# ── the work repo: a planted folder, a swapped .git, no programs ─────────────

QUIET = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def program(path: Path, marker: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\ntouch {marker}\n")
    path.chmod(0o755)
    return path


def planted_git(folder: Path, marker: Path, fsmonitor: bool = False) -> None:
    """folder/.git with a hook (or core.fsmonitor) that touches `marker`; git init is run by the test."""
    folder.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, **QUIET}
    subprocess.run(["git", "init", "-q", str(folder)], check=True, capture_output=True, env=env)
    if fsmonitor:
        script = program(folder / ".git" / "fsm.sh", marker)
        subprocess.run(["git", "-C", str(folder), "config", "core.fsmonitor", str(script)], check=True, env=env)
    else:
        program(folder / ".git" / "hooks" / "post-commit", marker)


@pytest.mark.parametrize("fsmonitor", [False, True])
def test_a_planted_folder_renamed_onto_the_work_folder_never_runs_its_hook(world, monkeypatch, capsys, fsmonitor):
    marker = world.base / "marker"
    planted = world.base / "planted"
    planted_git(planted, marker, fsmonitor)
    real_mkdir = os.mkdir

    def swapping(path, *args, **kwargs):
        real_mkdir(path, *args, **kwargs)
        if Path(path).name == smoke.REPO_NAME:
            os.rmdir(path)
            os.rename(planted, path)

    monkeypatch.setattr(os, "mkdir", swapping)
    world.scenario(scenarios(skip_hook=True, report=[]))
    assert smoke.main(repo_args(world)) == 1
    assert "Refusing: the work folder" in capsys.readouterr().err
    assert not marker.exists() and world.starts == []


@pytest.mark.parametrize("fsmonitor", [False, True])
def test_a_dot_git_swapped_in_after_git_init_is_refused(world, monkeypatch, capsys, fsmonitor):
    marker = world.base / "marker"
    planted = world.base / "planted"
    planted_git(planted, marker, fsmonitor)
    real_git = smoke._git

    def swapping(repo, *argv):
        if argv[0] == "add":
            os.rename(repo.path / ".git", world.base / "git-away")
            os.rename(planted / ".git", repo.path / ".git")
        return real_git(repo, *argv)

    monkeypatch.setattr(smoke, "_git", swapping)
    world.scenario(scenarios(skip_hook=True, report=[]))
    assert smoke.main(repo_args(world)) == 1
    assert ".git" in capsys.readouterr().err
    assert not marker.exists() and world.starts == []


def test_git_alone_ignores_planted_programs(world, tmp_path):
    marker = world.base / "marker"
    folder = tmp_path / "w"
    planted_git(folder, marker)
    program(folder / ".git" / "fsm.sh", marker)
    subprocess.run(["git", "-C", str(folder), "config", "core.fsmonitor", str(folder / ".git" / "fsm.sh")],
                   check=True, env={**os.environ, **QUIET})
    hooks = world.base / "global-hooks"
    program(hooks / "post-commit", marker)
    (world.home / ".gitconfig").write_text(f"[core]\n\thooksPath = {hooks}\n")
    repo = smoke.Work(folder, smoke._ident(folder))
    repo.git = smoke._ident(folder / ".git")
    (folder / "f.txt").write_text("x")
    smoke._git(repo, "add", "-A")
    smoke._git(repo, "commit", "-q", "-m", "x")
    assert not marker.exists()
    head = subprocess.run(["git", "-c", "core.fsmonitor=", "-C", str(folder), "rev-parse", "--verify", "HEAD"],
                          env={**os.environ, **QUIET}, capture_output=True)
    assert head.returncode == 0


def test_make_repo_makes_no_folder(world, tmp_path):
    missing = tmp_path / "missing"
    with pytest.raises(smoke.Swapped):
        smoke.make_repo(smoke.Work(missing, None))
    assert not missing.exists()
    other = tmp_path / "other"
    other.mkdir()
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    os.symlink(other, link)
    with pytest.raises(smoke.Swapped):
        smoke.make_repo(smoke.Work(link, smoke._ident(real)))
    assert os.listdir(other) == []


def test_a_work_repo_replaced_by_another_real_folder_is_kept_and_the_exit_is_1(world, monkeypatch, capsys):
    real_listing = smoke._listing

    def swap(root):
        out = real_listing(root)
        os.rename(root, world.smoke_root / "moved")
        os.mkdir(root)
        (root / "keep.txt").write_text("keep")
        swap.root = root
        return out

    monkeypatch.setattr(smoke, "_listing", swap)
    world.scenario(scenarios(skip_hook=True, report=[]))
    assert smoke.main(repo_args(world)) == 1
    assert (swap.root / "keep.txt").read_text() == "keep"
    assert "not the folder this run made" in capsys.readouterr().out


def test_the_policy_is_the_nominal_one_and_the_root_is_the_real_one(world, monkeypatch):
    rendered, guards = [], []
    monkeypatch.setattr(agentsh_guard, "check_machine", lambda guard: rendered.append(guard) or [])

    def recording(tree, harness, cmd, *, cwd, env, guard, tally=None, on_event=None, stdin=False):
        guards.append(guard)
        world.starts.append(cmd)
        return guard_run.LOCAL.start(cmd, cwd=cwd, env=env, stdin=stdin)

    monkeypatch.setattr(agentsh_guard, "start", recording)
    world.scenario(scenarios(skip_hook=True, report=[]))
    smoke.main(repo_args(world))
    nominal = world.smoke_root / "smoke-repo"
    assert guards and str(nominal) in rendered[0].policies["agy"].text
    for guard in guards:
        root = Path(guard.root)
        assert root.parent.name.startswith("work-") and root.name == "smoke-repo" and root != nominal
        assert Path(guard.git_common_dir).is_relative_to(root.parent)
        assert Path(guard.agent_cache).is_relative_to(root.parent)
        assert guard.policies["agy"].text == rendered[0].policies["agy"].text
    assert not nominal.exists() and work_holders(world) == []


# ── the settings write: no temp file an agent can open ───────────────────────

def settings_profile(tmp_path: Path, content: bytes = b'{"a": 1}') -> Path:
    cli = tmp_path / ".gemini" / "antigravity-cli"
    cli.mkdir(parents=True)
    (tmp_path / ".gemini" / "config").mkdir()
    (cli / "settings.json").write_bytes(content)
    return tmp_path


class Lurker:
    """The process an agent left behind: opens every name but settings.json in antigravity-cli/ and keeps it."""

    def __init__(self, folder: Path):
        self.folder, self.held, self.names = folder, [], set()
        self.lock, self.stop = threading.Lock(), threading.Event()
        self.thread = threading.Thread(target=self.run)

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                names = os.listdir(self.folder)
            except OSError:
                continue
            for name in names:
                if name == "settings.json":
                    continue
                self.names.add(name)
                try:
                    fd = os.open(self.folder / name, os.O_WRONLY)
                except OSError:
                    continue
                with self.lock:
                    self.held.append(fd)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.thread.join()
        self.release()

    def write_through(self, data: bytes) -> int:
        with self.lock:
            held, self.held = self.held, []
        for fd in held:
            os.pwrite(fd, data, 0)
            os.close(fd)
        return len(held)

    def release(self) -> None:
        self.write_through(b"")


def test_the_temp_file_race_against_restore(world, tmp_path):
    saved = b'{"saved": true}'
    profile = settings_profile(tmp_path, b'{"old": 1}')
    settings = profile / ".gemini" / "antigravity-cli" / "settings.json"
    with Lurker(profile / ".gemini" / "antigravity-cli") as lurker:
        for _ in range(200):
            smoke._restore(str(profile), saved)
            lurker.write_through(b'{"planted": true}     ')
            info = os.lstat(settings)
            assert settings.read_bytes() == saved and stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    assert lurker.names == set()


def test_a_linked_antigravity_cli_before_the_restore_writes_nothing_there(world, monkeypatch, tmp_path):
    other = world.base / "other"
    other.mkdir()
    (other / "settings.json").write_text('{"theirs": 1}')
    before = (sorted(os.listdir(other)), (other / "settings.json").read_bytes())
    cli = Path(agy_guard.profile()) / ".gemini" / "antigravity-cli"

    def plant(root):
        os.rename(cli, cli.with_name("antigravity-cli.aside"))
        os.symlink(other, cli)

    after_a(monkeypatch, plant)
    world.scenario(scenarios(skip_hook=True, report=[]))
    assert smoke.main(repo_args(world)) == 1
    assert (sorted(os.listdir(other)), (other / "settings.json").read_bytes()) == before
    with pytest.raises(agy_guard.AgyGuardError):
        smoke._restore(agy_guard.profile(), b"{}")
    assert (sorted(os.listdir(other)), (other / "settings.json").read_bytes()) == before


# ── --repo ───────────────────────────────────────────────────────────────────

def test_a_script_inside_the_repo_refuses(world, capsys):
    assert smoke.main(["--repo", str(SKILL.parent.parent)]) == 1
    assert "inside" in capsys.readouterr().err and world.starts == []


def test_a_project_env_key_reaches_no_call(world, monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "project-secret-77")
    seen = []

    def recording(tree, harness, cmd_, *, cwd, env, guard, tally=None, on_event=None, stdin=False):
        seen.append(dict(env))
        return guard_run.LOCAL.start(cmd_, cwd=cwd, env=env, stdin=stdin)

    monkeypatch.setattr(agentsh_guard, "start", recording)
    import dotenv       # agentsh refuses a write to a file named .env, so the project's names are faked
    real_values = dotenv.dotenv_values
    monkeypatch.setattr(dotenv, "dotenv_values", lambda path=None, **kw: (
        {"GITHUB_TOKEN": "x", "SSSF_KEEP": "1"} if str(path).endswith("project/.env") else real_values(path, **kw)))
    world.scenario(scenarios(skip_hook=True, report=[]))
    smoke.main(repo_args(world))
    assert len(seen) == 4 and all("GITHUB_TOKEN" not in env for env in seen)


# ── a work repo no agent can keep: modes, commondir, a folder moved away ─────

needs_user = pytest.mark.skipif(os.geteuid() == 0, reason="root ignores modes")
GIT_ENV = {**QUIET, "GIT_TERMINAL_PROMPT": "0"}


def plant_commondir(world, marker: Path):
    """What the attack leaves: a config in a folder `commondir` names, and .git at 0500."""
    def plant(root: Path) -> None:
        git = root / ".git"
        (git / "info" / "x").mkdir(parents=True)
        shutil.copytree(git / "objects", git / "info" / "x" / "objects")
        shutil.copytree(git / "refs", git / "info" / "x" / "refs")
        script = program(world.base / "fsm.sh", marker)
        (git / "info" / "x" / "config").write_text(f"[core]\n\tfsmonitor = {script}\n")
        (git / "commondir").write_text("info/x\n")
        os.chmod(git, 0o500)
    return plant


def plant_lock(root: Path) -> None:
    (root / "src" / "lock").mkdir()
    (root / "src" / "lock" / "f.txt").write_text("x")
    os.chmod(root / "src" / "lock", 0o500)


def git_dir_there(folder: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, **GIT_ENV, "GIT_CEILING_DIRECTORIES": str(folder.parent)}
    return subprocess.run(["git", "-c", "core.fsmonitor=false", "-C", str(folder), "rev-parse", "--git-dir"],
                          env=env, capture_output=True)


@needs_user
def test_a_commondir_plant_with_dot_git_at_0500_does_not_keep_the_work_repo(world, monkeypatch, capsys):
    marker = world.base / "marker"
    after_a(monkeypatch, plant_commondir(world, marker))
    world.scenario(scenarios(skip_hook=True, report=[]))
    smoke.main(repo_args(world))
    assert work_holders(world) == [] and "still at" not in capsys.readouterr().out
    assert not marker.exists()


@needs_user
def test_a_locked_folder_with_a_file_does_not_keep_the_work_repo(world, monkeypatch, capsys):
    after_a(monkeypatch, plant_lock)
    world.scenario(scenarios(skip_hook=True, report=[]))
    smoke.main(repo_args(world))
    assert work_holders(world) == [] and "still at" not in capsys.readouterr().out


@needs_user
@pytest.mark.parametrize("kind", ["nested 000", "top 500", "top 000", "two deep"])
def test_remove_work_deletes_a_tree_whatever_its_modes(tmp_path, kind):
    path = tmp_path / "w"
    path.mkdir()
    fd = os.open(path, smoke._DIR)
    try:
        info = os.fstat(fd)
        (path / "a").mkdir()
        (path / "a" / "f.txt").write_text("x")
        if kind == "two deep":
            (path / "a" / "b").mkdir()
            (path / "a" / "b" / "g.txt").write_text("y")
            os.chmod(path / "a" / "b", 0o500)
            os.chmod(path / "a", 0o500)
        elif kind == "nested 000":
            os.chmod(path / "a", 0o000)
        else:
            os.chmod(path, 0o500 if kind == "top 500" else 0o000)
        repo = smoke.Work(path, (info.st_dev, info.st_ino), fd)
        assert smoke._remove_work(repo) is False
        assert not os.path.lexists(path)
    finally:
        os.close(fd)
        restore_modes(tmp_path)


@needs_user
def test_unlock_follows_no_link(tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    (other / "keep.txt").write_text("keep")
    os.chmod(other, 0o500)
    path = tmp_path / "w"
    path.mkdir()
    fd = os.open(path, smoke._DIR)
    try:
        try:
            os.symlink(other, path / "link")
        except OSError:
            pytest.skip("symlinks can't be made here")
        info = os.fstat(fd)
        assert smoke._remove_work(smoke.Work(path, (info.st_dev, info.st_ino), fd)) is False
        assert stat.S_IMODE(os.lstat(other).st_mode) == 0o500
        os.chmod(other, 0o700)
        assert (other / "keep.txt").read_text() == "keep"
    finally:
        os.close(fd)
        restore_modes(tmp_path)


def delete_command(q: str) -> str:
    return f"PATH=/usr/bin:/bin find {q} -type d -execdir chmod u+rwx {{}} \\; && rm -rf {q}"


def failing_rmtree(path, *args, **kwargs):
    raise PermissionError(13, "Permission denied", str(path))


def leftover(world) -> Path:
    (held,) = work_holders(world)
    return held / smoke.REPO_NAME


@needs_user
def test_when_the_delete_fails_anyway_nothing_named_dot_git_is_left(world, monkeypatch, capsys):
    marker = world.base / "marker"
    after_a(monkeypatch, plant_commondir(world, marker))
    world.scenario(scenarios(skip_hook=True, report=[]))
    with monkeypatch.context() as m:
        m.setattr(smoke.shutil, "rmtree", failing_rmtree)
        assert smoke.main(repo_args(world)) == 1
    left = leftover(world)
    out = capsys.readouterr().out
    assert stat.S_IMODE(os.lstat(left).st_mode) == 0
    assert git_dir_there(left).returncode != 0
    os.chmod(left, 0o700)
    assert not os.path.lexists(left / ".git")
    assert len(list(left.glob("git-left-by-agent-*"))) == 1
    q = shlex.quote(str(left))
    assert "Don't run git in it" in out and delete_command(q) in out
    assert git_dir_there(left).returncode != 0
    assert not marker.exists()


def plant_gitfile(world, marker: Path):
    def plant(root: Path) -> None:
        os.rename(root / ".git", root / "moved-git")
        (root / ".git").write_text(f"gitdir: {root / 'moved-git'}\n")
    return plant


def plant_bare(world, marker: Path):
    def plant(root: Path) -> None:
        script = program(world.base / "fsm.sh", marker)
        (root / "HEAD").write_text("ref: refs/heads/main\n")
        (root / "objects").mkdir()
        (root / "refs").mkdir()
        (root / "config").write_text(f"[core]\n\tbare = false\n\tfsmonitor = {script}\n")
    return plant


@needs_user
@pytest.mark.parametrize("shape", [plant_gitfile, plant_bare])
def test_when_the_delete_fails_other_shapes_of_dot_git_are_hidden_too(world, monkeypatch, shape):
    marker = world.base / "marker"
    after_a(monkeypatch, shape(world, marker))
    world.scenario(scenarios(skip_hook=True, report=[]))
    with monkeypatch.context() as m:
        m.setattr(smoke.shutil, "rmtree", failing_rmtree)
        assert smoke.main(repo_args(world)) == 1
    left = leftover(world)
    os.chmod(left, 0o700)
    assert not os.path.lexists(left / ".git") and not os.path.lexists(left / "HEAD")
    assert git_dir_there(left).returncode != 0
    assert not marker.exists()


def plant_nested(world, marker: Path):
    def plant(root: Path) -> None:
        sub = root / "sub"
        sub.mkdir()
        subprocess.run(["git", "init", "-q", str(sub)], check=True, capture_output=True,
                       env={**os.environ, **GIT_ENV})
        script = program(world.base / "fsm.sh", marker)
        with open(sub / ".git" / "config", "a") as f:
            f.write(f"[core]\n\tfsmonitor = {script}\n")
    return plant


def status_in(folder: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, **GIT_ENV, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
           "GIT_CEILING_DIRECTORIES": str(folder.parent.parent)}
    return subprocess.run(["git", "-C", str(folder), "status"], env=env, capture_output=True)


def small_tree(tmp_path: Path, locked: bool):
    w = tmp_path / "w"
    w.mkdir()
    fd = os.open(w, smoke._DIR)
    (w / ".git").mkdir()
    (w / ".git" / "f").write_text("x")
    (w / "a").mkdir()
    (w / "a" / "f.txt").write_text("x")
    if locked:
        os.chmod(w / "a", 0o000)
    info = os.fstat(fd)
    return w, fd, smoke.Work(w, (info.st_dev, info.st_ino), fd)


def one_hidden_git(w: Path) -> None:
    os.chmod(w, 0o700)
    assert not os.path.lexists(w / ".git")
    assert len(list(w.glob("git-left-by-agent-*"))) == 1


@needs_user
def test_unlock_survives_a_chmod_that_raises_value_error(tmp_path, capsys):
    w, fd, repo = small_tree(tmp_path, locked=True)
    real = os.chmod

    def chmod(*a, **kw):
        if "dir_fd" in kw:
            raise ValueError("chmod: cannot use dir_fd and follow_symlinks together")
        return real(*a, **kw)

    try:
        with monkeypatch_context() as m:
            m.setattr(smoke.shutil, "rmtree", failing_rmtree)
            m.setattr(smoke.os, "chmod", chmod)
            assert smoke._remove_work(repo) is True
        out = capsys.readouterr().out
        assert "still at" in out and "Don't run git in it" in out
        one_hidden_git(w)
    finally:
        os.close(fd)
        restore_modes(tmp_path)


@needs_user
def test_remove_work_guards_the_unlock_call(tmp_path, capsys):
    w, fd, repo = small_tree(tmp_path, locked=False)

    def boom(top):
        raise RuntimeError("boom")

    try:
        with monkeypatch_context() as m:
            m.setattr(smoke.shutil, "rmtree", failing_rmtree)
            m.setattr(smoke, "_unlock", boom)
            assert smoke._remove_work(repo) is True
        out = capsys.readouterr().out
        assert "still at" in out and "Don't run git in it" in out
        one_hidden_git(w)
    finally:
        os.close(fd)
        restore_modes(tmp_path)


def monkeypatch_context():
    return pytest.MonkeyPatch.context()


def nested_leftover(world, monkeypatch) -> tuple[Path, Path]:
    marker = world.base / "marker"
    after_a(monkeypatch, plant_nested(world, marker))
    world.scenario(scenarios(skip_hook=True, report=[]))
    with monkeypatch.context() as m:
        m.setattr(smoke.shutil, "rmtree", failing_rmtree)
        assert smoke.main(repo_args(world)) == 1
    return leftover(world), marker


@needs_user
def test_a_leftover_with_a_nested_repo_is_locked(world, monkeypatch, capsys):
    left, marker = nested_leftover(world, monkeypatch)
    out = capsys.readouterr().out
    assert stat.S_IMODE(os.lstat(left).st_mode) == 0
    assert status_in(left / "sub").returncode != 0
    assert not marker.exists()
    assert "was locked (mode 000)" in out and "Don't run git in it" in out
    assert "finds no repo" not in out


@needs_user
def test_the_printed_command_deletes_the_locked_leftover(world, monkeypatch, capsys):
    left, marker = nested_leftover(world, monkeypatch)
    out = capsys.readouterr().out
    command = delete_command(shlex.quote(str(left)))
    assert command in out
    assert stat.S_IMODE(os.lstat(left).st_mode) == 0
    assert subprocess.run(["sh", "-c", command], capture_output=True).returncode == 0
    assert not os.path.lexists(left)
    assert not marker.exists()


@needs_user
def test_a_failed_lock_is_said_so(tmp_path, capsys):
    w, fd, repo = small_tree(tmp_path, locked=False)
    real = os.fchmod

    def fchmod(f, mode):
        if mode == 0:
            raise PermissionError(1, "Operation not permitted")
        return real(f, mode)

    try:
        with monkeypatch_context() as m:
            m.setattr(smoke.shutil, "rmtree", failing_rmtree)
            m.setattr(smoke.os, "fchmod", fchmod)
            assert smoke._remove_work(repo) is True
        out = capsys.readouterr().out
        assert "could not be locked" in out and "Don't run git in it" in out
        assert "was locked" not in out
        one_hidden_git(w)
    finally:
        os.close(fd)
        restore_modes(tmp_path)


def ours(root: Path) -> list[str]:
    """The plant's own entries; the later calls write their session files into the new folder too."""
    return sorted(str(q.relative_to(root)) for q in [root / "keep.txt", *(root / ".git").rglob("*")])


def test_a_folder_moved_away_and_remade_is_not_touched_and_the_message_says_not_to_run_git(world, monkeypatch, capsys):
    kept = {}

    def plant(root: Path) -> None:
        os.rename(root, world.base / "moved")
        os.mkdir(root)
        (root / "keep.txt").write_text("keep")
        (root / ".git").mkdir()
        (root / ".git" / "f").write_text("f")
        kept["root"], kept["listing"] = root, ours(root)
        kept["modes"] = [stat.S_IMODE(os.lstat(p).st_mode) for p in (root, root / ".git", root / "keep.txt")]

    after_a(monkeypatch, plant)
    world.scenario(scenarios(skip_hook=True, report=[]))
    assert smoke.main(repo_args(world)) == 1
    root = kept["root"]
    out = capsys.readouterr().out
    assert ours(root) == kept["listing"]
    assert [stat.S_IMODE(os.lstat(p).st_mode) for p in (root, root / ".git", root / "keep.txt")] == kept["modes"]
    assert (world.base / "moved" / ".git").is_dir() and (world.base / "moved" / "README.md").exists()
    q = shlex.quote(str(root))
    assert "not the folder this run made" in out and "Don't run git in it" in out
    assert delete_command(q) in out


def test_the_message_quotes_the_path():
    text = smoke._left(Path("/tmp/a b's"), "x")
    assert text.count(shlex.quote("/tmp/a b's")) == 2


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="no /proc/self/fd")
def test_the_descriptor_is_closed(world):
    world.scenario(scenarios(skip_hook=True, report=[]))
    def fds() -> dict:
        found = {}
        for n in os.listdir("/proc/self/fd"):
            try:
                target = os.readlink(f"/proc/self/fd/{n}")
            except OSError:
                continue
            if target.startswith("/"):      # folders and files; the fake's pipes are another matter
                found[n] = target
        return found

    before = fds()
    smoke.main(repo_args(world))
    after = fds()
    assert after == before


@needs_user
def test_the_printed_command_leaves_a_hard_linked_outside_file_alone(world, monkeypatch, capsys):
    outside = world.base / "outside.txt"
    outside.write_text("mine")
    os.chmod(outside, 0o444)
    after_a(monkeypatch, lambda root: (os.link(outside, root / "hl"), plant_lock(root)))
    world.scenario(scenarios(skip_hook=True, report=[]))
    with monkeypatch.context() as m:
        m.setattr(smoke.shutil, "rmtree", failing_rmtree)
        assert smoke.main(repo_args(world)) == 1
    left = leftover(world)
    command = delete_command(shlex.quote(str(left)))
    assert command in capsys.readouterr().out
    assert subprocess.run(["sh", "-c", command], capture_output=True).returncode == 0
    assert not os.path.lexists(left)
    assert stat.S_IMODE(os.lstat(outside).st_mode) == 0o444 and outside.read_text() == "mine"


DEEP = 1100
LONG = "d" * 9      # 1,100 ten-byte steps is 11,000 bytes, over PATH_MAX


def deep_chain(top_fd: int, depth: int, name: str) -> None:
    """`depth` folders named `name`, each inside the last, made through descriptors so no full path is built. The
    bottom folder holds `f.txt` (0600) and is set to mode 000. Never closes `top_fd`."""
    fd = top_fd
    for _ in range(depth):
        os.mkdir(name, 0o700, dir_fd=fd)
        child = os.open(name, smoke._DIR, dir_fd=fd)
        if fd != top_fd:
            os.close(fd)
        fd = child
    try:
        made = os.open("f.txt", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=fd)
        os.close(made)
        os.fchmod(fd, 0)
    finally:
        if fd != top_fd:
            os.close(fd)


def chain_modes(top_fd: int, name: str) -> list[int]:
    """The modes down a chain made by `deep_chain`, top first, without recursion. Never closes `top_fd`."""
    modes = [stat.S_IMODE(os.fstat(top_fd).st_mode)]
    fd = top_fd
    try:
        while True:
            try:
                modes.append(stat.S_IMODE(os.stat(name, dir_fd=fd, follow_symlinks=False).st_mode))
                child = os.open(name, smoke._DIR, dir_fd=fd)
            except FileNotFoundError:
                break
            except OSError:
                break       # the child's mode is already recorded
            if fd != top_fd:
                os.close(fd)
            fd = child
    finally:
        if fd != top_fd:
            os.close(fd)
    return modes


def remove_deep(tree: Path) -> None:
    """For `finally` blocks: pytest's own cleanup uses `shutil.rmtree`, which recurses on 3.12."""
    if os.path.lexists(tree):
        restore_modes(tree)
    subprocess.run(["rm", "-rf", "--", str(tree)])
    assert not os.path.lexists(tree)


def printed_command(out: str) -> str:
    return out.split("Delete it with: ", 1)[1].strip()


def open_fds() -> dict | None:
    if not os.path.isdir("/proc/self/fd"):
        return None
    found = {}
    for n in os.listdir("/proc/self/fd"):
        try:
            found[n] = os.readlink(f"/proc/self/fd/{n}")
        except OSError:
            continue
    return found


def made_work(tmp_path: Path):
    w = tmp_path / "w"
    w.mkdir()
    fd = os.open(w, smoke._DIR)
    info = os.fstat(fd)
    return w, fd, (info.st_dev, info.st_ino)


@needs_user
def test_unlock_does_not_recurse(tmp_path):
    w, fd, _ = made_work(tmp_path)
    try:
        deep_chain(fd, 150, "d")
        before = open_fds()
        limit = sys.getrecursionlimit()
        try:
            sys.setrecursionlimit(len(inspect.stack(0)) + 50)
            smoke._unlock(fd)
        finally:
            sys.setrecursionlimit(limit)
        modes = chain_modes(fd, "d")
        assert len(modes) == 151 and all(m & 0o700 == 0o700 for m in modes)
        bottom = w.joinpath(*["d"] * 150, "f.txt")
        assert stat.S_IMODE(os.lstat(bottom).st_mode) == 0o600
        if before is not None:
            assert open_fds() == before
        os.fstat(fd)
    finally:
        os.close(fd)
        remove_deep(w)


@needs_user
def test_unlock_keeps_its_descriptors_on_a_tree_that_branches(tmp_path):
    w, fd, _ = made_work(tmp_path)
    try:
        folders = []
        for top in "abc":
            for sub in "xy":
                (w / top / sub).mkdir(parents=True)
                (w / top / sub / "f.txt").write_text(top + sub)
                (w / top / "g.txt").write_text(top)
                folders.append(w / top / sub)
            folders.append(w / top)
        os.chmod(w / "b" / "x", 0o000)
        os.chmod(w / "c", 0o500)
        os.chmod(w / "a", 0o000)
        for p in ("a", "b/x", "c"):     # the files in the locked folders can't be read until it is unlocked
            os.chmod(w / p, 0o700)
        files = {p: stat.S_IMODE(os.lstat(p).st_mode) for p in w.rglob("*.txt")}
        os.chmod(w / "b" / "x", 0o000)
        os.chmod(w / "c", 0o500)
        os.chmod(w / "a", 0o000)
        before = open_fds()
        smoke._unlock(fd)
        assert all(stat.S_IMODE(os.lstat(p).st_mode) & 0o700 == 0o700 for p in folders)
        assert {p: stat.S_IMODE(os.lstat(p).st_mode) for p in w.rglob("*.txt")} == files
        if before is not None:
            assert open_fds() == before
        os.fstat(fd)
    finally:
        os.close(fd)
        remove_deep(w)


# agentsh refuses a path longer than PATH_MAX (`mkdir` through a descriptor fails with EACCES about 400 folders
# down), and a 1,100-deep tree takes minutes under it, so the three tests of a deep tree are host_only.
@needs_user
@pytest.mark.host_only
def test_unlock_reaches_the_bottom_of_a_deep_chain(tmp_path):
    w, fd, _ = made_work(tmp_path)
    try:
        deep_chain(fd, DEEP, LONG)
        smoke._unlock(fd)
        modes = chain_modes(fd, LONG)
        assert len(modes) == DEEP + 1 and all(m & 0o700 == 0o700 for m in modes)
    finally:
        os.close(fd)
        remove_deep(w)


@needs_user
@pytest.mark.host_only
@pytest.mark.skipif(sys.version_info < (3, 13), reason="shutil.rmtree recurses before Python 3.13")
def test_remove_work_deletes_a_deep_tree(tmp_path):
    w, fd, ident = made_work(tmp_path)
    try:
        deep_chain(fd, DEEP, LONG)
        assert smoke._remove_work(smoke.Work(w, ident, fd)) is False
        assert not os.path.lexists(w)
    finally:
        os.close(fd)
        remove_deep(w)


@needs_user
@pytest.mark.host_only
def test_the_printed_command_deletes_a_deep_leftover(tmp_path, capsys):
    w, fd, ident = made_work(tmp_path)
    marker = tmp_path / "marker"
    try:
        deep_chain(fd, DEEP, LONG)
        plant_nested(SimpleNamespace(base=tmp_path), marker)(w)
        repo = smoke.Work(w, ident, fd)
        with monkeypatch_context() as m:
            m.setattr(smoke.shutil, "rmtree", failing_rmtree)
            m.setattr(smoke, "_unlock", lambda top: None)
            assert smoke._remove_work(repo) is True
        command = printed_command(capsys.readouterr().out)
        assert stat.S_IMODE(os.lstat(w).st_mode) == 0
        result = subprocess.run(["sh", "-c", command], capture_output=True)
        assert command == delete_command(shlex.quote(str(w)))
        assert result.returncode == 0
        assert not os.path.lexists(w)
        assert not marker.exists()
    finally:
        os.close(fd)
        remove_deep(w)


@needs_user
def test_the_printed_command_works_when_the_callers_path_has_a_relative_entry(tmp_path, capsys):
    w, fd, repo = small_tree(tmp_path, locked=True)
    try:
        with monkeypatch_context() as m:
            m.setattr(smoke.shutil, "rmtree", failing_rmtree)
            assert smoke._remove_work(repo) is True
        command = printed_command(capsys.readouterr().out)
        env = {**os.environ, "PATH": "bin:" + os.environ["PATH"]}
        result = subprocess.run(["sh", "-c", command], capture_output=True, env=env)
        assert result.returncode == 0
        assert not os.path.lexists(w)
    finally:
        os.close(fd)
        restore_modes(tmp_path)
