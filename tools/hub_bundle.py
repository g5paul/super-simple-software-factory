#!/usr/bin/env python3
"""Move a git repo between the PC and the Mac in git bundles.

Run as `python3 -I tools/hub_bundle.py <command>`. Commands:

  make     Leave a machine: write a full bundle of every local branch except
           sssf/*, and every tag, into the bundle folder.
  receive  Arrive at a machine: fetch the other machine's newest bundle into
           refs/remotes/<other>/*, print what comes in and the merge command.
           It never merges and changes no local branch, file or index entry.
  list     List the bundles in the folder, newest first.

Settings come from ~/.config/sssf/bundle.json, for example
{"machine": "pc", "dir": "/path/to/bundle/folder"}. `--machine` and `--dir`
override the file. `--repo` picks the repo (default: the git top level of the
current folder) and `--name` the bundle's name (default `sssf-hub` for the hub,
else the repo folder's name).

Exit codes: 0 done, 1 a refusal or an error, 2 a usage or settings problem,
3 `receive` printed STOP.

Test seams (environment variables): HUB_BUNDLE_PROC names a folder to read
instead of /proc; HUB_BUNDLE_NOW gives the bundle time (20261214T200415Z)
instead of the clock.

The how-to is docs/moving-machines.md.
"""

from __future__ import annotations

import argparse
import datetime
import fnmatch
import json
import os
import re
import subprocess
import sys
from pathlib import Path

KEEP = 10
BUNDLE_RE = re.compile(
    r"^(?P<name>.+)-(?P<time>\d{8}T\d{6}Z)-(?P<machine>pc|mac)-(?P<sha>[0-9a-f]{4,40})\.bundle$"
)
EXAMPLE = '{"machine": "pc", "dir": "/path/to/bundle/folder"}'
SCRIPT = "python3 -I tools/hub_bundle.py"


class Fail(Exception):
    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


def git(repo, *args, input=None):
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")}
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        input=input, capture_output=True, text=True, env=env, check=False,
    )


def out(repo, *args) -> str:
    r = git(repo, *args)
    return r.stdout if r.returncode == 0 else ""


# ---------------------------------------------------------------- settings


def settings_path() -> Path:
    return Path.home() / ".config" / "sssf" / "bundle.json"


def resolve_settings(args):
    machine, folder = args.machine, args.dir
    if machine is None or folder is None:
        path = settings_path()
        data = {}
        try:
            data = json.loads(path.read_text())
            if not isinstance(data, dict):
                raise ValueError("not an object")
        except FileNotFoundError:
            pass
        except (ValueError, OSError) as e:
            raise Fail(f"cannot read {path}: {e}\nWrite it like this: {EXAMPLE}", 2)
        machine = machine or data.get("machine")
        folder = folder or data.get("dir")
    if machine not in ("pc", "mac") or not folder:
        raise Fail(
            f"Missing or bad settings. Write {settings_path()} like this:\n{EXAMPLE}\n"
            "(machine is pc or mac), or pass --machine and --dir.",
            2,
        )
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        raise Fail(f"the bundle folder {folder} does not exist; create it or mount it first")
    other = "mac" if machine == "pc" else "pc"
    return machine, other, folder.resolve()


def resolve_repo(args) -> Path:
    if args.repo:
        repo = Path(args.repo).expanduser().resolve()
        r = git(repo, "rev-parse", "--show-toplevel") if repo.is_dir() else None
    else:
        r = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
            env={k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")},
        )
    if r is None or r.returncode != 0:
        raise Fail("not a git repo; pass --repo", 2)
    return Path(r.stdout.strip()).resolve()


def is_hub(repo: Path) -> bool:
    return (repo / "adws" / "adw_guard_change.py").is_file() and (repo / ".claude" / "skills" / "sssf").is_dir()


# ---------------------------------------------------------------- bundles


def bundles(folder: Path, name: str, machine: str):
    """(time, file name, path) for this name and machine, newest first."""
    found = []
    for p in folder.iterdir():
        m = BUNDLE_RE.match(p.name)
        if m and m["name"] == name and m["machine"] == machine and p.is_file():
            found.append((m["time"], p.name, p))
    return sorted(found, reverse=True)


def heads(repo, path):
    """List of (sha, refname) or None when the bundle is unreadable."""
    r = git(repo, "bundle", "list-heads", str(path))
    if r.returncode != 0:
        return None
    res = []
    for line in r.stdout.splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2:
            res.append((parts[0], parts[1]))
    return res


