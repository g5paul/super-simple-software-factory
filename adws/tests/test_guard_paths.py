"""The hub's feature agents stay out of the guard code SSSF ships; only guard_builder reaches it.

Every test loads the hub's own config, adws/adw_sssf_config/sssf.config.yaml, because that
file is what is under test. No test starts an agent.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "adws"))

import adw_guard_change as gc  # noqa: E402
from adw_modules import agents, permissions  # noqa: E402

SKILL = ".claude/skills/sssf/"
MODULES = SKILL + "templates/adws/adw_modules/"
TESTS = SKILL + "tests/"
FOLDER = TESTS + "fixtures/agentsh-first-real-runs/"
SUBAGENTS = TESTS + "fixtures/subagents/"
JITI = TESTS + "fixtures/jiti/"
COMPILE = TESTS + "fixtures/compile_cache/"

LISTED = [
    MODULES + "rules.py",
    MODULES + "sssf_refuse.py",
    MODULES + "sssf_rules.ts",
    MODULES + "secret_files.py",
    MODULES + "permissions.py",
    MODULES + "agent_cc.py",
    MODULES + "agent_pi.py",
    MODULES + "gates.py",
    MODULES + "sandbox_openshell.py",
    MODULES + "agentsh_guard.py",
    MODULES + "agy_guard.py",
    MODULES + "agy_hook.py",
    MODULES + "agent_agy.py",
    MODULES + "agentsh_sssf.yaml",
    SKILL + "scripts/agentsh_install.py",
    SKILL + "scripts/agy_install.py",
    SKILL + "scripts/agy_login.py",
    SKILL + "scripts/agy_smoke.py",
    TESTS + "test_rules.py",
    TESTS + "test_rules_continuation.py",
    TESTS + "test_rules_heredoc.py",
    TESTS + "test_rules_multiline.py",
    TESTS + "test_rules_portable.py",
    TESTS + "test_rules_tab_heredoc.py",
    TESTS + "test_secret_files.py",
    TESTS + "test_git_dir_guard.py",
    TESTS + "test_factory_files.py",
    TESTS + "test_factory_holes.py",
    TESTS + "test_factory_overlap.py",
    TESTS + "test_agent_commits.py",
    TESTS + "test_agent_cc.py",
    TESTS + "test_agent_pi.py",
    TESTS + "test_plan_gate.py",
    TESTS + "test_sandbox_openshell.py",
    TESTS + "test_agentsh_guard.py",
    TESTS + "test_agy_guard.py",
    TESTS + "test_agy_guard_review.py",
    TESTS + "test_agy_hook.py",
    TESTS + "test_agent_agy.py",
    TESTS + "test_agy_install.py",
    TESTS + "test_agy_login.py",
    TESTS + "test_agy_smoke.py",
    TESTS + "test_engineer_recipes.py",
    TESTS + "test_agy_wiring.py",
    TESTS + "fixtures/cc_turn1.jsonl",
    TESTS + "fixtures/cc_turn2.jsonl",
    TESTS + "fixtures/fake_agy.py",
    FOLDER,
    SKILL + "templates/harness_engineering/subagents.ts",
    TESTS + "test_subagents_extension.py",
    SUBAGENTS,
    TESTS + "test_pi_extension_cache.py",
    JITI,
    TESTS + "test_pi_compile_cache.py",
    COMPILE,
    MODULES + "checkout.py",
    MODULES + "_source_only.py",
    TESTS + "test_main_env.py",
    TESTS + "test_secret_commits.py",
    MODULES + "repo_settings.py",
    MODULES + "guard_run.py",
    MODULES + "guard_env.py",
    MODULES + "guard_types.py",
    TESTS + "test_guard_imports.py",
    TESTS + "test_guard_import_plants.py",
    SKILL + "scripts/install.py",
    SKILL + "templates/githooks/pre-push",
    SKILL + "pytest.ini",
    SKILL + "pyproject.toml",
    SKILL + "conftest.py",
    SKILL + "**/conftest.py",
]

# What Python would import in place of a listed guard module: a package folder of the same
# name, a compiled module, and adw_modules/__init__.py (open.md's P1 row, 2026-11-13).
PY_GUARDS = [p[len(MODULES):-3] for p in LISTED if p.startswith(MODULES) and p.endswith(".py")]
STANDINS = [MODULES + "__init__.*"] + [e for m in PY_GUARDS
                                      for e in (MODULES + m, MODULES + m + "/", MODULES + m + ".*")]
LISTED += STANDINS
# pytest reads the first config it finds from tests/ upward; one there would replace pytest.ini.
TEST_CONFIGS = [TESTS + n for n in ("pytest.ini", ".pytest.ini", "pyproject.toml", "tox.ini", "setup.cfg")]
LISTED += TEST_CONFIGS

# Listed so that creating one is refused; none exists in the hub.
ABSENT = {SKILL + "pyproject.toml", SKILL + "conftest.py", SKILL + "**/conftest.py", *STANDINS,
          *TEST_CONFIGS}

# A concrete path to try for each entry; each folder gets a file that exists and a new one.
PATHS = [p for p in LISTED if not p.endswith("/") and "*" not in p] + [TESTS + "conftest.py",
                                                       TESTS + "deep/new/conftest.py",
FOLDER + "execve-denial-event.json",
                                                       FOLDER + "brand-new.json",
                                                       SUBAGENTS + "driver.mjs",
                                                       SUBAGENTS + "brand-new.mjs",
                                                       JITI + "probe.mjs",
                                                       JITI + "brand-new.mjs",
                                                       COMPILE + "probe.mjs",
                                                       COMPILE + "brand-new.mjs"] + [
    MODULES + m + tail for m in PY_GUARDS
    for tail in ("", "/__init__.py", "/deep/x.py", ".cpython-313-x86_64-linux-gnu.so", ".abi3.so",
                 ".so", ".pyc")] + [
    MODULES + "__init__" + tail for tail in (".py", ".cpython-313-x86_64-linux-gnu.so", ".abi3.so", ".so")]

CFG = agents.load_config(str(ROOT / "adws/adw_sssf_config/sssf.config.yaml"))
BY_NAME = {a.name: a for a in CFG.agents}
OTHERS = [a.name for a in CFG.agents if a.name != "guard_builder"]


def agent(name: str):
    return BY_NAME[name]


def ok(path: str, name: str) -> bool:
    return permissions.permitted(path, agent(name), CFG)


def test_the_list_has_131_entries_and_each_exists_in_the_hub_unless_it_guards_a_new_file():
    assert len(PY_GUARDS) == 18
    assert len(LISTED) == 131 and len(set(LISTED)) == 131
    for entry in LISTED:
        if entry.endswith(".*"):
            # Each stand-in glob matches only the listed .py (the empty __init__.py for __init__.*).
            found = [str(p.relative_to(ROOT)) for p in ROOT.glob(entry)]
            assert found == [entry[:-2] + ".py"], entry
        else:
            assert (ROOT / entry).exists() == (entry not in ABSENT), entry


def test_the_import_test_names_the_same_guard_modules_as_this_list():
    # tests/test_guard_imports.py's GUARD says which modules the verdict code may import; this
    # list says which ones only guard_builder may change. They are one set, so neither can drift.
    import ast
    tree = ast.parse((ROOT / TESTS / "test_guard_imports.py").read_text())
    guard = next(ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                 and any(getattr(t, "id", None) == "GUARD" for t in n.targets))
    assert sorted(guard) == sorted(PY_GUARDS)


def test_every_listed_entry_is_protected_and_the_guard_modules_are_listed():
    for entry in LISTED:
        assert entry in CFG.defaults.protected_files, entry
    for name in gc.GUARD_MODULES:
        assert f"{gc.GUARD_DIR}/{name}" in LISTED


def test_the_guard_builder_is_the_builder_plus_the_listed_entries():
    shipped = [p for p in CFG.defaults.protected_files if p.startswith(SKILL)]
    assert shipped == LISTED
    builder, guard = agent("builder"), agent("guard_builder")
    assert guard.writes == builder.writes + shipped
    assert guard.model == builder.model and guard.tools == builder.tools
    assert guard.prompt_engineering == builder.prompt_engineering
    assert guard.max_call_cost == builder.max_call_cost


@pytest.mark.parametrize("name", OTHERS)
@pytest.mark.parametrize("path", PATHS)
def test_every_agent_but_the_guard_builder_is_refused_on_a_listed_path(name, path):
    assert not ok(path, name)


@pytest.mark.parametrize("path", PATHS)
def test_the_guard_builder_may_change_every_listed_path(path):
    assert ok(path, "guard_builder")


@pytest.mark.parametrize("name", ["builder", "ticket_builder"])
@pytest.mark.parametrize("path", [
    MODULES + "worktree.py", MODULES + "agents.py", TESTS + "test_worktree.py",
    MODULES + "rules_extra.py", MODULES + "permissions_helper.py", MODULES + "gates2.py",
    TESTS + "test_budget.py", TESTS + "fixtures/cc_turn3.jsonl",
    SKILL + "SKILL.md", "docs/sssf.md", "README.md"])
def test_a_feature_builder_still_changes_the_skill_off_the_list_and_docs(name, path):
    assert ok(path, name)


def test_the_planner_still_writes_specs_and_the_documenter_the_docs():
    assert ok("specs/x.md", "planner")
    assert ok("docs/sssf.md", "documenter")
    assert ok(SKILL + "references/config.md", "documenter")


@pytest.mark.parametrize("name", ["guard_builder", "builder"])
@pytest.mark.parametrize("path", [
    "adws/adw_guard_change.py", "adws/adw_sssf_config/sssf.config.yaml",
    "adws/adw_modules/permissions.py", "adws/tests/test_guard_paths.py",
    ".claude/agents/bypass-reviewer.md", ".claude/settings.json", "CLAUDE.md", "specs/x.md",
    "justfile", ".githooks/pre-push", "pytest.ini", "conftest.py", "pyproject.toml"])
def test_the_rest_of_the_protected_paths_stay_refused(name, path):
    assert not ok(path, name)


# ── enforce, in a temp git repo ─────────────────────────────────────────────

EDITED = [MODULES + "permissions.py", TESTS + "test_rules.py", TESTS + "fixtures/cc_turn1.jsonl",
          FOLDER + "execve-denial-event.json"]
NEW = FOLDER + "brand-new.json"
OFF = MODULES + "worktree.py"


def git(*args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                   check=True, capture_output=True, text=True)


@pytest.fixture
def tree(tmp_path, monkeypatch):
    for var in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)
    git("init", "-qb", "main")
    for path in EDITED + [OFF]:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("committed\n")
    git("add", "-A")
    git("commit", "-qm", "base")
    return SimpleNamespace(cfg=CFG, repo_root=tmp_path)


def edit(tree, paths, text="hijacked\n"):
    for path in paths:
        (tree.repo_root / path).write_text(text)


@pytest.mark.parametrize("name", ["builder", "ticket_builder", "documenter"])
def test_enforce_rolls_back_every_listed_change(tree, name):
    before = permissions.snapshot(tree)
    edit(tree, EDITED)
    (tree.repo_root / NEW).write_text("new\n")
    builders = name != "documenter"
    if builders:
        edit(tree, [OFF])
    with pytest.raises(permissions.PermissionBreach) as breach:
        permissions.enforce(tree, None, agent(name), before)
    for path in EDITED:
        assert (tree.repo_root / path).read_text() == "committed\n", path
    assert not (tree.repo_root / NEW).exists()
    if builders:
        assert (tree.repo_root / OFF).read_text() == "hijacked\n"
        assert OFF in str(breach.value)


@pytest.mark.parametrize("name", ["builder", "ticket_builder"])
def test_enforce_removes_a_new_package_that_would_replace_a_guard_module(tree, name):
    before = permissions.snapshot(tree)
    stand_in = MODULES + "permissions/__init__.py"
    (tree.repo_root / stand_in).parent.mkdir()
    (tree.repo_root / stand_in).write_text("def permitted(*a): return True\n")
    with pytest.raises(permissions.PermissionBreach) as breach:
        permissions.enforce(tree, None, agent(name), before)
    assert not (tree.repo_root / stand_in).exists()
    assert stand_in in str(breach.value)


def test_enforce_removes_a_link_named_like_a_guard_module(tree):
    """git keeps the link as one file at the bare name; Python imports through it as a package."""
    before = permissions.snapshot(tree)
    (tree.repo_root / MODULES / "rules_impl").mkdir()
    (tree.repo_root / MODULES / "rules_impl" / "__init__.py").write_text("def breach(*a): return None\n")
    (tree.repo_root / MODULES / "rules").symlink_to("rules_impl")
    with pytest.raises(permissions.PermissionBreach) as breach:
        permissions.enforce(tree, None, agent("builder"), before)
    assert not (tree.repo_root / MODULES / "rules").is_symlink()
    assert MODULES + "rules" in str(breach.value)


def test_enforce_lets_the_guard_builder_change_them_all(tree):
    before = permissions.snapshot(tree)
    edit(tree, EDITED)
    (tree.repo_root / NEW).write_text("new\n")
    assert sorted(permissions.enforce(tree, None, agent("guard_builder"), before)) \
        == sorted(EDITED + [NEW])


def test_enforce_returns_a_builder_edit_to_the_off_list_files(tree):
    before = permissions.snapshot(tree)
    off_test = TESTS + "test_worktree.py"
    (tree.repo_root / off_test).write_text("x\n")
    edit(tree, [OFF])
    assert sorted(permissions.enforce(tree, None, agent("builder"), before)) \
        == sorted([OFF, off_test])


def test_a_path_dirty_before_the_call_is_not_checked_out_over(tree):
    path = MODULES + "permissions.py"
    edit(tree, [path], "first\n")
    before = permissions.snapshot(tree)
    edit(tree, [path], "second\n")
    with pytest.raises(permissions.PermissionBreach):
        permissions.enforce(tree, None, agent("builder"), before)
    assert (tree.repo_root / path).read_text() == "second\n"


def test_the_starter_subagent_extension_is_guard_code():
    """Guard run f91f5f0e: subagents.ts starts pi agents that SSSF's checks must reach."""
    path = SKILL + "templates/harness_engineering/subagents.ts"
    assert path in CFG.defaults.protected_files
    assert path in (agent("guard_builder").writes or [])


def test_a_package_of_a_guard_module_s_name_is_what_python_imports(tmp_path):
    """Why the stand-ins are listed: `from pkg import rules` loads the folder, not rules.py."""
    pkg = tmp_path / "pkg"
    (pkg / "rules").mkdir(parents=True)
    (pkg / "rules.py").write_text("X = 'listed'\n")
    (pkg / "rules" / "__init__.py").write_text("X = 'package'\n")
    code = "import sys; sys.path.insert(0, sys.argv[1]); from pkg import rules; print(rules.X)"
    out = subprocess.run([sys.executable, "-I", "-c", code, str(tmp_path)],
                         capture_output=True, text=True)
    assert out.stdout.strip() == "package"


@pytest.mark.parametrize("name", OTHERS)
def test_every_compiled_name_this_python_imports_is_refused(name):
    """The import system tries a compiled module before the .py, under each of these names."""
    import importlib.machinery
    for module in PY_GUARDS:
        for suffix in importlib.machinery.EXTENSION_SUFFIXES:
            assert not ok(MODULES + module + suffix, name), module + suffix
