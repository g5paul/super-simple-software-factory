"""Tests for tools/hub_bundle.py.

Run: uv run --with pytest pytest tools/tests -q -p no:cacheprovider
"""

import itertools
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "hub_bundle.py"
YAML = "merge: any\nsandbox: none\nlocal_guard: agentsh\n"
GUIDE_MD = "# Moving\n\nSome **text**.\n\n| A | B |\n|---|---|\n| 1 | `x` |\n\n```\nrun this\n```\n"


@pytest.fixture
def env(tmp_path):
    e = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    home = tmp_path / "home"
    home.mkdir()
    proc = tmp_path / "proc"
    proc.mkdir()
    e.update(
        HOME=str(home), GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_NOSYSTEM="1",
        GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.com",
        GIT_COMMITTER_NAME="T", GIT_COMMITTER_EMAIL="t@example.com",
        HUB_BUNDLE_PROC=str(proc),
    )
    return e


class Ctx:
    def __init__(self, tmp_path, env):
        self.tmp, self.env = tmp_path, env
        self.bundles = tmp_path / "bundles"
        self.bundles.mkdir()
        self.root = tmp_path / "root"
        self.root.mkdir()
        self.clock = itertools.count(1)

    def run_root(self, repo, machine, *args, now=None):
        """Run with the settings file under HOME (machine and root) and only --repo."""
        cfg = Path(self.env["HOME"]) / ".config" / "sssf"
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "bundle.json").write_text(json.dumps({"machine": machine, "root": str(self.root)}))
        e = dict(self.env)
        e["HUB_BUNDLE_NOW"] = now or f"20261214T2000{next(self.clock):02d}Z"
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), args[0], "--repo", str(repo), *args[1:]],
            capture_output=True, text=True, env=e,
        )

    def named_repo(self, name):
        d = self.tmp / "named" / name
        d.mkdir(parents=True)
        self.git(d, "init", "-q", "-b", "main")
        self.commit(d, "a", "a")
        return d

    def git(self, repo, *args, check=True):
        r = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, env=self.env)
        if check:
            assert r.returncode == 0, r.stderr
        return r.stdout.strip()

    def commit(self, repo, rel="f.txt", text=None, msg="c"):
        p = Path(repo) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(text, bytes):
            p.write_bytes(text)
        else:
            p.write_text(text if text is not None else os.urandom(4).hex())
        self.git(repo, "add", rel)
        self.git(repo, "commit", "-qm", msg)

    def repos(self, hub=False):
        o = self.tmp / "origin"
        o.mkdir()
        self.git(o, "init", "-q", "-b", "main")
        self.commit(o, "README", "hi", "init")
        if hub:
            self.commit(o, "adws/adw_guard_change.py", "x")
            self.commit(o, ".claude/skills/sssf/.keep", "")
            self.commit(o, "adws/adw_sssf_config/repo.yaml", YAML)
            self.commit(o, ".gitignore", "adws/adw_data/\n")
            self.commit(o, "docs/moving-machines.md", GUIDE_MD)
        out = {}
        for m in ("pc", "mac"):
            subprocess.run(["git", "clone", "-q", str(o), str(self.tmp / m)], check=True, env=self.env)
            out[m] = self.tmp / m
        return out["pc"], out["mac"]

    def run(self, repo, machine, *args, now=None, extra_env=None):
        e = dict(self.env)
        e["HUB_BUNDLE_NOW"] = now or f"20261214T2000{next(self.clock):02d}Z"
        e.update(extra_env or {})
        return subprocess.run(
            [sys.executable, "-I", str(SCRIPT), args[0], "--repo", str(repo), "--machine", machine,
             "--dir", str(self.bundles), *args[1:]],
            capture_output=True, text=True, env=e,
        )

    def files(self):
        return sorted(p.name for p in self.bundles.iterdir())


def text(r):
    return r.stdout + r.stderr


@pytest.fixture
def ctx(tmp_path, env):
    return Ctx(tmp_path, env)


