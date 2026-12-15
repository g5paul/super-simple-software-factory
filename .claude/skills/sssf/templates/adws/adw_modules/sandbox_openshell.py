"""A run's tree in a local OpenShell microVM. The work is in sandbox_remote; this
module makes and deletes the sandbox and puts the `openshell` CLI behind the
calls sandbox_remote makes, which follow Vercel's.

There is no SDK: every call is an `openshell` command. There is no session cap.
The image comes from scripts/openshell_image.py (`just openshell-setup`); it
bakes in one folder, shared by the repo and its worktrees, owned by the sandbox
user. The image holds node (its build chosen by the host's machine, `node_build`), uv, Claude Code, pi and bun (pinned, from npm). It also holds the repo's Python (`image_python`: repo.yaml's `sandbox_python`, else what uv picks): uv installs it at
build time, because the sandbox can't download one. The tag covers both, so a
changed Python needs `just openshell-setup`. The image also holds SSSF's two refusal files under `/usr/local/share/sssf`, which the policy reads and never writes, so no agent can rewrite them. It also holds the launcher (`sandbox_remote.launcher`), which Claude Code's prefix names: it runs the refusal script on a fixed `python3 -I`, and the build runs it once. The tag covers all their bytes, and a changed file needs `just openshell-setup`. Root owns everything the image unpacks under `/usr/local` (`tar --no-same-owner`), and the build fails unless root owns every folder above `claude`, `pi`, `node`, `uv`, the launcher and the guard folder; `Remote.open` checks the same in the VM. Denials from the sandbox's network policy go in the trace as
`sandbox_denied` events.

Every exec gets `TMPDIR=/var/tmp`, which is on the VM's disk, and the policy allows it
read-write. The policy allows `/var` read-only, so a tool can list `TMPDIR`'s parent:
pytest lists every parent of a test file outside its rootdir, and run 12ec0782's plan
check failed on `/var` before this. Nothing in `/var` but `/var/tmp` can be written, and
`/var/run` and `/var/lock` link to `/run`, which stays closed. The VM's size comes from the
gateway's config, which `just openshell-setup` writes.

A VM's processes can open `/dev/null` (read-write), `/dev/urandom`, `/dev/zero` and
`/dev/random` (read-only), and `/dev/fd/N`. `/dev/stdout` and `/dev/stderr` don't
open there, so write `>&2`.

The Claude token and a pi agent's ChatGPT token, like every env value, travel on stdin
in a framed block and are exported by a shell inside the sandbox. An input over
STDIN_MAX (1 MiB) goes by `openshell sandbox upload` from a fresh staging folder
instead, and the shell reads it as stdin, then removes it. Each roster's policy
opens only its own harnesses' model hosts. It is never on a command line, on
the host or in the sandbox (anyone can read another process's argv).

`sweep` reads the adw_id from the sandbox's name, `sssf-<adw_id>-<hex4>`, which is
kept within the CLI's 19-character limit (`OpenShell.sandbox_name_max`), so it
needs no JSON from `sandbox list`, whose shape v0.1.7 doesn't document. The
`adw_id` label is still set. The `sssf`
label is `project_label(project)`: a readable prefix and a hash of the exact
name, so no two projects share one.

The exec shell names `base64` and `rm` by absolute path and the ready probe starts `/bin/sh`, so no
program on the VM's `PATH` runs first.
"""

from __future__ import annotations

import base64
import hashlib
import math
import os
import platform
import re
import shlex
import shutil
import subprocess
import threading
import time
import tempfile
import types
import uuid
from pathlib import Path

import yaml

from .guard_run import SandboxFailed
from . import sandbox_remote, session_files
from .utils import git_location_env
from .sandbox_remote import Remote