def main_of(hs):
    for sha, ref in hs or []:
        if ref == "refs/heads/main":
            return sha
    return None


def contains(repo, sha) -> bool:
    if git(repo, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
        return False
    return git(repo, "merge-base", "--is-ancestor", sha, "refs/heads/main").returncode == 0


def require_main(repo):
    if git(repo, "rev-parse", "--verify", "-q", "refs/heads/main").returncode != 0:
        raise Fail("this repo has no local branch named main; the script works from main")


def dirty_tracked(repo) -> str:
    return out(repo, "status", "--porcelain", "--untracked-files=no").strip("\n")


# ---------------------------------------------------------------- make


def running_adws(repo: Path):
    proc = Path(os.environ.get("HUB_BUNDLE_PROC") or "/proc")
    adws = os.path.realpath(repo / "adws")
    wt = os.path.realpath(repo / "adws" / "adw_data" / "worktrees")
    found = []
    me = str(os.getpid())
    try:
        entries = sorted(proc.iterdir())
    except OSError:
        return found
    for d in entries:
        if not d.name.isdigit() or d.name == me:
            continue
        try:
            argv = [a for a in (d / "cmdline").read_bytes().decode(errors="replace").split("\0") if a]
        except OSError:
            continue
        cwd = None
        try:
            cwd = os.readlink(d / "cwd")
        except OSError:
            pass
        for a in argv:
            if not fnmatch.fnmatch(os.path.basename(a), "adw_*.py"):
                continue
            if not os.path.isabs(a):
                if cwd is None:
                    continue
                a = os.path.join(cwd, a)
            parent = os.path.dirname(os.path.realpath(a))
            grand = os.path.dirname(parent)
            if parent == adws or (os.path.basename(parent) == "adws" and os.path.dirname(grand) == wt):
                found.append(f"pid {d.name}: {' '.join(argv)}")
                break
    return found


def dirty_worktrees(repo: Path):
    base = os.path.realpath(repo / "adws" / "adw_data" / "worktrees")
    found = []
    for line in out(repo, "worktree", "list", "--porcelain").splitlines():
        if not line.startswith("worktree "):
            continue
        p = line[len("worktree "):]
        rp = os.path.realpath(p)
        if rp.startswith(base + os.sep) and os.path.isdir(rp):
            if git(rp, "status", "--porcelain").stdout.strip():
                found.append(p)
    return found


def now_stamp() -> str:
    env = os.environ.get("HUB_BUNDLE_NOW")
    if env:
        return env
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def cmd_make(repo, name, machine, other, folder) -> int:
    require_main(repo)
    if (repo / "adws").is_dir():
        procs = running_adws(repo)
        wts = dirty_worktrees(repo)
        if procs or wts:
            print("Refusing to make a bundle while a run could lose work:", file=sys.stderr)
            for p in procs:
                print(f"  running: {p}", file=sys.stderr)
            for w in wts:
                print(f"  worktree with uncommitted changes: {w}", file=sys.stderr)
            print(
                "A run's worktree and its sssf/<id> branch stay on this machine. "
                "Let the run end first, then try again.",
                file=sys.stderr,
            )
            return 1
    dirty = dirty_tracked(repo)
    if dirty:
        print("Refusing: the tree has uncommitted changes to tracked files:", file=sys.stderr)
        print(dirty, file=sys.stderr)
        print("Commit or stash them, then try again.", file=sys.stderr)
        return 1

    refs = []
    for line in out(repo, "for-each-ref", "--format=%(objectname) %(refname)", "refs/heads", "refs/tags").splitlines():
        sha, ref = line.split(" ", 1)
        if not ref.startswith("refs/heads/sssf/"):
            refs.append((sha, ref))

    warning = None
    theirs = bundles(folder, name, other)
    if theirs:
        th = heads(repo, theirs[0][2])
        tm = main_of(th)
        if tm is None or not contains(repo, tm):
            warning = (
                f"WARNING: {theirs[0][1]} holds a main that local main doesn't contain. "
                f"Receive and merge it first: {SCRIPT} receive"
            )

    mine = bundles(folder, name, machine)
    if mine:
        mh = heads(repo, mine[0][2])
        if mh is not None and sorted(mh) == sorted(refs):
            print("no new commits")
            print(f"newest bundle: {mine[0][2]}")
            if warning:
                print(warning)
            return 0

    main_sha = out(repo, "rev-parse", "refs/heads/main").strip()
    short = out(repo, "rev-parse", "--short", "refs/heads/main").strip()
    final = folder / f"{name}-{now_stamp()}-{machine}-{short}.bundle"
    if final.exists():
        raise Fail(f"{final} already exists; not overwriting it")
    tmp = folder / f".{final.name}.tmp-{os.getpid()}"
    try:
        r = git(repo, "bundle", "create", str(tmp), "--stdin", input="".join(ref + "\n" for _, ref in refs))
        if r.returncode != 0:
            raise Fail(f"git bundle create failed:\n{r.stderr}")
        r = git(repo, "bundle", "verify", str(tmp))
        if r.returncode != 0:
            raise Fail(f"the new bundle did not verify:\n{r.stderr}")
        fd = os.open(tmp, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, final)
    finally:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
    print(f"made {final}")
    print(f"commit {main_sha}")

    for _, fname, path in mine_after(folder, name, machine)[KEEP:]:
        mm = main_of(heads(repo, path))
        if mm is not None and contains(repo, mm):
            try:
                path.unlink()
                print(f"pruned {fname}")
            except OSError as e:
                print(f"could not prune {fname}: {e}", file=sys.stderr)
    if warning:
        print(warning)
    return 0


def mine_after(folder, name, machine):
    return bundles(folder, name, machine)


# ---------------------------------------------------------------- receive


def damaged(path, stderr="") -> int:
    print(
        f"{path} is damaged or incomplete. The copy may not have finished: "
        "copy it again, then run receive again.",
        file=sys.stderr,
    )
    if stderr.strip():
        print(stderr.strip(), file=sys.stderr)
    return 1


def cmd_receive(repo, name, machine, other, folder, bundle_arg) -> int:
    require_main(repo)
    if bundle_arg:
        path = Path(bundle_arg).expanduser().resolve()
        if not path.is_file():
            raise Fail(f"{path} is not a file")
    else:
        theirs = bundles(folder, name, other)
        if not theirs:
            raise Fail(f"no bundle from {other} named {name}-* is in {folder}")
        path = theirs[0][2]

    v = git(repo, "bundle", "verify", str(path))
    if v.returncode != 0:
        return damaged(path, v.stderr)
    hs = heads(repo, path)
    if main_of(hs) is None:
        return damaged(path)
    hs = [(s, r) for s, r in hs if not r.endswith("^{}")]
    branches = {r[len("refs/heads/"):]: s for s, r in hs if r.startswith("refs/heads/")}
    tags = {r: s for s, r in hs if r.startswith("refs/tags/")}

    local_tags = {}
    for line in out(repo, "for-each-ref", "--format=%(objectname) %(refname)", "refs/tags").splitlines():
        s, r = line.split(" ", 1)
        local_tags[r] = s
    refspecs = [f"+refs/heads/*:refs/remotes/{other}/*"]
    refspecs += [f"{t}:{t}" for t in tags if t not in local_tags]
    f = git(repo, "fetch", "--atomic", "--no-tags", "--no-write-fetch-head", str(path), *refspecs)
    if f.returncode != 0:
        return damaged(path, f.stderr)

    rm = f"refs/remotes/{other}/main"
    print(f"received {path.name}")
    print()
    print(f"== main ({other}/main)")
    log = out(repo, "log", "--oneline", f"refs/heads/main..{rm}").strip()
    if log:
        print(log)
        d = git(repo, "diff", "--stat", f"refs/heads/main...{rm}")
        if d.returncode == 0:
            print(d.stdout.rstrip())
        else:
            print("(no common commit with main, so no diff to show)")
    else:
        print(f"main: nothing new from {other}")

    current = out(repo, "symbolic-ref", "-q", "--short", "HEAD").strip()
    lines = []
    for b, sha in sorted(branches.items()):
        if b == "main":
            continue
        loc = out(repo, "rev-parse", "--verify", "-q", f"refs/heads/{b}").strip()
        rb = f"{other}/{b}"
        if not loc:
            lines.append(f"  git branch {b} {rb}")
        elif loc == sha or git(repo, "merge-base", "--is-ancestor", sha, loc).returncode == 0:
            continue
        elif git(repo, "merge-base", "--is-ancestor", loc, sha).returncode == 0:
            lines.append(f"  git merge --ff-only {rb}" if b == current else f"  git branch -f {b} {rb}")
        else:
            lines.append(f"  {b} has diverged from {rb}: git checkout {b} && git merge {rb}")
    if lines:
        print()
        print("== other branches that come in or move")
        print("\n".join(lines))

    diff_tags = [t for t, s in tags.items() if t in local_tags and local_tags[t] != s]
    if diff_tags:
        print()
        print("== tags that differ here and there (left alone)")
        for t in diff_tags:
            print(f"  {t}")

    dirty = dirty_tracked(repo)
    if dirty:
        print()
        print("== uncommitted changes here: commit them before merging")
        print(dirty)

    if log:
        print()
        print("== merge")
        if current != "main":
            print(f"{current or 'a detached HEAD'} is checked out here. First: git checkout main")
        print(f"git merge --no-ff -m 'Merge {path.name}' {other}/{'main'}")

    if is_hub(repo):
        d = git(repo, "diff", "-U0", f"refs/heads/main...{rm}", "--", "adws/adw_sssf_config/repo.yaml")
        changed = []
        for line in d.stdout.splitlines():
            if line.startswith(("+++", "---")) or not line.startswith(("+", "-")):
                continue
            if line[1:].startswith(("sandbox:", "local_guard:")):
                changed.append(line)
        if changed:
            print()
            print("STOP: the other machine changed the sandbox settings in adws/adw_sssf_config/repo.yaml:")
            for c in changed:
                print(f"  {c}")
            print(
                "The hub keeps `sandbox: none` with `local_guard: agentsh` on both machines. "
                "Find out why this changed before merging."
            )
            return 3
    return 0


# ---------------------------------------------------------------- list


def cmd_list(repo, name, folder) -> int:
    rows = []
    for m in ("pc", "mac"):
        rows += [(t, m, p) for t, _, p in bundles(folder, name, m)]
    if not rows:
        print("no bundles")
        return 0
    require_main(repo)
    for t, m, p in sorted(rows, reverse=True):
        sha = main_of(heads(repo, p))
        if sha is None:
            state = "unreadable"
            short = "unreadable"
        else:
            short = sha[:7]
            state = "merged" if contains(repo, sha) else "not merged"
        when = datetime.datetime.strptime(t, "%Y%m%dT%H%M%SZ").strftime("%Y-%m-%d %H:%M:%S UTC")
        print(f"{m:3} {when}  {short}  {state}  {p.name}")
    return 0


# ---------------------------------------------------------------- main


def build_parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--repo", help="the repo (default: git top level of the current folder)")
    common.add_argument("--machine", choices=["pc", "mac"], help="this machine (overrides bundle.json)")
    common.add_argument("--dir", help="the bundle folder (overrides bundle.json)")
    common.add_argument("--name", help="the bundle name (default: sssf-hub for the hub, else the repo folder's name)")
    p = argparse.ArgumentParser(
        prog="hub_bundle.py",
        description="Move a git repo between the PC and the Mac in git bundles. Settings: ~/.config/sssf/bundle.json. See docs/moving-machines.md.",
    )
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("make", parents=[common], help="leave a machine: write a full bundle into the folder")
    r = sub.add_parser("receive", parents=[common], help="arrive: fetch the other machine's newest bundle, never merge")
    r.add_argument("--bundle", help="a bundle file to receive instead of the newest one")
    sub.add_parser("list", parents=[common], help="list the bundles in the folder, newest first")
    return p


def run(argv) -> int:
    args = build_parser().parse_args(argv)
    if not sys.platform.startswith("linux"):
        raise Fail("the hub lives in Linux on both machines (WSL2 on the PC, the Lima VM on the Mac); run this there")
    repo = resolve_repo(args)
    machine, other, folder = resolve_settings(args)
    name = args.name or ("sssf-hub" if is_hub(repo) else repo.name)
    if args.command == "make":
        return cmd_make(repo, name, machine, other, folder)
    if args.command == "receive":
        return cmd_receive(repo, name, machine, other, folder, args.bundle)
    return cmd_list(repo, name, folder)


def main() -> None:
    try:
        code = run(sys.argv[1:])
    except Fail as e:
        print(str(e), file=sys.stderr)
        code = e.code
    sys.stdout.flush()
    sys.exit(code)


if __name__ == "__main__":
    main()
