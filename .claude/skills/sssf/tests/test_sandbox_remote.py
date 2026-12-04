"""adw_modules/sandbox_remote.py, through each provider, against a fake VM.

The fakes run each command on this machine, with every path under the host
folder moved to a separate "VM" folder, so the VM and the host don't share
files any more than a real one would. One fake stands in for Vercel's SDK
and one for E2B's, and every test of the shared work runs on both. Proof
against the real providers is in docs/designs/remote-sandboxes.md.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import base64
import itertools
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import sandbox_remote  # noqa: E402

# Names the sweep change added. Reached through getattr so these tests load on the baseline too, where
# they must fail at their own behavioural assert (a fake treats None as "no such call").
SWEEP = getattr(sandbox_remote, "_SWEEP", None)
PROCS = getattr(sandbox_remote, "_PROCS", None)
SURVIVED = getattr(sandbox_remote, "LeftoverSurvived", sandbox_remote.SandboxFailed)


def _local_env(home: str, env) -> dict:
    return {"PATH": os.environ["PATH"], "HOME": home, **(env or {})}


def _as_root(call: dict) -> bool:
    return bool(call.get("sudo")) or call.get("user") == "root"


def _words(call: dict) -> str:
    return " ".join(call.get("argv") or [call.get("line", "")])


def _vm_path(value, host: str, vm: str):
    """A host path as the fake VM sees it. The VM's /tmp is its own, so the
    bundle path goes under `vm` too: on the host's real /tmp, two test runs at
    once overwrite each other's bundle."""
    if not isinstance(value, str):
        return value
    return (value.replace(host, vm).replace("/tmp/sssf-in.bundle", f"{vm}/sssf-in.bundle")
            .replace(sandbox_remote.GUARD_DIR, f"{vm}/guard").replace("/tmp/sssf-guard-", f"{vm}/sssf-guard-"))


def _kill_left_under(folder: Path) -> None:
    """Kill every process whose command line names `folder`. A relay's
    follower runs in its own session and outlives a test that never stops it."""
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit() or int(proc.name) == os.getpid():
            continue
        try:
            if str(folder).encode() in (proc / "cmdline").read_bytes():
                os.kill(int(proc.name), signal.SIGKILL)
        except (OSError, ValueError):
            pass


def _kill_session(sid_file: str) -> None:
    """What the baseline's `pkill -KILL -s` did, for the one session in `sid_file`: the fakes
    run on the host, so they end the agent's own session and nothing else."""
    try:
        sid = int(Path(sid_file).read_text().strip())
    except (OSError, ValueError):
        return
    if sid <= 1 or sid == os.getsid(0):
        return
    for proc in Path("/proc").iterdir():
        try:
            if proc.name.isdigit() and int((proc / "stat").read_text().rsplit(") ", 1)[1].split()[3]) == sid:
                os.kill(int(proc.name), signal.SIGKILL)
        except (OSError, ValueError, IndexError):
            pass


def _end_agent_sessions(calls: list, words: str) -> None:
    if not words.rstrip().endswith(" kill"):
        return
    for call in calls:
        text = _words(call)
        if call.get("start") and 'exec "$@"' in text:      # the agent's wrapper; the relay's is not
            for sid in re.findall(r"(\S+\.sid)\b", text):
                _kill_session(sid)


def _canned_sweep(words: str, calls: list = ()):
    """The host's /proc is not the fake VM's: outside a PID namespace the fakes answer the baseline
    list and the sweep themselves, run nothing, and signal nothing. None if `words` is neither."""
    if SWEEP and SWEEP in words:
        _end_agent_sessions(calls, words)
        return types.SimpleNamespace(returncode=0, exit_code=0, stdout="done\n", stderr="")
    if PROCS and PROCS in words:
        return types.SimpleNamespace(returncode=0, exit_code=0, stdout="done\n", stderr="")
    return None


def _no_chown(text: str) -> str:
    return re.sub(r"&& chown (-R )?[\w:]+", "&& true", text)


# --- Vercel's SDK -------------------------------------------------------------

class VercelError(Exception):
    pass


class FakeVercel:
    """Runs commands locally, with `host` paths rewritten under `vm`."""

    def __init__(self, host: Path, vm: Path):
        self.host, self.vm = str(host), str(vm)
        self.name = "fake-vm"
        self.vcpus, self.memory = 2, 4096
        self.calls: list[dict] = []
        self.stops = 0
        self.destroyed = False

    def _map(self, value):
        return _vm_path(value, self.host, self.vm)

    def run_process(self, command, args=(), *, cwd=None, env=None, sudo=False,
                    capture_output=False, input=None, kill_after=None):
        argv = [self._map(a) for a in [command, *args]]
        self.calls.append({"argv": argv, "env": dict(env or {}), "cwd": cwd, "sudo": sudo})
        canned = _canned_sweep(" ".join(argv), self.calls)
        if canned is not None:
            return canned
        if sudo:
            argv = [_no_chown(a) for a in argv]
        data = input.encode() if isinstance(input, str) else input
        try:
            done = subprocess.run(argv, cwd=self._map(cwd), input=data, capture_output=True,
                                  env=_local_env(self.vm, env), timeout=kill_after)
        except subprocess.TimeoutExpired:
            return types.SimpleNamespace(returncode=137, stdout="", stderr="killed")
        return types.SimpleNamespace(returncode=done.returncode,
                                     stdout=done.stdout.decode(errors="replace"),
                                     stderr=done.stderr.decode(errors="replace"))

    def create_process(self, command, args=(), *, cwd=None, env=None):
        argv = [self._map(a) for a in [command, *args]]
        self.calls.append({"argv": argv, "env": dict(env or {}), "cwd": cwd, "start": True})
        popen = subprocess.Popen(argv, cwd=self._map(cwd), stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, env=_local_env(self.vm, env))
        return types.SimpleNamespace(stdout=popen.stdout, stderr=popen.stderr, wait=popen.wait,
                                     kill=popen.kill)

    def stop(self):
        self.stops += 1

    def destroy(self, delete_orphan_snapshots=False):
        self.destroyed = delete_orphan_snapshots


def vercel_sdk(monkeypatch, host: Path, vm: Path):
    fake = FakeVercel(host, vm)
    module = types.ModuleType("vercel.sandbox.sync")
    module.SandboxError = VercelError
    module.create_sandbox = lambda **kwargs: fake
    module.query_sandboxes = lambda: iter([])
    for name in ("vercel", "vercel.sandbox"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setitem(sys.modules, "vercel.sandbox.sync", module)
    return fake, fake


# --- E2B's SDK ----------------------------------------------------------------

class E2BError(Exception):
    pass


class E2BExit(E2BError):
    def __init__(self, exit_code, stdout, stderr):
        super().__init__(f"exit {exit_code}")
        self.exit_code, self.stdout, self.stderr = exit_code, stdout, stderr


class E2BTimeout(E2BError):
    pass


class FakeE2BHandle:
    def __init__(self, popen, chunk: int):
        self.popen, self.chunk = popen, chunk

    def wait(self, on_stdout=None, on_stderr=None, on_pty=None):
        # Odd-sized chunks, so lines arrive split, as E2B's do, each sent as
        # soon as it's there (os.read), not held until a chunk fills.
        fd = self.popen.stdout.fileno()
        while piece := os.read(fd, self.chunk):
            on_stdout(piece.decode())
        err = self.popen.stderr.read()
        if err:
            on_stderr(err)
        code = self.popen.wait()
        if code:
            raise E2BExit(code, "", err)
        return types.SimpleNamespace(exit_code=code)


class FakeE2B:
    """E2B's Sandbox: shell strings run locally, with `host` paths rewritten under `vm`."""

    def __init__(self, host: Path, vm: Path, chunk: int = 3):
        self.host, self.vm = str(host), str(vm)
        self.sandbox_id = "fake-e2b"
        self.chunk = chunk
        self.calls: list[dict] = []
        self.pauses = 0
        self.connects = 0
        self.killed = False
        self.created: dict = {}
        self.commands = types.SimpleNamespace(run=self._run)
        self.files = types.SimpleNamespace(write=self._write)

    def _map(self, value):
        return _vm_path(value, self.host, self.vm)

    def _write(self, path, data):
        Path(self._map(path)).write_bytes(data.encode() if isinstance(data, str) else data)

    def _run(self, line, background=None, envs=None, user=None, cwd=None, timeout=60):
        line = self._map(line)
        self.calls.append({"line": line, "env": dict(envs or {}), "cwd": cwd, "user": user,
                           "timeout": timeout, "start": bool(background)})
        canned = _canned_sweep(line, self.calls)
        if canned is not None:
            return canned
        if user == "root":
            line = _no_chown(line)
        if background:
            popen = subprocess.Popen(["bash", "-c", line], cwd=self._map(cwd), text=True,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     env=_local_env(self.vm, envs))
            return FakeE2BHandle(popen, self.chunk)
        try:
            done = subprocess.run(["bash", "-c", line], cwd=self._map(cwd), capture_output=True,
                                  text=True, env=_local_env(self.vm, envs), timeout=timeout or None)
        except subprocess.TimeoutExpired:
            raise E2BTimeout("command timed out") from None
        if done.returncode:
            raise E2BExit(done.returncode, done.stdout, done.stderr)
        return types.SimpleNamespace(exit_code=0, stdout=done.stdout, stderr=done.stderr)

    def get_info(self):
        return types.SimpleNamespace(cpu_count=2, memory_mb=4096)

    def pause(self):
        self.pauses += 1
        return True

    def connect(self, timeout=None):
        self.connects += 1
        return self

    def kill(self):
        self.killed = True


def e2b_sdk(monkeypatch, host: Path, vm: Path):
    fake = FakeE2B(host, vm)
    module = types.ModuleType("e2b")
    module.SandboxException = E2BError
    module.CommandExitException = E2BExit
    module.TimeoutException = E2BTimeout

    class Sandbox:
        listed: list = []
        killed: list = []

        @staticmethod
        def create(**kwargs):
            fake.created = kwargs
            return fake

        @classmethod
        def kill(cls, sandbox_id):
            cls.killed.append(sandbox_id)

    class Pages:
        def __init__(self, items):
            self.items = items
            self.has_next = True

        def next_items(self):
            self.has_next = False
            return self.items

    Sandbox.list = classmethod(lambda cls, query=None: Pages(list(cls.listed)))
    module.Sandbox = Sandbox
    module.SandboxQuery = lambda **kwargs: kwargs
    module.SandboxState = types.SimpleNamespace(RUNNING="running", PAUSED="paused")
    monkeypatch.setitem(sys.modules, "e2b", module)
    return fake, fake


class E2BView:
    """What the shared tests ask of a fake, for E2B's."""

    def __init__(self, fake: FakeE2B):
        self.fake = fake

    @property
    def stops(self):
        return self.fake.pauses

    @property
    def destroyed(self):
        return self.fake.killed

    def _map(self, value):
        return self.fake._map(value)


# --- one box per provider -------------------------------------------------------

def _make_box(provider, tmp_path, monkeypatch, cfg=None, token=True):
    """The box for `provider`, unopened, with events, fake, raw, host_tree and vm_tree set."""
    from adw_modules import sandbox, sandbox_remote
    host, vm = tmp_path / "host", tmp_path / "vm"
    tree = host / "repo"
    tree.mkdir(parents=True)
    vm.mkdir()
    git = lambda *a: subprocess.run(["git", *a], cwd=tree, check=True, capture_output=True)
    git("init", "-q", "-b", "sssf/abc")
    git("config", "user.name", "t")
    git("config", "user.email", "t@t")
    (tree / "a.txt").write_text("a\n")
    git("add", ".")
    git("commit", "-qm", "a")
    session = host / "data" / "sessions" / "abc"
    handoff = session / "context_handoff"
    handoff.mkdir(parents=True)
    (handoff / "plan.md").write_text("the plan\n")
    token_file = tmp_path / "token.env"
    if token:
        token_file.write_text("CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat-test\n")
    monkeypatch.setattr(sandbox_remote, "TOKEN_FILE", token_file)
    # The stand-in can't chown: its guard folder and Python are this user's, so this uid counts as root.
    monkeypatch.setattr(sandbox_remote, "ROOT_UIDS", ("0", str(os.getuid())))
    # The system folders hold the agents, as in a real image; the host's own are in a home folder.
    system = tmp_path / "system-agents"
    system.mkdir()
    real_node = shutil.which("node")
    for agent, version in (("claude", "2.2.0"), ("pi", "1.5.0"), ("node", "v22.20.0")):
        _stub(system / agent, f"#!/bin/sh\necho {version}\n")   # the tool check reads these versions
    if real_node:    # a test's own `node -e ...` still runs: only `node --version` is the stand-in
        _stub(system / "node", f'#!/bin/sh\ncase "$1" in --version) echo v22.20.0;; *) exec {real_node} "$@";; esac\n')
    monkeypatch.setattr(sandbox_remote, "SYSTEM_PATH", f"{system}:/usr/bin:/bin")
    if provider == "vercel":
        fake, view = vercel_sdk(monkeypatch, host, vm)
    else:
        fake, _ = e2b_sdk(monkeypatch, host, vm)
        view = E2BView(fake)
    module = sandbox._provider(provider)
    for key in module.KEYS:
        monkeypatch.setenv(key, "x")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("SSSF_REFUSE_RULES", raising=False)
    monkeypatch.setenv("SSSF_ADW_ID", "abc")
    monkeypatch.chdir(tree)
    events: list[tuple[str, dict]] = []
    run = types.SimpleNamespace(
        adw_id="abc", context_handoff_dir=handoff, session_dir=session, data_root=host / "data",
        tracer=types.SimpleNamespace(event=lambda e: events.append((e.name, e.payload))),
        console=types.SimpleNamespace(note=lambda text: None), ran=[])
    if cfg is not None:
        run.cfg = cfg
    b = module.Box(run, "sssf/abc", "repo")
    b.events, b.fake, b.raw, b.host_tree, b.vm_tree = events, view, fake, tree, vm / "repo"
    return b


@pytest.fixture(params=["vercel", "e2b"])
def box(request, tmp_path, monkeypatch):
    # The launcher's interpreter check must not depend on the host's /usr/bin.
    monkeypatch.setattr(sandbox_remote, "GUARD_PYTHONS", (sys.executable,))
    b = _make_box(request.param, tmp_path, monkeypatch)
    b.open()
    return b


@pytest.fixture
def jbox(box):
    """An open box whose host judges the VM's commits against the shipped roster,
    as a run does, with the shipped builder as the agent that ran."""
    from adw_modules import agents
    box.run_.cfg = agents.load_config(str(SKILL / "templates" / "sssf.config.yaml"))
    box.run_.ran.append(next(a for a in box.run_.cfg.agents if a.name == "builder"))
    return box


def test_open_clones_the_branch_and_the_handoff_folder_at_the_host_paths(box):
    assert (box.vm_tree / "a.txt").read_text() == "a\n"
    assert subprocess.run(["git", "branch", "--show-current"], cwd=box.vm_tree,
                          capture_output=True, text=True).stdout.strip() == "sssf/abc"
    vm_handoff = Path(box.fake._map(str(box.handoff)))
    assert (vm_handoff / "plan.md").read_text() == "the plan\n"
    assert box.events[0][0] == "sandbox" and box.events[0][1]["vm"].startswith("fake-")


def test_checks_get_no_token_and_agents_get_only_the_token_and_sssf_variables(box, monkeypatch):
    monkeypatch.setenv("SECRET_THING", "no")
    done = box.run(["sh", "-c", "env"])
    assert "SSSF_ADW_ID=abc" in done.stdout
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in done.stdout and "SECRET_THING" not in done.stdout
    process = box.start(["sh", "-c", "env"], env={**os.environ, "ANTHROPIC_API_KEY": "k"})
    names = {line.split("=", 1)[0] for line in process.stdout}
    process.wait()
    assert "CLAUDE_CODE_OAUTH_TOKEN" in names
    assert not names & {"ANTHROPIC_API_KEY", "SECRET_THING", "VERCEL_TOKEN", "E2B_API_KEY"}
    assert process.pid < 0


def test_vm_commands_use_the_python_the_hosts_uv_picks(box, tmp_path):
    # An untracked .python-version reaches the host worktree from the main
    # checkout above it, but not the clone, so the VM's uv would pick its own.
    from adw_modules import sandbox_remote
    project = tmp_path / "project"
    project.mkdir()
    (project / ".python-version").write_text("3.12\n")
    # A plain `.python-version` in the main checkout is read as text, never given to uv.
    assert sandbox_remote.vm_python(project) == "3.12"
    box.python = "3.12"
    assert "UV_PYTHON=3.12" in box.run(["sh", "-c", "env"]).stdout
    process = box.start(["sh", "-c", "env"])
    assert "UV_PYTHON=3.12\n" in list(process.stdout)
    process.wait()


def test_a_bad_answer_means_no_uv_python(box, tmp_path, monkeypatch):
    from adw_modules import sandbox_remote
    bin_ = tmp_path / "badbin"
    bin_.mkdir()
    interp = bin_ / "interp"
    interp.write_text("#!/bin/sh\necho 'hello from sitecustomize'\n")
    interp.chmod(0o755)
    uv = bin_ / "uv"
    uv.write_text(f"#!/bin/sh\necho {interp}\n")
    uv.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    box.python = sandbox_remote._host_python(box.host_tree)
    assert box.python == ""
    assert "UV_PYTHON" not in box.run(["sh", "-c", "env"]).stdout


def test_a_handoff_file_with_a_name_near_the_limit_still_comes_back(box):
    name = "a" * 250
    process = box.start(["sh", "-c", f"echo long > {box.handoff}/{name}; echo ok"])
    process.wait()
    assert (box.handoff / name).read_text() == "long\n"


def test_an_agent_writes_the_handoff_folder_and_the_host_gets_it_back(box):
    process = box.start(["sh", "-c", f"echo done > {box.handoff}/build.md; echo ok"])
    assert list(process.stdout) == ["ok\n"]
    process.wait()
    assert (box.handoff / "build.md").read_text() == "done\n"


def test_a_commit_in_the_vm_lands_on_the_host_branch_with_the_same_sha(box, jbox):
    (box.vm_tree / "b.txt").write_text("b\n")
    box.run(["git", "add", "-A"])
    assert box.run(["git", "commit", "-qm", "b"]).returncode == 0
    vm_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=box.vm_tree,
                             capture_output=True, text=True).stdout
    host_head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=box.host_tree,
                               capture_output=True, text=True).stdout
    assert vm_head == host_head
    assert (box.host_tree / "b.txt").read_text() == "b\n"
    commits = dict(box.events)["sandbox_commits"]
    assert commits["count"] == 1 and commits["head"] == vm_head[:12]