CLI = "openshell"
SANDBOX_USER = "ubuntu"
BASE_IMAGE = "nvcr.io/nvidia/base/ubuntu:24.04"
NODE = "24.11.1"
BUN = "1.4.4"   # from npm, so the package spec pins it and npm checks the tarball
PYTHON_DIR = "/usr/local/share/uv/python"   # under /usr, which the policy reads
PYTHON_BIN = "/usr/local/bin"               # on PATH, so uv finds python3.<minor>
NODE_EXE = "/usr/local/bin/node"
GUARD_FILES = ("sssf_refuse.py", "sssf_rules.ts")   # the refusal files the image holds
GUARD_SOURCE = Path(__file__).parent                 # where they are on the host (a test points it elsewhere)
CLAUDE_EXE = "/usr/local/lib/node_modules/@anthropic-ai/claude-code/bin/claude.exe"
ANY_BINARY = "/**"      # untested reading: the proof run checks it
# The devices are read-only because nothing needs to write them. /dev/tty, /dev/ptmx,
# /dev/pts and the three std streams are left out on purpose; `>&2` works without them.
# /var is read-only so a tool can list TMPDIR's parent: pytest lists every parent of a test
# file outside its rootdir (run 12ec0782). Only /var/tmp, in read_write, can be written.
READ_ONLY_PATHS = ["/bin", "/usr", "/lib", "/proc", "/dev/urandom", "/dev/zero", "/dev/random",
                   "/etc", "/var/log", "/var"]
TMPDIR = "/var/tmp"   # on the overlay disk; /tmp is a tmpfs taken from the VM's RAM
REGISTRIES = ("pypi.org", "files.pythonhosted.org", "registry.npmjs.org")
CONFIG = "adws/adw_sssf_config/sssf.config.yaml"
DATA_DIR = "adws/adw_data"
READY_SECONDS = 180
SENTINEL = "sssf-openshell-exec-started"
SETUP = "just openshell-setup"
_SETUP_HINT = f"`{SETUP}` (or `just sssf openshell-setup` where SSSF's recipes are a module)"
_TIMEOUT = 30
LABEL_MAX = 63       # a Kubernetes label value's limit; the CLI's help gives none
LABEL_HASH = 12      # hex characters of the name's SHA-256 in the project label
KILL_SLACK = 30    # seconds past kill_after the CLI gets to return on its own
# OpenShell 0.1.7 refuses more piped stdin than this: "piped stdin exceeds the 4 MiB
# limit; use `sandbox upload` for larger input". Documents the number; code uses STDIN_MAX.
STDIN_LIMIT = 4 * 1024 * 1024
STDIN_MAX = 1024 * 1024    # the most SSSF pipes to one exec (frame and input), a quarter of the limit
UPLOAD_SECONDS = 120       # inside the 180 seconds Remote._call gives a _must


class OpenShellError(RuntimeError):
    """A failure of the openshell CLI itself, not of a command run through it."""


# --- the layout, shared with scripts/openshell_image.py ----------------------

def repo_root(cwd: Path) -> Path:
    """The main checkout of the repo `cwd` is in, also from a worktree."""
    out = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
                         cwd=cwd, capture_output=True, text=True, timeout=_TIMEOUT, check=True,
                         env=git_location_env())
    return Path(out.stdout.strip()).parent


def data_dir(root: Path) -> str:
    """`defaults.data_dir` from the repo's shipped config, or the default."""
    try:
        data = yaml.safe_load((root / CONFIG).read_text())
        value = data["defaults"]["data_dir"]
    except (OSError, yaml.YAMLError, KeyError, TypeError):
        return DATA_DIR
    return value if isinstance(value, str) and value else DATA_DIR


def shared_folder(root: Path, worktree_root: Path, home: Path) -> Path:
    """The deepest folder holding both, which must be strictly below `home`."""
    root, worktree_root, home = (p.resolve() for p in (root, worktree_root, home))
    try:
        common = Path(os.path.commonpath([root, worktree_root]))
    except ValueError:
        common = Path("/")
    if common == home or home not in common.parents:
        raise ValueError(f"the repo's root ({root}) and its worktree root ({worktree_root}) share "
                         f"no folder below the home folder ({home}), so the sandbox image can't "
                         "give the sandbox user one folder for both. Move the repo, or its data "
                         "folder, under the home folder.")
    return common