def merge_cmd(ctx, repo, r):
    m = re.search(r"^(git merge --no-ff -m '[^']+' \S+)$", r.stdout, re.M)
    assert m, r.stdout
    import shlex
    argv = shlex.split(m.group(1))
    return ctx.git(repo, *argv[1:])


def snapshot(ctx, repo):
    s = [ctx.git(repo, "for-each-ref", "refs/heads", "refs/tags"), ctx.git(repo, "rev-parse", "HEAD"),
         ctx.git(repo, "symbolic-ref", "HEAD"), ctx.git(repo, "status", "--porcelain"),
         (repo / ".git" / "index").read_bytes()]
    for p in sorted(repo.rglob("*")):
        if ".git" not in p.relative_to(repo).parts and p.is_file():
            s.append((str(p), p.read_bytes()))
    return s


def test_round_trip(ctx):
    pc, mac = ctx.repos()
    ctx.commit(pc, "a.txt", "a", "pc work")
    ctx.git(pc, "branch", "keep/x")
    ctx.git(pc, "checkout", "-q", "keep/x")
    ctx.commit(pc, "k.txt", "k", "keep commit")
    ctx.git(pc, "checkout", "-q", "-b", "sssf/abc123")
    ctx.commit(pc, "s.txt", "s", "sssf commit")
    ctx.git(pc, "checkout", "-q", "main")
    r = ctx.run(pc, "pc", "make", "--name", "h")
    assert r.returncode == 0, text(r)
    b = ctx.files()[0]
    assert "sssf/" not in ctx.git(pc, "bundle", "list-heads", str(ctx.bundles / b))
    r = ctx.run(mac, "mac", "receive", "--name", "h")
    assert r.returncode == 0, text(r)
    assert "pc work" in r.stdout and "git branch keep/x pc/keep/x" in r.stdout and b in r.stdout
    assert ctx.git(mac, "rev-parse", "pc/main")
    assert ctx.git(mac, "rev-parse", "pc/keep/x")
    assert ctx.git(mac, "for-each-ref", "refs/remotes/pc/sssf") == ""
    merge_cmd(ctx, mac, r)
    ctx.git(mac, "branch", "keep/x", "pc/keep/x")
    ctx.commit(mac, "m.txt", "m", "mac work")
    ctx.git(mac, "checkout", "-q", "keep/x")
    ctx.commit(mac, "k2.txt", "k2", "mac keep")
    ctx.git(mac, "checkout", "-q", "main")
    r = ctx.run(mac, "mac", "make", "--name", "h")
    assert r.returncode == 0, text(r)
    r = ctx.run(pc, "pc", "receive", "--name", "h")
    assert r.returncode == 0, text(r)
    assert "git branch -f keep/x mac/keep/x" in r.stdout
    merge_cmd(ctx, pc, r)
    assert ctx.git(pc, "merge-base", "--is-ancestor", "mac/main", "main", check=False) == ""
    assert (pc / "m.txt").exists()
    mac_bundle = [f for f in ctx.files() if "-mac-" in f][0]
    assert "sssf/" not in ctx.git(pc, "bundle", "list-heads", str(ctx.bundles / mac_bundle))


def test_refuses_during_run(ctx):
    pc, _ = ctx.repos(hub=True)
    proc = Path(ctx.env["HUB_BUNDLE_PROC"])
    (proc / "4242").mkdir()
    (proc / "4242" / "cmdline").write_bytes(b"python3\0adws/adw_plan_build.py\0x\0")
    (proc / "4242" / "cwd").symlink_to(pc)
    r = ctx.run(pc, "pc", "make", "--name", "h")
    assert r.returncode == 1
    assert "4242" in text(r) and "adw_plan_build.py" in text(r)
    assert ctx.files() == []
    (proc / "4242" / "cwd").unlink()
    (proc / "4242" / "cwd").symlink_to(ctx.tmp)
    r = ctx.run(pc, "pc", "make", "--name", "h")
    assert r.returncode == 0, text(r)


