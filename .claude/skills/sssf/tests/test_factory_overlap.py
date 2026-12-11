"""A path inside two fixed factory entries is unlocked only when `writes` names both.

`<data_dir>/prompt_engineering/` can sit inside `adws/`, `.claude/` or `.agents/`,
all fixed entries. Naming the outer folder must not unlock a prompt there, and a
path that reaches a fixed entry only by fold (another case, an 8.3 shape, a
trailing dot) is never unlocked. Configs come from the shipped rosters.

Run from the skill root:
    uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_factory_overlap.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SKILL = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SKILL / "templates" / "adws"))

from adw_modules import agents, permissions

ROSTERS = ["sssf.config.yaml", "sssf.config.claude_code.yaml", "sssf.config.chatgpt.yaml"]
HUB = SKILL.parents[2] / "adws" / "adw_sssf_config" / "sssf.config.yaml"
ONE_NAMED = [["**", ".agents/"], [".agents/"], [".agents/**"], ["**", ".agents/sssf/"]]
ROUND_ONE = [".agents/SSSF/prompt_engineering/reviewer/system.md",
             ".agents/sssf/Harness_Engineering/new.ts",
             ".agents/sssf/HARNES~1/new.ts",
             ".agents/sssf/harness_engineering./new.ts"]


def load(roster: str):
    return agents.load_config(str(SKILL / "templates" / roster))


def named(cfg, name: str):
    return next(a for a in cfg.agents if a.name == name)


def git(*args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def with_data_dir(cfg, data_dir):
    return cfg.model_copy(update={"defaults": cfg.defaults.model_copy(update={"data_dir": data_dir})})


def builder(cfg, writes):
    return named(cfg, "builder").model_copy(update={"writes": writes})


def _head_permitted(path, agent, cfg):
    """permitted() as it was on the head, before the overlap rule."""
    P = permissions
    if P._too_long(path):
        return False
    if any(P._matches(path, p) for p in P.always_writable(cfg)):
        return True
    writes = agent.writes or []
    exact_fixed = [p for p in P.factory_files(cfg) if P._matches(path, p) or P._matches(path + "/", p)]
    folded_fixed = [p for p in P.factory_files(cfg) if P._folds_to(path, p, bare=True)]
    if (exact_fixed or folded_fixed) and not any(
            P._matches(path, w) and P._names(w, g) for w in writes for g in exact_fixed):
        return False
    exact = [p for p in cfg.defaults.protected_files if P._matches(path, p)]
    folded = [p for p in cfg.defaults.protected_files if P._folds_to(path, p)]
    if exact or folded:
        return any(P._matches(path, w) and P._names(w, g) for w in writes for g in exact)
    if any(P._matches(path, w) for w in writes):
        return True
    return agent.writes is None


@pytest.mark.parametrize("roster", ROSTERS)
@pytest.mark.parametrize("data_dir", [".agents/sssf", ".agents", ".agents/", "./.agents/sssf"])
@pytest.mark.parametrize("writes", ONE_NAMED)
def test_naming_one_overlapping_entry_does_not_unlock_the_other(roster, data_dir, writes):
    # The 6 parameters with data_dir `.agents` or `.agents/` and
    # ["**", ".agents/sssf/"] were refused before the change too.
    cfg = with_data_dir(load(roster), data_dir)
    agent = builder(cfg, writes)
    data = permissions._clean(data_dir)
    assert not permissions.permitted(f"{data}/prompt_engineering/reviewer/system.md", agent, cfg)
    assert not permissions.permitted(f"{data}/harness_engineering/new.ts", agent, cfg)
    assert permissions.permitted(f"{data}/sessions/abc/x.md", agent, cfg)


@pytest.mark.parametrize("roster", ROSTERS)
@pytest.mark.parametrize("writes", ONE_NAMED + [
    ["**", ".agents/", ".agents/sssf/prompt_engineering/"],
    ["**", ".agents/", ".agents/sssf/harness_engineering/"]])
@pytest.mark.parametrize("path", ROUND_ONE)
def test_another_spelling_of_the_inner_folder_is_refused(roster, writes, path):
    cfg = with_data_dir(load(roster), ".agents/sssf")
    assert not permissions.permitted(path, builder(cfg, writes), cfg)


@pytest.mark.parametrize("roster", ROSTERS)
def test_the_older_overlaps_are_closed(roster):
    cfg = load(roster)
    agent = builder(cfg, ["**", "adws/"])
    assert not permissions.permitted("adws/adw_data/prompt_engineering/reviewer/system.md", agent, cfg)
    assert not permissions.permitted("adws/adw_data/harness_engineering/new.ts", agent, cfg)
    cfg = with_data_dir(cfg, ".claude/sssf")
    agent = builder(cfg, ["**", ".claude/"])
    assert not permissions.permitted(".claude/sssf/prompt_engineering/reviewer/system.md", agent, cfg)


@pytest.mark.parametrize("roster", ROSTERS)
def test_naming_both_entries_unlocks(roster):
    cfg = with_data_dir(load(roster), ".agents/sssf")
    both = builder(cfg, ["**", ".agents/", ".agents/sssf/prompt_engineering/"])
    assert permissions.permitted(".agents/sssf/prompt_engineering/reviewer/system.md", both, cfg)
    inner = builder(cfg, ["**", ".agents/sssf/prompt_engineering/"])
    assert permissions.permitted(".agents/sssf/prompt_engineering/reviewer/system.md", inner, cfg)
    assert not permissions.permitted(".agents/sssf/harness_engineering/new.ts", inner, cfg)
    assert not permissions.permitted(".agents/hooks.json", inner, cfg)
    cfg = load(roster)
    both = builder(cfg, ["**", "adws/", "adws/adw_data/prompt_engineering/"])
    assert permissions.permitted("adws/adw_data/prompt_engineering/reviewer/system.md", both, cfg)
    only = builder(cfg, ["adws/adw_data/prompt_engineering/"])
    assert permissions.permitted("adws/adw_data/prompt_engineering/reviewer/system.md", only, cfg)


@pytest.mark.parametrize("roster", ROSTERS)
def test_a_folder_entry_still_unlocks_its_whole_folder(roster):
    cfg = load(roster)
    for writes in (["**", ".agents/"], [".agents/**"]):
        agent = builder(cfg, writes)
        for path in (".agents/hooks.json", ".agents/skills/x/SKILL.md"):
            assert permissions.permitted(path, agent, cfg), (writes, path)
    agent = builder(cfg, ["**", ".claude/"])
    assert permissions.permitted(".claude/settings.json", agent, cfg)


def test_a_fold_only_match_stays_refused():
    cfg = load(ROSTERS[0])
    for writes in (["**", ".agents/"], [".AGENTS/"]):
        agent = builder(cfg, writes)
        for path in (".AGENTS/hooks.json", "AGENTS~1/hooks.json"):
            assert not permissions.permitted(path, agent, cfg), (writes, path)
    assert not permissions.permitted("JUSTFILE", builder(cfg, ["justfile"]), cfg)


@pytest.mark.parametrize("roster", ROSTERS)
@pytest.mark.parametrize("data_dir, own", [(".AGENTS/sssf", ".agents/"), ("Adws/adw_data", "adws/"),
                                           (".Claude/sssf", ".claude/")])
@pytest.mark.parametrize("with_own", [False, True])
def test_a_fold_only_reach_cannot_be_unlocked(roster, data_dir, own, with_own):
    """The accepted false positive: it fails closed. config.md tells the engineer
    to spell data_dir in its folder's own case."""
    cfg = with_data_dir(load(roster), data_dir)
    writes = ["**", f"{data_dir}/prompt_engineering/"] + ([own] if with_own else [])
    agent = builder(cfg, writes)
    assert not permissions.permitted(f"{data_dir}/prompt_engineering/reviewer/system.md", agent, cfg)
    assert permissions.permitted(f"{data_dir}/sessions/abc/x.md", agent, cfg)


