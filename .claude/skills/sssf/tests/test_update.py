"""`install.py --update` brings a stamped repo up to the skill's current version
without losing what the repo customized.

The installer records the hash of every file it stamps in
adws/adw_sssf_config/stamp.json. An update replaces a file only while it still
matches that record, so a file the repo changed (the roster, quality.py, a
prompt) is kept and listed. Repos stamped before the record existed get one
exception: SSSF's own code (adw_modules/ except quality.py, and the starter
adw_*.py) is replaced, because a repo is not meant to edit it.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent
TEMPLATES = SKILL / "templates"
STAMP = Path("adws/adw_sssf_config/stamp.json")

AGENTS = Path("adws/adw_modules/agents.py")
QUALITY = Path("adws/adw_modules/quality.py")
CONFIG = Path("adws/adw_sssf_config/sssf.config.yaml")
REVIEWER = Path("adws/adw_data/prompt_engineering/reviewer/user.md")


def install(*args: str) -> subprocess.CompletedProcess:
    result = subprocess.run([sys.executable, str(SKILL / "scripts" / "install.py"), *args],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return result


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stamp() -> dict:
    return json.loads(STAMP.read_text())


def pretend_an_older_skill_stamped(path: Path) -> None:
    """Make `path` look like an untouched copy of an OLDER template."""
    path.write_text(path.read_text() + "\n# older template\n")
    record = stamp()
    record["files"][str(path)]["sha256"] = sha(path)
    STAMP.write_text(json.dumps(record))


@pytest.fixture
def repo(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    install("--coding-agent", "claude_code")
    return tmp_path


def test_install_records_every_stamped_file(repo):
    files = stamp()["files"]
    assert files[str(AGENTS)]["sha256"] == sha(AGENTS)
    assert files[str(CONFIG)]["source"] == "sssf.config.claude_code.yaml"
    assert str(STAMP) not in files


def test_update_replaces_an_untouched_file(repo):
    pretend_an_older_skill_stamped(REVIEWER)
    out = install("--update").stdout
    assert REVIEWER.read_text() == (TEMPLATES / "prompt_engineering/reviewer/user.md").read_text()
    assert f"~ {REVIEWER}" in out


def customize_quality() -> None:
    QUALITY.write_text(QUALITY.read_text().replace('_placeholder("test")', '["make", "test"]'))


def test_update_keeps_a_file_the_repo_changed(repo):
    customize_quality()
    CONFIG.write_text(CONFIG.read_text() + "\n# tuned\n")
    install("--update")
    assert '["make", "test"]' in QUALITY.read_text()
    assert CONFIG.read_text().endswith("# tuned\n")


def test_a_changed_file_is_quiet_while_the_skill_version_is_the_same(repo):
    # The repo is meant to edit quality.py. With nothing new in the skill's
    # version there is nothing to review, so it must not be flagged.
    customize_quality()
    out = install("--update").stdout
    assert f"! {QUALITY}" not in out
    assert "customized: 1" in out


def test_a_changed_file_is_flagged_when_the_skill_version_moved(repo):
    customize_quality()
    record = stamp()
    record["files"][str(QUALITY)]["sha256"] = "0" * 64      # stamped from an older template
    STAMP.write_text(json.dumps(record))
    out = install("--update").stdout
    assert f"! {QUALITY}" in out
    assert '["make", "test"]' in QUALITY.read_text()


def test_keep_records_a_reviewed_file_so_it_goes_quiet(repo):
    customize_quality()
    record = stamp()
    record["files"][str(QUALITY)]["sha256"] = "0" * 64
    STAMP.write_text(json.dumps(record))
    install("--update", "--keep", str(QUALITY))
    assert '["make", "test"]' in QUALITY.read_text()
    out = install("--update").stdout
    assert f"! {QUALITY}" not in out


def test_update_adds_a_missing_file(repo):
    AGENTS.unlink()
    out = install("--update").stdout
    assert AGENTS.read_text() == (TEMPLATES / "adws/adw_modules/agents.py").read_text()
    assert f"+ {AGENTS}" in out


def test_second_update_changes_nothing(repo):
    install("--update")
    out = install("--update").stdout
    assert "updated: 0" in out and "added: 0" in out


def test_update_records_the_new_hashes(repo):
    pretend_an_older_skill_stamped(REVIEWER)
    install("--update")
    assert stamp()["files"][str(REVIEWER)]["sha256"] == sha(REVIEWER)


def test_take_replaces_a_kept_file(repo):
    REVIEWER.write_text("my own reviewer prompt\n")
    install("--update", "--take", str(REVIEWER))
    assert REVIEWER.read_text() == (TEMPLATES / "prompt_engineering/reviewer/user.md").read_text()


# ── a repo with its own justfile and .env.sample ─────────────────────────────

def test_a_repos_own_files_are_kept_at_install_and_stay_quiet(tmp_path, monkeypatch):
    # pi-agent-observability had both before SSSF. Install skipped them but
    # never recorded them, so its first update flagged both for review.
    monkeypatch.chdir(tmp_path)
    Path("justfile").write_text("test:\n    bun test\n")
    Path(".env.sample").write_text("OBS_PORT=43190\n")
    install("--coding-agent", "claude_code")
    files = stamp()["files"]
    assert files["justfile"]["sha256"] == sha(TEMPLATES / "justfile")
    assert files[".env.sample"]["sha256"] == sha(TEMPLATES / "env.sample")
    out = install("--update").stdout
    assert "to review: 0" in out
    assert Path("justfile").read_text() == "test:\n    bun test\n"
    assert Path(".env.sample").read_text() == "OBS_PORT=43190\n"


def test_a_leftover_under_adws_stays_unrecorded_at_install(tmp_path, monkeypatch):
    # A file under adws/ that differs is SSSF's own, left by an older install,
    # so an update must still be free to replace it.
    monkeypatch.chdir(tmp_path)
    AGENTS.parent.mkdir(parents=True)
    AGENTS.write_text("# older agents.py\n")
    install("--coding-agent", "claude_code")
    assert str(AGENTS) not in stamp()["files"]



# ── a repo that loads SSSF's recipes with `mod sssf` ─────────────────────────

MODULE = Path("sssf.just")
OWN_JUSTFILE = "mod sssf 'sssf.just'\n\ntest:\n    bun test\n"


def test_a_repo_that_loads_the_module_gets_sssf_just_stamped(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("justfile").write_text(OWN_JUSTFILE)
    install("--coding-agent", "claude_code")
    assert MODULE.read_text() == (TEMPLATES / "justfile").read_text()
    files = stamp()["files"]
    assert files["sssf.just"]["sha256"] == sha(TEMPLATES / "justfile")
    assert "justfile" not in files
    assert Path("justfile").read_text() == OWN_JUSTFILE


def test_a_hand_copied_sssf_just_is_brought_up_to_date(tmp_path, monkeypatch):
    # pi-agent-observability copied sssf.just by hand, and install recorded its
    # own justfile as kept. The update never touched sssf.just, so it missed
    # every later change to SSSF's recipes.
    monkeypatch.chdir(tmp_path)
    install("--coding-agent", "claude_code")
    Path("justfile").write_text(OWN_JUSTFILE)
    MODULE.write_text("# an older copy of SSSF's recipes\n")
    out = install("--update").stdout
    assert "sssf.just  (SSSF code, no stamp record yet)" in out
    assert "to review: 0" in out
    assert MODULE.read_text() == (TEMPLATES / "justfile").read_text()
    files = stamp()["files"]
    assert "sssf.just" in files and "justfile" not in files
    assert Path("justfile").read_text() == OWN_JUSTFILE
    assert "updated: 0" in install("--update").stdout

# ── repos stamped before stamp.json existed ──────────────────────────────────

@pytest.fixture
def old_repo(repo):
    """An install from before the record: older module and prompt, no stamp.json."""
    STAMP.unlink()
    AGENTS.write_text(AGENTS.read_text() + "\n# older template\n")
    REVIEWER.write_text(REVIEWER.read_text() + "\n# older template\n")
    QUALITY.write_text(QUALITY.read_text().replace('_placeholder("test")', '["make", "test"]'))
    return repo


def test_old_repo_gets_sssf_code_replaced(old_repo):
    out = install("--update").stdout
    assert AGENTS.read_text() == (TEMPLATES / "adws/adw_modules/agents.py").read_text()
    assert f"~ {AGENTS}  (SSSF code, no stamp record yet)" in out


def test_keep_ends_the_flag_for_an_unrecorded_file(old_repo):
    install("--update", "--keep", str(QUALITY))
    out = install("--update").stdout
    assert f"! {QUALITY}" not in out
    assert '["make", "test"]' in QUALITY.read_text()


def test_old_repo_keeps_quality_and_prompts(old_repo):
    out = install("--update").stdout
    assert '["make", "test"]' in QUALITY.read_text()
    assert REVIEWER.read_text().endswith("# older template\n")
    assert f"! {REVIEWER}" in out and f"! {QUALITY}" in out


def test_old_repo_gets_a_record(old_repo):
    install("--update")
    files = stamp()["files"]
    assert files[str(AGENTS)]["sha256"] == sha(AGENTS)
    # A kept file has no trusted base yet, so it stays unrecorded and is
    # listed again next time instead of being replaced silently.
    assert str(REVIEWER) not in files


def test_update_refuses_without_an_install(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    result = subprocess.run([sys.executable, str(SKILL / "scripts" / "install.py"), "--update"],
                            capture_output=True, text=True, check=False)
    assert result.returncode != 0
    assert "install" in result.stderr


# ── what install tells you to run next ──────────────────────────────────────

def test_next_steps_use_just_when_sssf_owns_the_justfile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    out = install("--coding-agent", "claude_code").stdout
    assert "  2. just demo " in out and "mod sssf" not in out


def test_next_steps_use_just_sssf_for_the_module(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("justfile").write_text(OWN_JUSTFILE)
    out = install("--coding-agent", "claude_code").stdout
    assert "  2. just sssf demo " in out and "  3. just sssf sessions " in out


def test_next_steps_say_how_to_load_the_recipes_into_a_repos_own_justfile(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Path("justfile").write_text("test:\n    bun test\n")
    out = install("--coding-agent", "claude_code").stdout
    assert "add  mod sssf 'sssf.just'  to it and run install.py again" in out


# ── what the update reports ─────────────────────────────────────────────────

def test_update_names_each_customized_file(repo):
    customize_quality()
    out = install("--update").stdout
    assert "customized: 1" in out
    assert f"    = {QUALITY}" in out


# host_only, downstream: under agentsh it fails with: AssertionError:...
@pytest.mark.host_only
def test_the_skill_commit_is_recorded(repo):
    # A docs-only update changes no stamped file, so without this only a commit
    # message would say which skill a repo is on.
    import re
    version = stamp().get("skill", "")
    assert re.fullmatch(r"[0-9a-f]{7,}(\+dirty)?", version), version
    assert f"skill: {version}" in install("--update").stdout


@pytest.fixture
def shipped(tmp_path):
    """A source repo holding the skill, and a shop holding a copy of its last commit,
    as an update's git archive gives it. Returns (source skill, shop, short hash)."""
    import shutil
    ident = ["-c", "user.name=t", "-c", "user.email=t@example.com"]

    def git(*args, cwd):
        subprocess.run(["git", *ident, *args], cwd=cwd, check=True, capture_output=True)

    factory = tmp_path / "factory"
    source = factory / ".claude" / "skills" / "sssf"
    shutil.copytree(SKILL, source, ignore=shutil.ignore_patterns(
        "node_modules", "dist", "__pycache__", ".pytest_cache"))
    git("init", "-q", "-b", "main", cwd=factory)
    git("add", "-A", cwd=factory)
    git("commit", "-qm", "skill", cwd=factory)
    git("clone", "-q", str(factory), str(tmp_path / "export"), cwd=tmp_path)
    shop = tmp_path / "shop"
    shutil.copytree(tmp_path / "export" / ".claude" / "skills" / "sssf",
                    shop / ".claude" / "skills" / "sssf")
    git("init", "-q", cwd=shop)
    want = subprocess.run(["git", "-C", str(factory), "log", "-1", "--format=%h", "--", ".claude/skills/sssf"],
                          capture_output=True, text=True, check=True).stdout.strip()
    return source, shop, want