def test_refuses_dirty_worktree(ctx):
    pc, _ = ctx.repos(hub=True)
    wt = pc / "adws" / "adw_data" / "worktrees" / "r1"
    ctx.git(pc, "worktree", "add", "-q", str(wt), "-b", "sssf/r1")
    (wt / "new.txt").write_text("x")
    r = ctx.run(pc, "pc", "make", "--name", "h")
    assert r.returncode == 1 and "worktrees/r1" in text(r)
    assert ctx.files() == []
    (wt / "new.txt").unlink()
    r = ctx.run(pc, "pc", "make", "--name", "h")
    assert r.returncode == 0, text(r)


def test_refuses_tracked_changes(ctx):
    pc, _ = ctx.repos()
    (pc / "README").write_text("changed")
    r = ctx.run(pc, "pc", "make", "--name", "h")
    assert r.returncode == 1 and "README" in text(r) and ctx.files() == []
    ctx.git(pc, "checkout", "README")
    (pc / "untracked.txt").write_text("u")
    r = ctx.run(pc, "pc", "make", "--name", "h")
    assert r.returncode == 0, text(r)


def test_no_new_commits(ctx):
    pc, _ = ctx.repos()
    assert ctx.run(pc, "pc", "make", "--name", "h").returncode == 0
    first = ctx.files()
    r = ctx.run(pc, "pc", "make", "--name", "h")
    assert r.returncode == 0 and "no new commits" in r.stdout and first[0] in r.stdout
    assert ctx.files() == first
    ctx.commit(pc, "n.txt", "n")
    assert ctx.run(pc, "pc", "make", "--name", "h").returncode == 0
    assert len(ctx.files()) == 2


def test_output_and_name(ctx):
    pc, _ = ctx.repos()
    r = ctx.run(pc, "pc", "make", now="20261214T200415Z")
    sha = ctx.git(pc, "rev-parse", "main")
    assert f"commit {sha}" in r.stdout
    assert f"made {ctx.bundles}/{pc.name}-20261214T200415Z-pc-{sha[:7]}.bundle" in r.stdout
    assert (ctx.bundles / f"pc-20261214T200415Z-pc-{sha[:7]}.bundle").is_file()


def test_unmerged_warning(ctx):
    pc, mac = ctx.repos()
    name = ["--name", "h"]
    ctx.commit(mac, "m.txt", "m")
    assert ctx.run(mac, "mac", "make", *name).returncode == 0
    ctx.commit(pc, "p.txt", "p")
    r = ctx.run(pc, "pc", "make", *name)
    assert r.returncode == 0 and "WARNING" in r.stdout and "receive" in r.stdout
    assert len(ctx.files()) == 2
    r = ctx.run(pc, "pc", "receive", *name)
    merge_cmd(ctx, pc, r)
    ctx.commit(pc, "p2.txt", "p2")
    r = ctx.run(pc, "pc", "make", *name)
    assert r.returncode == 0 and "WARNING" not in r.stdout


def test_pruning(ctx):
    pc, _ = ctx.repos()
    n = ["--name", "h"]
    ctx.run(pc, "pc", "make", *n)
    a = ctx.files()[0]
    ctx.commit(pc, "x.txt", "x")
    ctx.run(pc, "pc", "make", *n)
    b = [f for f in ctx.files() if f != a][0]
    ctx.git(pc, "reset", "-q", "--hard", "HEAD~1")
    mac_file = ctx.bundles / "h-20200101T000000Z-mac-abc1234.bundle"
    mac_file.write_bytes(b"junk")
    for i in range(11):
        ctx.commit(pc, f"c{i}.txt", str(i))
        r = ctx.run(pc, "pc", "make", *n)
        assert r.returncode == 0, text(r)
    files = ctx.files()
    assert b in files and a not in files and mac_file.name in files
    assert len([f for f in files if "-pc-" in f]) == 11


