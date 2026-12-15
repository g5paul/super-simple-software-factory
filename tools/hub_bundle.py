#!/usr/bin/env python3
"""Move the hub, the agentsh fork and sssf-private between the PC and the Mac in git bundles.

Run it in the hub as `./sssf-bundle.sh <command>`. That runs
`python3 -I tools/hub_bundle.py <command>` from the hub, so every bundle
carries the version of the script that made it. Commands:

  make     Leave a machine: write a full bundle of every local branch except
           sssf/*, and every tag, into the repo's bundle folder. For the hub
           it also copies docs/moving-machines.md and an HTML version (made by
           tools/md_html.py) to the root.
  receive  Arrive at a machine: fetch the other machine's newest bundle into
           refs/remotes/<other>/*, print what comes in and the merge command.
           It refuses a repo with uncommitted changes to tracked files, before
           it fetches anything. It never merges and changes no local branch,
           file or index entry.
  list     List the bundles in the folder, newest first.

With no --repo, each command works on the hub first, then on the agentsh fork,
then on sssf-private, under a header line for each. By default the two
companions are the hub's siblings: <hub's parent>/agentsh and
<hub's parent>/sssf-private. bundle.json may name other paths:
{"repos": {"agentsh": "<path>", "private": "<path>"}}. A companion that is not
on this machine is skipped and named. Nothing is cloned.

Settings come from ~/.config/sssf/bundle.json, for example
{"machine": "pc", "root": "/path/to/sssf"}. The root has no default and must
already exist. Each repo has a folder under it: hub, agentsh and private.
--repo <path> works on that one repo only. With --repo, --folder overrides the
subfolder name; --dir names the whole bundle folder and then the root is not
used; --name sets the bundle's name (default sssf-hub for the hub, else the
repo folder's name). --dir, --folder, --name and --bundle need --repo.
--machine overrides the file.

Exit codes: 0 done, 1 a refusal or an error, 2 a usage or settings problem,
3 `receive` printed STOP. Across several repos the worst result wins: 3 if any
repo printed STOP, else 1 if any repo was refused or failed, else 0.

Test seams (environment variables): HUB_BUNDLE_PROC names a folder to read
instead of /proc; HUB_BUNDLE_NOW gives the bundle time (20261214T200415Z)
instead of the clock.

The how-to is docs/moving-machines.md.
"""

from __future__ import annotations

import argparse
import datetime
import filecmp
import fnmatch
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

KEEP = 10
BUNDLE_RE = re.compile(
    r"^(?P<name>.+)-(?P<time>\d{8}T\d{6}Z)-(?P<machine>pc|mac)-(?P<sha>[0-9a-f]{7,40})\.bundle$"
)
EXAMPLE = '{"machine": "pc", "root": "/path/to/sssf"}'
GUIDE = "moving-machines.md"
REPOS_EXAMPLE = '{"machine": "pc", "root": "/path/to/sssf", "repos": {"agentsh": "/path/to/agentsh", "private": "/path/to/sssf-private"}}'
SCRIPT = "./sssf-bundle.sh"
# key -> (default folder name beside the hub, folder under the root, bundle name)
COMPANIONS = {
    "agentsh": ("agentsh", "agentsh", "agentsh"),
    "private": ("sssf-private", "private", "sssf-private"),
}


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


def subfolder(repo: Path, override=None) -> str:
    if override is not None:
        return override
    if is_hub(repo):
        return "hub"
    n = repo.name
    return n[len("sssf-"):] if n.startswith("sssf-") and len(n) > len("sssf-") else n


def read_settings(args):
    """(machine, other, root or None, dir folder or None, repos map). Creates nothing."""
    if args.folder is not None:
        if args.dir:
            raise Fail("--folder and --dir cannot be used together; --dir names the whole bundle folder", 2)
        if args.folder in ("", ".", "..") or "/" in args.folder or "\\" in args.folder:
            raise Fail("--folder must be one folder name, not a path", 2)
    machine, root, repos = args.machine, None, {}
    if machine is None or not args.dir:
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
        if not args.dir:
            root = data.get("root")
        raw = data.get("repos")
        if raw is not None:
            bad = (
                not isinstance(raw, dict)
                or any(k not in COMPANIONS for k in raw)
                or any(not isinstance(v, str) or not v.strip() or not Path(v).expanduser().is_absolute() for v in raw.values())
            )
            if bad:
                raise Fail(
                    f'"repos" in {path} must be an object with the keys agentsh and private, '
                    f"each an absolute path. Write it like this:\n{REPOS_EXAMPLE}",
                    2,
                )
            repos = {k: Path(v).expanduser() for k, v in raw.items()}
    if machine not in ("pc", "mac") or not (args.dir or root):
        raise Fail(
            f"Missing or bad settings. Write {settings_path()} like this:\n{EXAMPLE}\n"
            "(machine is pc or mac), or pass --machine and --dir.",
            2,
        )
    other = "mac" if machine == "pc" else "pc"
    if args.dir:
        folder = Path(args.dir).expanduser()
        if not folder.is_dir():
            raise Fail(f"the bundle folder {folder} does not exist; create it or mount it first")
        return machine, other, None, folder.resolve(), repos
    rootp = Path(str(root)).expanduser()
    if not rootp.is_dir():
        raise Fail(
            f"the bundle root {rootp} does not exist; create it or mount it first. "
            "On the Mac this usually means the Lima mount isn't there."
        )
    return machine, other, rootp.resolve(), None, repos