@pytest.mark.parametrize("roster", ROSTERS)
def test_a_fold_only_reach_under_a_correct_data_dir_is_refused(roster):
    """The accepted false positive, under the default data_dir."""
    cfg = load(roster)
    agent = builder(cfg, ["**", "adws/"])
    for path in ("adws/ADW_DATA/prompt_engineering/x.md", "adws/adw_data/ab~1/x.py",
                 "adws/adw_data/harness_engineering./x.ts"):
        assert not permissions.permitted(path, agent, cfg), path
    assert permissions.permitted("adws/adw_data/notes.md", agent, cfg)


def test_a_below_root_agents_folder_is_not_protected():
    cfg = load(ROSTERS[0])
    assert permissions.permitted("src/.agents/hooks.json", builder(cfg, ["**"]), cfg)


# ── through snapshot and enforce ──

@pytest.fixture(params=ROSTERS)
def tree(request, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    git("init", "-qb", "main")
    (tmp_path / ".gitignore").write_text(".agents/sssf/sessions/\n")
    for rel in (".agents/sssf/prompt_engineering/reviewer/system.md", "src/app.py"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("committed\n")
    git("add", "-A")
    git("commit", "-qm", "base")
    cfg = with_data_dir(load(request.param), ".agents/sssf")
    return SimpleNamespace(cfg=cfg, repo_root=tmp_path)


def _agent(tree):
    return builder(tree.cfg, ["**", ".agents/"])


def _breach(tree, before):
    with pytest.raises(permissions.PermissionBreach) as breach:
        permissions.enforce(tree, None, _agent(tree), before)
    return str(breach.value)


def test_an_overlapping_prompt_edit_is_rolled_back(tree):
    path = ".agents/sssf/prompt_engineering/reviewer/system.md"
    before = permissions.snapshot(tree)
    (tree.repo_root / path).write_text("hijacked\n")
    assert path in _breach(tree, before)
    assert (tree.repo_root / path).read_text() == "committed\n"


def test_a_new_overlapping_extension_is_deleted(tree):
    path = ".agents/sssf/harness_engineering/new.ts"
    before = permissions.snapshot(tree)
    (tree.repo_root / path).parent.mkdir(parents=True)
    (tree.repo_root / path).write_text("new\n")
    assert path in _breach(tree, before)
    assert not (tree.repo_root / path).exists()


@pytest.mark.parametrize("path", ROUND_ONE)
def test_a_new_file_in_another_spelling_is_deleted(tree, path):
    before = permissions.snapshot(tree)
    (tree.repo_root / path).parent.mkdir(parents=True, exist_ok=True)
    (tree.repo_root / path).write_text("new\n")
    assert path in _breach(tree, before)
    assert not (tree.repo_root / path).exists()


def test_an_edit_in_another_spelling_is_rolled_back(tree):
    path = ".agents/SSSF/prompt_engineering/reviewer/system.md"
    (tree.repo_root / path).parent.mkdir(parents=True)
    (tree.repo_root / path).write_text("committed\n")
    git("add", "-A")
    git("commit", "-qm", "spelling")
    before = permissions.snapshot(tree)
    (tree.repo_root / path).write_text("hijacked\n")
    assert path in _breach(tree, before)
    assert (tree.repo_root / path).read_text() == "committed\n"


def test_ordinary_work_is_kept(tree):
    before = permissions.snapshot(tree)
    (tree.repo_root / "src/app.py").write_text("edited\n")
    permissions.enforce(tree, None, _agent(tree), before)
    assert (tree.repo_root / "src/app.py").read_text() == "edited\n"


# ── the head's verdicts ──

def _samples(entries, extra=()):
    out = list(extra) + ["src/app.py", "README.md", "docs/a.md", "specs/new.md"]
    for entry in entries:
        s = entry.replace("**", "a/b").replace("*", "x").replace("?", "y")
        out += [s, s.rstrip("/"), s.upper()]
        if s.endswith("/"):
            out += [s + "x.md", s + "sub/x.py"]
    return list(dict.fromkeys(out))


def _rosters_with_hub():
    for roster in ["hub", *ROSTERS]:
        yield roster


def _load_any(roster):
    if roster == "hub":
        if not HUB.is_file():
            pytest.skip("no hub roster beside the skill")
        return agents.load_config(str(HUB))
    return load(roster)


@pytest.mark.parametrize("roster", list(_rosters_with_hub()))
def test_every_shipped_agent_gets_the_heads_verdict(roster):
    cfg = _load_any(roster)
    for agent in cfg.agents:
        entries = (agent.writes or []) + permissions.factory_files(cfg) + list(cfg.defaults.protected_files)
        for p in _samples(entries):
            assert permissions.permitted(p, agent, cfg) == _head_permitted(p, agent, cfg), (
                roster, agent.name, p)


@pytest.mark.parametrize("roster", ROSTERS)
@pytest.mark.parametrize("data_dir", ["adws/adw_data", ".agents/sssf", ".claude/sssf", ".pi/sssf", "data"])
@pytest.mark.parametrize("writes", [None, ["**"], ["**", ".agents/"], ["**", "adws/"], ["**", ".claude/"],
                                    ["**", ".agents/", ".agents/sssf/prompt_engineering/"]])
def test_the_new_rule_only_refuses_and_only_where_it_says(roster, data_dir, writes):
    P = permissions
    cfg = with_data_dir(load(roster), data_dir)
    agent = builder(cfg, writes)
    extra = [f"{data_dir}/prompt_engineering/x.md", f"{data_dir}/harness_engineering/x.ts",
             f"{data_dir}/ab~1/x.py", f"{data_dir}/notes.md", *ROUND_ONE]
    entries = (writes or []) + P.factory_files(cfg) + list(cfg.defaults.protected_files)
    for p in _samples(entries, extra):
        new, old = P.permitted(p, agent, cfg), _head_permitted(p, agent, cfg)
        msg = (roster, data_dir, writes, p)
        assert not (new and not old), msg
        if new != old:
            exact = [e for e in P.factory_files(cfg) if P._matches(p, e) or P._matches(p + "/", e)]
            folded_only = [e for e in P.factory_files(cfg)
                           if P._folds_to(p, e, bare=True) and e not in exact]
            assert len(exact) >= 2 or folded_only, msg