def test_receive_changes_nothing(ctx):
    pc, mac = ctx.repos()
    ctx.commit(mac, "m.txt", "m", "mac commit")
    ctx.git(mac, "branch", "side")
    assert ctx.run(mac, "mac", "make", "--name", "h").returncode == 0
    ctx.commit(pc, "p.txt", "p")
    ctx.git(pc, "branch", "other")
    (pc / "README").write_text("modified")
    (pc / "staged.txt").write_text("s")
    ctx.git(pc, "add", "staged.txt")
    (pc / "untracked.txt").write_text("u")
    before = snapshot(ctx, pc)
    r = ctx.run(pc, "pc", "receive", "--name", "h")
    assert r.returncode == 0, text(r)
    assert snapshot(ctx, pc) == before
    assert not (pc / ".git" / "FETCH_HEAD").exists() and not (pc / ".git" / "MERGE_HEAD").exists()
    assert "README" in r.stdout and "commit them" in r.stdout


@pytest.mark.parametrize("keep", [0.5, 20])
def test_truncated_bundle(ctx, keep):
    pc, mac = ctx.repos()
    ctx.commit(pc, "big.bin", os.urandom(400_000), "big")
    assert ctx.run(pc, "pc", "make", "--name", "h").returncode == 0
    f = ctx.bundles / ctx.files()[0]
    data = f.read_bytes()
    f.write_bytes(data[: int(len(data) * keep) if keep < 1 else int(keep)])
    r = ctx.run(mac, "mac", "receive", "--name", "h")
    assert r.returncode == 1 and "damaged or incomplete" in text(r)
    assert ctx.git(mac, "for-each-ref", "refs/remotes/pc") == ""


def test_partial_files_ignored(ctx):
    pc, mac = ctx.repos()
    n = ["--name", "h"]
    ctx.commit(pc, "p.txt", "p")
    assert ctx.run(pc, "pc", "make", *n).returncode == 0
    good = ctx.files()[0]
    (ctx.bundles / "h-20291231T000000Z-pc-abc1234.bundle.part").write_bytes(b"garbage")
    (ctx.bundles / ".h-20291231T000000Z-pc-abc1234.bundle.tmp-1").write_bytes(b"garbage")
    r = ctx.run(mac, "mac", "receive", *n)
    assert r.returncode == 0 and good in r.stdout
    r = ctx.run(mac, "mac", "list", *n)
    assert len([ln for ln in r.stdout.splitlines() if ".bundle" in ln]) == 1


def test_bundle_option(ctx):
    pc, mac = ctx.repos()
    ctx.commit(pc, "p.txt", "p")
    assert ctx.run(pc, "pc", "make", "--name", "h").returncode == 0
    f = ctx.bundles / ctx.files()[0]
    elsewhere = ctx.tmp / "elsewhere"
    elsewhere.mkdir()
    copy = elsewhere / f.name
    copy.write_bytes(f.read_bytes())
    f.unlink()
    r = ctx.run(mac, "mac", "receive", "--name", "h", "--bundle", str(copy))
    assert r.returncode == 0, text(r)
    assert "copied" in r.stdout and f"Merge {f.name}" in r.stdout
    assert (ctx.bundles / f.name).read_bytes() == copy.read_bytes()


def test_receive_refuses_foreign_name(ctx):
    pc, mac = ctx.repos()
    ctx.commit(pc, "p.txt", "p")
    assert ctx.run(pc, "pc", "make", "--name", "h").returncode == 0
    f = ctx.bundles / ctx.files()[0]
    odd = ctx.tmp / "odd-name.bin"
    odd.write_bytes(f.read_bytes())
    before = ctx.files()
    r = ctx.run(mac, "mac", "receive", "--name", "h", "--bundle", str(odd))
    assert r.returncode == 1 and "odd-name.bin" in text(r)
    assert ctx.git(mac, "for-each-ref", "refs/remotes/pc") == ""
    assert ctx.files() == before