def resolve_settings(args, repo: Path):
    """(machine, other, root or None, folder). Creates nothing."""
    machine, other, root, folder, repos = read_settings(args)
    if root is None:
        return machine, other, None, folder
    sub = args.folder
    if sub is None:
        for key, path in repos.items():
            if same_path(path, repo):
                sub = COMPANIONS[key][1]
    return machine, other, root, root / subfolder(repo, sub)


def same_path(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def companion_path(hub: Path, key: str, repos) -> Path:
    return repos.get(key) or hub.parent / COMPANIONS[key][0]


def companion_there(path: Path) -> bool:
    if not path.is_dir():
        return False
    r = git(path, "rev-parse", "--show-toplevel")
    return r.returncode == 0 and same_path(Path(r.stdout.strip()), path)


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
    if not folder.is_dir():
        return found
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


def nothing_to_send(repo, other, refs) -> bool:
    rm = f"refs/remotes/{other}/main"
    theirs = out(repo, "rev-parse", "--verify", "-q", f"{rm}^{{tree}}").strip()
    mine = out(repo, "rev-parse", "--verify", "-q", "refs/heads/main^{tree}").strip()
    if not theirs or theirs != mine:
        return False
    for sha, ref in refs:
        if not ref.startswith("refs/heads/") or ref == "refs/heads/main":
            continue
        b = ref[len("refs/heads/"):]
        if out(repo, "rev-parse", "--verify", "-q", f"refs/remotes/{other}/{b}").strip() != sha:
            return False
    return True


def write_guide(repo, root) -> None:
    src = repo / "docs" / GUIDE
    data = src.read_bytes()
    spec = importlib.util.spec_from_file_location("md_html", Path(__file__).resolve().parent / "md_html.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    page = mod.convert(data.decode("utf-8")).encode("utf-8")
    for fname, content in ((GUIDE, data), ("moving-machines.html", page)):
        tmp = root / f".{fname}.tmp-{os.getpid()}"
        try:
            tmp.write_bytes(content)
            os.replace(tmp, root / fname)
        finally:
            try:
                tmp.unlink()
            except FileNotFoundError:
                pass


def cmd_make(repo, name, machine, other, root, folder, args, all_repos=False) -> int:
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

    if root is not None:
        folder.mkdir(exist_ok=True)

    refs = []
    for line in out(repo, "for-each-ref", "--format=%(objectname) %(refname)", "refs/heads", "refs/tags").splitlines():
        sha, ref = line.split(" ", 1)
        if not ref.startswith("refs/heads/sssf/"):
            refs.append((sha, ref))

    warnings = []
    for _, fname, path in bundles(folder, name, other):
        tm = main_of(heads(repo, path))
        if tm is None:
            warnings.append(f"WARNING: {fname} can't be read. Copy it again.")
        elif not contains(repo, tm):
            warnings.append(f"WARNING: {fname} holds a main that local main doesn't contain.")
    if warnings:
        warnings.append(f"Receive and merge them first: {SCRIPT} receive")

    def show_warnings():
        for w in warnings:
            print(w)

    mine = bundles(folder, name, machine)
    if mine:
        mh = heads(repo, mine[0][2])
        if mh is not None and sorted(mh) == sorted(refs):
            print("no new commits")
            print(f"newest bundle: {mine[0][2]}")
            show_warnings()
            return 0

    if nothing_to_send(repo, other, refs):
        print(f"nothing to send: the last bundle from the {other} has the same files")
        show_warnings()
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
    if root is not None:
        print(f"Copy it to the {other}'s folder for this repo: <the {other}'s root>/{folder.name}/")
    else:
        print(f"Copy it to the {other}'s bundle folder for this repo.")
    cmd = f"{SCRIPT} receive"
    if all_repos:
        print(f"Then on the {other} run, in the hub: {cmd}")
    else:
        if not is_hub(repo):
            cmd += f" --repo <the {other}'s copy of {repo.name}>"
        if args.folder is not None:
            cmd += f" --folder {args.folder}"
        if args.name:
            cmd += f" --name {args.name}"
        print(f"Then on the {other} run: {cmd}")

    if root is not None and is_hub(repo) and (repo / "docs" / GUIDE).is_file():
        try:
            write_guide(repo, root)
            print(f"wrote {root / GUIDE} and {root / 'moving-machines.html'}")
        except Exception as e:  # the bundle exists; a guide copy is a courtesy
            print(f"could not write the guide copies: {e}", file=sys.stderr)

    for _, fname, path in bundles(folder, name, machine)[KEEP:]:
        mm = main_of(heads(repo, path))
        if mm is not None and contains(repo, mm):
            try:
                path.unlink()
                print(f"pruned {fname}")
            except OSError as e:
                print(f"could not prune {fname}: {e}", file=sys.stderr)
    show_warnings()
    return 0


# ---------------------------------------------------------------- receive


def damaged(path, stderr="") -> int:
    print(
        f"{path} is damaged or incomplete. The copy did not finish. "
        "Wait for Google Drive to finish, or copy the file again. Then run receive again.",
        file=sys.stderr,
    )
    if stderr.strip():
        print(stderr.strip(), file=sys.stderr)
    return 1


def cmd_receive(repo, name, machine, other, root, folder, bundle_arg) -> int:
    require_main(repo)
    dirty = dirty_tracked(repo)
    if dirty:
        print(f"Refusing: {repo} has uncommitted changes to tracked files:", file=sys.stderr)
        print(dirty, file=sys.stderr)
        print("Commit them first, then run receive again.", file=sys.stderr)
        return 1
    if bundle_arg:
        path = Path(bundle_arg).expanduser().resolve()
        if not path.is_file():
            raise Fail(f"{path} is not a file")
    else:
        theirs = bundles(folder, name, other)
        if not theirs:
            raise Fail(f"no bundle from {other} named {name}-* is in {folder}")
        path = theirs[0][2]

    m = BUNDLE_RE.match(path.name)
    if not m or m["name"] != name:
        raise Fail(
            f"{path.name} is not a name this script writes. Refusing it. "
            f"Bundles for this repo are named {name}-<UTC time>-<pc|mac>-<commit>.bundle"
        )
    if m["machine"] == machine:
        raise Fail(f"{path.name} was made here, on the {machine}; receive takes the {other}'s bundle")

    v = git(repo, "bundle", "verify", str(path))
    if v.returncode != 0:
        return damaged(path, v.stderr)
    hs = heads(repo, path)
    bmain = main_of(hs)
    if bmain is None:
        return damaged(path)
    if not bmain.startswith(m["sha"]):
        raise Fail(
            f"{path.name} names commit {m['sha']}, but the bundle's main is {bmain[:12]}. "
            "The name and the content differ; refusing it."
        )

    copied = None
    in_folder = folder.is_dir() and path.parent == folder.resolve()
    if not in_folder:
        dest = folder / path.name
        if dest.exists():
            if not filecmp.cmp(path, dest, shallow=False):
                raise Fail(f"{dest} already exists with different content; not overwriting it")
        else:
            if root is not None:
                folder.mkdir(exist_ok=True)
            elif not folder.is_dir():
                raise Fail(f"the bundle folder {folder} does not exist")
            tmp = folder / f".{path.name}.tmp-{os.getpid()}"
            try:
                tmp.write_bytes(path.read_bytes())
                os.replace(tmp, dest)
            finally:
                try:
                    tmp.unlink()
                except FileNotFoundError:
                    pass
            copied = dest
            print(f"copied {path.name} into {folder}")
        path = dest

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
        if copied is not None:
            try:
                copied.unlink()
            except OSError:
                pass
        return damaged(path, f.stderr)

    rm = f"refs/remotes/{other}/main"
    print(f"received {path.name}")
    print()
    print(f"== main ({other}/main)")
    log = out(repo, "log", "--oneline", f"refs/heads/main..{rm}").strip()
    have = contains(repo, bmain)
    same_files = (
        not have
        and out(repo, "rev-parse", "refs/heads/main^{tree}").strip() == out(repo, "rev-parse", f"{rm}^{{tree}}").strip()
    )
    to_merge = not have and not same_files
    if have:
        print("main has it already")
    elif same_files:
        print(log)
        print("the files are the same as in main")
    else:
        print(log)
        d = git(repo, "diff", "--stat", f"refs/heads/main...{rm}")
        if d.returncode == 0:
            print(d.stdout.rstrip())
        else:
            print("(no common commit with main, so no diff to show)")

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

    if to_merge:
        print()
        print("== merge")
        if current != "main":
            print(f"{current or 'a detached HEAD'} is checked out here. First: git checkout main")
        mt = git(repo, "merge-tree", "--write-tree", "--name-only", "--no-messages", "refs/heads/main", rm)
        if mt.returncode == 1:
            print("the merge will have conflicts in:")
            for ln in mt.stdout.splitlines()[1:]:
                if ln.strip():
                    print(f"  {ln}")
        elif mt.returncode != 0:
            print("(the merge couldn't be previewed for conflicts)")
        print(f"git merge --no-ff -m 'Merge {path.name}' {other}/{'main'}")

    if to_merge and is_hub(repo):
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
    common.add_argument("--repo", help="work on this one repo only (default: the hub, the agentsh fork and sssf-private)")
    common.add_argument("--machine", choices=["pc", "mac"], help="this machine (overrides bundle.json)")
    common.add_argument("--folder", help="the repo's subfolder name under the root (default: hub, or the repo folder's name without a leading sssf-)")
    common.add_argument("--dir", help="the whole bundle folder; the root is then not used and no guide copies are written")
    common.add_argument("--name", help="the bundle name (default: sssf-hub for the hub, else the repo folder's name)")
    p = argparse.ArgumentParser(
        prog="sssf-bundle.sh",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("make", parents=[common], help="leave a machine: write a full bundle into the folder")
    r = sub.add_parser("receive", parents=[common], help="arrive: fetch the other machine's newest bundle, never merge")
    r.add_argument("--bundle", help="a bundle file to receive instead of the newest one")
    sub.add_parser("list", parents=[common], help="list the bundles in the folder, newest first")
    return p


def top_level():
    r = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True,
        env={k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")},
    )
    return Path(r.stdout.strip()).resolve() if r.returncode == 0 else None


def run_all(args, hub: Path) -> int:
    if args.dir or args.folder is not None or args.name or getattr(args, "bundle", None):
        raise Fail("--dir, --folder, --name and --bundle work on one repo; add --repo <path>", 2)
    machine, other, root, _, repos = read_settings(args)
    targets = [("hub", hub, "hub", "sssf-hub")]
    for key, (_, folder, bname) in COMPANIONS.items():
        targets.append((key, companion_path(hub, key, repos), folder, bname))
    results = []
    for idx, (key, path, folder, bname) in enumerate(targets):
        if idx:
            print()
        print(f"=== {key}: {path}")
        sys.stdout.flush()
        fdir = root / folder
        try:
            if key != "hub" and not companion_there(path):
                print(f"skipped: {key} is not on this machine")
                if args.command == "receive":
                    theirs = bundles(fdir, bname, other)
                    if theirs:
                        print(f"newest bundle for it: {theirs[0][2]}")
                    print('See "The first time on a machine" in docs/moving-machines.md.')
                code = 0
            elif args.command == "make":
                code = cmd_make(path, bname, machine, other, root, fdir, args, all_repos=True)
            elif args.command == "receive":
                code = cmd_receive(path, bname, machine, other, root, fdir, None)
            else:
                code = cmd_list(path, bname, fdir)
        except Fail as e:
            sys.stdout.flush()
            print(str(e), file=sys.stderr)
            code = e.code
        sys.stdout.flush()
        sys.stderr.flush()
        results.append(code)
    if 3 in results:
        return 3
    return 1 if any(results) else 0


def run(argv) -> int:
    args = build_parser().parse_args(argv)
    if not sys.platform.startswith("linux"):
        raise Fail("the hub lives in Linux on both machines (WSL2 on the PC, the Lima VM on the Mac); run this there")
    if not args.repo:
        top = top_level()
        if top is not None and is_hub(top):
            return run_all(args, top)
    repo = resolve_repo(args)
    machine, other, root, folder = resolve_settings(args, repo)
    name = args.name or ("sssf-hub" if is_hub(repo) else repo.name)
    if args.repo and root is not None and not args.name:
        _, _, _, _, repos = read_settings(args)
        for key, path in repos.items():
            if same_path(path, repo):
                name = COMPANIONS[key][2]
    if args.command == "make":
        return cmd_make(repo, name, machine, other, root, folder, args)
    if args.command == "receive":
        return cmd_receive(repo, name, machine, other, root, folder, args.bundle)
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
