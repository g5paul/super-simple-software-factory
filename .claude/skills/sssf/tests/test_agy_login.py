"""`just agy-login`'s script (scripts/agy_login.py), against a stand-in binary.

The stand-in is a small Python script the test writes. It appends its argv, working folder, environment and the
bytes of the profile's settings.json to a log, and makes the sign-in file when told to. HOME is a temp folder
and the pinned checksum is patched, so the real binary check runs. The real agy is never run.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_login.py
"""

from __future__ import annotations

import builtins
import hashlib
import importlib.util
import io
import json
import os
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import agent_agy, agy_guard  # noqa: E402

_spec = importlib.util.spec_from_file_location("agy_login", SKILL / "scripts" / "agy_login.py")
agy_login = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(agy_login)

STAND_IN = '''#!/usr/bin/python3
import json, os, sys
settings = os.path.join(os.environ["HOME"], ".gemini", "antigravity-cli", "settings.json")
with open(os.environ["STANDIN_LOG"], "a") as log:
    log.write(json.dumps({"argv": sys.argv, "cwd": os.getcwd(), "env": dict(os.environ),
                          "settings": open(settings).read() if os.path.exists(settings) else None}) + "\\n")
if os.environ.get("STANDIN_SIGN_IN"):
    path = os.path.join(os.environ["HOME"], ".gemini", "antigravity-cli", "antigravity-oauth-token")
    open(path, "w").write("")
sys.exit(int(os.environ.get("STANDIN_EXIT", "0")))
'''


class Setup:
    def __init__(self, tmp_path: Path, monkeypatch):
        self.tmp = tmp_path
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.monkeypatch = monkeypatch
        monkeypatch.setenv("HOME", str(self.home))
        monkeypatch.delenv("SSSF_ADW_ID", raising=False)
        monkeypatch.setenv("STANDIN_LOG", str(tmp_path / "standin.log"))
        monkeypatch.delenv("STANDIN_SIGN_IN", raising=False)
        monkeypatch.delenv("STANDIN_EXIT", raising=False)

    @property
    def binary(self) -> Path:
        return Path(agy_guard.binary_path())

    def install(self, text: str = STAND_IN, pin: bool = True) -> None:
        self.binary.parent.mkdir(parents=True)
        self.binary.write_text(text)
        self.binary.chmod(0o555)
        sha = hashlib.sha256(text.encode()).hexdigest() if pin else "0" * 64
        self.monkeypatch.setattr(agy_guard, "AGY_SHA256", sha)

    @property
    def sign_in(self) -> Path:
        return Path(agy_guard.sign_in_path(agy_guard.profile()))

    def make_sign_in(self, mode: int = 0o600) -> None:
        self.sign_in.parent.mkdir(parents=True, exist_ok=True)
        self.sign_in.write_text("")
        self.sign_in.chmod(mode)

    def runs(self) -> list[dict]:
        log = self.tmp / "standin.log"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


@pytest.fixture
def setup(tmp_path, monkeypatch):
    return Setup(tmp_path, monkeypatch)


def repo_args(setup) -> list[str]:
    """`--repo` for a project: an empty folder with .git/."""
    proj = setup.tmp / "project"
    (proj / ".git").mkdir(parents=True, exist_ok=True)
    return ["--repo", str(proj)]


def fake_project_env(monkeypatch, names: dict) -> None:
    """The project's .env, faked: agentsh refuses a write to a file named .env."""
    monkeypatch.setattr(agy_login, "dotenv_values", lambda path: dict(names))


def test_inside_a_run_it_refuses_and_the_binary_does_not_start(setup, monkeypatch, capsys):
    setup.install()
    monkeypatch.setenv("SSSF_ADW_ID", "adw1")
    assert agy_login.main(repo_args(setup)) == 1
    assert "SSSF_ADW_ID" in capsys.readouterr().err and setup.runs() == []