def folder_for(cwd: Path) -> Path:
    root = repo_root(cwd)
    return shared_folder(root, root / data_dir(root) / "worktrees", Path.home())


def image_python(path: Path) -> str:
    """The Python, as major.minor, the image holds for the repo `path` is in:
    repo.yaml's `sandbox_python` in the main checkout when set, else what the host's uv
    picks there. It is the value a run passes as UV_PYTHON (sandbox_remote.vm_python).
    `repo_root` is the main checkout from a worktree too, and `_host_python` drops the
    run's own UV_PROJECT_ENVIRONMENT. "" when neither gives one.
    Raises ValueError when the interpreter's answer isn't a major.minor, or repo.yaml
    can't be read or validated."""
    problems: list[str] = []
    python = sandbox_remote.vm_python(repo_root(path), problems)
    if problems:
        raise ValueError(problems[0])
    return python


NODE_BUILDS = {"x86_64": "linux-x64", "aarch64": "linux-arm64", "arm64": "linux-arm64"}   # by `uname -m`; macOS says arm64


def node_build() -> str:
    """node's build name for this machine. The sandbox VM runs on the host's own CPU, so the host's machine is the image's."""
    machine = platform.machine()
    if machine not in NODE_BUILDS:
        raise ValueError(f"the sandbox image has no node build for this machine ({machine!r}); "
                         "SSSF supports x86_64, aarch64 and arm64")
    return NODE_BUILDS[machine]


def containerfile(folder: Path, python: str | None = None) -> str:
    node = node_build()
    if python is None:
        python = image_python(folder)
    if python and not re.fullmatch(r"\d+\.\d+", python, re.ASCII):
        raise ValueError(f"not a Python major.minor: {python!r}")
    q = shlex.quote(str(folder))
    install = ([f"RUN UV_PYTHON_INSTALL_DIR={PYTHON_DIR} UV_PYTHON_BIN_DIR={PYTHON_BIN}"
                f" uv python install {python}"] if python else [])
    find = f" && uv python find {python}" if python else ""
    gd = sandbox_remote.GUARD_DIR
    guards = [f"RUN mkdir -p {gd} && echo "
              f"{base64.b64encode((GUARD_SOURCE / name).read_bytes()).decode()} | base64 -d > {gd}/{name}"
              f" && chmod 755 {gd} {gd}/{name}" for name in GUARD_FILES]
    lp = sandbox_remote.launcher_path()
    guards.append(f"RUN echo {base64.b64encode(sandbox_remote.launcher().encode()).decode()}"
                  f" | base64 -d > {lp} && chmod 755 {lp}")
    guards.append(f"RUN {lp} true")
    return "\n".join([
        f"FROM {BASE_IMAGE}",
        "RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends"
        " git curl ca-certificates python3 xz-utils ripgrep fd-find rsync && rm -rf /var/lib/apt/lists/*",
        f"RUN curl -fsSL https://nodejs.org/dist/v{NODE}/node-v{NODE}-{node}.tar.xz"
        " | tar -xJ --no-same-owner -C /usr/local --strip-components=1",
        "RUN curl -LsSf https://astral.sh/uv/install.sh"
        " | UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh",
        *install,
        "RUN npm install -g @anthropic-ai/claude-code",
        f"RUN npm install -g @earendil-works/pi-coding-agent@{sandbox_remote.PI_VERSION}",
        f"RUN npm install -g bun@{BUN}",
        f"RUN mkdir -p {q} && chown -R {SANDBOX_USER}:{SANDBOX_USER} {q}",
        *guards,
        "RUN " + sandbox_remote.owner_check_line(["/usr/local/bin/claude", "/usr/local/bin/pi", NODE_EXE,
                                                  lp, "/usr/local/bin/uv"]),
        "RUN node --version && uv --version && claude --version && pi --version && bun --version"
        ' && v=$(rg --version) && echo "$v" | head -1 && fdfind --version && git --version' + find,
        "",
    ])