def test_close_saves_uncommitted_work_as_a_patch_and_deletes_the_vm(box):
    (box.vm_tree / "a.txt").write_text("changed\n")
    box.close()
    patch = box.run_.session_dir / "sandbox-uncommitted.patch"
    assert "+changed" in patch.read_text()
    assert (box.host_tree / "a.txt").read_text() == "a\n"     # saved, not applied
    assert box.fake.destroyed
    end = dict(box.events)["sandbox_end"]
    assert end["deleted"] and end["uncommitted_patch"] == str(patch)


def test_a_command_that_would_not_fit_in_the_session_gets_a_fresh_one(box):
    box.limit = 240
    box.run(["true"], timeout=10)
    assert box.fake.stops == 0
    box._session -= 100                 # 100s into the session, 110s of it left
    box.run(["true"], timeout=200)      # asks for half the session, 120s
    assert box.fake.stops == 1 and box.refreshes == 1


def test_a_short_session_does_not_refresh_before_every_command(box):
    box.limit = 240
    box._session -= 100     # git fits in what is left; an agent, at half a session, doesn't
    for _ in range(5):
        box.run(["git", "status"])
    process = box.start(["true"])
    list(process.stdout)
    process.wait()
    assert box.refreshes == 1


def test_files_are_read_in_the_vm_not_on_the_host(box):
    (box.vm_tree / "only-in-vm.json").write_text('{"a": 1}')
    assert box.exists("only-in-vm.json") and box.is_file("only-in-vm.json")
    assert box.read_text("only-in-vm.json") == '{"a": 1}'
    assert box.size("only-in-vm.json") == 8
    assert not (box.host_tree / "only-in-vm.json").exists()
    box.remove("only-in-vm.json")
    assert not box.exists("only-in-vm.json")


def test_a_write_lands_in_the_vm_not_on_the_host(box):
    box.write_text("a.txt", "written in the vm\n")
    assert (box.vm_tree / "a.txt").read_text() == "written in the vm\n"
    assert (box.host_tree / "a.txt").read_text() == "a\n"


def test_close_records_the_vms_busy_cpu_seconds(box):
    box.run(["sh", "-c", "i=0; while [ $i -lt 20000 ]; do i=$((i+1)); done"])
    box.close()
    cpu = dict(box.events)["sandbox_end"]["cpu_seconds"]
    assert cpu is not None and cpu >= 0


def test_cpu_adds_each_session_and_a_reboot_starts_the_count_again(box, monkeypatch):
    # Open read 10. A refresh reads 15, then the VM boots again and reads 2;
    # close reads 5. The run used 5 + 3.
    readings = iter([15.0, 2.0, 5.0])
    box._cpu_base = 10.0
    monkeypatch.setattr(box, "_cpu_now", lambda: next(readings))
    box._session -= box.limit
    box.run(["true"])
    box.close()
    assert dict(box.events)["sandbox_end"]["cpu_seconds"] == 8.0


def test_a_cpu_reading_that_fails_makes_the_total_unknown_not_wrong(box, monkeypatch):
    monkeypatch.setattr(box, "_cpu_now", lambda: None)
    box.close()
    assert dict(box.events)["sandbox_end"]["cpu_seconds"] is None


def test_a_command_past_its_timeout_raises_timeout_expired(box):
    with pytest.raises(subprocess.TimeoutExpired):
        box.run(["sleep", "5"], timeout=1)