def test_receive_refuses_own_bundle(ctx):
    pc, _ = ctx.repos()
    ctx.commit(pc, "p.txt", "p")
    assert ctx.run(pc, "pc", "make", "--name", "h").returncode == 0
    r = ctx.run(pc, "pc", "receive", "--name", "h", "--bundle", str(ctx.bundles / ctx.files()[0]))
    assert r.returncode == 1 and "made here" in text(r)


def test_receive_name_content_differ(ctx):
    pc, mac = ctx.repos()
    ctx.commit(pc, "p.txt", "p")
    assert ctx.run(pc, "pc", "make", "--name", "h").returncode == 0
    f = ctx.bundles / ctx.files()[0]
    real = ctx.git(pc, "rev-parse", "main")
    elsewhere = ctx.tmp / "elsewhere"
    elsewhere.mkdir()
    liar = elsewhere / "h-20261214T200000Z-pc-0123456.bundle"
    liar.write_bytes(f.read_bytes())
    r = ctx.run(mac, "mac", "receive", "--name", "h", "--bundle", str(liar))
    assert r.returncode == 1 and "0123456" in text(r) and real[:12] in text(r)
    assert ctx.git(mac, "for-each-ref", "refs/remotes/pc") == ""


def test_receive_main_has_it_already(ctx):
    pc, mac = ctx.repos()
    n = ["--name", "h"]
    ctx.commit(pc, "p.txt", "p")
    assert ctx.run(pc, "pc", "make", *n).returncode == 0
    r = ctx.run(mac, "mac", "receive", *n)
    merge_cmd(ctx, mac, r)
    r = ctx.run(mac, "mac", "receive", *n)
    assert r.returncode == 0 and "main has it already" in r.stdout
    assert "git merge --no-ff" not in r.stdout


def test_receive_same_files(ctx):
    pc, mac = ctx.repos()
    n = ["--name", "h"]
    ctx.commit(pc, "same.txt", "same", "pc says it")
    ctx.commit(mac, "same.txt", "same", "mac says it")
    assert ctx.run(pc, "pc", "make", *n).returncode == 0
    r = ctx.run(mac, "mac", "receive", *n)
    assert r.returncode == 0, text(r)
    assert "the files are the same as in main" in r.stdout
    assert "git merge --no-ff" not in r.stdout


def test_receive_conflict_preview(ctx):
    pc, mac = ctx.repos()
    n = ["--name", "h"]
    ctx.commit(pc, "README", "pc version", "pc readme")
    ctx.commit(mac, "README", "mac version", "mac readme")
    assert ctx.run(pc, "pc", "make", *n).returncode == 0
    before = snapshot(ctx, mac)
    r = ctx.run(mac, "mac", "receive", *n)
    assert r.returncode == 0, text(r)
    assert "will have conflicts" in r.stdout and "README" in r.stdout.split("will have conflicts")[1]
    assert "git merge --no-ff" in r.stdout
    assert snapshot(ctx, mac) == before


def test_make_warns_for_every_unmerged_bundle(ctx):
    pc, mac = ctx.repos()
    n = ["--name", "h"]
    ctx.commit(mac, "m1.txt", "1")
    assert ctx.run(mac, "mac", "make", *n).returncode == 0
    ctx.commit(mac, "m2.txt", "2")
    assert ctx.run(mac, "mac", "make", *n).returncode == 0
    ctx.commit(pc, "p.txt", "p")
    r = ctx.run(pc, "pc", "make", *n)
    assert r.returncode == 0, text(r)
    warned = [ln for ln in r.stdout.splitlines() if ln.startswith("WARNING")]
    macs = [f for f in ctx.files() if "-mac-" in f]
    assert len(macs) == 2 and len(warned) == 2
    for f in macs:
        assert any(f in ln for ln in warned)