def image_tag(folder: Path, python: str | None = None) -> str:
    return "localhost/sssf-openshell:" + hashlib.sha256(containerfile(folder, python).encode()).hexdigest()[:12]


def policy(folder: Path, allow: list, harnesses=frozenset({"claude_code"})) -> dict:
    def rule(host: str, port: int, access: str, binary: str) -> dict:
        return {"endpoints": [{"host": host, "port": port, "protocol": "rest",
                               "enforcement": "enforce", "access": access}],
                "binaries": [{"path": binary}]}

    registries = {"endpoints": [
        {"host": host, "port": 443, "protocol": "rest", "enforcement": "enforce",
         "access": "read-only", **({"allow_encoded_slash": True} if host == "registry.npmjs.org" else {})}
        for host in REGISTRIES], "binaries": [{"path": ANY_BINARY}]}
    rules = {}
    if "claude_code" in harnesses:
        rules["anthropic_api"] = rule("api.anthropic.com", 443, "full", CLAUDE_EXE)
    if "pi" in harnesses:
        rules["openai_api"] = rule("api.openai.com", 443, "full", NODE_EXE)
    rules["package_registries"] = registries
    for n, entry in enumerate(allow):
        rules[f"repo_allow_{n}"] = rule(entry.host, entry.port, entry.access,
                                        ANY_BINARY if entry.binary == "*" else entry.binary)
    return {"version": 1,
            # include_workdir stays: both policies the 2026-11-07 tests ran had it, and
            # Claude Code's home is most likely the workdir. The proof run checks it.
            "filesystem_policy": {"include_workdir": True, "read_only": list(READ_ONLY_PATHS),
                                  "read_write": ["/tmp", TMPDIR, "/dev/null", str(folder)]},
            "landlock": {"compatibility": "hard_requirement"},
            "network_policies": rules}


def policy_yaml(folder: Path, allow: list, harnesses=frozenset({"claude_code"})) -> str:
    return yaml.safe_dump(policy(folder, allow, harnesses), sort_keys=False)


# --- require_sdk, sweep ------------------------------------------------------

def _last(text: str) -> str:
    lines = (text or "").strip().splitlines()
    return lines[-1] if lines else ""


def require_sdk() -> None:
    if shutil.which(CLI) is None:
        raise SystemExit(f"--sandbox openshell: the openshell CLI isn't on PATH. Run {_SETUP_HINT}.")
    try:
        done = subprocess.run([CLI, "status"], capture_output=True, text=True, timeout=_TIMEOUT)
        failed, why = done.returncode != 0, _last(done.stderr)
    except (OSError, subprocess.TimeoutExpired) as error:
        failed, why = True, str(error)
    if failed:
        raise SystemExit(f"--sandbox openshell: no OpenShell gateway answers ({why}). Run {_SETUP_HINT}.")
    try:
        folder = folder_for(Path.cwd())
        python = image_python(Path.cwd())
        tag = image_tag(folder, python)
    except (ValueError, subprocess.SubprocessError, OSError) as error:
        raise SystemExit(f"--sandbox openshell: {error}. See {_SETUP_HINT}.")
    try:
        have = subprocess.run(["podman", "image", "exists", tag], capture_output=True,
                              timeout=_TIMEOUT).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        have = False
    if not have:
        raise SystemExit(f"--sandbox openshell: the sandbox image {tag} isn't built"
                         f"{f' (with Python {python})' if python else ''}. "
                         f"Run {_SETUP_HINT}.")


def label(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "-", value)[:63]