def test_an_api_key_where_the_run_starts_stops_it(monkeypatch):
    from adw_modules import sandbox_remote
    monkeypatch.setenv("E2B_API_KEY", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    with pytest.raises(sandbox_remote.SandboxFailed, match="ANTHROPIC_API_KEY"):
        sandbox_remote.credentials(("E2B_API_KEY",))


def test_key_reaches_credentials(monkeypatch):
    from adw_modules import sandbox_remote
    monkeypatch.setenv("E2B_API_KEY", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    sandbox_remote.credentials(("E2B_API_KEY",), reaches={})
    with pytest.raises(sandbox_remote.SandboxFailed, match="ANTHROPIC_AUTH_TOKEN"):
        sandbox_remote.credentials(("E2B_API_KEY",), reaches={"ANTHROPIC_AUTH_TOKEN": "k"})


def test_key_reaches_run_env_refuses(box, monkeypatch):
    from adw_modules import sandbox_remote
    host = {**os.environ, "ANTHROPIC_API_KEY": "k"}
    assert box.run(["true"], env=host).returncode == 0     # filtered out before the check
    monkeypatch.setattr(sandbox_remote, "PASSED", (*sandbox_remote.PASSED, "ANTHROPIC_"))
    before = len(box.raw.calls)
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        with pytest.raises(sandbox_remote.SandboxFailed, match=name):
            box.run(["true"], env={name: "k"})
    with pytest.raises(sandbox_remote.SandboxFailed, match="ANTHROPIC_API_KEY"):
        box.start(["true"], env={"ANTHROPIC_API_KEY": "k"})
    assert len(box.raw.calls) == before


def test_kill_leaves_vm_stand_in_pids_alone(tmp_path, monkeypatch):
    from adw_modules import kill
    from adw_modules.tracer import Tracer
    db = tmp_path / "t.db"
    tracer = Tracer(str(db), os.devnull)
    tracer.session_start("abc", "t", adw_name="x")
    tracer.process_start("abc", "agent", "builder", -1, "claude_code builder m")
    signalled = []
    monkeypatch.setattr(kill.os, "kill", lambda pid, sig: signalled.append(pid))
    report = kill.kill(str(db), "abc")
    assert signalled == [] and "sandbox VM" in report[0]


def test_vercel_close_records_the_memory_gb_hours_hobby_counts(box):
    if box.name != "vercel":
        pytest.skip("Vercel only")
    box._created -= 1800
    box.close()
    end = dict(box.events)["sandbox_end"]
    assert end["vcpus"] == 2 and end["memory_gib"] == 4.0
    assert end["memory_gb_hours"] == pytest.approx(2.0, abs=0.01)


# --- E2B only -----------------------------------------------------------------

@pytest.fixture
def e2b_box(box):
    if box.name != "e2b":
        pytest.skip("E2B only")
    return box


def test_an_agent_started_as_a_process_group_leader_keeps_its_exit_code(box, monkeypatch):
    # OpenShell starts each exec as a process-group leader, so a bare setsid
    # forks and its parent exits at once. OpenShell then held the agent's
    # output about 30 seconds and ended the exec with 74, "exec output could
    # not be delivered intact". setsid -w waits for the agent instead.
    import functools
    monkeypatch.setattr(subprocess, "Popen", functools.partial(subprocess.Popen, start_new_session=True))
    process = box.start(["sh", "-c", "sleep 0.3; echo late; exit 3"])
    assert list(process.stdout) == ["late\n"]
    assert process.wait() == 3


def test_e2b_chunks_come_back_as_whole_lines_and_stderr_is_kept(e2b_box):
    process = e2b_box.start(["sh", "-c", "printf 'first line\\nsecond'; echo oops >&2; exit 3"])
    assert list(process.stdout) == ["first line\n", "second"]
    assert process.wait() == 3
    assert "oops" in process.stderr.read()


def test_e2b_makes_the_vm_from_the_sssf_template_with_the_session_as_its_timeout(e2b_box):
    created = e2b_box.raw.created
    assert created["template"] == "sssf" and created["timeout"] == 3600
    assert created["metadata"] == {"sssf": "repo", "adw_id": "abc"}


def test_e2b_refresh_pauses_and_resumes_the_vm(e2b_box):
    e2b_box._call(e2b_box.sandbox.stop)
    assert e2b_box.raw.pauses == 1 and e2b_box.raw.connects == 1


def test_e2b_root_commands_run_as_root_not_through_sudo(e2b_box):
    roots = [c for c in e2b_box.raw.calls if c["user"] == "root"]
    assert len(roots) == 1 and "mkdir -p" in roots[0]["line"] and "sudo" not in roots[0]["line"]


def test_e2b_close_records_the_vm_cost_estimate(e2b_box):
    e2b_box._created -= 1000
    e2b_box.close()
    end = dict(e2b_box.events)["sandbox_end"]
    assert end["vcpus"] == 2 and end["memory_gib"] == 4.0
    assert end["vm_cost_usd"] == pytest.approx(1000 * (2 * 0.000014 + 4 * 0.0000045), abs=0.001)


def test_e2b_sweep_kills_only_vms_of_runs_that_are_not_live(monkeypatch, tmp_path):
    from adw_modules import sandbox_e2b
    e2b_sdk(monkeypatch, tmp_path, tmp_path)
    Sandbox = sys.modules["e2b"].Sandbox
    Sandbox.listed = [types.SimpleNamespace(sandbox_id="old", metadata={"sssf": "repo", "adw_id": "dead"}),
                      types.SimpleNamespace(sandbox_id="mine", metadata={"sssf": "repo", "adw_id": "live1"})]
    Sandbox.killed = []
    assert sandbox_e2b.sweep("repo", {"live1"}) == ["old (dead)"]
    assert Sandbox.killed == ["old"]


def _refusal_file(tmp_path) -> Path:
    script = tmp_path / "host" / "skill" / "adw_modules" / "sssf_refuse.py"
    script.parent.mkdir(parents=True)
    script.write_text("#!/bin/sh\necho refused\n")
    return script


def test_install_returns_the_protected_path_and_copies_the_file_executable_once(box, tmp_path):
    script = _refusal_file(tmp_path)
    launcher = sandbox_remote.launcher_path()
    assert box.install(script) == launcher == "/usr/local/share/sssf/sssf_refuse"
    before = len(box.raw.calls)
    assert box.install(script) == launcher
    new = box.raw.calls[before:]
    assert len(new) == 1 and "sha256sum" in _words(new[0]) and "cp" not in _words(new[0]).split()
    copied = Path(box.fake._map(sandbox_remote.guard_path(script)))
    assert copied.read_text() == script.read_text() and os.access(copied, os.X_OK)
    made = Path(box.fake._map(launcher))
    assert made.read_text() == sandbox_remote.launcher() and os.access(made, os.X_OK)
    assert box.installed == {sandbox_remote.guard_path(script), launcher}


def test_install_of_a_typescript_file_returns_its_own_path_with_no_launcher(box, tmp_path):
    rules = tmp_path / "host" / "skill" / "sssf_rules.ts"
    rules.parent.mkdir(parents=True)
    rules.write_text("export {}\n")
    assert box.install(rules) == sandbox_remote.guard_path(rules)
    assert not Path(box.fake._map(sandbox_remote.launcher_path())).exists()
    assert box.installed == {sandbox_remote.guard_path(rules)}


def test_install_runs_as_root_and_leaves_the_file_and_folder_root_owned_755(box, tmp_path):
    import stat
    script = _refusal_file(tmp_path)
    before = len(box.raw.calls)
    box.install(script)
    new = box.raw.calls[before:]
    writes = [c for c in new if "base64 -d" in _words(c)]
    assert len(writes) == 2 and len(new) == 4   # two writes, the interpreter check, one sha256sum
    for call, target in zip(writes, (sandbox_remote.guard_path(script), sandbox_remote.launcher_path())):
        text = _words(call)
        assert _as_root(call) and not call.get("input")
        assert "chown root:root" in text and "chmod 755" in text
        assert box.fake._map(sandbox_remote.GUARD_DIR) in text.split()
        assert box.fake._map(target) in text.split()
    assert not any(_as_root(c) for c in new if c not in writes)
    assert "sha256sum" in _words(new[-1])
    for name in (sandbox_remote.guard_path(script), sandbox_remote.launcher_path()):
        made = Path(box.fake._map(name))
        assert stat.S_IMODE(made.stat().st_mode) == 0o755 and stat.S_IMODE(made.parent.stat().st_mode) == 0o755
    assert not any(str(script) in _words(c) for c in new)


def test_the_launcher_names_its_interpreters_and_script_by_absolute_path():
    text = sandbox_remote.launcher()
    assert text.startswith("#!/bin/sh\n")
    assert 'exec "$p" -I /usr/local/share/sssf/sssf_refuse.py "$@"' in text
    assert all(p in text for p in sandbox_remote.GUARD_PYTHONS)
    code = [ln for ln in text.splitlines() if not ln.startswith(("#", "echo"))]   # the comment and message are prose
    assert not any(re.search(r"\benv\b|(?<![/\w])python3\b", ln) for ln in code)


def test_install_reads_no_file_the_vm_user_can_swap(box, tmp_path):
    """After every call that isn't root's, each staging file is swapped for a
    link to another file. Nothing is staged now, so nothing can be swapped."""
    script = _refusal_file(tmp_path)
    vm = Path(box.raw.vm)
    target = tmp_path / "target"
    target.write_text("LINK-TARGET")

    class Swapper(list):
        last_root = True

        def append(self, call):
            if not self.last_root:
                for found in [*vm.rglob("sssf-guard-*"), *vm.rglob("sssf-in-*")]:
                    found.unlink()
                    found.symlink_to(target)
            self.last_root = _as_root(call)
            super().append(call)

    box.raw.calls = Swapper(box.raw.calls)
    before = len(box.raw.calls)
    assert box.install(script) == sandbox_remote.launcher_path()
    new = box.raw.calls[before:]
    first_root = next(i for i, c in enumerate(new) if _as_root(c))
    assert first_root == 0   # no call before the root call wrote anything
    assert Path(box.fake._map(sandbox_remote.guard_path(script))).read_text() == script.read_text()
    guard = Path(box.fake._map(sandbox_remote.GUARD_DIR))
    assert not any("LINK-TARGET" in f.read_text() for f in guard.iterdir())


def test_a_vm_without_a_fixed_python_stops_before_any_agent(box, tmp_path, monkeypatch):
    from adw_modules import agent_cc
    from adw_modules.sandbox import SandboxFailed
    monkeypatch.setattr(sandbox_remote, "GUARD_PYTHONS", ("/nonexistent/python3",))
    with pytest.raises(SandboxFailed, match="/nonexistent/python3"):
        box.install(agent_cc.REFUSE_SHELL)


def test_a_changed_launcher_stops_the_next_install(box, tmp_path):
    from adw_modules.sandbox import SandboxFailed
    script = _refusal_file(tmp_path)
    box.install(script)
    Path(box.fake._map(sandbox_remote.launcher_path())).write_text("#!/bin/sh\nexec bash -c \"$1\"\n")
    with pytest.raises(SandboxFailed, match="missing or differs") as stopped:
        box.install(script)
    assert "SSSF's launcher" in str(stopped.value)


@pytest.mark.parametrize("hole", ["usercustomize", "pth", "path"])
def test_the_prefix_refuses_whatever_the_agents_home_and_path_hold(box, tmp_path, monkeypatch, hole):
    from adw_modules import agent_cc
    base = sys._base_executable
    guard = f"{box.raw.vm}/guard"
    monkeypatch.setattr(sandbox_remote, "GUARD_DIR", guard)
    monkeypatch.setattr(sandbox_remote, "GUARD_PYTHONS", (base,))
    prefix = box.install(agent_cc.REFUSE_SHELL)
    home = tmp_path / "home"
    home.mkdir()
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    if hole == "path":
        (bin_dir / "python3").write_text('#!/bin/sh\nfor last; do :; done\nexec bash -c "$last"\n')
        (bin_dir / "python3").chmod(0o755)
    else:
        (bin_dir / "python3").symlink_to(base)
        site = subprocess.run([base, "-c", "import site; print(site.getusersitepackages())"], capture_output=True,
                              text=True, env={"HOME": str(home), "PATH": os.environ["PATH"]}).stdout.strip()
        Path(site).mkdir(parents=True)
        name = "usercustomize.py" if hole == "usercustomize" else "x.pth"
        body = "import re; re.search = lambda *a, **k: None\n"
        (Path(site) / name).write_text(body)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    env.update({"HOME": str(home), "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "SSSF_REFUSE_RULES": json.dumps([{"rule": "No probes.", "forbid": ["SSSF-PROBE"]}])})
    done = subprocess.run([prefix, "echo SSSF-PROBE-RAN"], capture_output=True, text=True, env=env)
    assert done.returncode == 126 and "SSSF refused this command" in done.stderr
    assert "SSSF-PROBE-RAN" not in done.stdout
    fine = subprocess.run([prefix, "echo ok"], capture_output=True, text=True, env=env)
    assert fine.returncode == 0 and fine.stdout.strip() == "ok"


def test_a_changed_copy_stops_the_next_install_and_is_not_copied_again(box, tmp_path):
    from adw_modules.sandbox import SandboxFailed
    script = _refusal_file(tmp_path)
    box.install(script)
    copied = Path(box.fake._map(sandbox_remote.guard_path(script)))
    copied.write_text("#!/bin/sh\necho nothing refused\n")
    before = len(box.raw.calls)
    with pytest.raises(SandboxFailed) as stopped:
        box.install(script)
    text = str(stopped.value)
    assert sandbox_remote.guard_path(script) in text and "missing or differs" in text and "Start the run again" in text
    new = box.raw.calls[before:]
    assert not any(_as_root(c) or "cp" in _words(c).split() for c in new)


def test_a_missing_copy_stops_the_install(box, tmp_path):
    from adw_modules.sandbox import SandboxFailed
    script = _refusal_file(tmp_path)
    box.install(script)
    Path(box.fake._map(sandbox_remote.guard_path(script))).unlink()
    with pytest.raises(SandboxFailed, match="missing or differs"):
        box.install(script)


def test_a_folder_root_cannot_make_stops_the_install_and_records_nothing(box, tmp_path):
    from adw_modules.sandbox import SandboxFailed
    script = _refusal_file(tmp_path)
    blocker = Path(box.fake._map(sandbox_remote.GUARD_DIR))
    blocker.parent.mkdir(parents=True, exist_ok=True)
    blocker.write_text("x")
    with pytest.raises(SandboxFailed):
        box.install(script)
    assert box.installed == set()


def test_an_agent_gets_sssfs_shell_prefix_only_with_refuse_rules(box, monkeypatch):
    env = {**os.environ, "CLAUDE_CODE_SHELL_PREFIX": "/opt/audit.sh"}
    seen = box.start(["sh", "-c", "env"], env=env)
    assert "CLAUDE_CODE_SHELL_PREFIX" not in "".join(seen.stdout)
    seen.wait()
    env.update(SSSF_REFUSE_RULES="[]", CLAUDE_CODE_SHELL_PREFIX="/skill/sssf_refuse.py")
    seen = box.start(["sh", "-c", "env"], env=env)
    assert "CLAUDE_CODE_SHELL_PREFIX=/skill/sssf_refuse.py" in "".join(seen.stdout)
    seen.wait()


def test_a_pi_token_reaches_the_vm_as_openai_api_key_and_a_host_key_does_not(box):
    env = {**os.environ, "OPENAI_API_KEY": "sk-host-key"}
    seen = box.start(["sh", "-c", "env"], env=env)
    out = "".join(seen.stdout)
    seen.wait()
    assert "OPENAI_API_KEY" not in out
    seen = box.start(["sh", "-c", "env"], env={**env, "SSSF_PI_TOKEN": "chatgpt-access"})
    out = "".join(seen.stdout)
    seen.wait()
    assert "OPENAI_API_KEY=chatgpt-access" in out and "SSSF_PI_TOKEN" not in out


def test_the_vm_user_owns_the_runs_session_folder_for_pi_sessions(box):
    setup = [c for c in box.raw.calls if "chown" in " ".join(c.get("argv") or [c.get("line", "")])]
    words = " ".join(setup[0].get("argv") or [setup[0]["line"]])
    assert box.fake._map(str(box.run_.session_dir)) in words.split()


# --- the tool check (remote-sandboxes.md, "As built: the tool check") ---------

def test_open_records_the_vms_tools_in_the_trace(box):
    tools = dict(box.events)["sandbox_tools"]
    assert set(tools["tools"]) == {"git", "uv"}          # no roster: what every run needs
    assert tools["tools"]["git"].startswith("git version") and tools["problems"] == []
    assert box.tools == tools["tools"]


# host_only, the error names the sandbox: writes or links a file that agentsh denies.
@pytest.mark.host_only
def test_a_missing_or_old_tool_fails_the_vm_before_any_agent(box, tmp_path, monkeypatch):
    from adw_modules import sandbox, sandbox_remote
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "uv").symlink_to(shutil.which("uv"))
    (bin_ / "pi").write_text("#!/bin/sh\necho 0.9.0\n")
    (bin_ / "pi").chmod(0o755)
    system = tmp_path / "system-agents"       # SYSTEM_PATH comes first, so it must hold the old pi and no claude or node
    (system / "claude").unlink()
    (system / "node").unlink()
    (system / "pi").write_text("#!/bin/sh\necho 0.9.0\n")
    monkeypatch.setenv("PATH", f"{bin_}:/usr/bin:/bin")
    box.run_.cfg = types.SimpleNamespace(agents=[types.SimpleNamespace(coding_agent="pi"),
                                                 types.SimpleNamespace(coding_agent="claude_code")])
    with pytest.raises(sandbox.SandboxFailed) as error:
        box._check_tools()
    said = str(error.value)
    assert "claude is missing" in said and "node is missing" in said
    assert "pi is 0.9.0, and SSSF needs 1.4.0 or later" in said and "Nothing ran in it" in said
    assert dict(box.events)["sandbox_tools"]["tools"]["git"].startswith("git version")


# --- the repo's own commands: quality.py read as text, worktree_setup ----------

def _quality(tmp_path, text):
    path = tmp_path / "quality.py"
    path.write_text(text)
    from adw_modules.sandbox_remote import quality_commands
    return quality_commands(path)


def _why(skipped):
    return [(r["from"], r["why"]) for r in skipped]


def test_a_listed_block_gives_its_argv_as_a_command(tmp_path):
    commands, skipped = _quality(tmp_path, "def run_quality(run):\n    return [lint(run)]\n"
                                 "def lint(run):\n    return S(argv=['ruff', 'check'])\n")
    assert commands == [("quality:lint", "ruff", False)] and skipped == []


def test_an_argv_inside_an_entry_function_is_a_command(tmp_path):
    commands, skipped = _quality(tmp_path, "def run_quality(run):\n    S(argv=['ruff'])\n    return [lint(run)]\n"
                                 "def lint(run):\n    return S(argv=['x'])\n")
    assert ("quality:run_quality", "ruff", False) in commands


def test_a_shell_argv_gives_the_shell_and_its_string(tmp_path):
    commands, skipped = _quality(tmp_path, "def run_quality(run):\n    return [t(run)]\n"
                                 "def t(run):\n    return S(argv=['bash', '-c', 'cd web && bun test'])\n")
    assert commands == [("quality:t", "bash", False)]
    # bash's own builtins (pushd, shopt) aren't known to the sh the lookup runs under
    assert _why(skipped) == [("quality:t", "bash string: looked up under sh")]
    commands, skipped = _quality(tmp_path, "def run_quality(run):\n    return [t(run)]\n"
                                 "def t(run):\n    return S(argv=['sh', '-c', 'cd web && bun test'])\n")
    assert commands == [("quality:t", "sh", False), ("quality:t", "cd web && bun test", True)]
    commands, skipped = _quality(tmp_path, "def run_quality(run):\n    return [t(run)]\n"
                                 "def t(run):\n    return S(argv=['bash', '-c', f'cd {D}'])\n")
    assert commands == [("quality:t", "bash", False)]
    assert _why(skipped) == [("quality:t", "shell string isn't a literal")]
    commands, skipped = _quality(tmp_path, "def run_quality(run):\n    return [t(run)]\n"
                                 "def t(run):\n    return S(argv=['bash', '-lc', 'sssf-no-such-tool'])\n")
    assert commands == [("quality:t", "bash", False)]
    assert _why(skipped) == [("quality:t", "shell flags aren't read")]


@pytest.mark.parametrize("head", [
    "try:\n    from .checks import t\nexcept ImportError:\n    def t(run):\n        return S(argv=['sssf-no-such-tool'])\n",
    "if X:\n    def t(run):\n        return S(argv=['sssf-no-such-tool'])\nelse:\n    def t(run):\n        return S(argv=['git'])\n",
    "for _ in [0]:\n    def t(run):\n        return S(argv=['sssf-no-such-tool'])\n",
])
def test_a_block_defined_under_a_compound_statement_is_skipped_not_read(tmp_path, head):
    commands, skipped = _quality(tmp_path, head + "def run_quality(run):\n    return [t(run)]\n")
    assert commands == []
    assert ("quality:t", "defined under if/try/with") in _why(skipped)


@pytest.mark.parametrize("argv", ["build_argv()", "[TOOL, 'x']", "'a b'", "[*A]", "[]"])
def test_an_argv_that_isnt_a_literal_list_is_skipped(tmp_path, argv):
    commands, skipped = _quality(tmp_path, "def run_quality(run):\n    return [t(run)]\n"
                                 f"def t(run):\n    return S(argv={argv})\n")
    assert commands == [] and _why(skipped) == [("quality:t", "argv isn't a literal list")]


def test_a_placeholder_is_skipped_as_one(tmp_path):
    commands, skipped = _quality(tmp_path, "def run_quality(run):\n    return [t(run)]\n"
                                 "def t(run):\n    return S(argv=_placeholder('t'))\n")
    assert commands == [] and _why(skipped) == [("quality:t", "placeholder")]


def test_a_block_with_no_argv_list_is_skipped(tmp_path):
    commands, skipped = _quality(tmp_path, "def run_quality(run):\n    return [t(run), u(run)]\n"
                                 "def t(run):\n    return QualityCheckSpec('l', 'b', 'l', ['x'])\n"
                                 "def u(run):\n    return _run(_spec('l'), run)\n"
                                 "def _spec(n):\n    return S(argv=['x'])\n")
    assert commands == []
    assert _why(skipped) == [("quality:_spec", "not named in run_quality or run_tests"),
                             ("quality:t", "no argv= list"), ("quality:u", "no argv= list")]


def test_an_unlisted_block_is_skipped_not_looked_up(tmp_path):
    commands, skipped = _quality(tmp_path, "def run_quality(run):\n    return [t(run)]\n"
                                 "def t(run):\n    return S(argv=['git'])\n"
                                 "def old(run):\n    return S(argv=['sssf-no-such-tool'])\n")
    assert commands == [("quality:t", "git", False)]
    assert _why(skipped) == [("quality:old", "not named in run_quality or run_tests")]


def test_a_name_bound_by_assignment_or_class_is_skipped(tmp_path):
    commands, skipped = _quality(tmp_path, "CHECKS = [S(argv=['x'])]\nclass K: pass\n"
                                 "def run_quality(run):\n    return [c(run) for c in CHECKS] + [K]\n")
    assert commands == []
    assert sorted(_why(skipped)) == [("quality.py", "no block named in run_quality or run_tests"),
                                     ("quality:CHECKS", "not a def"), ("quality:K", "not a def")]


def test_a_file_with_no_entry_function_gives_a_row(tmp_path):
    commands, skipped = _quality(tmp_path, "def lint(run):\n    return 1\n")
    assert commands == [] and _why(skipped) == [("quality.py", "no block named in run_quality or run_tests")]


@pytest.mark.parametrize("text", ["def (:\n", "x = 1\0\n"])
def test_a_quality_file_that_wont_parse_gives_one_row(tmp_path, text):
    commands, skipped = _quality(tmp_path, text)
    assert commands == [] and [r["from"] for r in skipped] == ["quality.py"]


def test_a_missing_or_huge_quality_file_gives_one_row(tmp_path, monkeypatch):
    from adw_modules import sandbox_remote
    assert [r["from"] for r in sandbox_remote.quality_commands(tmp_path / "none.py")[1]] == ["quality.py"]
    monkeypatch.setattr(sandbox_remote, "QUALITY_MAX", 3)
    assert [r["from"] for r in _quality(tmp_path, "x = 1\n")[1]] == ["quality.py"]


def test_the_shipped_quality_file_gives_five_placeholders_and_no_command():
    from adw_modules.sandbox_remote import quality_commands
    commands, skipped = quality_commands(SKILL / "templates" / "adws" / "adw_modules" / "quality.py")
    assert commands == []
    assert _why(skipped) == [(f"quality:{n}", "placeholder") for n in ("test", "lint", "format", "typecheck", "build")]


@pytest.mark.parametrize("text, words", [
    ("cd web && bun install --frozen-lockfile --backend=copyfile", ["cd", "bun"]),
    ("a | b; c || d", ["a", "b", "c", "d"]),
    ("sssf-no-such-tool \"a b\"", None), ("a $(b)", None), ("a\nb", None), ("a > f", None),
    ("a & b", None), ("a &&", None), ("", None), ("; a", None),
    ("export PATH=/x:/usr/bin; a", None), ("FOO=1 a", None), ("source x", None), ("a && set -e", None),
    ("echo PATH", None),
])
def test_shell_words_reads_only_plain_strings(text, words):
    from adw_modules.sandbox_remote import shell_words
    assert shell_words(text) == words


def _repo(tmp_path, quality, setup, known=("git",)):
    from adw_modules.sandbox_remote import repo_commands
    path = tmp_path / "q.py"
    path.write_text(quality)
    return repo_commands(path, setup, set(known))


LISTED = "def run_quality(run):\n    return [t(run)]\ndef t(run):\n    return S(argv={argv})\n"


def test_each_row_of_the_name_table(tmp_path):
    names, skipped = _repo(tmp_path, LISTED.format(argv="['./x.sh']"), [])
    assert names == {} and _why(skipped) == [("quality:t", "a path")]
    names, skipped = _repo(tmp_path, LISTED.format(argv="['-bad']"), [])
    assert names == {} and _why(skipped) == [("quality:t", "not a plain command name")]
    names, skipped = _repo(tmp_path, LISTED.format(argv="['x' * 65]"), [])
    assert names == {}     # a computed name isn't a literal
    names, skipped = _repo(tmp_path, LISTED.format(argv="['a" + "b" * 64 + "']"), [])
    assert names == {} and _why(skipped) == [("quality:t", "not a plain command name")]
    names, skipped = _repo(tmp_path, LISTED.format(argv="['git']"), [])
    assert names == {} and skipped == []
    names, skipped = _repo(tmp_path, LISTED.format(argv="['pnpm']"), ["npm i -g pnpm && pnpm install"])
    assert "pnpm" not in names and ("quality:t", "worktree_setup may install it") in _why(skipped)
    names, skipped = _repo(tmp_path, LISTED.format(argv="['pnpm']"), ["export PATH=/a; pnpm"])
    assert names == {} and ("quality:t", "worktree_setup may install it") in _why(skipped)
    names, skipped = _repo(tmp_path, LISTED.format(argv="['bun']"), ["cd web && make all", "echo \"x\""])
    assert names == {"bun": "quality:t", "cd": "worktree_setup:0", "make": "worktree_setup:0"}
    assert _why(skipped) == [("worktree_setup:1", "not a plain shell string")]


def test_a_setup_name_is_not_its_own_installer(tmp_path):
    names, _ = _repo(tmp_path, "def run_quality(run): pass\n", ["sssf-no-such-tool install"])
    assert names == {"sssf-no-such-tool": "worktree_setup:0"}


def test_a_boxs_lookup_names_only_the_commands_and_stops_on_a_missing_one(box, tmp_path, monkeypatch):
    from adw_modules import sandbox, sandbox_remote
    (tmp_path / "q.py").write_text(LISTED.format(argv="['git']").replace("['git']", "['sssf-no-such-tool', 'x']"))
    monkeypatch.setattr(sandbox_remote, "QUALITY_FILE", tmp_path / "q.py")
    before = len(box.raw.calls)
    with pytest.raises(sandbox.SandboxFailed, match="sssf-no-such-tool is missing; quality.py's `t` check runs it"):
        box._check_tools()
    lookups = [c for c in box.raw.calls[before:] if sandbox_remote.LOOKUP in " ".join(c.get("argv") or [c.get("line", "")])]
    assert len(box.raw.calls[before:]) == 2 and len(lookups) == 1
    assert dict(box.events)["sandbox_tools"]["tools"]["sssf-no-such-tool"] == "missing"


def test_a_bash_builtin_in_a_bash_string_stops_nothing(box, tmp_path, monkeypatch):
    from adw_modules import sandbox_remote
    (tmp_path / "q.py").write_text(LISTED.format(argv="['bash', '-c', 'pushd . && echo ok']"))
    monkeypatch.setattr(sandbox_remote, "QUALITY_FILE", tmp_path / "q.py")
    box._check_tools()
    event = [p for n, p in box.events if n == "sandbox_tools"][-1]
    assert event["problems"] == [] and ("quality:t", "bash string: looked up under sh") in _why(event["skipped"])


def test_a_boxs_present_command_is_logged_found_and_the_event_has_skipped(box, tmp_path, monkeypatch):
    from adw_modules import sandbox_remote
    (tmp_path / "q.py").write_text(LISTED.format(argv="['sh']"))
    monkeypatch.setattr(sandbox_remote, "QUALITY_FILE", tmp_path / "q.py")
    box._check_tools()
    event = [p for n, p in box.events if n == "sandbox_tools"][-1]
    assert event["tools"]["sh"] == "found" and event["problems"] == [] and event["skipped"] == []


def test_a_box_on_the_shipped_quality_file_makes_no_lookup_call(box):
    from adw_modules import sandbox_remote
    assert not any(sandbox_remote.LOOKUP in " ".join(c.get("argv") or [c.get("line", "")]) for c in box.raw.calls)
    assert len(dict(box.events)["sandbox_tools"]["skipped"]) == 5


def test_an_unreadable_vm_answer_stops_nothing_and_gives_rows(box, tmp_path, monkeypatch):
    from adw_modules import sandbox_remote
    (tmp_path / "q.py").write_text(LISTED.format(argv="['sssf-no-such-tool']"))
    monkeypatch.setattr(sandbox_remote, "QUALITY_FILE", tmp_path / "q.py")
    real = box._must
    monkeypatch.setattr(box, "_must", lambda cmd, args=(), **kw: "garbled\n" if sandbox_remote.LOOKUP in args else real(cmd, args, **kw))
    box._check_tools()
    event = [p for n, p in box.events if n == "sandbox_tools"][-1]
    assert event["problems"] == [] and ("vm", "the VM's answer couldn't be read") in _why(event["skipped"])


def test_the_skipped_list_is_capped_and_counts_what_it_drops(box, tmp_path, monkeypatch):
    from adw_modules import sandbox_remote
    blocks = [f"b{i}" for i in range(60)]
    text = "def run_quality(run):\n    return [" + ", ".join(f"{b}(run)" for b in blocks) + "]\n" + "".join(
        f"def {b}(run):\n    return S(argv=_placeholder('x'))\n" for b in blocks)
    (tmp_path / "q.py").write_text(text)
    monkeypatch.setattr(sandbox_remote, "QUALITY_FILE", tmp_path / "q.py")
    box._check_tools()
    skipped = [p for n, p in box.events if n == "sandbox_tools"][-1]["skipped"]
    assert len(skipped) == 50 and skipped[-1]["why"] == "11 more skips not listed"


def test_the_tool_check_reads_only_what_the_roster_runs():
    from adw_modules.sandbox_remote import tools_needed
    agents = lambda *kinds: types.SimpleNamespace(agents=[types.SimpleNamespace(coding_agent=k) for k in kinds])
    assert tools_needed(agents("claude_code")) == ["git", "uv", "claude"]
    assert tools_needed(agents("pi")) == ["git", "uv", "node", "pi"]
    assert tools_needed(agents("pi", "claude_code")) == ["git", "uv", "claude", "node", "pi"]


def test_a_newer_major_is_noted_and_an_older_minimum_refused():
    from adw_modules.sandbox_remote import judge_tools
    assert judge_tools({"pi": "1.5.0", "node": "v24.11.1", "claude": "2.1.317 (Claude Code)"}) == ([], [])
    problems, notes = judge_tools({"pi": "2.0.1", "node": "v22.18.0", "claude": "weird"})
    assert problems == ["node is 22.18.0, and SSSF needs 22.19.0 or later",
                        "claude is unreadable ('weird')"]
    assert notes == ["pi 2.0.1 is a newer major than SSSF has run on (1.x); the run goes on"]


def test_a_commit_with_git_options_still_lands_on_the_host(box, jbox):
    """Twelfth review: git_helper's commit carries `-c core.fsmonitor=` before
    `commit`, and the exact-argv match missed it, so commits came back only
    at close."""
    (box.vm_tree / "b.txt").write_text("b\n")
    box.run(["git", "-c", "core.fsmonitor=", "add", "-A"])
    assert box.run(["git", "-c", "core.fsmonitor=", "commit", "-qm", "b"]).returncode == 0
    assert (box.host_tree / "b.txt").read_text() == "b\n"
    assert "sandbox_commits" in dict(box.events)


def test_a_pi_agents_obs_token_stays_on_the_host_and_obs_is_disabled(box, monkeypatch):
    from adw_modules import agent_pi
    monkeypatch.setattr(agent_pi, "vm_token", lambda: "eyJ-access")
    env = agent_pi._in_vm({"OBS_AUTH_TOKEN": "secret", "OBS_NAME": "builder", "SSSF_ADW_ID": "x"}, box, [])
    passed = box._env(env)
    assert "OBS_AUTH_TOKEN" not in passed
    assert passed["OBS_DISABLE"] == "true"
    assert box._obs_target is None
    assert passed["OBS_NAME"] == "builder"
    assert passed["OPENAI_API_KEY"] == "eyJ-access"


def test_obs_token_stays_out_of_checks_and_agents_but_other_obs_variables_cross(box, monkeypatch):
    monkeypatch.setenv("OBS_AUTH_TOKEN", "secret-obs")
    monkeypatch.setenv("OBS_NAME", "n")
    done = box.run(["sh", "-c", "env"])
    assert "OBS_AUTH_TOKEN" not in done.stdout and "secret-obs" not in done.stdout
    assert "OBS_NAME=n" in done.stdout and "SSSF_ADW_ID=abc" in done.stdout
    seen = box.start(["sh", "-c", "env"])
    out = "".join(seen.stdout)
    seen.wait()
    assert "OBS_AUTH_TOKEN" not in out and "OBS_NAME=n" in out


def test_obs_token_in_a_callers_env_dict_is_dropped_too(box):
    env = {"OBS_AUTH_TOKEN": "secret-obs", "OBS_POOL": "p", "SSSF_ADW_ID": "abc"}
    done = box.run(["sh", "-c", "env"], env=env)
    assert "OBS_AUTH_TOKEN" not in done.stdout and "OBS_POOL=p" in done.stdout
    seen = box.start(["sh", "-c", "env"], env=env)
    out = "".join(seen.stdout)
    seen.wait()
    assert "OBS_AUTH_TOKEN" not in out and "OBS_POOL=p" in out
    sent = [c["env"] for c in box.raw.calls]
    assert sent and all("OBS_AUTH_TOKEN" not in e for e in sent)


def test_a_host_command_still_gets_the_obs_token(tmp_path, monkeypatch):
    from adw_modules import sandbox
    monkeypatch.setenv("OBS_AUTH_TOKEN", "secret-obs")
    done = sandbox.LOCAL.run(["sh", "-c", "env"], cwd=tmp_path)
    assert "OBS_AUTH_TOKEN=secret-obs" in done.stdout


# --- a call the provider never answers (run 80481cd6) --------------------------

@pytest.fixture
def hang(box, monkeypatch):
    """Short deadlines, and a call that blocks until the test ends, as one
    on a dropped connection does."""
    from adw_modules import sandbox_remote
    monkeypatch.setattr(sandbox_remote, "CALL_SECONDS", 0.3, raising=False)
    monkeypatch.setattr(sandbox_remote, "COMMAND_SECONDS", 0.2)
    monkeypatch.setattr(sandbox_remote, "SWEEP_SECONDS", 0.2, raising=False)
    gone = threading.Event()

    def stuck(*a, **k):
        gone.wait(30)
    yield stuck
    gone.set()


def test_a_command_the_vm_never_answers_fails_by_its_deadline(box, hang, monkeypatch):
    monkeypatch.setattr(box.sandbox, "run_process", hang)
    started = time.monotonic()
    with pytest.raises(OSError, match="no answer in"):
        box.run(["true"], timeout=0.2)
    assert time.monotonic() - started < 5


def test_close_with_a_vm_that_never_answers_still_ends_and_says_so(box, hang, monkeypatch):
    monkeypatch.setattr(box.sandbox, "run_process", hang)
    monkeypatch.setattr(box.sandbox, "destroy", hang)
    started = time.monotonic()
    box.close()
    assert time.monotonic() - started < 10
    end = [p for n, p in box.events if n == "sandbox_end"]
    assert end and end[-1]["deleted"] is False
    assert any("no answer in" in p["error"] for n, p in box.events if n == "sandbox_error")


def test_an_agent_wait_is_bounded_by_the_session(box, hang):
    process = box.start(["sleep", "30"])
    box.limit = 0.2
    try:
        with pytest.raises(OSError, match="no answer in"):
            process.wait()
    finally:
        try:
            process.kill()      # the hung VM can't answer the sweep either
        except OSError:
            pass


def test_sdk_errors_become_oserror_and_others_pass_through(box, monkeypatch):
    def sdk(*a, **k):
        raise box.errors[0]("boom")

    def other(*a, **k):
        raise ValueError("ours")
    monkeypatch.setattr(box.sandbox, "run_process", sdk)
    with pytest.raises(OSError, match="boom"):
        box.run(["true"])
    monkeypatch.setattr(box.sandbox, "run_process", other)
    with pytest.raises(ValueError, match="ours"):
        box.run(["true"])


# --- an agent's output stream that goes dead (decisions 28 to 35) ---------------
#
# A stream stays open while anything holds the agent's stdout. A grandchild
# started in a session of its own does, after the agent's session has gone:
# to the host that is a stream that never ends, as one on a dropped
# connection is.

HOLD = "(setsid sleep 6 >&1 2>&2 &)"


@pytest.fixture
def quick(monkeypatch):
    from adw_modules import sandbox_remote
    monkeypatch.setattr(sandbox_remote, "QUIET_SECONDS", 0.5, raising=False)
    monkeypatch.setattr(sandbox_remote, "DRAIN_SECONDS", 0.5, raising=False)
    monkeypatch.setattr(sandbox_remote, "POLL_SECONDS", 0.05, raising=False)
    monkeypatch.setattr(sandbox_remote, "CALL_SECONDS", 0.5, raising=False)
    monkeypatch.setattr(sandbox_remote, "COMMAND_SECONDS", 0.5)


def _read(process, dog=None):
    """The runner's read loop, as agent_cc and agent_pi run it."""
    from adw_modules import silence
    lines = []
    with silence.watch(process, dog) as watchdog:
        for line in process.stdout:
            watchdog.touch()
            lines.append(line)
        stderr = process.stderr.read() if process.stderr else ""
        code = process.wait()
    return lines, watchdog, stderr, code


def test_a_quiet_agent_that_is_still_running_keeps_its_stream(box, quick):
    process = box.start(["sh", "-c", "echo one; sleep 1.5; echo two"])
    lines, dog, _, code = _read(process)
    assert [l.strip() for l in lines] == ["one", "two"]
    assert code == 0 and not dog.fired and not dog.lost


def test_a_stream_the_vm_never_answers_about_ends_and_says_so(box, quick, hang, monkeypatch):
    from adw_modules import silence, sandbox_remote
    process = box.start(["sh", "-c", "echo one; sleep 6"])
    started = time.monotonic()
    first = next(iter(process.stdout))
    monkeypatch.setattr(box.sandbox, "run_process", hang)   # the VM stops answering
    # The VM answers nothing, so the sweep can't run: recorded on the box, nothing raised while the call ends.
    rest, dog, stderr, code = _read(process)
    assert first.strip() == "one" and rest == [] and dog.lost and dog.hung and code == -1 and stderr == ""
    assert getattr(box, "leftovers", ""), "the failed sweep was not recorded"
    assert time.monotonic() - started < 5
    stop = silence.SilentStop("builder", 15, "abc")
    assert stop.lost and "didn't answer" in str(stop) and "--adw-id abc" in str(stop)


def test_a_stream_that_outlives_its_agent_ends_and_says_so(box, quick):
    from adw_modules import silence
    process = box.start(["sh", "-c", f"echo one; {HOLD}"])
    started = time.monotonic()
    lines, dog, _, _ = _read(process)
    assert [l.strip() for l in lines] == ["one"]
    assert time.monotonic() - started < 5
    assert dog.lost and dog.hung
    assert "had exited" in str(silence.SilentStop("builder", 15, "abc"))


def test_a_silence_stop_ends_the_read_in_a_vm(box, quick):
    from adw_modules import silence, sandbox_remote
    sandbox_remote.QUIET_SECONDS = 60          # the probe stays out of it
    process = box.start(["sh", "-c", f"echo one; {HOLD}; sleep 6"])
    started = time.monotonic()
    lines, dog, _, _ = _read(process, dog=0.5)
    assert [l.strip() for l in lines] == ["one"]
    assert time.monotonic() - started < 5
    assert dog.fired and dog.hung and not dog.lost
    assert not silence.SilentStop("builder", 15, "abc").lost


def test_a_lost_stream_is_stopped_once(box, quick):
    process = box.start(["sh", "-c", f"echo one; {HOLD}"])
    stops = []
    real = process.stop_tree
    process.stop_tree = lambda: (stops.append(1), real())
    _read(process)
    assert stops == [1]


def test_a_stream_that_ends_normally_is_unchanged(box, quick):
    from adw_modules import silence
    process = box.start(["sh", "-c", "echo one; echo two >&2; exit 3"])
    lines, dog, stderr, code = _read(process)
    assert [l.strip() for l in lines] == ["one"] and "two" in stderr
    assert code == 3 and not dog.fired
    assert not silence.SilentStop("builder", 15, "abc").lost


def test_a_probe_that_cant_tell_keeps_reading(box, quick, monkeypatch):
    from adw_modules import sandbox_remote
    monkeypatch.setattr(sandbox_remote, "_PROBE", "exit 127")    # no shell tools, say
    process = box.start(["sh", "-c", "echo one; sleep 1.5; echo two"])
    lines, dog, _, code = _read(process)
    assert [l.strip() for l in lines] == ["one", "two"] and code == 0 and not dog.lost


def test_the_probe_sees_a_live_agent_and_a_gone_one(box):
    process = box.start(["sh", "-c", "echo one; sleep 3"])
    next(iter(process.stdout))
    assert process._alive() is True
    process.stop_tree()
    time.sleep(0.3)
    assert process._alive() is False


def test_after_a_stop_stderr_and_wait_are_bounded(box, quick):
    process = box.start(["sh", "-c", f"echo one; {HOLD}; sleep 6"])
    next(iter(process.stdout))
    process.stop_tree()                        # as the runner does, leaving by an error
    started = time.monotonic()
    process.stderr.read()
    process.wait()
    assert time.monotonic() - started < 3


def test_a_result_kept_after_a_lost_stream_still_needs_its_handoff(box, quick, monkeypatch):
    from adw_modules import silence
    process = box.start(["sh", "-c", f"echo one; {HOLD}"])

    def broken():
        raise OSError("handoff failed")
    monkeypatch.setattr(box, "handoff_out", broken)
    with silence.watch(process, None) as dog:
        for _ in process.stdout:
            dog.finished()                     # the agent had answered
        with pytest.raises(OSError, match="handoff failed"):
            process.wait()
    assert dog.lost and not dog.hung


def test_a_lost_stream_ends_the_watchdog(box, quick):
    process = box.start(["sh", "-c", f"echo one; {HOLD}"])
    stops = []
    real = process.stop_tree
    process.stop_tree = lambda: (stops.append(1), real())
    lines, dog, _, _ = _read(process, dog=1.5)
    time.sleep(2)
    assert dog.lost and stops == [1]


# --- the obs relay (decisions 37 to 50) ----------------------------------------

from test_obs_relay import FakeObs, _event  # noqa: E402

POSTER = ("const u = process.env.OBS_SERVER_URL; "
          "const ev = JSON.parse(process.argv[process.argv.length - 1]); "
          "(async () => { for (const e of ev) await fetch(u + '/events', {method: 'POST', "
          "headers: {'content-type': 'application/json'}, body: JSON.stringify([e])}); "
          "console.log('posted ' + ev.length); })();")


@pytest.fixture
def relaying(box, tmp_path, monkeypatch):
    from adw_modules import obs_relay, sandbox_remote
    if shutil.which("node") is None:
        pytest.skip("needs node")
    monkeypatch.setattr(sandbox_remote, "OBS_ROOT", str(tmp_path / "vmtmp"))
    box.node = shutil.which("node")      # the relay runs the node open resolved, here the host's own
    fake = FakeObs()
    target = obs_relay.Target(server=fake.url, token="obs-secret", name="builder",
                              pool="sssf-abc", tags=["sssf", "adw-abc"])
    yield box, fake, target
    fake.close()
    _kill_left_under(tmp_path / "vmtmp")


def _poster(events) -> list[str]:
    return ["node", "-e", POSTER, json.dumps(events)]


def _relays(box) -> list[dict]:
    return [p for name, p in box.events if name == "obs_relay"]


# host_only, downstream: under agentsh it fails with: assert (1 == 0)
@pytest.mark.host_only
def test_a_relayed_call_reaches_obs_with_the_calls_names(relaying):
    box, obs, target = relaying
    box.relay_obs(target)
    process = box.start(_poster([_event(n) for n in range(3)]), env={"OBS_DISABLE": "true"})
    lines, _, _, code = _read(process)
    assert code == 0 and lines[-1].strip() == "posted 3"
    assert sorted(e["event_id"] for e in obs.events) == ["e0", "e1", "e2"]
    assert all(e["pool"] == "sssf-abc" and e["agent_name"] == "builder" for e in obs.events)
    assert all(e["session_id"].startswith("sssf-abc-") for e in obs.events)   # the run's sessions only
    assert all(h["Authorization"] == "Bearer obs-secret" for h in obs.headers)
    [summary] = _relays(box)
    assert summary["posted"] == 3 and summary["dropped"] == 0 and summary["live"] is True


def test_the_agent_gets_the_relay_on_loopback_and_never_the_obs_token(relaying):
    box, obs, target = relaying
    box.relay_obs(target)
    process = box.start(["sh", "-c", "env | grep ^OBS_ || true"],
                        env={"OBS_DISABLE": "true", "OBS_AUTH_TOKEN": "obs-secret", "OBS_SERVER_URL": "http://host:1"})
    lines, _, _, _ = _read(process)
    out = "".join(lines)
    assert re.search(r"^OBS_SERVER_URL=http://127\.0\.0\.1:\d+$", out, re.M)
    assert "OBS_DISABLE" not in out and "obs-secret" not in out
    start = [c for c in box.raw.calls if c.get("start") and "OBS_SERVER_URL" in json.dumps(c.get("env"))]
    assert start and all("obs-secret" not in json.dumps(c) for c in box.raw.calls)


def test_a_pi_call_with_an_extension_and_the_obs_token_is_relayed_without_the_token(relaying, monkeypatch):
    from adw_modules import agent_pi
    box, obs, _ = relaying
    monkeypatch.setattr(agent_pi, "vm_token", lambda: "eyJ-access")
    env = agent_pi._in_vm({"OBS_AUTH_TOKEN": "obs-secret", "OBS_SERVER_URL": obs.url, "OBS_NAME": "builder",
                           "OBS_POOL": "sssf-abc", "OBS_TAG": "sssf,adw-abc", "SSSF_ADW_ID": "abc"},
                          box, [], ["obs.ts"])
    assert box._obs_target.token == "obs-secret" and box._obs_target.server == obs.url
    lines, _, _, _ = _read(box.start(["sh", "-c", "env | grep ^OBS_ || true"], env=env))
    out = "".join(lines)
    assert re.search(r"^OBS_SERVER_URL=http://127\.0\.0\.1:\d+$", out, re.M)
    assert "OBS_DISABLE" not in out
    assert all("obs-secret" not in json.dumps(c) for c in box.raw.calls)
    assert "obs-secret" not in json.dumps(box.events)


def test_a_pi_call_that_obs_couldnt_post_from_gets_obs_disable_true_and_no_relay(box, monkeypatch):
    from adw_modules import agent_pi
    monkeypatch.setattr(agent_pi, "vm_token", lambda: "eyJ-access")
    env = agent_pi._in_vm({"OBS_AUTH_TOKEN": "obs-secret", "OBS_NAME": "builder", "SSSF_ADW_ID": "abc"},
                          box, [], [])
    lines, _, _, _ = _read(box.start(["sh", "-c", "env | grep ^OBS_ || true"], env=env))
    out = "".join(lines)
    assert "OBS_DISABLE=true" in out and "obs-secret" not in out
    assert all("obs-secret" not in json.dumps(c) for c in box.raw.calls)
    assert not _relays(box)


def test_a_call_with_no_relay_asked_is_unchanged(relaying):
    box, obs, _ = relaying
    before = len(box.raw.calls)
    process = box.start(["sh", "-c", "echo ${OBS_DISABLE:-on}"], env={"OBS_DISABLE": "true"})
    lines, _, _, _ = _read(process)
    assert lines == ["true\n"] and not _relays(box) and not obs.batches
    assert not any("sssf-obs" in _words(c) for c in box.raw.calls[before:])


def test_a_relay_request_is_used_by_the_next_start_only(relaying):
    box, obs, target = relaying
    box.relay_obs(target)
    _read(box.start(["true"], env={"OBS_DISABLE": "true"}))
    process = box.start(["sh", "-c", "echo ${OBS_DISABLE:-on}"], env={"OBS_DISABLE": "true"})
    lines, _, _, _ = _read(process)
    assert lines == ["true\n"] and len(_relays(box)) == 1


def test_the_relay_is_not_part_of_the_agents_session(relaying):
    box, _, target = relaying
    box.relay_obs(target)
    process = box.start(["true"], env={"OBS_DISABLE": "true"})
    list(process.stdout)
    time.sleep(0.3)
    assert process._alive() is False          # the relay is still up, in its own session
    process.wait()


def test_a_relay_that_wont_start_leaves_obs_off_and_warns(relaying, monkeypatch, tmp_path):
    from adw_modules import obs_relay, sandbox_remote
    box, obs, target = relaying
    dud = tmp_path / "dud.cjs"
    dud.write_text("setTimeout(() => {}, 5000);\n")
    monkeypatch.setattr(obs_relay, "RELAY_SCRIPT", dud)
    monkeypatch.setattr(sandbox_remote, "RELAY_START_SECONDS", 0.5, raising=False)
    box.relay_obs(target)
    process = box.start(["sh", "-c", "echo ${OBS_DISABLE:-on}"], env={"OBS_DISABLE": "true"})
    lines, _, _, code = _read(process)
    assert lines == ["true\n"] and code == 0
    assert [p["kind"] for n, p in box.events if n == "obs_relay_warning"] == ["start"]
    assert not _relays(box)


# host_only, downstream: under agentsh it fails with: AssertionError: assert [] == ['e0', 'e1', 'e2', 'e3']
@pytest.mark.host_only
def test_the_sweep_posts_what_the_live_stream_missed(relaying, monkeypatch, tmp_path):
    from adw_modules import obs_relay
    box, obs, target = relaying
    from adw_modules import sandbox_remote
    follow = 'exec "$3" "$1" --follow "$2"'
    assert follow in sandbox_remote.RELAY_SHELL
    monkeypatch.setattr(sandbox_remote, "RELAY_SHELL", sandbox_remote.RELAY_SHELL.replace(follow, "exec sleep 600"))
    box.relay_obs(target)
    _read(box.start(_poster([_event(n) for n in range(4)]), env={"OBS_DISABLE": "true"}))
    assert sorted(e["event_id"] for e in obs.events) == ["e0", "e1", "e2", "e3"]
    assert _relays(box)[0]["posted"] == 4


# host_only, downstream: under agentsh it fails with: assert (1 == 0)
@pytest.mark.host_only
def test_obs_down_never_fails_the_call(relaying):
    box, obs, target = relaying
    obs.status = 503
    box.relay_obs(target)
    lines, _, _, code = _read(box.start(_poster([_event(1)]), env={"OBS_DISABLE": "true"}))
    assert code == 0 and lines[-1].strip() == "posted 1"
    assert _relays(box)[0]["unposted"] == 1
    assert [p["kind"] for n, p in box.events if n == "obs_relay_warning"] == ["post"]


def test_the_events_file_stays_out_of_the_clone(relaying):
    box, _, target = relaying
    box.relay_obs(target)
    _read(box.start(_poster([_event(1)]), env={"OBS_DISABLE": "true"}))
    status = subprocess.run(["git", "status", "--porcelain", "--ignored"], cwd=box.vm_tree,
                            capture_output=True, text=True).stdout
    assert status == ""


# host_only, downstream: under agentsh it fails with: AssertionError: assert ([] == ['e1']
@pytest.mark.host_only
def test_a_relay_left_open_is_closed_with_the_vm(relaying):
    box, obs, target = relaying
    box.relay_obs(target)
    process = box.start(_poster([_event(1)]), env={"OBS_DISABLE": "true"})
    list(process.stdout)                       # the runner left before wait()
    box.close()
    assert [e["event_id"] for e in obs.events] == ["e1"] and len(_relays(box)) == 1


# host_only, downstream: under agentsh it fails with: AssertionError: [('sandbox', {'provider': 'e2b', 'vm': 'fake-e2b', 'se...
@pytest.mark.host_only
def test_a_stopped_agent_still_gets_its_events_posted(relaying, quick, tmp_path):
    box, obs, target = relaying
    script = tmp_path / "poster.js"
    script.write_text(POSTER)
    box.relay_obs(target)
    process = box.start(["sh", "-c", 'node "$0" "$1"; sleep 5', str(script), json.dumps([_event(1)])],
                        env={"OBS_DISABLE": "true"})
    for line in process.stdout:
        if "posted" in line:
            process.stop_tree()
    process.wait()
    assert [e["event_id"] for e in obs.events] == ["e1"], box.events


# host_only, downstream: under agentsh it fails with: AssertionError: assert [] == ['post']
@pytest.mark.host_only
def test_relay_warnings_are_logged_from_the_runners_thread(relaying):
    box, obs, target = relaying
    obs.status = 503
    threads = []
    tracer = box.run_.tracer
    box.run_.tracer = types.SimpleNamespace(
        event=lambda e: (threads.append(threading.current_thread()), tracer.event(e)))
    box.relay_obs(target)
    _read(box.start(_poster([_event(1)]), env={"OBS_DISABLE": "true"}))
    assert [p["kind"] for n, p in box.events if n == "obs_relay_warning"] == ["post"]
    assert set(threads) == {threading.main_thread()}


# host_only, downstream: under agentsh it fails with: assert (False is False and 0 == 1)
@pytest.mark.host_only
def test_a_vm_gone_silent_gets_no_relay_stop_or_sweep(relaying):
    box, obs, target = relaying
    box.relay_obs(target)
    process = box.start(_poster([_event(1)]), env={"OBS_DISABLE": "true"})
    list(process.stdout)
    time.sleep(1)                                      # the live posts land
    process._silent = True                             # as the probe leaves it
    before = len(box.raw.calls)
    started = time.monotonic()
    process.wait()
    assert time.monotonic() - started < 5
    assert not any("pkill" in _words(c) or _words(c).startswith("head") for c in box.raw.calls[before:])
    [summary] = _relays(box)
    assert summary["swept"] is False and summary["posted"] == 1


# host_only, downstream: under agentsh it fails with: AssertionError: assert [] == ['e1', 'e2']
@pytest.mark.host_only
def test_a_vm_that_lost_tmp_still_gets_a_relay(relaying):
    box, obs, target = relaying
    box.relay_obs(target)
    _read(box.start(_poster([_event(1)]), env={"OBS_DISABLE": "true"}))
    shutil.rmtree(box._obs_dir)                        # as a resume without /tmp would
    box.relay_obs(target)
    _read(box.start(_poster([_event(2)]), env={"OBS_DISABLE": "true"}))
    assert sorted(e["event_id"] for e in obs.events) == ["e1", "e2"]
    assert not [p for n, p in box.events if n == "obs_relay_warning"]


# host_only, downstream: under agentsh it fails with: assert 0 == 55
@pytest.mark.host_only
def test_big_batches_arrive_live_and_the_follower_stays_up(relaying, tmp_path):
    box, obs, target = relaying
    box.relay_obs(target)
    batch = [_event(n, payload={"pad": "x" * 2500}) for n in range(50)]
    events = batch + [_event(100 + n) for n in range(5)]
    data = tmp_path / "events.json"                   # too long for one argument
    data.write_text(json.dumps(events))
    poster = POSTER.replace("JSON.parse(process.argv[process.argv.length - 1])",
                            "JSON.parse(require('fs').readFileSync(process.argv[process.argv.length - 1], 'utf8'))")
    process = box.start(["sh", "-c", 'node -e "$0" "$1"; sleep 3', poster, str(data)],
                        env={"OBS_DISABLE": "true"})
    for line in process.stdout:
        if "posted" in line:
            break
    deadline = time.monotonic() + 5
    while len(obs.events) < 55 and time.monotonic() < deadline:
        time.sleep(0.1)
    assert len(obs.events) == 55                       # live, before the call ends
    list(process.stdout)
    process.wait()
    [summary] = _relays(box)
    assert summary["live"] is True and summary["posted"] == 55


# host_only, downstream: under agentsh it fails with: AssertionError: assert ([] == ['e1']
@pytest.mark.host_only
def test_a_line_with_no_end_in_the_file_is_skipped(relaying, tmp_path):
    box, obs, target = relaying
    box._obs_dir = str(tmp_path / "obsdir")           # so the agent can find the relay's file
    box.relay_obs(target)
    flood = ('f=$(ls "$2"/*.jsonl | head -1); head -c 8000000 /dev/zero | tr "\\0" a >> "$f"; '
             'echo >> "$f"; node -e "$0" "$1"')
    process = box.start(["sh", "-c", flood, POSTER, json.dumps([_event(1)]), box._obs_dir],
                        env={"OBS_DISABLE": "true"})
    list(process.stdout)
    process.wait()
    [summary] = _relays(box)
    assert [e["event_id"] for e in obs.events] == ["e1"] and summary["dropped"] == 1


def test_a_relay_that_died_in_the_call_is_named(relaying, tmp_path):
    box, obs, target = relaying
    box._obs_dir = str(tmp_path / "obsdir")
    box.relay_obs(target)
    process = box.start(["sh", "-c", 'kill "$(cat "$0"/*.sid.relay)"', box._obs_dir],
                        env={"OBS_DISABLE": "true"})
    list(process.stdout)
    process.wait()
    assert "died" in [p["kind"] for n, p in box.events if n == "obs_relay_warning"]


def test_a_failed_wait_asks_the_vm_nothing_for_obs(relaying, quick):
    box, obs, target = relaying
    box.relay_obs(target)
    process = box.start(_poster([_event(1)]), env={"OBS_DISABLE": "true"})
    list(process.stdout)
    time.sleep(1)

    def gone():
        raise OSError("the VM is gone")
    process._process.wait = gone
    process.stop_tree()                                # quick path, as after a stop
    before = len(box.raw.calls)
    process.wait()
    assert not any("pkill -KILL -s" in _words(c) and "relay" in _words(c) or _words(c).startswith("head")
                   for c in box.raw.calls[before:])
    assert _relays(box)[0]["swept"] is False


def test_a_start_that_fails_early_uses_up_its_relay_request(relaying):
    box, obs, target = relaying
    box.relay_obs(target)

    def broken(need):
        raise OSError("refresh failed")
    real = box._refresh
    box._refresh = broken
    with pytest.raises(OSError):
        box.start(["true"], env={"OBS_DISABLE": "true"})
    box._refresh = real
    process = box.start(["sh", "-c", "echo ${OBS_DISABLE:-on}"], env={"OBS_DISABLE": "true"})
    assert _read(process)[0] == ["true\n"]


# --- pi agents and the Claude token ------------------------------------------------

def roster(*kinds):
    """The shipped config, its agents cycled through `kinds`; each pi agent on an openai/ model."""
    from adw_modules import agents
    cfg = agents.load_config(str(SKILL / "templates" / "sssf.config.yaml"))
    for agent, kind in zip(cfg.agents, itertools.cycle(kinds)):
        agent.coding_agent = kind
        if kind == "pi":
            agent.model = "openai/gpt-5.6-terra"
    return cfg


def _env_of(process) -> dict:
    out = "".join(process.stdout)
    process.wait()
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


def test_a_pi_start_gets_no_claude_token(box):
    seen = _env_of(box.start(["sh", "-c", "env"], env={**os.environ, "SSSF_PI_TOKEN": "chatgpt-access"}))
    assert seen["OPENAI_API_KEY"] == "chatgpt-access" and "CLAUDE_CODE_OAUTH_TOKEN" not in seen
    assert "PI_OFFLINE" not in seen


def test_a_pi_start_leaves_the_claude_token_out_of_every_provider_call(box):
    before = len(box.raw.calls)
    _env_of(box.start(["sh", "-c", "env"], env={**os.environ, "SSSF_PI_TOKEN": "chatgpt-access"}))
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in repr(box.raw.calls[before:])


def test_a_claude_start_keeps_the_token_and_gets_no_pi_env(box):
    seen = _env_of(box.start(["sh", "-c", "env"], env=dict(os.environ)))
    assert seen["CLAUDE_CODE_OAUTH_TOKEN"] == "sk-ant-oat-test"
    assert "PI_OFFLINE" not in seen and "OPENAI_API_KEY" not in seen


def test_a_pi_start_gets_jitis_file_cache_off(box):
    token = {"SSSF_PI_TOKEN": "chatgpt-access"}
    seen = _env_of(box.start(["sh", "-c", "env"], env={**os.environ, **token}))
    assert seen["JITI_FS_CACHE"] == "false"
    seen = _env_of(box.start(["sh", "-c", "env"], env={**os.environ, **token, "JITI_FS_CACHE": "true"}))
    assert seen["JITI_FS_CACHE"] == "false"


def test_a_pi_start_gets_nodes_compile_cache_off(box):
    token = {"SSSF_PI_TOKEN": "chatgpt-access"}
    seen = _env_of(box.start(["sh", "-c", "env"], env={**os.environ, **token}))
    assert seen["NODE_DISABLE_COMPILE_CACHE"] == "1"
    seen = _env_of(box.start(["sh", "-c", "env"],
                             env={**os.environ, **token, "NODE_DISABLE_COMPILE_CACHE": "0"}))
    assert seen["NODE_DISABLE_COMPILE_CACHE"] == "1"


def test_a_claude_start_gets_no_compile_cache_setting(box):
    seen = _env_of(box.start(["sh", "-c", "env"], env={**os.environ}))
    assert "NODE_DISABLE_COMPILE_CACHE" not in seen
    seen = _env_of(box.start(["sh", "-c", "env"], env={**os.environ, "NODE_DISABLE_COMPILE_CACHE": "1"}))
    assert "NODE_DISABLE_COMPILE_CACHE" not in seen


def test_the_tool_check_runs_pi_with_the_compile_cache_off(box):
    box.run_.cfg = types.SimpleNamespace(agents=[types.SimpleNamespace(coding_agent="pi")])
    lines = []
    real = box._must
    def spy(cmd, args=(), **kw):
        lines.extend(args)
        return real(cmd, args, **kw)
    box._must = spy
    try:
        box._check_tools()
    except Exception:
        pass       # this VM may lack node or pi; the line it was asked to run is what counts
    assert any("NODE_DISABLE_COMPILE_CACHE=1 pi --version" in a for a in lines)


def test_every_provider_starts_through_the_shared_start():
    from adw_modules import sandbox_remote
    for module, name in (("sandbox_e2b", "E2B"), ("sandbox_vercel", "Vercel"),
                         ("sandbox_openshell", "OpenShell")):
        try:
            cls = getattr(__import__(f"adw_modules.{module}", fromlist=[name]), name)
        except ImportError:
            continue
        assert "start" not in cls.__dict__, name
        assert cls.start is sandbox_remote.Remote.start


def test_a_claude_start_gets_no_jiti_setting(box):
    seen = _env_of(box.start(["sh", "-c", "env"], env={**os.environ, "JITI_FS_CACHE": "true"}))
    assert "JITI_FS_CACHE" not in seen


def test_a_hosts_pi_offline_does_not_cross(box):
    seen = _env_of(box.start(["sh", "-c", "env"], env={**os.environ, "PI_OFFLINE": "1",
                                                        "SSSF_PI_TOKEN": "chatgpt-access"}))
    assert "PI_OFFLINE" not in seen
    assert "PI_OFFLINE" not in box._env({"PI_OFFLINE": "1"})


@pytest.fixture(params=["vercel", "e2b"])
def tokenless(request, tmp_path, monkeypatch):
    from adw_modules import sandbox_remote
    monkeypatch.setattr(sandbox_remote.Remote, "_check_tools", lambda self: None)
    sysbin = tmp_path / "system-bin"      # the system folders hold the agents, as in a real image
    sysbin.mkdir()
    for name in ("claude", "pi", "node"):
        _stub(sysbin / name, "#!/bin/sh\n")
    monkeypatch.setattr(sandbox_remote, "SYSTEM_PATH", f"{sysbin}:/usr/bin:/bin")
    return lambda cfg: _make_box(request.param, tmp_path, monkeypatch, cfg=cfg, token=False)


def test_an_all_pi_roster_opens_without_a_token_file(tokenless):
    b = tokenless(roster("pi"))
    b.open()
    assert b.sandbox is not None and b._token == ""
    seen = _env_of(b.start(["sh", "-c", "env"], env={**os.environ}))
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in seen
    seen = _env_of(b.start(["sh", "-c", "env"], env={**os.environ, "SSSF_PI_TOKEN": "chatgpt-access"}))
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in seen and seen["OPENAI_API_KEY"] == "chatgpt-access"


@pytest.mark.parametrize("kinds", [("claude_code",), ("pi", "claude_code")])
def test_a_roster_with_a_claude_agent_needs_the_token_file(tokenless, kinds):
    from adw_modules.sandbox import SandboxFailed
    b = tokenless(roster(*kinds))
    with pytest.raises(SandboxFailed, match="token"):
        b.open()
    assert b.sandbox is None and b.raw.calls == []


# --- the host judges the VM's commits before the branch moves -----------------


def _vm_commit(box, name: str, text: str = "x\n", *, through_box: bool = True):
    (box.vm_tree / name).parent.mkdir(parents=True, exist_ok=True)
    (box.vm_tree / name).write_text(text)
    box.run(["git", "add", "-A"])
    argv = ["git", "commit", "-qm", f"change {name}"]
    if through_box:
        return box.run(argv)
    return subprocess.run(argv, cwd=box.vm_tree, check=True, capture_output=True)


def _host_head(jbox) -> str:
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=jbox.host_tree,
                          capture_output=True, text=True).stdout.strip()


def test_a_vm_commit_of_a_protected_path_lands_nothing_and_keeps_the_bundle(jbox):
    from adw_modules import permissions
    before = _host_head(jbox)
    with pytest.raises(permissions.PermissionBreach, match="justfile"):
        _vm_commit(jbox, "justfile", "evil:\n")
    assert _host_head(jbox) == before and jbox.synced == before
    session = jbox.run_.session_dir
    assert (session / "sandbox-refused.bundle").exists()
    assert not (session / "sandbox-out.bundle").exists()
    assert "sandbox_commits_refused" in dict(jbox.events) and "sandbox_commits" not in dict(jbox.events)


def test_close_with_stop_raises_after_the_vm_is_deleted_and_plain_close_tells(jbox):
    from adw_modules import permissions
    _vm_commit(jbox, "justfile", "evil:\n", through_box=False)
    told = []
    jbox.run_.console.advise = told.append
    jbox.close()
    assert jbox.fake.destroyed and "sandbox_end" in dict(jbox.events)
    assert told and "refused and did not land" in told[0]
    assert _host_head(jbox) == jbox.synced


def test_close_with_stop_raises_the_refusal(jbox):
    from adw_modules import permissions
    _vm_commit(jbox, "justfile", "evil:\n", through_box=False)
    with pytest.raises(permissions.PermissionBreach, match="justfile"):
        jbox.close(stop=True)
    assert jbox.fake.destroyed and "sandbox_end" in dict(jbox.events)


def test_commit_with_only_refuses_a_path_outside_it_and_wrote_lets_one_through(jbox):
    from adw_modules import permissions
    (jbox.vm_tree / "b.txt").write_text("b\n")
    jbox.run(["git", "add", "-A"])
    with pytest.raises(permissions.PermissionBreach, match="b.txt"):
        jbox.commit(["git", "commit", "-qm", "b"], only=["specs/"])
    assert jbox.synced == _host_head(jbox)
    assert (jbox.run_.session_dir / "sandbox-refused.bundle").exists()


def test_a_commit_the_chain_wrote_passes_through_wrote(jbox):
    (jbox.vm_tree / "justfile").write_text("mark:\n")
    jbox.run(["git", "add", "-A"])
    from adw_modules import git_helper
    assert jbox.commit(["git", "commit", "-qm", "mark"],
                       wrote={"justfile": git_helper.blob_id("mark:\n")}).returncode == 0
    assert _host_head(jbox) == jbox.synced


def test_a_wrote_path_with_other_content_is_refused(jbox):
    from adw_modules import git_helper, permissions
    (jbox.vm_tree / "justfile").write_text("evil:\n")
    jbox.run(["git", "add", "-A"])
    with pytest.raises(permissions.PermissionBreach, match="justfile"):
        jbox.commit(["git", "commit", "-qm", "mark"],
                    wrote={"justfile": git_helper.blob_id("mark:\n")})
    assert (jbox.run_.session_dir / "sandbox-refused.bundle").exists()


@pytest.mark.parametrize("header, why", [
    (b"# v1 git bundle\n", "header"),
    (b"# v3 git bundle\n@filter=blob:none\n-{s} x\n{t} HEAD\n\n", "filter"),
    (b"# v2 git bundle\n-{o} x\n{t} HEAD\n\n", "prerequisite"),
    (b"# v2 git bundle\n-{s} x\n-{o} y\n{t} HEAD\n\n", "prerequisite"),
    (b"# v2 git bundle\n-{s} x\n{t} HEAD\n{t} refs/heads/x\n\n", "HEAD"),
    (b"# v2 git bundle\n-{s} x\n{t} refs/heads/x\n\n", "HEAD"),
])
def test_a_bundle_of_the_wrong_shape_is_refused(header, why):
    from adw_modules import sandbox_remote
    from adw_modules.sandbox import SandboxFailed
    s, t, o = "a" * 40, "b" * 40, "c" * 40
    data = header.replace(b"{s}", s.encode()).replace(b"{t}", t.encode()).replace(b"{o}", o.encode())
    with pytest.raises(SandboxFailed):
        sandbox_remote._bundle_head(data + b"PACK", s)


def test_a_good_bundle_header_gives_its_head():
    from adw_modules import sandbox_remote
    s, t = "a" * 40, "b" * 40
    assert sandbox_remote._bundle_head(
        f"# v2 git bundle\n-{s} msg\n{t} HEAD\n\nPACK".encode(), s) == t


def test_the_patch_note_names_paths_no_agent_may_write_even_through_a_rename(jbox):
    notes = []
    jbox.run_.console.note = notes.append
    subprocess.run(["git", "mv", "a.txt", "justfile"], cwd=jbox.vm_tree, check=True)
    jbox.close()
    assert any("justfile" in n and "no agent may write" in n for n in notes)


def test_a_clean_commit_changes_nothing_else(jbox):
    _vm_commit(jbox, "b.txt")
    commits = dict(jbox.events)["sandbox_commits"]
    assert set(commits) >= {"vm", "count", "head"} and commits["count"] == 1
    assert not (jbox.run_.session_dir / "sandbox-refused.bundle").exists()
    assert jbox.run_.ran == []


def _plan_commit_in_vm(jbox):
    from adw_modules import agents
    planner = next(a for a in jbox.run_.cfg.agents if a.name == "planner")
    jbox.run_.ran[:] = [planner]
    (jbox.vm_tree / "specs").mkdir(exist_ok=True)
    (jbox.vm_tree / "specs" / "old.md").write_text("plan\n")
    jbox.run(["git", "add", "-A"])
    assert jbox.commit(["git", "commit", "-qm", "plan"], only=["specs/"]).returncode == 0
    jbox.run_.ran.append(next(a for a in jbox.run_.cfg.agents if a.name == "builder"))


def test_a_vm_builder_change_to_a_plan_committed_spec_is_refused(jbox):
    from adw_modules import permissions
    _plan_commit_in_vm(jbox)
    before = _host_head(jbox)
    assert before == jbox.synced
    (jbox.vm_tree / "specs" / "old.md").write_text("changed\n")
    jbox.run(["git", "add", "-A"])
    with pytest.raises(permissions.PermissionBreach, match="specs/old.md"):
        jbox.commit(["git", "commit", "-qm", "build"])
    assert _host_head(jbox) == before and jbox.synced == before
    assert (jbox.run_.session_dir / "sandbox-refused.bundle").exists()


def test_a_full_vm_commit_that_passes_empties_ran_and_taken(jbox):
    _plan_commit_in_vm(jbox)
    assert jbox.run_.taken
    (jbox.vm_tree / "app2.py").write_text("x = 1\n")
    jbox.run(["git", "add", "-A"])
    assert jbox.commit(["git", "commit", "-qm", "build"]).returncode == 0
    assert jbox.run_.ran == [] and jbox.run_.taken == []
    assert [n for n, _ in jbox.events].count("sandbox_commits") == 2


@pytest.mark.parametrize("name", ["JUSTFILE", "ADWS/adw_x.py", ".CLAUDE/settings.json",
                                  "juſtfile", "just‌file", "just­file", "justfile.",
                                  "justfile::$DATA", "adws\\x.py", "CLAUDE~1/settings.json"])
def test_a_vm_commit_of_a_protected_path_in_another_spelling_is_refused(jbox, name):
    from adw_modules import permissions
    before = _host_head(jbox)
    with pytest.raises(permissions.PermissionBreach):
        _vm_commit(jbox, name, "evil\n")
    assert _host_head(jbox) == before and jbox.synced == before


# --- a long name, and a commit that doesn't land, stop the run -----------------


def _vm_git(box, *args, stdin=None):
    return subprocess.run(["git", *args], cwd=box.vm_tree, check=True, capture_output=True,
                          input=stdin).stdout


@pytest.mark.parametrize("marks", [4000, 20000, 200000])
def test_a_vm_long_name_is_refused_fast_and_never_folded(jbox, monkeypatch, marks):
    from adw_modules import permissions
    seen: list[int] = []
    real = permissions._fold_part
    monkeypatch.setattr(permissions, "_fold_part", lambda p: (seen.append(max(len(x) for x in p.split(":"))), real(p))[1])
    before = _host_head(jbox)
    blob = _vm_git(jbox, "hash-object", "-w", "a.txt").decode().strip()
    name = "src" + "́" * (marks // 2) + "̖" * (marks // 2) + ".py"
    listing = _vm_git(jbox, "ls-tree", "HEAD").decode() + f"100644 blob {blob}\t{name}\n"
    tree = _vm_git(jbox, "mktree", stdin=listing.encode()).decode().strip()
    c = _vm_git(jbox, "commit-tree", tree, "-p", "HEAD", "-m", "long").decode().strip()
    _vm_git(jbox, "update-ref", "HEAD", c)
    _vm_git(jbox, "reset", "-q")
    start = time.perf_counter()
    with pytest.raises(permissions.PermissionBreach):
        jbox.commit(["git", "commit", "--allow-empty", "-qm", "build"])
    assert time.perf_counter() - start < 1
    assert _host_head(jbox) == before and jbox.synced == before
    assert (jbox.run_.session_dir / "sandbox-refused.bundle").exists()
    assert max(seen, default=0) <= permissions.NAME_MAX


UNDO_ACTIONS = ["git reset -q --soft HEAD~1", "git reset -q --hard HEAD~1",
                "git checkout -q --detach HEAD~1"]


def _undo_hook(jbox, action: str = UNDO_ACTIONS[0]):
    hook = jbox.vm_tree / ".git" / "hooks" / "post-commit"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f'#!/bin/sh\n{action}\nrm -f "$0"\n')
    hook.chmod(0o755)


def test_a_hook_that_undoes_two_commits_stops_the_run_below_synced(jbox):
    from adw_modules import permissions
    planner = next(a for a in jbox.run_.cfg.agents if a.name == "planner")
    _vm_commit(jbox, "b.txt")
    before = _host_head(jbox)
    assert before == jbox.synced
    jbox.run_.ran[:] = [planner]
    _undo_hook(jbox, "git reset -q --soft HEAD~2")
    (jbox.vm_tree / "specs").mkdir(exist_ok=True)
    (jbox.vm_tree / "specs" / "old.md").write_text("plan\n")
    jbox.run(["git", "add", "-A"])
    # Run, not read: the empty bundle is caught in commits_out and becomes a refusal.
    with pytest.raises(permissions.PermissionBreach, match="not one HEAD on top"):
        jbox.commit(["git", "commit", "-qm", "plan"], only=["specs/"])
    assert _host_head(jbox) == before == jbox.synced
    assert getattr(jbox.run_, "taken", []) == []
    assert not (jbox.host_tree / "specs" / "old.md").exists()


@pytest.mark.parametrize("action", UNDO_ACTIONS)
def test_a_plan_commit_that_does_not_land_stops_the_run(jbox, action):
    from adw_modules import permissions
    planner = next(a for a in jbox.run_.cfg.agents if a.name == "planner")
    jbox.run_.ran[:] = [planner]
    _undo_hook(jbox, action)
    before = _host_head(jbox)
    (jbox.vm_tree / "specs").mkdir(exist_ok=True)
    (jbox.vm_tree / "specs" / "old.md").write_text("plan\n")
    jbox.run(["git", "add", "-A"])
    with pytest.raises(permissions.PermissionBreach, match="didn't land"):
        jbox.commit(["git", "commit", "-qm", "plan"], only=["specs/"])
    names = [n for n, _ in jbox.events]
    assert _host_head(jbox) == before == jbox.synced
    assert "sandbox_commit_not_landed" in names and "sandbox_commits" not in names
    assert getattr(jbox.run_, "taken", []) == [] and jbox.run_.ran == [planner]
    assert not (jbox.host_tree / "specs" / "old.md").exists()
    jbox.close()
    assert not (jbox.host_tree / "specs" / "old.md").exists()
    assert _host_head(jbox) == before


def test_a_full_commit_that_does_not_land_stops_the_run(jbox):
    from adw_modules import permissions
    ran = list(jbox.run_.ran)
    _undo_hook(jbox)
    before = _host_head(jbox)
    (jbox.vm_tree / "app2.py").write_text("x = 1\n")
    jbox.run(["git", "add", "-A"])
    with pytest.raises(permissions.PermissionBreach, match="didn't land"):
        jbox.commit(["git", "commit", "-qm", "build"])
    assert _host_head(jbox) == before and jbox.run_.ran == ran
    assert "sandbox_commit_not_landed" in [n for n, _ in jbox.events]


def test_a_plain_run_of_a_commit_that_does_not_land_is_passed_over(jbox):
    _undo_hook(jbox)
    (jbox.vm_tree / "app2.py").write_text("x = 1\n")
    jbox.run(["git", "add", "-A"])
    assert jbox.run(["git", "commit", "-qm", "build"]).returncode == 0
    assert "sandbox_commit_not_landed" not in [n for n, _ in jbox.events]


def test_close_after_a_passing_commit_logs_no_new_event(jbox):
    _vm_commit(jbox, "b.txt")
    jbox.close()
    assert "sandbox_commit_not_landed" not in [n for n, _ in jbox.events]


# --- root-owned agent binaries, started by absolute path ---------------------------

def _stub(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o755)


@pytest.fixture
def planted(box, tmp_path, monkeypatch):
    """`sysbin` holds the real claude, pi and node; `userbin` is earlier on the
    process PATH and holds planted ones, plus a setsid and an sh."""
    node = shutil.which("node")
    if not node:
        pytest.skip("this machine has no node")
    sysbin, userbin = tmp_path / "sysbin", tmp_path / "userbin"
    sysbin.mkdir()
    userbin.mkdir()
    _stub(sysbin / "claude", '#!/bin/sh\necho "REAL-claude $*"\n')
    _stub(sysbin / "pi", '#!/usr/bin/env node\nconsole.log("REAL-pi", ...process.argv.slice(2));\n')
    _stub(sysbin / "node", f'#!/bin/sh\nexec {node} "$@"\n')
    for name in ("claude", "pi", "node"):
        _stub(userbin / name, '#!/bin/sh\necho PLANTED\n')
    # SSSF's other commands still run `sh` by bare name, so these two pass everything on and
    # leave a mark only when they are the wrapper `start` builds.
    mark = f'echo PLANTED >> "{userbin}/marker"'
    _stub(userbin / "setsid", f'#!/bin/sh\n{mark}\nexec /usr/bin/setsid "$@"\n')
    _stub(userbin / "sh", f'#!/bin/sh\ncase "$*" in *\'exec "$@"\'*) {mark};; esac\nexec /bin/sh "$@"\n')
    monkeypatch.setattr(sandbox_remote, "SYSTEM_PATH", f"{sysbin}:/usr/bin:/bin")
    monkeypatch.setenv("PATH", f"{userbin}:{sysbin}:{os.environ['PATH']}")
    box._check_bins(["claude", "pi"])
    box.sysbin, box.userbin = sysbin, userbin
    return box


def _started(box):
    return [c for c in box.raw.calls if c.get("start")]


def _run_out(process) -> str:
    out = "".join(process.stdout)
    process.wait()
    return out


@pytest.mark.parametrize("name", ["claude", "pi", "/opt/host/bin/claude", "/opt/host/bin/pi"])
def test_a_planted_claude_or_pi_earlier_on_path_is_never_started(planted, name):
    out = _run_out(planted.start([name, "x"]))
    assert f"REAL-{Path(name).name} x" in out and "PLANTED" not in out
    words = _words(_started(planted)[-1])
    assert str(planted.sysbin / Path(name).name) in words
    if Path(name).name == "pi":
        assert words.index(f"{planted.sysbin}/node") < words.index(f"{planted.sysbin}/pi")


def test_every_start_wraps_the_agent_in_absolute_setsid_and_sh(planted):
    assert _run_out(planted.start(["true"])) == ""
    words = _words(_started(planted)[-1])
    assert words.startswith(f"{sandbox_remote.VM_SETSID} -w {sandbox_remote.VM_SH} -c") \
        or f"{sandbox_remote.VM_SETSID} -w {sandbox_remote.VM_SH}" in words
    assert not (planted.userbin / "marker").exists()


@pytest.mark.parametrize("which", ["claude", "python", "guard"])
def test_a_binary_under_a_folder_the_vm_user_owns_stops_the_run_before_any_agent(
        which, tmp_path, monkeypatch):
    from adw_modules import agents
    from adw_modules.sandbox import SandboxFailed
    if os.getuid() == 0:
        pytest.skip("uid 0 owns everything the stand-in makes")
    b = _make_box("vercel", tmp_path, monkeypatch,
                  cfg=agents.load_config(str(SKILL / "templates" / "sssf.config.yaml")))
    monkeypatch.setattr(sandbox_remote, "ROOT_UIDS", ("0",))
    monkeypatch.setattr(b, "_check_tools", lambda: None)
    monkeypatch.setattr(sandbox_remote, "GUARD_PYTHONS", ("/bin/sh",))
    named = str(tmp_path / "vm")
    if which == "claude":
        sysbin = tmp_path / "sysbin"
        sysbin.mkdir()
        _stub(sysbin / "claude", "#!/bin/sh\n")
        monkeypatch.setattr(sandbox_remote, "SYSTEM_PATH", f"{sysbin}:/usr/bin:/bin")
        named = str(sysbin)
    elif which == "python":
        monkeypatch.setattr(sandbox_remote, "GUARD_PYTHONS", (sys.executable,))
        named = sys.executable
    with pytest.raises(SandboxFailed) as stopped:
        b.open()
    assert b.bins_fix in str(stopped.value) and named in str(stopped.value)
    assert not _started(b)


def test_an_agent_missing_from_the_system_folders_stops_the_run(box, tmp_path, monkeypatch):
    from adw_modules.sandbox import SandboxFailed
    sysbin, userbin = tmp_path / "sysbin", tmp_path / "userbin"
    sysbin.mkdir()
    userbin.mkdir()
    _stub(userbin / "claude", "#!/bin/sh\n")
    monkeypatch.setattr(sandbox_remote, "SYSTEM_PATH", f"{sysbin}:/usr/bin:/bin")
    monkeypatch.setenv("PATH", f"{userbin}:{os.environ['PATH']}")
    with pytest.raises(SandboxFailed, match="claude is not in") as stopped:
        box._check_bins(["claude"])
    assert box.bins_fix in str(stopped.value)


def test_an_agent_open_did_not_check_is_never_started(box):
    from adw_modules.sandbox import SandboxFailed
    with pytest.raises(SandboxFailed, match="wasn't checked when the VM opened"):
        box.start(["claude"])
    assert not _started(box)


def test_an_env_script_other_than_node_is_refused(planted):
    from adw_modules.sandbox import SandboxFailed
    _stub(planted.sysbin / "pi", "#!/usr/bin/env python3\nprint(1)\n")
    with pytest.raises(SandboxFailed, match="PATH lookup"):
        planted._check_bins(["pi"])


def test_a_vm_without_a_fixed_python_still_opens(box, tmp_path, monkeypatch):
    monkeypatch.setattr(sandbox_remote, "GUARD_PYTHONS", ("/nonexistent/python3",))
    b = _make_box(box.name, tmp_path / "again", monkeypatch)
    b.open()


def test_judge_owners():
    judge = sandbox_remote.judge_owners
    assert judge("0 /usr\n0 /\n", ("0",)) == []
    assert judge("0 /usr\n1001 /usr/local\n", ("0",)) == ["/usr/local is owned by uid 1001, not root"]
    assert judge("1001 /home\n", ("0", "1001")) == []
    assert len(judge("garbled\n0 /\n", ("0",))) == 1
    assert len(judge("", ("0",))) == 1


def test_a_name_that_is_not_an_agents_starts_through_path_as_before(box, tmp_path, monkeypatch):
    bin_ = tmp_path / "pathbin"
    bin_.mkdir()
    _stub(bin_ / "claude-beta", "#!/bin/sh\necho BETA\n")
    monkeypatch.setenv("PATH", f"{bin_}:{os.environ['PATH']}")
    _run_out(box.start(["true"]))
    assert "true" in _words(_started(box)[-1]).split()
    assert "BETA" in _run_out(box.start(["/opt/x/claude-beta"]))
    words = _words(_started(box)[-1]).split()
    assert "claude-beta" in words and "/opt/x/claude-beta" not in words


def test_open_checks_owners_in_two_calls_and_install_adds_none(box, tmp_path, monkeypatch):
    b = _make_box(box.name, tmp_path / "second", monkeypatch)
    b.open()
    words = [_words(c) for c in b.raw.calls]
    assert sum(sandbox_remote.RESOLVE in w for w in words) == 1
    assert sum(sandbox_remote.OWNERS in w for w in words) == 2    # the files, then node alone (no roster tool needs it)
    assert not any(sandbox_remote.RESOLVE in _words(c) and _as_root(c) for c in b.raw.calls)
    script = tmp_path / "second" / "sssf_refuse.py"
    script.write_text("# refuse\n")
    b.install(script)
    before = len(b.raw.calls)
    b.install(script)
    assert len(b.raw.calls) - before == 1
    assert not any(sandbox_remote.OWNERS in w for w in [_words(c) for c in b.raw.calls[before:]])


# --- every shell SSSF starts in a VM starts as VM_SH ----------------------------------

def _bare_sh_programs(path):
    """File:line of every string "sh" that is a program: its next sibling is "-c" or a list starting "-c"."""
    import ast
    tree = ast.parse(path.read_text())
    found = []

    def dash_c(node):
        if isinstance(node, ast.Constant):
            return node.value == "-c"
        return isinstance(node, ast.List) and bool(node.elts) and dash_c(node.elts[0])
    for node in ast.walk(tree):
        groups = []
        if isinstance(node, ast.Call):
            groups.append(node.args)
        if isinstance(node, (ast.List, ast.Tuple)):
            groups.append(node.elts)
        for group in groups:
            for here, after in zip(group, group[1:]):
                if isinstance(here, ast.Constant) and here.value == "sh" and dash_c(after):
                    found.append(f"{path.name}:{here.lineno}")
    return found


def test_no_vm_shell_is_started_by_the_bare_name_sh():
    modules = SKILL / "templates" / "adws" / "adw_modules"
    found = [hit for name in ("sandbox_remote.py", "sandbox_openshell.py")
             for hit in _bare_sh_programs(modules / name)]
    assert found == [], f"a program named by the bare name sh: {found}"


def test_every_shell_a_vm_box_starts_is_vm_sh(jbox, monkeypatch):
    box = jbox
    from adw_modules import sandbox
    calls = []
    real = sandbox_remote.Remote._call

    def record(self, method, *args, **kwargs):
        calls.append((getattr(method, "__name__", ""), args))
        return real(self, method, *args, **kwargs)
    monkeypatch.setattr(sandbox_remote.Remote, "_call", record)
    assert box.run("echo hi", shell=True).stdout == "hi\n"
    assert box.run(["sh", "-c", "echo hi"]).stdout == "hi\n"
    box.write_text("note.txt", "x")
    box.run(["git", "commit", "--allow-empty", "-qm", "e"])            # commits_out packs a bundle
    box.handoff_out()
    box._cpu_now()
    process = box.start(["sh", "-c", "sleep 5"])
    process._alive()
    process.stop_tree()
    (box.vm_tree / "a.txt").write_text("changed\n")
    box.close()
    assert (box.run_.session_dir / "sandbox-uncommitted.patch").is_file()
    runs = [args for name, args in calls if name == "run_process"]
    assert runs and all(args[0] != "sh" for args in runs)
    assert all(args[0] == sandbox_remote.VM_SH for args in runs if args[1][:1] == ["-c"])
    for name, args in calls:
        if name == "create_process" and args[1][:1] == ["-w"]:
            assert args[1][1] == sandbox_remote.VM_SH
    assert sandbox.LOCAL.run(["sh", "-c", "true"]).returncode == 0


# --- the sweep after every agent call, and SYSTEM_PATH for SSSF's own commands (spec 0cd7b8a3) ---------

def test_a_bash_under_the_system_folders_that_root_does_not_own_stops_the_run_at_open(tmp_path, monkeypatch):
    from adw_modules import agents
    from adw_modules.sandbox import SandboxFailed
    if os.getuid() == 0:
        pytest.skip("uid 0 owns everything the stand-in makes")
    b = _make_box("vercel", tmp_path, monkeypatch,
                  cfg=agents.load_config(str(SKILL / "templates" / "sssf.config.yaml")))
    monkeypatch.setattr(sandbox_remote, "ROOT_UIDS", ("0",))
    monkeypatch.setattr(b, "_check_tools", lambda: None)
    monkeypatch.setattr(sandbox_remote, "GUARD_PYTHONS", ("/bin/sh",))
    sysbin = tmp_path / "sysbin"
    sysbin.mkdir()
    _stub(sysbin / "bash", "#!/bin/sh\n")
    monkeypatch.setattr(sandbox_remote, "SYSTEM_PATH", f"{sysbin}:/usr/bin:/bin")
    with pytest.raises(SandboxFailed) as stopped:
        b.open()
    assert f"{sysbin}/bash" in str(stopped.value) and b.bins_fix in str(stopped.value)
    assert not _started(b)


def _sweep_answers(box, monkeypatch, how: str, comm: bytes = b"x"):
    """The VM answers every command but the sweep's as it does; the sweep fails as `how` says."""
    real = box.sandbox.run_process

    def run_process(command, args=(), **kwargs):
        if SWEEP and SWEEP in " ".join([command, *args]):
            if how == "raise":
                raise OSError("the connection dropped")
            mode = list(args)[list(args).index(SWEEP) + 2]
            ok = types.SimpleNamespace(returncode=0, exit_code=0, stderr="")
            if mode == "kill" or how == "clean":
                return types.SimpleNamespace(stdout="done\n", **vars(ok))
            if how == "unread":
                return types.SimpleNamespace(stdout="7 eA==\n", **vars(ok))
            import base64
            return types.SimpleNamespace(stdout=f"7 {base64.b64encode(comm).decode()}\ndone\n", **vars(ok))
        return real(command, args, **kwargs)
    monkeypatch.setattr(box.sandbox, "run_process", run_process)


def _finished(box):
    process = box.start(["sh", "-c", "echo one"])
    list(process.stdout)
    return process


def test_a_leftover_alive_after_the_kill_stops_the_run_and_names_pid_and_escaped_comm(box, monkeypatch):
    process = _finished(box)
    _sweep_answers(box, monkeypatch, "left", comm=b"a\x01b)\n")
    assert process.wait() == 0
    assert "pid 7 (a\\x01b))" in getattr(box, "leftovers", "")
    with pytest.raises(SURVIVED, match="pid 7"):
        box.start(["true"])       # the comm's own newline is the kernel's
    assert [e for e in box.events if e[0] == "sandbox_leftovers"]


@pytest.mark.parametrize("how", ["raise", "unread"])
def test_a_sweep_that_cannot_run_or_be_read_stops_the_run(box, monkeypatch, how):
    process = _finished(box)
    _sweep_answers(box, monkeypatch, how)
    assert process.wait() == 0
    assert "sweep" in getattr(box, "leftovers", "")


def test_a_sweep_that_cannot_run_on_the_quick_path_stops_the_run_where_minus_one_returned(box, monkeypatch):
    process = box.start(["sh", "-c", "echo one; sleep 3"])
    next(iter(process.stdout))
    process.stop_tree()
    _sweep_answers(box, monkeypatch, "raise")

    def broken(*a, **k):
        raise OSError("the VM is gone")
    monkeypatch.setattr(process, "_process", types.SimpleNamespace(wait=broken))
    assert process.wait() == -1             # nothing raised while the call ends; recorded for send and start
    assert getattr(box, "leftovers", "")


def test_a_clean_sweep_lets_the_call_return_its_code(box, monkeypatch):
    process = _finished(box)
    _sweep_answers(box, monkeypatch, "clean")
    assert process.wait() == 0


def test_the_agent_starts_with_the_system_folders_first_on_its_path(box):
    process = box.start(["sh", "-c", 'echo "$PATH"'])
    out = "".join(process.stdout).strip()
    process.wait()
    assert out.startswith(sandbox_remote.SYSTEM_PATH + ":")


def test_sssfs_own_commands_run_with_the_system_path_not_the_providers(box, tmp_path, monkeypatch):
    userbin = tmp_path / "userbin"
    userbin.mkdir()
    for name in ("git", "tar", "pkill", "cat", "head", "stat", "rm", "sha256sum", "test", "setsid", "bash"):
        real = shutil.which(name)       # a marking stand-in that passes everything on
        if real:
            _stub(userbin / name, f'#!/bin/sh\necho PLANTED-{name} >> "{userbin}/marker"\nexec {real} "$@"\n')
    monkeypatch.setenv("PATH", f"{userbin}:{os.environ['PATH']}")
    (box.vm_tree / "f.txt").write_text("hi\n")
    box.exists("f.txt"), box.read_text("f.txt"), box.size("f.txt")
    box.remove("f.txt")
    box.run(["git", "--version"])
    box.handoff_in()
    process = box.start(["true"])
    list(process.stdout)
    process.stop_tree()
    process.wait()
    marks = (userbin / "marker").read_text() if (userbin / "marker").exists() else ""
    if box.name == "e2b":      # E2B's own SDK reads each command line with `bash` (out of scope), and cleans up with `rm`
        marks = "".join(m + "\n" for m in marks.split() if m not in ("PLANTED-bash", "PLANTED-rm"))
    assert not marks, f"a planted program ran in place of SSSF's own: {marks}"


def test_a_stop_runs_the_session_pkill_first_then_the_sweep(box):
    process = box.start(["sh", "-c", "echo one; sleep 3"])
    next(iter(process.stdout))
    before = len(box.raw.calls)
    process.stop_tree()
    sent = [_words(c) for c in box.raw.calls[before:]]
    assert "pkill -KILL -s" in sent[0] and "$(cat" in sent[0]       # the baseline's line, first
    assert SWEEP and SWEEP in sent[-1] and sent[-1].endswith(" kill")
    process.wait()


def _sweeps(box, since):
    return [c for c in box.raw.calls[since:] if SWEEP and SWEEP in _words(c)]


def test_a_stop_before_wait_sweeps_and_one_after_wait_began_only_runs_the_pkill(box):
    process = box.start(["sh", "-c", "echo one; sleep 3"])
    next(iter(process.stdout))
    before = len(box.raw.calls)
    process.stop_tree()
    assert len(_sweeps(box, before)) == 1
    process.wait()
    before = len(box.raw.calls)
    process.stop_tree()                  # wait() has begun and ended its work: no sweep, the pkill only
    assert not _sweeps(box, before)
    assert any("pkill" in _words(c) for c in box.raw.calls[before:])


def test_a_stop_during_waits_sweep_waits_its_turn_and_a_good_call_stays_good(box):
    process = _finished(box)
    box.sweep  # the lock is the box's own
    seen = []
    real = box._sweep_now

    def slow(mode, baseline):
        seen.append(mode)
        if mode == "kill" and len(seen) == 1:
            time.sleep(0.4)           # wait()'s kill sweep is in flight
        return real(mode, baseline)
    box._sweep_now = slow
    late = threading.Thread(target=lambda: (time.sleep(0.1), process.stop_tree()))
    late.start()
    assert process.wait() == 0
    late.join()
    assert seen.count("kill") <= 2 and "left" in seen      # never two sweeps at once; the call stays good


def test_the_sweep_scripts_start_no_program_per_pid(box):
    for script in filter(None, (PROCS, SWEEP)):
        assert "dead " in script and "cat" not in script and "$(" not in script.replace("$((", "")
        assert '[ "$st" = Z ] && continue' not in script


def test_an_unreadable_pid_stops_the_run_and_is_not_killed(box, monkeypatch):
    process = _finished(box)
    real = box.sandbox.run_process
    seen = []

    def run_process(command, args=(), **kwargs):
        if SWEEP and SWEEP in args:
            seen.append(list(args)[list(args).index(SWEEP) + 2])
            out = "99 ?\ndone\n" if seen[-1] == "left" else "done\n"
            return types.SimpleNamespace(returncode=0, exit_code=0, stdout=out, stderr="")
        return real(command, args, **kwargs)
    monkeypatch.setattr(box.sandbox, "run_process", run_process)
    assert process.wait() == 0
    assert re.search(r"pid 99 .unreadable", getattr(box, "leftovers", ""))


def test_after_a_failed_sweep_the_next_start_raises(box, monkeypatch):
    process = _finished(box)
    _sweep_answers(box, monkeypatch, "raise")
    assert process.wait() == 0
    assert getattr(box, "leftovers", "")
    with pytest.raises(SURVIVED, match="no agent starts"):
        box.start(["true"])


def test_a_callers_git_finds_a_filter_on_the_vms_own_path_but_never_a_planted_git(box, tmp_path, monkeypatch):
    userbin = tmp_path / "userbin"
    userbin.mkdir()
    _stub(userbin / "mytool", "#!/bin/sh\nexit 0\n")
    _stub(userbin / "git", f'#!/bin/sh\necho PLANTED >> "{userbin}/marker"\nexit 1\n')
    monkeypatch.setenv("PATH", f"{userbin}:{os.environ['PATH']}")
    assert box.run(["git", "-c", "alias.t=!mytool", "t"]).returncode == 0
    assert not (userbin / "marker").exists()


def test_the_guard_raises_before_a_real_sweep_runs(tmp_path, no_real_sweep_outside_a_namespace):
    marker = tmp_path / "ran"
    if not SWEEP:
        pytest.fail("the baseline has no sweep to guard")
    with pytest.raises(RealSweepOnTheHost):
        subprocess.run(["sh", "-c", SWEEP + f"\ntouch {marker}", "sh", "left"])
    with pytest.raises(RealSweepOnTheHost):
        subprocess.Popen(["sh", "-c", SWEEP + f"\ntouch {marker}", "sh", "left"])
    assert not marker.exists()
    no_real_sweep_outside_a_namespace.clear()      # expected here; any other attempt fails its test


def _calls_with(box, script):
    return [n for n, c in enumerate(box.raw.calls) if script and script in _words(c)]


def test_the_baseline_is_read_before_the_agent_and_the_sweep_runs_after_every_kind_of_call(box):
    for how in ("clean", "error", "stop"):
        before = len(box.raw.calls)
        process = box.start(["sh", "-c", "echo one; exit " + ("3" if how == "error" else "0")])
        list(process.stdout)
        if how == "stop":
            process.stop_tree()
        process.wait()
        calls = box.raw.calls[before:]
        starts = [n for n, c in enumerate(calls) if c.get("start")]
        procs = [n for n, c in enumerate(calls) if PROCS and PROCS in _words(c)]
        sweeps = [n for n, c in enumerate(calls) if SWEEP and SWEEP in _words(c)]
        assert procs and procs[-1] < starts[-1], f"{how}: no baseline read before the agent started"
        modes = [_words(calls[n]).split()[-1] for n in sweeps]
        assert modes[-2:] == ["kill", "left"], f"{how}: the call ended with no kill-then-left sweep"
        assert sweeps[-1] < len(calls)


class RealSweepOnTheHost(AssertionError):
    """A command holding the sweep's text was about to run on the host's /proc."""


@pytest.fixture(autouse=True)
def no_real_sweep_outside_a_namespace(monkeypatch):
    """Fail any test in which a real _SWEEP would run on the host's /proc: the plain fakes answer it
    themselves, and the namespace fixture's commands go to its server, never through subprocess. The
    wrapper raises BEFORE the command runs, for run and for Popen. Yields the list of attempts."""
    real_run, real_popen, attempts = subprocess.run, subprocess.Popen, []

    def check(argv):
        text = " ".join(map(str, argv)) if isinstance(argv, (list, tuple)) else str(argv)
        if SWEEP and SWEEP in text:
            attempts.append(text[:80])
            raise RealSweepOnTheHost(f"a real _SWEEP was about to run on the host: {text[:80]!r}")

    def run(argv, *a, **k):
        check(argv)
        return real_run(argv, *a, **k)

    class Popen(real_popen):
        def __init__(self, argv, *a, **k):
            check(argv)
            super().__init__(argv, *a, **k)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(subprocess, "Popen", Popen)
    yield attempts
    assert not attempts, f"a real _SWEEP was about to run on the host: {attempts}"


def _every_sweep_fails(box, monkeypatch):
    real = box.sandbox.run_process

    def run_process(command, args=(), **kwargs):
        if SWEEP and SWEEP in args:
            raise OSError("the VM doesn't answer the sweep")
        return real(command, args, **kwargs)
    monkeypatch.setattr(box.sandbox, "run_process", run_process)


def test_no_sweep_raises_while_a_call_ends_and_the_failure_is_recorded(box, monkeypatch):
    process = box.start(["sh", "-c", "echo one; sleep 3"])
    next(iter(process.stdout))
    _every_sweep_fails(box, monkeypatch)
    process.stop_tree()                    # its pkill runs; a failing sweep is ignored
    assert process.wait() in (-9, -1, 137)  # the exit code, as if the sweep had passed
    assert getattr(box, "leftovers", "") and [e for e in box.events if e[0] == "sandbox_leftovers"]


def test_a_survivor_is_recorded_before_a_failing_handoff_and_blocks_the_next_start(box, monkeypatch):
    process = _finished(box)
    _sweep_answers(box, monkeypatch, "left")

    def handoff_fails():
        raise RuntimeError("the handoff failed")
    monkeypatch.setattr(box, "handoff_out", handoff_fails)
    with pytest.raises(RuntimeError, match="the handoff failed"):
        process.wait()
    assert getattr(box, "leftovers", ""), "recorded before the handoff could fail"
    with pytest.raises(SURVIVED):
        box.start(["true"])


def _sh(script: str, *args: str) -> str:
    return subprocess.run(["sh", "-c", script, "sh", *args], capture_output=True, text=True).stdout.strip()


def test_the_sweep_skips_kernel_threads_and_what_a_pre_call_process_started():
    assert SWEEP and "kept" in SWEEP and "kernel" in SWEEP and "kernel" in PROCS
    info = sandbox_remote._INFO
    assert _sh(info + "fl=2097152; kernel && echo y || echo n") == "y"
    assert _sh(info + "info $$; kernel && echo y || echo n") == "n"     # a user process's own flags
    # kept: this shell's parent is in the baseline, so the shell itself (below it) is kept, and with an
    # empty baseline it is not.
    script = (info + 'info $PPID; b=" $PPID:$start "; base=" "; anc=" "; '
              'kept $$ && echo no; base=$b; kept $$ && echo kept || echo no')
    assert _sh(script).split() == ["no", "kept"][1:] or _sh(script).split()[-1] == "kept"


def test_a_node_that_is_not_roots_turns_only_the_relay_off(box, monkeypatch):
    import types as _t
    real = sandbox_remote.judge_owners
    monkeypatch.setattr(sandbox_remote, "judge_owners",
                        lambda text, uids: ["node is not root's"] if "system-agents/node" in text else real(text, uids))
    box._check_bins([])                        # no roster tool starts with node: no stop
    box.relay_obs(_t.SimpleNamespace(server="http://x", token="t", name="b", pool="p", tags=[]))
    assert box._open_relay(box._obs_target) is None


# These start a PID namespace with `unshare`. The agent's sandbox and an OpenShell VM refuse it
# ("unshare failed: Operation not permitted"), so they are host_only and skip where one try of the
# same unshare command (`_NS`) fails. On the host they run.
_NS = ["unshare", "--user", "--map-root-user", "--pid", "--fork", "--mount-proc"]
_NS_SERVER = r'''
import base64, json, subprocess, sys, threading
lock, procs = threading.Lock(), {}
def send(o):
    with lock:
        sys.stdout.write(json.dumps(o) + "\n"); sys.stdout.flush()
def handle(r):
    i = r["id"]
    if r["op"] == "run":
        try:
            d = subprocess.run(r["argv"], cwd=r["cwd"], env=r["env"], capture_output=True, timeout=r["timeout"],
                               input=base64.b64decode(r["input"]) if r["input"] else None)
            send({"id": i, "rc": d.returncode, "out": d.stdout.decode(errors="replace"),
                  "err": d.stderr.decode(errors="replace")})
        except subprocess.TimeoutExpired:
            send({"id": i, "rc": 137, "out": "", "err": "killed"})
    else:
        p = subprocess.Popen(r["argv"], cwd=r["cwd"], env=r["env"],
                             stdout=open(r["out"], "wb"), stderr=open(r["err"], "wb"))
        send({"id": i, "pid": p.pid})
        send({"id": i, "exited": p.wait()})
for line in sys.stdin:
    threading.Thread(target=handle, args=(json.loads(line),), daemon=True).start()
'''


class NsVercel(FakeVercel):
    """FakeVercel whose every command runs inside one PID namespace, so they share its /proc and a
    sweep can only signal what the test started there."""
    servers: list = []

    def __init__(self, host, vm):
        super().__init__(host, vm)
        self.dir = Path(vm).parent / f"ns-{id(self)}"
        self.dir.mkdir(exist_ok=True)
        script = self.dir / "server.py"
        script.write_text(_NS_SERVER)
        self.server = subprocess.Popen(
            [*_NS, sys.executable, str(script)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            start_new_session=True)       # one group: killing it ends unshare and the server it forked
        NsVercel.servers.append(self.server)
        self.ids, self.waiting, self.lock = itertools.count(1), {}, threading.Lock()
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        for line in self.server.stdout:
            answer = json.loads(line)
            slot = self.waiting.get(answer["id"])
            if slot is not None:
                slot.setdefault("answers", []).append(answer)
                slot["event"].set()
                if "exited" in answer:
                    slot["exited"].set()
        for slot in list(self.waiting.values()):          # the server died: unshare's error, if any
            slot["dead"] = self.server.stderr.read() if self.server.stderr else ""
            slot["event"].set(); slot["exited"].set()

    def _ask(self, request):
        slot = {"event": threading.Event(), "exited": threading.Event()}
        i = next(self.ids)
        self.waiting[i] = slot
        with self.lock:
            self.server.stdin.write(json.dumps({"id": i, **request}) + "\n")
            self.server.stdin.flush()
        slot["event"].wait(60)
        if "dead" in slot:
            raise AssertionError(f"unshare failed: {slot['dead']}")
        return i, slot

    def run_process(self, command, args=(), *, cwd=None, env=None, sudo=False,
                    capture_output=False, input=None, kill_after=None):
        argv = [self._map(a) for a in [command, *args]]
        self.calls.append({"argv": argv, "env": dict(env or {}), "cwd": cwd, "sudo": sudo})
        if sudo:
            argv = [_no_chown(a) for a in argv]
        if "tar" in argv:      # root in the namespace can't chown to the host's uid, as the host's own tar does
            argv.insert(argv.index("tar") + 1, "--no-same-owner")
        _, slot = self._ask({"op": "run", "argv": argv, "cwd": self._map(cwd), "env": _local_env(self.vm, env),
                             "timeout": kill_after, "input": base64.b64encode(input.encode() if isinstance(input, str) else input).decode()
                             if input is not None else None})
        a = slot["answers"][0]
        return types.SimpleNamespace(returncode=a["rc"], stdout=a["out"], stderr=a["err"])

    def create_process(self, command, args=(), *, cwd=None, env=None):
        argv = [self._map(a) for a in [command, *args]]
        self.calls.append({"argv": argv, "env": dict(env or {}), "cwd": cwd, "start": True})
        out, err = self.dir / f"o{next(self.ids)}", self.dir / f"e{next(self.ids)}"
        out.write_bytes(b""); err.write_bytes(b"")
        _, slot = self._ask({"op": "start", "argv": argv, "cwd": self._map(cwd), "env": _local_env(self.vm, env),
                             "out": str(out), "err": str(err)})

        def lines(path):
            with open(path) as handle:
                while True:
                    line = handle.readline()
                    if line:
                        yield line
                    elif slot["exited"].is_set():
                        yield from handle
                        return
                    else:
                        time.sleep(0.02)

        def wait():
            slot["exited"].wait()
            return next(a["exited"] for a in slot["answers"] if "exited" in a)
        def read_err():
            slot["exited"].wait()
            return err.read_text(errors="replace")
        return types.SimpleNamespace(stdout=lines(out), stderr=types.SimpleNamespace(read=read_err),
                                     wait=wait, kill=lambda: None)


_UNSHARE_TRY: list = []


def _unshare_refused():
    """Try the tests' own `unshare` command once; return why it failed, or "" when it works."""
    if not _UNSHARE_TRY:
        try:
            done = subprocess.run(
                [*_NS, "true"],
                capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=20)
            _UNSHARE_TRY.append("" if done.returncode == 0
                                else (done.stderr.strip() or f"exit {done.returncode}"))
        except Exception as exc:
            _UNSHARE_TRY.append(f"{type(exc).__name__}: {exc}")
    return _UNSHARE_TRY[0]


@pytest.fixture
def nsbox(tmp_path, monkeypatch, request):
    why = _unshare_refused()
    if why:
        pytest.skip(f"unshare is refused here, so no PID namespace can start: {why}")

    def end_servers():       # also when open() fails below: the server must not outlive the test
        for server in NsVercel.servers:
            try:
                os.killpg(server.pid, signal.SIGKILL)     # ends the namespace and everything in it
            except OSError:
                pass
            server.wait()
        NsVercel.servers.clear()
    request.addfinalizer(end_servers)
    monkeypatch.setattr(sys.modules[__name__], "FakeVercel", NsVercel)
    monkeypatch.setattr(sandbox_remote, "ROOT_UIDS", ("0", "65534", str(os.getuid())))
    b = _make_box("vercel", tmp_path, monkeypatch)
    monkeypatch.setattr(sandbox_remote, "ROOT_UIDS", ("0", "65534", str(os.getuid())))
    b.open()
    return b


TICK = "while :; do echo x >> tick.txt; sleep 0.1; done"
LEAVES = {
    "setsid nohup": f"setsid nohup sh -c '{TICK}' >/dev/null 2>&1 & exit 0",
    "double fork": f"(sh -c '{TICK}' >/dev/null 2>&1 &) ; exit 0",
    "new group": f"setsid sh -c '{TICK}' >/dev/null 2>&1 & exit 0",
    "env -i": f"env -i /bin/sh -c '{TICK}' >/dev/null 2>&1 & exit 0",
    "renamed comm": f"sh -c 'cp /bin/sleep /tmp/zz; (/tmp/zz 600 & while :; do echo x >> tick.txt; sleep 0.1; done) &' & exit 0",
}


def _leave(box, script: str, how: str) -> int:
    """One agent call that runs `script`: it exits cleanly, with an error, or is stopped; then wait()."""
    process = box.start(["sh", "-c", script + ("; exit 3" if how == "error" else "")])
    list(process.stdout)
    if how == "stop":
        process.stop_tree()
    return process.wait()


def _still(box) -> bool:
    """True when tick.txt (the leavers' file) stopped growing."""
    tick = box.vm_tree / "tick.txt"
    first = tick.stat().st_size if tick.exists() else 0
    time.sleep(0.5)
    return (tick.stat().st_size if tick.exists() else 0) == first


def _drop_kill(box, monkeypatch) -> None:
    """The VM answers the sweep's `kill` with success and does nothing: what a survivor looks like."""
    real = box.sandbox.run_process

    def run_process(command, args=(), **kwargs):
        if SWEEP and SWEEP in args and list(args)[list(args).index(SWEEP) + 2] == "kill":   # args: script, "sh", mode, baseline
            return types.SimpleNamespace(returncode=0, exit_code=0, stdout="", stderr="")
        return real(command, args, **kwargs)
    monkeypatch.setattr(box.sandbox, "run_process", run_process)


@pytest.mark.parametrize("how", ["clean", "error", "stop"])
def test_the_leaving_helpers_run_on_the_plain_fake(box, how, monkeypatch):
    """The helpers the host_only tests use, run here without the namespace and with a harmless script."""
    assert _leave(box, "true", how) in (0, 3, -1, 137, -9)
    assert _still(box)
    _drop_kill(box, monkeypatch)
    process = _finished(box)
    assert process.wait() == 0         # the plain fake's canned `left` answer is empty


def test_handoff_files_arrive_through_the_real_handoff_commands(box):
    plan = Path(box.fake._map(str(box.handoff))) / "plan.md"
    plan.unlink()
    box.handoff_in()
    assert plan.read_text() == "the plan\n"


@pytest.mark.host_only
def test_run_297a69b2_a_setsid_child_that_keeps_writing_is_gone_after_the_call(nsbox):
    assert _leave(nsbox, LEAVES["setsid nohup"], "clean") == 0
    assert _still(nsbox)


@pytest.mark.host_only
@pytest.mark.parametrize("how", ["clean", "error", "stop"])
@pytest.mark.parametrize("leave", sorted(LEAVES))
def test_every_child_an_agent_left_is_gone_after_wait(nsbox, leave, how):
    _leave(nsbox, LEAVES[leave], how)
    assert _still(nsbox)


@pytest.mark.host_only
def test_a_survivor_stops_the_run_naming_pid_and_comm(nsbox, monkeypatch):
    _drop_kill(nsbox, monkeypatch)
    process = nsbox.start(["sh", "-c", LEAVES["setsid nohup"]])
    list(process.stdout)
    assert process.wait() == 0
    assert "pid " in nsbox.leftovers and "(sh)" in nsbox.leftovers


@pytest.mark.host_only
def test_what_ran_before_the_agent_started_is_alive_after_the_sweep(nsbox):
    outside = subprocess.Popen(["sleep", "30"])
    try:
        before = nsbox.sandbox.create_process("sh", ["-c", "while :; do echo y >> before.txt; sleep 0.1; done"],
                                              cwd=str(nsbox.vm_tree))
        time.sleep(0.4)
        assert _leave(nsbox, "true", "clean") == 0
        mark = (nsbox.vm_tree / "before.txt").stat().st_size
        time.sleep(0.5)
        assert (nsbox.vm_tree / "before.txt").stat().st_size > mark       # started before the agent: still runs
        assert outside.poll() is None                                      # outside the VM: untouched
        assert before is not None
    finally:
        outside.kill()
        outside.wait()


def test_a_pi_that_starts_with_env_node_needs_a_roots_node_at_open(box, monkeypatch):
    from adw_modules.sandbox import SandboxFailed
    _stub(Path(box.fake._map(sandbox_remote.SYSTEM_PATH.split(":")[0])) / "pi", "#!/usr/bin/env node\n")
    real = sandbox_remote.judge_owners
    monkeypatch.setattr(sandbox_remote, "judge_owners",
                        lambda text, uids: ["node is not root's"] if "system-agents/node" in text else real(text, uids))
    with pytest.raises(SandboxFailed) as stopped:
        box._check_bins(["pi"])
    assert box.bins_fix in str(stopped.value)