def test_with_no_binary_it_refuses(setup, capsys):
    assert agy_login.main(repo_args(setup)) == 1
    assert "just agy-install" in capsys.readouterr().err and setup.runs() == []


def test_with_a_wrong_checksum_it_refuses(setup, capsys):
    setup.install(pin=False)
    assert agy_login.main(repo_args(setup)) == 1
    assert "just agy-install" in capsys.readouterr().err and setup.runs() == []


def test_the_binary_gets_the_drivers_argv_folder_and_environment(setup, monkeypatch):
    setup.install()
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_NAME", "CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.setenv(key, "secret")
    monkeypatch.setenv("STANDIN_SIGN_IN", "1")
    assert agy_login.main(repo_args(setup)) == 0
    (ran,) = setup.runs()
    profile = agy_guard.profile()
    assert ran["argv"] == [agy_guard.binary_path(), "acp", "--login"]
    assert os.path.realpath(ran["cwd"]) == os.path.realpath(profile)
    env = ran["env"]
    assert env["HOME"] == profile and env["SSH_CONNECTION"] == "127.0.0.1 1 127.0.0.1 22"
    assert env["AGY_ACP_FORCE_FILE_STORAGE"] == "1" and env["AGY_CLI_DISABLE_AUTO_UPDATE"] == "true"
    assert not [k for k in env if k.startswith(agent_agy.KEY_PREFIXES)]
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env


def test_the_settings_are_written_before_the_binary_starts(setup, monkeypatch):
    setup.install()
    monkeypatch.setenv("STANDIN_SIGN_IN", "1")
    assert agy_login.main(repo_args(setup)) == 0
    (ran,) = setup.runs()
    assert json.loads(ran["settings"])["telemetryEnabled"] is False


def test_a_signed_in_profile_returns_0_and_prints_the_path_even_at_mode_000(setup, capsys):
    setup.install()
    setup.make_sign_in(0o000)
    assert agy_login.main(repo_args(setup)) == 0
    assert str(setup.sign_in) in capsys.readouterr().out
    setup.sign_in.chmod(0o600)


def test_the_sign_in_file_is_never_opened(setup, monkeypatch):
    setup.install()
    setup.make_sign_in(0o000)
    info = os.lstat(setup.sign_in)
    seen = []
    real_open, real_io_open, real_os_open = builtins.open, io.open, os.open

    def note(fd):
        got = os.fstat(fd)
        seen.append((got.st_dev, got.st_ino))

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
    assert agy_login.main(repo_args(setup)) == 0
    assert (info.st_dev, info.st_ino) not in seen


def test_no_sign_in_after_the_binary_ends_returns_1(setup, capsys):
    setup.install()
    assert agy_login.main(repo_args(setup)) == 1
    assert "just agy-login" in capsys.readouterr().err


def test_a_binary_that_exits_1_returns_1(setup, monkeypatch, capsys):
    setup.install()
    monkeypatch.setenv("STANDIN_EXIT", "1")
    monkeypatch.setenv("STANDIN_SIGN_IN", "1")
    assert agy_login.main(repo_args(setup)) == 1
    assert "exited 1" in capsys.readouterr().err


def test_a_hub_env_key_does_not_reach_the_binary(setup, monkeypatch):
    setup.install()
    monkeypatch.setattr(agent_agy.guard_env, "DOTENV_KEYS", frozenset({"GITHUB_TOKEN", "E2B_API_KEY"}))
    monkeypatch.setenv("GITHUB_TOKEN", "hub-secret")
    monkeypatch.setenv("E2B_API_KEY", "hub-secret")
    monkeypatch.setenv("STANDIN_SIGN_IN", "1")
    assert agy_login.main(repo_args(setup)) == 0
    (ran,) = setup.runs()
    assert "GITHUB_TOKEN" not in ran["env"] and "E2B_API_KEY" not in ran["env"]