def project_label(project: str) -> str:
    """The `sssf=` label for a project: its name cleaned to [A-Za-z0-9_.-] and cut,
    then `-` and 12 hex of the SHA-256 of the exact name, so distinct names get
    distinct labels. At most 63 characters, starting and ending with a letter or
    digit."""
    digest = hashlib.sha256(project.encode("utf-8", "surrogatepass")).hexdigest()[:LABEL_HASH]
    prefix = re.sub(r"[^A-Za-z0-9_.-]", "-", project)[:LABEL_MAX - LABEL_HASH - 1]
    prefix = re.sub(r"^[^A-Za-z0-9]+", "", prefix)
    return f"{prefix}-{digest}" if prefix else digest


def sweep(project: str, live: set[str]) -> list[str]:
    """Delete this project's SSSF sandboxes whose run isn't live. Returns their names
    and ids. The id is read from the name; a name that doesn't parse is left alone."""
    listed = subprocess.run([CLI, "sandbox", "list", "--selector", f"sssf={project_label(project)}",
                             "--names", "--page-size", "1000"],
                            capture_output=True, text=True, timeout=_TIMEOUT)
    if listed.returncode != 0:
        raise OpenShellError(f"openshell sandbox list failed: {_last(listed.stderr)}")
    gone = []
    for name in listed.stdout.split():
        if not re.fullmatch(r"sssf-.+-[0-9a-f]{4}", name):
            continue
        adw_id = name[len("sssf-"):].rsplit("-", 1)[0]
        if adw_id in live:
            continue
        done = subprocess.run([CLI, "sandbox", "delete", name], capture_output=True,
                              text=True, timeout=_TIMEOUT)
        if done.returncode != 0:
            raise OpenShellError(f"openshell sandbox delete {name} failed: {_last(done.stderr)}")
        gone.append(f"{name} ({adw_id})")
    return gone


# --- exec: the env frame, the sh line, the sentinel ---------------------------

_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _frame(env: dict) -> bytes:
    """Each item as `KEY=<base64 of the value>`, then a `.` line."""
    lines = []
    for key, value in env.items():
        if not _KEY.fullmatch(key):
            raise ValueError(f"not an env name: {key!r}")
        if "\0" in value:
            raise ValueError(f"env {key} holds a NUL byte")
        lines.append(f"{key}=" + base64.b64encode(value.encode()).decode() + "\n")
    return ("".join(lines) + ".\n").encode()


_SHELL = r"""while IFS= read -r l && [ "$l" != . ]; do
  k=${l%%=*}; v=$(printf %s "${l#*=}" | /usr/bin/base64 -d; echo x); export "$k=${v%x}"
done
printf '%s\n' SENTINEL >&2
m=$1; shift
if [ "$m" = file ]; then f=$1; shift; exec 3<"$f"; /usr/bin/rm -f "$f"; exec "$@" <&3 3<&-
elif [ "$m" = null ]; then exec "$@" </dev/null; else exec "$@"; fi""".replace("SENTINEL", SENTINEL)


def _exec_argv(name: str, cwd, timeout) -> list[str]:
    return [CLI, "sandbox", "exec", "-n", name, "--no-tty", "--no-login-shell",
            *(["--workdir", str(cwd)] if cwd else []),
            *(["--timeout", str(math.ceil(timeout))] if timeout else []),
            "--", sandbox_remote.VM_SH, "-c", _SHELL, "sh"]


def _strip(err: str) -> tuple[str, bool]:
    """stderr without its first line when that is the sentinel, and whether it was."""
    first, nl, rest = err.partition("\n")
    return (rest, True) if nl and first == SENTINEL else (err, False)


def _judge(code: int, seen: bool, err: str) -> int:
    if not seen:
        raise OpenShellError(f"openshell exec failed (exit {code}, the command never started): "
                             f"{err.strip()[-500:]}")
    return code


class _Stream:
    """A background command's output as lines. stderr is drained by a thread; its
    first line is the sentinel when the command started."""

    def __init__(self, popen: subprocess.Popen):
        self._p = popen
        self._err: list[str] = []
        self.stdout = iter(popen.stdout.readline, "")
        self.stderr = self
        self._thread = threading.Thread(target=self._drain, daemon=True)
        self._thread.start()

    def _drain(self) -> None:
        self._err = list(self._p.stderr)

    def _text(self) -> tuple[str, bool]:
        self._thread.join()
        return _strip("".join(self._err))

    def read(self) -> str:
        return self._text()[0]

    def wait(self) -> int:
        code = self._p.wait()
        err, seen = self._text()
        return _judge(code, seen, err)


