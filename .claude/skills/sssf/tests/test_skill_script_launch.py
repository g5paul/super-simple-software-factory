"""The skill's own scripts launch through a launcher, never a bare `uv run`.

Baseline (`b466c27`): the cookbooks, the scripts' usage text and `install.py`'s printed
hints said `uv run .claude/skills/sssf/scripts/<script>.py`, which reads the folder's
`uv.toml`, `[tool.uv]`, `.python-version` and `.venv`. Now they say
`sh adws/sssf_run.sh <script>` (or the skill's own `sssf_run.sh` before the first
install, or the `just take` / `just keep` recipes). No test reaches the network
(UV_OFFLINE=1, an empty cache of its own).

The `.python-version` first-install case: the baseline's bare line was run by hand against
a planted `.python-version`, and the marker was written (checked while building; see the
build report).

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_skill_script_launch.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from test_uv_no_config import plant

SKILL = Path(__file__).resolve().parent.parent
JUST = shutil.which("just")
UV = shutil.which("uv")
needs_tools = pytest.mark.skipif(not (JUST and UV), reason="uv and just aren't installed")

SKIP_DIRS = {"tests", "node_modules", "dist", ".venv", ".git", "__pycache__", ".pytest_cache",
             ".mypy_cache", ".ruff_cache"}
BINARY = {".png", ".jpg", ".ico", ".woff2"}
BARE = re.compile(r"uv run (?!--directory |--no-config )[^|;&]*(\.claude/skills/sssf|<skill>|\$dest)?/scripts/\w+\.py")
BRIEF = re.compile(r"uv run [^-]*\.claude/skills/sssf/scripts/|uv run <skill>")
STAMP = Path("adws/adw_sssf_config/stamp.json")
FLAGGED = Path("adws/adw_modules/quality.py")
FORM_S = "sh .claude/skills/sssf/scripts/sssf_run.sh .claude/skills/sssf/scripts/install.py"
FORM_A = "sh adws/sssf_run.sh .claude/skills/sssf/scripts/install.py"


@pytest.fixture
def env(tmp_path, monkeypatch):
    for name in ("UV_NO_CONFIG", "UV_PYTHON", "UV_CONFIG_FILE", "UV_PROJECT_ENVIRONMENT", "VIRTUAL_ENV"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("UV_OFFLINE", "1")
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "uv-cache"))
    monkeypatch.setenv("JUST_NO_DOTENV", "true")
    monkeypatch.setenv("SSSF_REGISTRY", str(tmp_path / "registry"))
    return os.environ.copy()


def copy_skill(dest: Path) -> None:
    for part in ("scripts", "templates"):
        shutil.copytree(SKILL / part, dest / part, ignore=shutil.ignore_patterns("__pycache__", "node_modules"))


def sh(cmd: str, cwd: Path, env: dict) -> subprocess.CompletedProcess:
    return subprocess.run(["sh", "-c", cmd], cwd=cwd, env=env, capture_output=True, text=True, timeout=300)


def make_repo(tmp_path: Path, env: dict, justfile: str | None = None) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    copy_skill(repo / ".claude" / "skills" / "sssf")
    if justfile is not None:
        (repo / "justfile").write_text(justfile)
    done = sh(f"{FORM_S} --coding-agent claude_code", repo, env)
    assert done.returncode == 0, done.stdout + done.stderr
    return repo


def flag(repo: Path) -> None:
    target = repo / FLAGGED
    target.write_text(target.read_text() + "\n# the repo's own line\n")
    record = json.loads((repo / STAMP).read_text())
    record["files"][str(FLAGGED)]["sha256"] = "0" * 64
    (repo / STAMP).write_text(json.dumps(record))


def printed(out: str) -> tuple[str, str, str]:
    """The flagged path, and the take and keep lines up to their comment."""
    path = re.search(r"^\s+! (\S+)", out, re.MULTILINE).group(1)
    lines = {}
    for word in ("take", "keep"):
        found = [l for l in out.splitlines() if f"{word} <path>" in l or f"--{word} <path>" in l]
        assert len(found) == 1, out
        lines[word] = found[0].split("#")[0].strip()
    return path, lines["take"], lines["keep"]


def test_no_bare_uv_run_of_a_skill_script_in_the_docs_and_hints():
    hits = []
    for path in SKILL.rglob("*"):
        rel = path.relative_to(SKILL)
        if not path.is_file() or SKIP_DIRS & set(rel.parts):
            continue
        if path.name.endswith(".test.ts") or path.suffix in BINARY or path.stat().st_size > 2_000_000:
            continue
        for n, line in enumerate(path.read_text(errors="ignore").splitlines(), 1):
            if BARE.search(line) or BRIEF.search(line):
                hits.append((rel, n, line))
    assert [rel for rel, _, _ in hits] == [Path("references/config.md")], hits
    assert "sh adws/sssf_run.sh .claude/skills/sssf/scripts/" in hits[0][2]


@needs_tools
@pytest.mark.parametrize("module", [False, True], ids=["justfile", "mod-sssf"])
@pytest.mark.parametrize("word", ["keep", "take"])
def test_the_review_hint_names_the_recipes_and_they_clear_the_file(tmp_path, env, module, word):
    repo = make_repo(tmp_path, env, "mod sssf 'sssf.just'\n\nmine:\n    echo mine\n" if module else None)
    flag(repo)
    out = sh(f"{FORM_A} --update", repo, env)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "to review: 1" in out.stdout and "uv run" not in out.stdout
    path, take, keep = printed(out.stdout)
    j = "just sssf" if module else "just"
    assert take == f"{j} take <path>" and keep == f"{j} keep <path>"
    done = sh({"take": take, "keep": keep}[word].replace("<path>", path), repo, env)
    assert done.returncode == 0, done.stdout + done.stderr
    after = sh(f"{FORM_A} --update", repo, env)
    assert "to review: 0" in after.stdout, after.stdout + after.stderr


@needs_tools
def test_the_review_hint_launches_by_path_when_run_from_outside_the_repo(tmp_path, env):
    repo = make_repo(tmp_path, env)
    flag(repo)
    script = SKILL / "scripts" / "install.py"
    out = subprocess.run([sys.executable, str(script), "--update"], cwd=repo, env=env,
                         capture_output=True, text=True)
    assert out.returncode == 0, out.stdout + out.stderr
    path, take, keep = printed(out.stdout)
    assert take.startswith("sh adws/sssf_run.sh ") and str(script) in take
    assert take.endswith("--update --take <path>") and keep.endswith("--update --keep <path>")
    done = sh(keep.replace("<path>", path), repo, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "to review: 0" in sh(f"{FORM_A} --update", repo, env).stdout


@needs_tools
def test_a_repos_own_justfile_without_the_module_prints_the_launcher(tmp_path, env):
    repo = make_repo(tmp_path, env, "mine:\n    echo mine\n")
    flag(repo)
    out = sh(f"{FORM_A} --update", repo, env)
    assert out.returncode == 0, out.stdout + out.stderr
    _, take, _ = printed(out.stdout)
    assert take == f"{FORM_A} --update --take <path>"


@needs_tools
def test_the_stamp_refusal_prints_the_launcher(tmp_path, env):
    repo = make_repo(tmp_path, env)
    (repo / STAMP).write_text("not json")
    out = sh(f"{FORM_A} --update", repo, env)
    assert out.returncode == 1
    assert "sh adws/sssf_run.sh" in out.stderr and "uv run" not in out.stderr


def bash_blocks() -> list[str]:
    text = (SKILL / "cookbooks" / "install.md").read_text()
    return re.findall(r"```bash\n(.*?)```", text, re.DOTALL)


@needs_tools
@pytest.mark.parametrize("place", ["repo", "user"])
@pytest.mark.parametrize("case", ["pyproject", ".python-version", ".venv"])
def test_the_first_install_the_cookbook_says_runs_no_agent_code(tmp_path, env, case, place):
    blocks = bash_blocks()[:2]
    for block in blocks:
        assert len(block.strip().splitlines()) == 1, block
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    marker = tmp_path / "marker"
    plant(case, repo, tmp_path, marker)
    if place == "repo":
        copy_skill(repo / ".claude" / "skills" / "sssf")
        command = blocks[0].strip()
    else:
        home = tmp_path / "home"
        copy_skill(home / ".claude" / "skills" / "sssf")
        env["HOME"] = str(home)
        command = blocks[1].strip()
    done = sh(f"{command} --coding-agent claude_code", repo, env)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (repo / "adws" / "sssf_run.sh").is_file()
    assert not marker.exists()