def test_make_nothing_to_send(ctx):
    pc, mac = ctx.repos()
    n = ["--name", "h"]
    ctx.commit(mac, "m.txt", "m")
    ctx.git(mac, "branch", "keep/x")
    assert ctx.run(mac, "mac", "make", *n).returncode == 0
    r = ctx.run(pc, "pc", "receive", *n)
    merge_cmd(ctx, pc, r)
    ctx.git(pc, "branch", "keep/x", "mac/keep/x")
    r = ctx.run(pc, "pc", "make", *n)
    assert r.returncode == 0, text(r)
    assert "nothing to send: the last bundle from the mac has the same files" in r.stdout
    assert not any("-pc-" in f for f in ctx.files())
    ctx.git(pc, "checkout", "-q", "keep/x")
    ctx.commit(pc, "k.txt", "k", "keep moved")
    ctx.git(pc, "checkout", "-q", "main")
    r = ctx.run(pc, "pc", "make", *n)
    assert r.returncode == 0 and "nothing to send" not in r.stdout
    assert any("-pc-" in f for f in ctx.files())
    assert "receive" in r.stdout and "mac" in r.stdout


def test_layout(ctx):
    hub, _ = ctx.repos(hub=True)
    r = ctx.run_root(hub, "pc", "make")
    assert r.returncode == 0, text(r)
    assert len(list((ctx.root / "hub").glob("*.bundle"))) == 1
    r = ctx.run_root(ctx.named_repo("agentsh"), "pc", "make")
    assert r.returncode == 0, text(r)
    assert len(list((ctx.root / "agentsh").glob("agentsh-*.bundle"))) == 1
    r = ctx.run_root(ctx.named_repo("sssf-private"), "pc", "make")
    assert r.returncode == 0, text(r)
    assert len(list((ctx.root / "private").glob("sssf-private-*.bundle"))) == 1
    r = ctx.run_root(ctx.named_repo("other"), "pc", "make", "--folder", "x")
    assert r.returncode == 0, text(r)
    assert len(list((ctx.root / "x").glob("other-*.bundle"))) == 1


def test_missing_root(ctx):
    pc, _ = ctx.repos()
    ctx.root.rmdir()
    r = ctx.run_root(pc, "pc", "make")
    assert r.returncode == 1 and "does not exist" in text(r)
    assert not ctx.root.exists()


def test_subfolder_created(ctx):
    pc, _ = ctx.repos()
    assert not (ctx.root / pc.name).exists()
    r = ctx.run_root(pc, "pc", "make")
    assert r.returncode == 0, text(r)
    assert len(list((ctx.root / pc.name).glob("*.bundle"))) == 1


def test_guide_copies_hub(ctx):
    hub, _ = ctx.repos(hub=True)
    r = ctx.run_root(hub, "pc", "make")
    assert r.returncode == 0, text(r)
    assert (ctx.root / "moving-machines.md").read_text() == GUIDE_MD
    page = (ctx.root / "moving-machines.html").read_text()
    assert "<table>" in page and "<pre>" in page and "<title>" in page


def test_guide_copies_other_repo(ctx):
    r = ctx.run_root(ctx.named_repo("agentsh"), "pc", "make")
    assert r.returncode == 0, text(r)
    assert not (ctx.root / "moving-machines.md").exists()
    assert not (ctx.root / "moving-machines.html").exists()


def _stop_case(ctx, hub, old, new):
    pc, mac = ctx.repos(hub=hub)
    p = mac / "adws" / "adw_sssf_config" / "repo.yaml"
    if not hub:
        p.parent.mkdir(parents=True)
        p.write_text(YAML)
        ctx.git(mac, "add", ".")
        ctx.git(mac, "commit", "-qm", "yaml")
        ctx.git(pc, "pull", "-q", str(mac), "main")
    p.write_text(p.read_text().replace(old, new))
    ctx.git(mac, "commit", "-qam", "change yaml")
    assert ctx.run(mac, "mac", "make", "--name", "h").returncode == 0
    return ctx.run(pc, "pc", "receive", "--name", "h")