def run_shop(shop: Path, source: Path, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "SSSF_SOURCE": str(source)}
    result = subprocess.run([sys.executable, str(shop / ".claude/skills/sssf/scripts/install.py"), *args],
                            cwd=shop, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stdout + result.stderr
    return result


def shop_skill(shop: Path) -> str:
    return json.loads((shop / STAMP).read_text())["skill"]


def test_the_stamp_names_the_commit_whatever_the_sources_tree_holds(shipped):
    source, shop, want = shipped
    with (source / "templates" / "justfile").open("a") as f:
        f.write("\n# uncommitted\n")
    (source / "templates" / "adws" / "adw_modules" / "extra.py").write_text("x = 1\n")
    run_shop(shop, source, "--coding-agent", "claude_code")
    assert shop_skill(shop) == want
    out = run_shop(shop, source, "--update").stdout
    assert shop_skill(shop) == want
    assert f"skill: {want}" in out and "+dirty" not in out


def test_a_template_the_commit_does_not_hold_stamps_dirty(shipped):
    source, shop, want = shipped
    run_shop(shop, source, "--coding-agent", "claude_code")
    with (shop / ".claude/skills/sssf/templates/adws/adw_modules/utils.py").open("a") as f:
        f.write("\n# not in the commit\n")
    run_shop(shop, source, "--update")
    assert shop_skill(shop) == want + "+dirty"


def test_a_template_missing_from_the_copy_stamps_dirty(shipped):
    source, shop, want = shipped
    run_shop(shop, source, "--coding-agent", "claude_code")
    (shop / ".claude/skills/sssf/templates/prompt_engineering/reviewer/user.md").unlink()
    run_shop(shop, source, "--update")
    assert shop_skill(shop) == want + "+dirty"


@pytest.mark.parametrize("victim, target", [
    ("adws/adw_modules/utils.py", "adws/adw_modules/rules.py"),
    ("adws/adw_modules/sssf_refuse.py", "adws/adw_modules/utils.py"),
    ("prompt_engineering/reviewer", "prompt_engineering/builder"),
])
def test_a_template_replaced_by_a_link_to_another_stamps_dirty(shipped, victim, target):
    import shutil
    source, shop, want = shipped
    run_shop(shop, source, "--coding-agent", "claude_code")
    templates = shop / ".claude/skills/sssf/templates"
    link = templates / victim
    if link.is_dir():
        shutil.rmtree(link)
    else:
        link.unlink()
    link.symlink_to((templates / target).resolve())
    run_shop(shop, source, "--update")
    assert shop_skill(shop) == want + "+dirty"


def test_a_copy_inside_the_repo_is_not_taken_for_the_source(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("SSSF_SOURCE", str(tmp_path / ".claude" / "skills" / "sssf"))
    install("--coding-agent", "claude_code")
    assert "skill" not in stamp()


def test_a_hand_run_without_a_source_keeps_saying_the_recorded_skill(repo, monkeypatch):
    record = stamp()
    record["skill"] = "abc1234"
    STAMP.write_text(json.dumps(record))
    monkeypatch.setenv("SSSF_SOURCE", str(repo / "nowhere"))
    out = install("--update").stdout
    assert "skill: abc1234 (as recorded" in out
    assert stamp()["skill"] == "abc1234"


def test_a_flagged_file_shows_the_skills_own_change(repo):
    # Stamped from quality.py as it was before 253e22e changed the template.
    rel = "templates/adws/adw_modules/quality.py"
    if subprocess.run(["git", "-C", str(SKILL), "cat-file", "-e", "253e22e"],
                      capture_output=True).returncode != 0:
        pytest.skip("the skill's git history isn't here: an installed repo's copy has none of the hub's commits")
    old = subprocess.run(["git", "-C", str(SKILL), "show", f"253e22e~1:./{rel}"],
                         capture_output=True, check=True).stdout
    customize_quality()
    record = stamp()
    record["files"][str(QUALITY)]["sha256"] = hashlib.sha256(old).hexdigest()
    STAMP.write_text(json.dumps(record))
    out = install("--update").stdout
    assert f"! {QUALITY}" in out
    line = next(l for l in out.splitlines() if "the skill's change" in l)
    command = line.split("to copy in: ")[1].split()
    diff = subprocess.run(command, capture_output=True, text=True, check=True).stdout
    assert 'verdict = ("not configured"' in diff


RETIRED = Path("adws/adw_retired.py")


def record_retired(path: Path, source: str | None = None) -> None:
    record = stamp()
    record["files"][str(path)] = {"source": source or str(path), "sha256": sha(path)}
    STAMP.write_text(json.dumps(record))


def test_update_removes_unchanged_retired_code(repo):
    RETIRED.write_text("old = 1\n")
    record_retired(RETIRED)
    out = install("--update").stdout
    assert not RETIRED.exists() and str(RETIRED) not in stamp()["files"]
    assert "removed: 1" in out and f"- {RETIRED}" in out


def test_update_keeps_changed_retired_code(repo):
    RETIRED.write_text("old = 1\n")
    record_retired(RETIRED)
    RETIRED.write_text("old = 2\n")
    out = install("--update").stdout
    assert RETIRED.exists() and "left in place" in out and f"- {RETIRED}" in out


def test_update_keeps_retired_non_code(repo):
    old = Path("adws/adw_data/prompt_engineering/old/user.md")
    old.parent.mkdir(parents=True)
    old.write_text("x\n")
    record_retired(old)
    install("--update")
    assert old.exists()


def test_update_unlinks_a_retired_link_not_its_target(repo, tmp_path_factory):
    target = tmp_path_factory.mktemp("outside") / "target.py"
    target.write_text("old = 1\n")
    RETIRED.symlink_to(target)
    record_retired(RETIRED)
    install("--update")
    assert not os.path.lexists(RETIRED) and target.read_text() == "old = 1\n"


def test_update_leaves_a_retired_link_to_a_folder(repo, tmp_path_factory):
    target = tmp_path_factory.mktemp("outside")
    RETIRED.symlink_to(target, target_is_directory=True)
    record = stamp()
    record["files"][str(RETIRED)] = {"source": str(RETIRED), "sha256": "0" * 64}
    STAMP.write_text(json.dumps(record))
    install("--update")
    assert RETIRED.is_symlink() and target.exists()


def test_update_never_deletes_through_a_traversal_key_or_a_linked_parent(repo, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    victim = outside / "x.py"
    victim.write_text("keep\n")
    git_config = Path(".git/config")
    git_config.parent.mkdir(exist_ok=True)
    git_config.write_text("[core]\n")
    (Path("adws/adw_modules") / "evil").symlink_to(outside, target_is_directory=True)
    record = stamp()
    for key, target in (("adws/adw_modules/../../.git/config", git_config),
                        (f"adws/adw_modules/{os.path.relpath(victim, Path.cwd() / 'adws/adw_modules')}", victim),
                        ("adws/adw_modules/evil/x.py", victim)):
        record["files"][key] = {"source": "adws/gone.py", "sha256": sha(target)}
    STAMP.write_text(json.dumps(record))
    install("--update")
    assert git_config.exists() and victim.exists()


def test_retire_unlinks_through_the_open_parent_not_a_re_resolved_path(repo, tmp_path_factory, monkeypatch):
    """A parent folder swapped for a link after the check must not redirect the unlink."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("sssf_install", SKILL / "scripts/install.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    outside = tmp_path_factory.mktemp("outside")
    victim = outside / "x.py"
    victim.write_text("keep\n")
    sub = Path("adws/adw_modules/sub")
    sub.mkdir()
    (sub / "x.py").write_text("keep\n")
    real_unlink = os.unlink

    def swap_then_unlink(name, *, dir_fd=None, **kw):
        sub.rename("adws/adw_modules/sub_moved")
        sub.symlink_to(outside, target_is_directory=True)
        return real_unlink(name, dir_fd=dir_fd, **kw)

    monkeypatch.setattr(mod.os, "unlink", swap_then_unlink)
    assert mod.retire(Path.cwd(), "adws/adw_modules/sub/x.py", sha(sub / "x.py")) == "removed"
    assert victim.exists() and not Path("adws/adw_modules/sub_moved/x.py").exists()


# ── a malformed stamp.json is refused before anything is written ─────────────

def run_update() -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SKILL / "scripts" / "install.py"), "--update"],
                          capture_output=True, text=True, check=False)


def snapshot(root: Path) -> dict:
    seen = {}
    for folder, dirs, names in os.walk(root, followlinks=False):
        for name in [*dirs, *names]:
            path = Path(folder) / name
            mode = path.lstat().st_mode
            if path.is_symlink():
                data = os.readlink(path)
            elif path.is_file():
                data = path.read_bytes()
            else:
                data = None
            seen[str(path)] = (mode, data)
    registry = Path(os.environ["SSSF_REGISTRY"])
    seen["registry"] = registry.read_bytes() if registry.exists() else None
    return seen


def assert_refused(result: subprocess.CompletedProcess, *keys: str) -> None:
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Traceback" not in result.stderr
    assert "git checkout -- adws/adw_sssf_config/stamp.json" in result.stderr
    assert "git log -- adws/adw_sssf_config/stamp.json" in result.stderr
    for key in keys:
        assert json.dumps(key) in result.stderr


def prime() -> None:
    """Make the cwd a repo where an unchecked update would copy, add and delete."""
    pretend_an_older_skill_stamped(REVIEWER)
    for path in Path("adws/adw_data/prompt_engineering").rglob("user.md"):
        if path != REVIEWER:
            path.unlink()
            break
    RETIRED.write_text("old = 1\n")
    record_retired(RETIRED)


@pytest.fixture
def primed(repo):
    """A repo where an unchecked update would copy, add and delete."""
    prime()
    return repo


@pytest.fixture
def plain_primed(tmp_path, monkeypatch):
    """The same, from a plain install that stamps the shipped sssf.config.yaml."""
    monkeypatch.chdir(tmp_path)
    install()
    prime()
    return tmp_path


GOOD = "a" * 64
GONE = "adws/zz_gone.py"
NUL_KEY = "adws/adw_modules/a\x00b.py"
SURROGATE_KEY = "adws/adw_modules/\ud800.py"
EXTRA_ROSTER = "adws/adw_sssf_config/sssf.config.x.yaml"

MALFORMED_RECORDS = [
    (NUL_KEY, {"source": "x", "sha256": GOOD}),
    (SURROGATE_KEY, {"source": "x", "sha256": GOOD}),
    (GONE, {"source": GONE}),
    (GONE, {"source": GONE, "sha256": "0" * 63}),
    (GONE, {"source": GONE, "sha256": "z" * 64}),
    (GONE, {"source": GONE, "sha256": "0" * 64 + "\n"}),
    (GONE, "x"),
    (GONE, []),
    (GONE, None),
    (GONE, 1),
    (GONE, {"sha256": "0" * 64}),
    (GONE, {"source": 1, "sha256": "0" * 64}),
    (str(AGENTS), "REMOVE_SHA256"),
    (str(CONFIG), {"source": "nope.yaml", "sha256": GOOD}),
    (str(CONFIG), {"source": "adws", "sha256": GOOD}),
    (str(CONFIG), {"source": "../../../etc/hostname", "sha256": GOOD}),
    (str(CONFIG), {"source": "sssf.config.yaml\x00", "sha256": GOOD}),
    (EXTRA_ROSTER, {"source": "adws/adw_modules/agents.py", "sha256": GOOD}),
]


@pytest.mark.parametrize("key,value", MALFORMED_RECORDS)
def test_a_malformed_record_is_refused_before_any_write(primed, key, value):
    record = stamp()
    if value == "REMOVE_SHA256":
        value = dict(record["files"][key])
        del value["sha256"]
    record["files"][key] = value
    STAMP.write_text(json.dumps(record))
    before = snapshot(primed)
    assert_refused(run_update(), key)
    assert snapshot(primed) == before


def test_every_bad_record_is_named_at_once(primed):
    record = stamp()
    record["files"][NUL_KEY] = {"source": "x", "sha256": GOOD}
    record["files"][GONE] = {"source": GONE}
    STAMP.write_text(json.dumps(record))
    before = snapshot(primed)
    assert_refused(run_update(), NUL_KEY, GONE)
    assert snapshot(primed) == before


def _folder() -> None:
    STAMP.unlink()
    STAMP.mkdir()


@pytest.mark.parametrize("raw", [
    b"{", b"\xff\xfe", b"[]", b"{}", b'{"files": []}', b"[" * 100000,
    b'{"files": {}, "skill": "\\ud800"}', b'{"files": {}, "skill": 1}', _folder,
])
def test_a_malformed_stamp_file_is_refused(primed, raw):
    if callable(raw):
        raw()
    else:
        STAMP.write_bytes(raw)
    before = snapshot(primed)
    assert_refused(run_update())
    assert snapshot(primed) == before


@pytest.mark.parametrize("args", [[], ["--coding-agent", "claude_code"], ["--chatgpt"], ["--container"]])
def test_a_stamp_from_every_install_shape_updates(tmp_path, monkeypatch, args):
    monkeypatch.chdir(tmp_path)
    install(*args)
    names = {"sssf.config.yaml": "pi", "sssf.config.claude_code.yaml": "claude_code",
             "sssf.config.chatgpt.yaml": "chatgpt"}
    own = stamp()["files"][str(CONFIG)]["source"]
    for source, name in names.items():
        if source != own:
            install("--add-roster", name)
    for _ in range(2):
        result = install("--update")
        assert "refusing" not in result.stderr
    assert "updated: 0" in result.stdout


def test_a_stamp_without_skill_and_with_an_extra_key_updates(repo):
    record = stamp()
    record.pop("skill", None)
    record["note"] = "x"
    STAMP.write_text(json.dumps(record, indent=2, sort_keys=True))
    install("--update")


# ── a stamp nested too deeply to save is refused, or saved; never a traceback ─

def write_nested(base: str, where: str, depth: int) -> None:
    """Write `base` with a `depth`-level array in it, by text substitution.

    The test process never parses or encodes the deep value: it would recurse here.
    """
    record = json.loads(base)
    if where == "top":
        record["note"] = "__DEEP__"
    else:
        record["files"][GONE] = {"source": GONE, "sha256": GOOD, "extra": "__DEEP__"}
    STAMP.write_text(json.dumps(record).replace('"__DEEP__"', "[" * depth + "]" * depth))


def unreadable_depth() -> int:
    for depth in (20_000, 200_000, 2_000_000):
        try:
            json.loads("[" * depth + "]" * depth)
        except RecursionError:
            return depth
    pytest.skip("this interpreter reads 2,000,000 levels")


def saved_deep(depth: int) -> bool:
    """Whether stamp.json holds a `depth`-level array. save_stamp indents it onto
    separate lines, so compare with whitespace removed; nothing is parsed."""
    return "[" * depth in "".join(STAMP.read_text().split())


def assert_refused_or_saved(result: subprocess.CompletedProcess, before: dict, depth: int) -> None:
    message = result.stdout + result.stderr
    if result.returncode == 1:
        assert_refused(result)
        assert "nested too deeply" in result.stderr, message
        assert snapshot(Path.cwd()) == before
    else:
        assert result.returncode == 0, message
        assert "Traceback" not in result.stderr and "refusing" not in result.stderr, message
        assert saved_deep(depth), message


@pytest.mark.parametrize("where", ["top", "record"])
@pytest.mark.parametrize("depth", [900, 990, 1200, 2000, 5000])
def test_a_deep_stamp_is_refused_before_any_write_or_saved(plain_primed, where, depth):
    base = STAMP.read_text()
    write_nested(base, where, depth)
    before = snapshot(plain_primed)
    assert_refused_or_saved(run_update(), before, depth)


@pytest.mark.parametrize("where", ["top", "record"])
def test_a_stamp_too_deep_to_read_is_refused_before_any_write(plain_primed, where):
    base = STAMP.read_text()
    write_nested(base, where, unreadable_depth())
    before = snapshot(plain_primed)
    result = run_update()
    assert_refused(result)
    assert "nested too deeply" in result.stderr
    assert snapshot(plain_primed) == before


@pytest.mark.parametrize("where", ["top", "record"])
def test_a_moderately_nested_stamp_updates(tmp_path, monkeypatch, where):
    monkeypatch.chdir(tmp_path)
    install()
    base = STAMP.read_text()
    write_nested(base, where, 100)
    for _ in range(2):
        result = run_update()
        assert result.returncode == 0, result.stdout + result.stderr
        assert "refusing" not in result.stderr and "Traceback" not in result.stderr
        assert saved_deep(100)


def test_whatever_read_stamp_accepts_saves(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("sssf_install", SKILL / "scripts/install.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.chdir(tmp_path)
    install()
    base = STAMP.read_text()
    root = Path.cwd()
    too_deep = ["stamp.json is nested too deeply"]

    hi = unreadable_depth()
    write_nested(base, "top", hi)
    assert mod.read_stamp(root)[1] == too_deep

    def accepted(depth: int) -> bool:
        write_nested(base, "top", depth)
        return mod.read_stamp(root)[1] == []

    lo = 1                      # accepted; the search keeps lo accepted and hi refused
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if accepted(mid):
            lo = mid
        else:
            hi = mid
    n = lo
    assert n >= 100

    def read_then_save(depth: int):
        write_nested(base, "top", depth)
        record, problems = mod.read_stamp(root)
        if not problems:
            mod.save_stamp(root, record)
        return problems

    assert read_then_save(n) == []
    assert read_then_save(n + 1) == too_deep


def test_read_stamp_has_one_try():
    import ast
    tree = ast.parse((SKILL / "scripts/install.py").read_text())
    func = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "read_stamp")
    assert sum(isinstance(n, ast.Try) for n in ast.walk(func)) == 1
    for call in (n for n in ast.walk(func) if isinstance(n, ast.Call)):
        name = getattr(call.func, "attr", getattr(call.func, "id", ""))
        assert name != "setrecursionlimit"


def test_the_skills_change_diffs_from_head_when_head_has_the_stamped_template(tmp_path):
    # A project's skill copy: the template arrived two updates ago, an unrelated
    # commit came after, and the update has just written the new template.
    import importlib.util
    spec = importlib.util.spec_from_file_location("sssf_install", SKILL / "scripts" / "install.py")
    installer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(installer)
    def git(*args: str) -> str:
        return subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t",
                               *args], capture_output=True, text=True, check=True).stdout.strip()
    git("init", "-q")
    template = tmp_path / "templates" / "quality.py"
    template.parent.mkdir()
    template.write_text("old\n")
    git("add", "-A")
    git("commit", "-q", "-m", "the template arrives")
    (tmp_path / "other").write_text("x\n")
    git("add", "-A")
    git("commit", "-q", "-m", "an update that left the template alone")
    base = hashlib.sha256(b"old\n").hexdigest()
    template.write_text("new\n")
    assert installer.skill_change(tmp_path, template, base) == "git diff HEAD -- templates/quality.py"