def test_a_project_env_key_does_not_reach_the_binary(setup, monkeypatch):
    setup.install()
    fake_project_env(monkeypatch, {"GITHUB_TOKEN": "x", "E2B_API_KEY": "x", "SSSF_KEEP": "1"})
    monkeypatch.setenv("GITHUB_TOKEN", "project-secret")
    monkeypatch.setenv("E2B_API_KEY", "project-secret")
    monkeypatch.setenv("SSSF_KEEP", "1")
    monkeypatch.setenv("STANDIN_SIGN_IN", "1")
    assert agy_login.main(repo_args(setup)) == 0
    (ran,) = setup.runs()
    assert "GITHUB_TOKEN" not in ran["env"] and "E2B_API_KEY" not in ran["env"]
    assert ran["env"]["SSSF_KEEP"] == "1"


def test_an_unreadable_project_env_refuses(setup, monkeypatch, capsys):
    setup.install()

    def unreadable(path):
        raise PermissionError("denied")

    monkeypatch.setattr(agy_login, "dotenv_values", unreadable)
    assert agy_login.main(repo_args(setup)) == 1
    assert ".env" in capsys.readouterr().err and setup.runs() == []


def test_the_binary_gets_exactly_the_drivers_environment(setup, monkeypatch):
    from adw_modules import guard_env
    from adw_modules.guard_types import AgentRequest
    setup.install()
    monkeypatch.setenv("STANDIN_SIGN_IN", "1")
    assert agy_login.main(repo_args(setup)) == 0
    (ran,) = setup.runs()
    profile = agy_guard.profile()
    expected = agent_agy.agy_env(guard_env.operator_env(), profile)
    extra = {k for k in ran["env"] if k not in expected and not k.startswith("STANDIN_")}
    assert extra <= {"LC_CTYPE"}, extra
    request = AgentRequest(prompt="p", system_prompt="s", agent_name="builder", adw_id="adw1", model="m",
                           thinking="low", session_id="s", session_dir=str(setup.tmp), raw_output_path=str(setup.tmp / "r"),
                           data_root=str(setup.tmp), cwd=str(setup.tmp))
    child = agent_agy.child_env(request, profile)
    marked = agent_agy.agy_env(guard_env.operator_env(), profile, agent_name="builder", adw_id="adw1")
    assert {k: v for k, v in child.items() if k in marked} == marked
    assert set(child) - set(marked) <= {k for k in child if k.startswith(("GIT_", "SSSF_"))} | set(
        agent_agy._git_identity(str(setup.tmp), guard_env.operator_env()))


def test_a_script_inside_the_repo_refuses_and_the_binary_does_not_start(setup, capsys):
    setup.install()
    assert agy_login.main(["--repo", str(SKILL.parent.parent)]) == 1
    assert "inside" in capsys.readouterr().err and setup.runs() == []


def test_profile_env_and_child_env_agree_on_the_four_values(setup, monkeypatch):
    env = agent_agy.profile_env({"HOME": "/x", "ANTHROPIC_API_KEY": "k", "PATH": "/bin"}, "/profile")
    assert env == {"HOME": "/profile", "PATH": "/bin", "SSH_CONNECTION": "127.0.0.1 1 127.0.0.1 22",
                   "AGY_ACP_FORCE_FILE_STORAGE": "1", "AGY_CLI_DISABLE_AUTO_UPDATE": "true"}
    from adw_modules.guard_types import AgentRequest
    request = AgentRequest(prompt="p", system_prompt="s", agent_name="builder", adw_id="adw1", model="m",
                           thinking="low", session_id="s", session_dir=str(setup.tmp), raw_output_path=str(setup.tmp / "r"),
                           data_root=str(setup.tmp), cwd=str(setup.tmp))
    child = agent_agy.child_env(request, "/profile")
    for key in ("HOME", "SSH_CONNECTION", "AGY_ACP_FORCE_FILE_STORAGE", "AGY_CLI_DISABLE_AUTO_UPDATE"):
        assert child[key] == env[key]