class _VM:
    """An OpenShell sandbox behind run_process, create_process, stop and destroy."""

    def __init__(self, name: str):
        self.name = name

    def _upload(self, body: bytes) -> str:
        """Put `body` in the VM by `sandbox upload`, from a fresh staging folder, at a
        path SSSF picks. Returns the path; the exec's shell opens and removes it."""
        dest = f"/tmp/sssf-in-{uuid.uuid4().hex}"
        staging = Path(tempfile.mkdtemp(prefix="sssf-up-"))
        try:
            staged = staging / "input"
            fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(body)
            done = subprocess.run([CLI, "sandbox", "upload", "--no-git-ignore", self.name,
                                   str(staged), dest],
                                  stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  timeout=UPLOAD_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise OpenShellError(f"openshell sandbox upload failed: {error}")
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        if done.returncode != 0:
            raise OpenShellError(f"openshell sandbox upload failed: {_last(done.stderr)}")
        return dest

    def run_process(self, command: str, args=(), *, cwd=None, env=None, sudo=False,
                    capture_output=True, input=None, kill_after=None):
        data = _frame({**(env or {}), "TMPDIR": TMPDIR})
        tail = ["null", command, *args]
        if input is not None:
            body = input.encode() if isinstance(input, str) else bytes(input)
            if len(data) + len(body) <= STDIN_MAX:
                data += body
                tail = ["input", command, *args]
            else:
                tail = ["file", self._upload(body), command, *args]
        popen = subprocess.Popen(
            _exec_argv(self.name, cwd, kill_after) + tail,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            out, err = popen.communicate(data, timeout=kill_after + KILL_SLACK if kill_after else None)
        except subprocess.TimeoutExpired:
            popen.kill()
            popen.communicate()
            return types.SimpleNamespace(returncode=124, stdout="", stderr="openshell exec timed out")
        err_text, seen = _strip(err.decode("utf-8", errors="replace"))
        code = _judge(popen.returncode, seen, err_text)
        return types.SimpleNamespace(returncode=code, stdout=out.decode("utf-8", errors="replace"),
                                     stderr=err_text)

    def create_process(self, command: str, args=(), *, cwd=None, env=None) -> _Stream:
        frame = _frame({**(env or {}), "TMPDIR": TMPDIR})
        popen = subprocess.Popen(_exec_argv(self.name, cwd, None) + ["null", command, *args],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, bufsize=1, errors="replace")
        popen.stdin.write(frame.decode())
        popen.stdin.close()
        return _Stream(popen)

    def stop(self) -> None:
        """No session cap, so nothing to refresh."""

    def destroy(self) -> None:
        done = subprocess.run([CLI, "sandbox", "delete", self.name], capture_output=True,
                              text=True, timeout=_TIMEOUT)
        if done.returncode != 0:
            raise OpenShellError(f"openshell sandbox delete {self.name} failed: {_last(done.stderr)}")


class OpenShell(Remote):
    name = "openshell"
    keys = ()
    session_minutes = 24 * 60
    # The CLI's limit on a sandbox name; its --help gives none. OpenShell 0.1.7 said:
    # "name exceeds maximum length (20 > 19)"
    sandbox_name_max = 19
    owner = SANDBOX_USER
    guards_in_image = True
    guard_fix = (f"The sandbox image is older than this SSSF, or isn't the one SSSF built. "
                 f"Run {_SETUP_HINT}, then start the run again.")
    bins_fix = (f"The sandbox image is older than this SSSF, or isn't the one SSSF built. "
                f"Run {_SETUP_HINT}, then start the run again.")
    errors = (OpenShellError,)
    pi_env = {"PI_OFFLINE": "1"}
    cc_env = {"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}

    def _create(self) -> _VM:
        name = f"sssf-{self.run_.adw_id}-{uuid.uuid4().hex[:4]}"
        if len(name) > self.sandbox_name_max:
            raise SandboxFailed(
                f"the OpenShell sandbox name {name} is {len(name)} characters, and the "
                f"openshell CLI takes at most {self.sandbox_name_max}. The run's id "
                f"{self.run_.adw_id} is too long for it.")
        if self.python_problem:
            raise OpenShellError(self.python_problem)
        from . import repo_settings
        try:
            folder = folder_for(self.tree)
            python = image_python(self.tree)
        except (ValueError, subprocess.SubprocessError, OSError) as error:
            raise OpenShellError(str(error))
        guard = Path(sandbox_remote.GUARD_DIR)
        if folder == guard or folder in guard.parents:
            # The policy lists the folder read-write and Landlock rules add up, so a folder at or
            # above the refusal files' folder would make them writable despite a read-only /usr.
            raise OpenShellError(f"the sandbox image's folder {folder} holds SSSF's refusal files' folder "
                                 f"{guard}, which would make them writable. Move the repo.")
        for path in (self.tree, self.handoff, self.run_.session_dir):
            if folder != Path(path).resolve() and folder not in Path(path).resolve().parents:
                raise OpenShellError(f"{path} is outside the sandbox image's folder {folder}. "
                                     f"Run {_SETUP_HINT} for this layout.")
        file = Path(self.run_.session_dir) / "openshell-policy.yaml"
        session_files.write(file, policy_yaml(folder, repo_settings.load(repo_root(self.tree)).sandbox_allow,
                                              sandbox_remote.harnesses(getattr(self.run_, "cfg", None))),
                            self.run_.data_root)
        try:
            done = subprocess.run(
                [CLI, "sandbox", "create", "--name", name, "--from", image_tag(folder, python),
                 "--policy", str(file), "--label", f"sssf={project_label(self.project)}",
                 "--label", f"adw_id={label(self.run_.adw_id)}", "--detach", "--no-tty",
                 "--no-auto-providers"],
                capture_output=True, text=True, timeout=READY_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise OpenShellError(f"openshell sandbox create: {error}")
        if done.returncode != 0:
            raise OpenShellError(f"openshell sandbox create failed: {_last(done.stderr)}")
        vm = _VM(name)
        end = time.monotonic() + READY_SECONDS
        while True:
            try:
                if vm.run_process(sandbox_remote.VM_SH, ["-c", ":"], kill_after=10).returncode == 0:
                    return vm
            except OpenShellError:
                pass
            if time.monotonic() > end:
                raise OpenShellError(f"sandbox {name} wasn't ready in {READY_SECONDS}s")
            time.sleep(2)

    def _delete(self) -> None:
        self.sandbox.destroy()

    def _call_end(self, started: float) -> None:
        """Log the denials from the call's window. Never raises."""
        try:
            done = subprocess.run(
                [CLI, "logs", self.vm, "--source", "sandbox",
                 "--since", f"{math.ceil(time.time() - started) + 2}s", "-n", "10000"],
                capture_output=True, text=True, timeout=_TIMEOUT)
            if done.returncode != 0:
                raise OpenShellError(_last(done.stderr))
            for line in done.stdout.splitlines():
                if " DENIED " not in line:
                    continue
                m = re.search(r"DENIED\s+(\S+?)(?:\(\d+\))?\s+->\s+(\S+)", line)
                self._log("sandbox_denied", {"vm": self.vm, "binary": m.group(1) if m else "",
                                             "destination": m.group(2) if m else "",
                                             "line": line.strip()[-500:]})
        except Exception as error:
            try:
                self._log("sandbox_error", {"vm": self.vm,
                                            "error": f"denial log read failed: {error}"[-500:]})
            except Exception:
                pass


Box = OpenShell
