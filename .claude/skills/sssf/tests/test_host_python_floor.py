"""SSSF's host Python lookups: the 3.11 floor, a PATH of absolute entries only, and a
refusal before anything changes. Planted tools in a relative PATH entry must never run.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_host_python_floor.py
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))
sys.path.insert(0, str(SKILL / "scripts"))

from adw_modules import sandbox_remote, utils  # noqa: E402

JUST, UV = shutil.which("just"), shutil.which("uv")
pytestmark = pytest.mark.skipif(not (JUST and UV), reason="uv and just aren't installed")

FIRST_LINE = "#!/usr/bin/env -S sh -c 'exec sh \"${0%/*}/sssf_run.sh\" \"$0\" \"$@\"'"
PLANTED = ("python3", "tr", "grep", "paste", "dirname", "printf")
SYSTEM = "/usr/bin:/bin"

UV_SEARCH = """#!/bin/sh
echo "$@" >> LOG
if [ "$1 $2" = "python find" ]; then
  want=
  for a; do case "$a" in \\>=*) want=${a#>=};; esac; done
  [ -n "$WANT_FAILS" ] && [ -n "$want" ] && exit 1
  IFS=:
  for d in $PATH; do
    [ -n "$d" ] || d=.
    [ -x "$d/python3" ] || continue
    v=$("$d/python3" --version)
    if [ -z "$want" ] || [ "${v#*.}" -ge "${want#*.}" ]; then echo "$d/python3"; exit 0; fi
  done
  exit 1
fi
exit 0
"""
UV_FAIL = "#!/bin/sh\necho \"$@\" >> LOG\n[ \"$1 $2\" = \"python find\" ] && exit 1\nexit 0\n"


def make(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    path.chmod(0o755)
    return path


class Lab:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.marker = tmp / "marker"
        self.log = tmp / "uv.log"
        self.just_dir = str(Path(JUST).parent)
        self.env_base = {"HOME": str(tmp / "home"), "UV_OFFLINE": "1", "UV_CACHE_DIR": str(tmp / "cache"),
                         "JUST_NO_DOTENV": "true", "XDG_RUNTIME_DIR": str(tmp), "UV_PYTHON_DOWNLOADS": "never"}

    def python(self, name: str, version: str, marks: bool = False) -> str:
        body = f"echo {name} >> {self.marker}\n" if marks else ""
        make(self.tmp / name / "python3", f"#!/bin/sh\n{body}echo {version}\n")
        return str(self.tmp / name)

    def uv(self, text: str = UV_SEARCH, name: str = "uvbin") -> str:
        make(self.tmp / name / "uv", text.replace("LOG", str(self.log)))
        return str(self.tmp / name)

    def planted(self, name: str = "bin") -> Path:
        base = Path(name) if os.path.isabs(name) else self.tmp / name
        for tool in PLANTED:
            make(base / tool, f"#!/bin/sh\necho {tool} >> {self.marker}\n")
        return base

    def path(self, uvdir: str, rel: str | None, *rest: str) -> str:
        return ":".join([uvdir, self.just_dir, *([rel] if rel is not None else []), *rest, SYSTEM])

    def env(self, path: str) -> dict:
        return {**self.env_base, "PATH": path}

    def repo(self, script_text: str = "print('ran')\n") -> Path:
        repo = self.tmp / "repo"
        (repo / "adws").mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        shutil.copy(SKILL / "templates" / "justfile", repo / "justfile")
        shutil.copy(SKILL / "templates" / "adws" / "sssf_run.sh", repo / "adws" / "sssf_run.sh")
        make(repo / "adws" / "adw_quality.py", script_text)
        make(repo / "adws" / "x.py", FIRST_LINE + "\n# /// script\n# dependencies = []\n# ///\nprint('ran')\n")
        return repo

    def uv_calls(self) -> list[str]:
        return self.log.read_text().splitlines() if self.log.exists() else []


@pytest.fixture
def lab(tmp_path):
    (tmp_path / "home").mkdir()
    return Lab(tmp_path)


def run_just(lab: Lab, path: str, cwd: Path, *args: str):
    return subprocess.run([JUST, *args], cwd=cwd, env=lab.env(path), capture_output=True, text=True)


def run_script(lab: Lab, path: str, cwd: Path):
    return subprocess.run(["./adws/x.py"], cwd=cwd, env=lab.env(path), capture_output=True, text=True)


def python_flag(argv_line: str) -> str:
    return argv_line.split("--python ")[1].split()[0]


# ---- the older Python ahead of a newer one --------------------------------------------------

def test_an_older_python_first_does_not_win(lab, monkeypatch):
    old, new = lab.python("py310", "3.10"), lab.python("py312", "3.12")
    uvdir = lab.uv()
    path = lab.path(uvdir, None, old, new)
    repo = lab.repo()
    done = run_just(lab, path, repo, "quality", "x")
    assert done.returncode == 0, done.stderr
    assert python_flag(lab.uv_calls()[-1]) == f"{new}/python3"
    lab.log.unlink()
    done = run_script(lab, path, repo)
    assert done.returncode == 0, done.stderr
    assert python_flag(lab.uv_calls()[-1]) == f"{new}/python3"
    lab.log.unlink()
    monkeypatch.setenv("PATH", path)
    assert utils.own_uv_run("x.py")[5] == f"{new}/python3"


# ---- planted tools in a relative entry, in the four lookups ---------------------------------

REL = ["bin", ".", ""]


def arrange(lab: Lab, rel: str):
    """Plant the tools where the relative entry points when run from the repo."""
    repo = lab.repo()
    planted = lab.planted(str(repo / "bin" if rel == "bin" else repo))
    old, new = lab.python("py310", "3.10"), lab.python("py312", "3.12")
    uvdir = lab.uv()
    make(planted / "python3", f"#!/bin/sh\necho python3 >> {lab.marker}\necho 3.12\n")
    return lab.path(uvdir, rel, old, new), repo


@pytest.mark.parametrize("rel", REL, ids=["bin", "dot", "empty"])
def test_host_python_runs_no_planted_tool(lab, monkeypatch, rel):
    path, cwd = arrange(lab, rel)
    monkeypatch.setenv("PATH", path)
    monkeypatch.chdir(cwd)
    assert os.path.isabs(utils.host_python())
    assert not lab.marker.exists()


@pytest.mark.parametrize("rel", REL, ids=["bin", "dot", "empty"])
def test_host_python_for_the_vm_runs_no_planted_tool(lab, monkeypatch, rel):
    path, cwd = arrange(lab, rel)
    monkeypatch.setenv("PATH", path)
    monkeypatch.chdir(cwd)
    sandbox_remote._host_python(cwd)
    assert not lab.marker.exists()


@pytest.mark.parametrize("rel", REL, ids=["bin", "dot", "empty"])
def test_the_justfile_runs_no_planted_tool(lab, rel):
    path, cwd = arrange(lab, rel)
    repo = cwd
    done = subprocess.run([JUST, "quality", "x"], cwd=cwd, env=lab.env(path), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert not lab.marker.exists()


@pytest.mark.parametrize("rel", REL, ids=["bin", "dot", "empty"])
def test_the_first_line_runs_no_planted_tool(lab, rel):
    path, cwd = arrange(lab, rel)
    repo = cwd
    done = subprocess.run([str(repo / "adws" / "x.py")], cwd=cwd, env=lab.env(path),
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert not lab.marker.exists()


# ---- real uv --------------------------------------------------------------------------------

def real_lab(lab: Lab, floor: str | None = None):
    planted = lab.planted()
    make(planted / "python3", f"#!/bin/sh\necho python3 >> {lab.marker}\necho 3.12\n")
    repo = lab.repo()
    if floor:
        for f in (repo / "justfile", repo / "adws" / "sssf_run.sh"):
            f.write_text(f.read_text().replace("3.11", floor))
    path = f"{Path(UV).parent}:{lab.just_dir}:bin:{SYSTEM}"
    return repo, path


@pytest.mark.parametrize("floor", ["3.99", None], ids=["unmet", "met"])
def test_real_uv_with_a_planted_folder(lab, floor):
    repo, path = real_lab(lab, floor)
    env = lab.env(path)
    env["HOME"] = os.environ["HOME"]
    for run in (lambda: subprocess.run([JUST, "quality", "x"], cwd=repo, env=env, capture_output=True, text=True),
                lambda: subprocess.run(["./adws/x.py"], cwd=repo, env=env, capture_output=True, text=True)):
        (repo / "bin").mkdir(exist_ok=True)
        for tool in PLANTED:
            shutil.copy(lab.tmp / "bin" / tool, repo / "bin" / tool)
        done = run()
        assert not lab.marker.exists(), done.stderr
        if floor:
            assert done.returncode != 0
            assert "Install one" in done.stderr or "uv python install" in done.stderr


def test_host_python_with_an_unmet_floor_refuses_and_runs_nothing(lab, monkeypatch):
    planted = lab.planted()
    monkeypatch.setattr(utils, "HOST_PYTHON_FLOOR", "3.99")
    monkeypatch.setenv("PATH", f"{Path(UV).parent}:bin:{SYSTEM}")
    for k, v in lab.env_base.items():
        if k != "HOME":
            monkeypatch.setenv(k, v)
    monkeypatch.chdir(planted.parent)
    with pytest.raises(SystemExit, match="uv python install 3.12"):
        utils.host_python()
    assert not lab.marker.exists()


def test_a_first_python_that_meets_the_floor_is_the_one_before(monkeypatch):
    first = subprocess.run([UV, "python", "find", "--no-config", "--no-project", "--system"],
                           capture_output=True, text=True)
    if first.returncode != 0:
        pytest.skip("no host Python")
    version = subprocess.run([first.stdout.strip(), "-c", "import sys; print(sys.version_info >= (3, 11))"],
                             capture_output=True, text=True).stdout.strip()
    if version != "True":
        pytest.skip("the first Python is below the floor")
    assert utils.host_python() == first.stdout.strip()


# ---- no leak from uv_run into a bash recipe -------------------------------------------------

def test_uv_run_leaves_ifs_and_globbing_alone(lab):
    text = (SKILL / "templates" / "justfile").read_text()
    line = next(l for l in text.splitlines() if l.startswith("uv_run :="))
    repo = lab.tmp / "leak"
    repo.mkdir()
    (repo / "a.txt").write_text("")
    (repo / "justfile").write_text(line + """
t:
    #!/usr/bin/env bash
    set -euo pipefail
    {{uv_run}} x
    for w in a b; do echo "w=$w"; done
    echo *.txt
    s="p q"; set -- $s; echo "n=$#"
""")
    uvdir = lab.uv()
    done = run_just(lab, lab.path(uvdir, None, lab.python("py312", "3.12")), repo, "t")
    assert done.returncode == 0, done.stderr
    assert "w=a" in done.stdout and "w=b" in done.stdout and "a.txt" in done.stdout and "n=2" in done.stdout


# ---- a failing lookup stops the recipe ------------------------------------------------------

def test_a_failing_lookup_stops_a_line_recipe_and_a_bash_recipe(lab):
    uvdir = lab.uv(UV_FAIL)
    path = lab.path(uvdir, None, lab.python("py312", "3.12"))
    repo = lab.repo()
    done = run_just(lab, path, repo, "quality", "x")
    assert done.returncode == 1 and "uv python install 3.12" in done.stderr
    assert not any(l.startswith("run") for l in lab.uv_calls())
    text = (SKILL / "templates" / "justfile").read_text()
    line = next(l for l in text.splitlines() if l.startswith("uv_run :="))
    (repo / "justfile").write_text(line + "\nt:\n    #!/usr/bin/env bash\n    set -euo pipefail\n"
                                   "    {{uv_run}} x\n    echo later > later\n")
    done = run_just(lab, path, repo, "t")
    assert done.returncode == 1
    assert not (repo / "later").exists()


# ---- login-check keeps the working folder off sys.path --------------------------------------

def test_login_check_runs_python_isolated():
    text = (SKILL / "templates" / "justfile").read_text()
    recipe = text[text.index("login-check:"):]
    assert "python -I -c" in recipe.split("\n\n")[0]


# ---- .python-version --------------------------------------------------------------------------

@pytest.mark.parametrize("text, want", [
    ("3.12\n", "3.12"), ("3.12.4\n", "3.12"), ("cpython-3.12\n", "3.12"), ("python3.12\n", "3.12"),
    ("# note\n\n3.12\n", "3.12"), ("tools/py\n", ""), ("/abs/py\n", ""), ("3\n", ""), (">=3.11\n", ""), ("", ""),
])
def test_pinned_python(tmp_path, text, want):
    (tmp_path / ".python-version").write_text(text)
    assert sandbox_remote.pinned_python(tmp_path)[0] == want


def test_pinned_python_of_a_missing_file(tmp_path):
    assert sandbox_remote.pinned_python(tmp_path) == ("", "")


def test_a_plain_pin_gives_the_vm_that_python_and_calls_no_uv(lab, monkeypatch, tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    (main / ".python-version").write_text("3.12\n")
    monkeypatch.setattr(sandbox_remote, "_host_python", lambda *a: pytest.fail("uv was called"))
    assert sandbox_remote.vm_python(main) == "3.12"


def test_a_pin_that_names_a_program_is_never_run(lab, monkeypatch, tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    make(main / "tools" / "py", f"#!/bin/sh\necho py >> {lab.marker}\n")
    (main / ".python-version").write_text("tools/py\n")
    uvdir = lab.uv()
    monkeypatch.setenv("PATH", lab.path(uvdir, None, lab.python("py312", "3.12")))
    problems, notes = [], []
    assert sandbox_remote.vm_python(main, problems, notes) == "3.12"
    assert not lab.marker.exists()
    assert len(notes) == 1 and "tools/py" not in notes[0] and problems == []


def test_a_pin_is_not_given_to_real_uv(lab, monkeypatch, tmp_path):
    main = tmp_path / "main"
    main.mkdir()
    make(main / "tools" / "py", f"#!/bin/sh\necho py >> {lab.marker}\n")
    (main / ".python-version").write_text("tools/py\n")
    monkeypatch.setenv("PATH", f"{Path(UV).parent}:{SYSTEM}")
    sandbox_remote._host_python(main)
    assert not lab.marker.exists()


# ---- the pieces agree -----------------------------------------------------------------------

def test_the_two_launchers_are_the_same_file():
    assert (SKILL / "templates/adws/sssf_run.sh").read_bytes() == (SKILL / "scripts/sssf_run.sh").read_bytes()


def code_lines(text: str) -> str:
    return "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))


def test_the_floor_is_the_same_everywhere_and_no_tool_is_looked_up():
    launcher = code_lines((SKILL / "templates/adws/sssf_run.sh").read_text())
    just_text = (SKILL / "templates" / "justfile").read_text()
    line = next(l for l in just_text.splitlines() if l.startswith("uv_run :="))
    assert re.search(r"floor=(\S+)", launcher).group(1) == utils.HOST_PYTHON_FLOOR
    assert f'">={utils.HOST_PYTHON_FLOOR}"' in line
    for text in (launcher, line):
        for word in ("tr ", "grep", "paste", "dirname"):
            assert word not in text, word


def test_no_shipped_script_asks_for_more_than_the_floor():
    floor = tuple(int(x) for x in utils.HOST_PYTHON_FLOOR.split("."))
    for folder in (SKILL / "templates" / "adws", SKILL / "scripts"):
        for path in folder.glob("*.py"):
            for found in re.finditer(r'requires-python\s*=\s*"\s*>=\s*(\d+)\.(\d+)', path.read_text()):
                assert (int(found.group(1)), int(found.group(2))) <= floor, path