def test_stop_sandbox(ctx):
    r = _stop_case(ctx, True, "sandbox: none", "sandbox: openshell")
    assert r.returncode == 3 and "STOP" in r.stdout
    assert "change yaml" in r.stdout and "git merge --no-ff" in r.stdout


def test_stop_local_guard(ctx):
    r = _stop_case(ctx, True, "local_guard: agentsh", "local_guard: none")
    assert r.returncode == 3 and "STOP" in r.stdout


def test_no_stop_other_line(ctx):
    r = _stop_case(ctx, True, "merge: any", "merge: ff_only")
    assert r.returncode == 0 and "STOP" not in r.stdout


def test_no_stop_non_hub(ctx):
    r = _stop_case(ctx, False, "sandbox: none", "sandbox: openshell")
    assert r.returncode == 0 and "STOP" not in r.stdout


def test_non_hub_repo(ctx):
    d = ctx.tmp / "agentsh"
    d.mkdir()
    ctx.git(d, "init", "-q", "-b", "main")
    ctx.commit(d, "a", "a")
    proc = Path(ctx.env["HUB_BUNDLE_PROC"])
    (proc / "1").mkdir()
    (proc / "1" / "cmdline").write_bytes(b"python3\0adws/adw_x.py\0")
    (proc / "1" / "cwd").symlink_to(d)
    r = ctx.run(d, "pc", "make")
    assert r.returncode == 0, text(r)
    assert ctx.files()[0].startswith("agentsh-")
    ctx.commit(d, "b", "b")
    assert ctx.run(d, "pc", "make", "--name", "other").returncode == 0
    assert any(f.startswith("other-") for f in ctx.files())


def test_list(ctx):
    pc, mac = ctx.repos()
    n = ["--name", "h"]
    ctx.commit(pc, "p.txt", "p")
    ctx.run(pc, "pc", "make", *n)
    r = ctx.run(mac, "mac", "receive", *n)
    merge_cmd(ctx, mac, r)
    ctx.commit(mac, "m.txt", "m")
    ctx.run(mac, "mac", "make", *n)
    ctx.commit(pc, "p2.txt", "p2")
    ctx.run(pc, "pc", "make", *n)
    r = ctx.run(pc, "pc", "list", *n)
    lines = [ln for ln in r.stdout.splitlines() if ".bundle" in ln]
    assert len(lines) == 3
    assert lines[0].startswith("pc") and lines[0].split()[-2:-1] == ["merged"] and "not merged" not in lines[0]
    assert "not merged" in lines[1] and lines[1].startswith("mac")
    assert "merged" in lines[2] and "not merged" not in lines[2]


def test_settings(ctx):
    pc, _ = ctx.repos()
    base = [sys.executable, "-I", str(SCRIPT), "make", "--repo", str(pc)]
    r = subprocess.run(base, capture_output=True, text=True, env=ctx.env)
    assert r.returncode == 2 and "bundle.json" in text(r)
    cfg = Path(ctx.env["HOME"]) / ".config" / "sssf"
    cfg.mkdir(parents=True)
    (cfg / "bundle.json").write_text('{"machine": "pc", "dir": "%s"}' % ctx.bundles)
    r = subprocess.run(base, capture_output=True, text=True, env=ctx.env)
    assert r.returncode == 2 and "bundle.json" in text(r)
    (cfg / "bundle.json").write_text('{"machine": "pc", "root": "%s"}' % ctx.root)
    r = subprocess.run(base, capture_output=True, text=True, env=ctx.env)
    assert r.returncode == 0, text(r)
    assert "-pc-" in next((ctx.root / pc.name).iterdir()).name
    ctx.commit(pc, "z", "z")
    r = subprocess.run(base + ["--machine", "mac"], capture_output=True, text=True, env=ctx.env)
    assert r.returncode == 0 and any("-mac-" in p.name for p in (ctx.root / pc.name).iterdir())
    r = subprocess.run(base + ["--dir", str(ctx.tmp / "nope")], capture_output=True, text=True, env=ctx.env)
    assert r.returncode == 1 and "does not exist" in text(r)
