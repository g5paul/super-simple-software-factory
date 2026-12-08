#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
# /// script
# dependencies = []
# ///
"""/install — stamp the SSSF factory from the skill into the cwd. Idempotent.

Usage:
    sh <skill>/scripts/sssf_run.sh <skill>/scripts/install.py [--force] [--coding-agent pi|claude_code] [--chatgpt] [--container]
    sh adws/sssf_run.sh <skill>/scripts/install.py --update [--take PATH ...] [--keep PATH ...]
    sh adws/sssf_run.sh <skill>/scripts/install.py --add-roster chatgpt|claude_code|pi

Stamps: adws/ (modules + starter ADWs), adws/adw_data/prompt_engineering/
(the starter agents), adws/adw_sssf_config/sssf.config.yaml and repo.yaml, .env.sample,
.githooks/pre-push (a secret scan before every push, which the engineer turns
on with `git config core.hooksPath .githooks`), .gitignore entries. --container adds container/, to run the operator
session in a Podman container; run it again with
--container in an installed repo to add it later.
Existing files are skipped unless --force. --add-roster stamps a second
roster beside the repo's own, as sssf.config.<name>.yaml, for `just trial`.

Every stamped file's hash goes into adws/adw_sssf_config/stamp.json.
--update uses it to bring the repo up to this skill's version: a file that
still matches its record is replaced, a file the repo changed is kept and
listed, a missing file is added. --take PATH replaces a kept file anyway;
--keep PATH records that you reviewed it, so it stays quiet until the
skill's version of it changes again.

--update removes SSSF code the skill dropped, if the repo never changed it.
--update refuses, writing nothing, when stamp.json is malformed: restore it
with git checkout and run it again.

Install and --update also record the repo in the user's project registry
(~/.config/sssf/projects.json, or $SSSF_REGISTRY), which `just obs-all`
reads to show every repo in one dashboard.
"""

import argparse
import hashlib
import json
import os
import stat
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

TEMPLATES = Path(__file__).resolve().parent.parent / "templates"

# One starter roster per harness. Pi stays the default; claude_code stamps a
# roster that runs on the `claude` CLI and the subscription login.
ROSTERS = {
    "pi": TEMPLATES / "sssf.config.yaml",
    "claude_code": TEMPLATES / "sssf.config.claude_code.yaml",
}
# --chatgpt: still Pi, with every model on the ChatGPT subscription sign-in.
CHATGPT_ROSTER = TEMPLATES / "sssf.config.chatgpt.yaml"
# --add-roster: a second roster beside the repo's own, for `just trial`.
STARTERS = {**ROSTERS, "chatgpt": CHATGPT_ROSTER}
ADDED_ROSTER = re.compile(r"^adws/adw_sssf_config/sssf\.config\.([A-Za-z0-9_-]+)\.yaml$")

GITIGNORE_HEADER = "# sssf runtime"
GITIGNORE_ENTRIES = [
    "adws/adw_data/sessions/",
    "adws/adw_data/sssf.db*",
    "adws/adw_data/worktrees/",     # a --worktree run's folder, so the checkout stays clean
    "adws/adw_data/agent-cache/",  # agents' own tool caches under local_guard: agentsh
    ".env",
    # The ADWs are Python, so importing adw_modules writes bytecode next to it.
    # Chains that end in a commit phase call `git add -A`, so without this a
    # stamped repo commits its own .pyc files — 15 of them showed up in the
    # first repo that was ever installed into from scratch.
    "__pycache__/",
    "*.pyc",
    # `just obs` runs `bun install` inside the skill. The same `git add -A`
    # would then commit the visualizer's packages with the next phase.
    ".claude/skills/sssf/apps/visualizer/node_modules/",
    # `just obs` also builds the UI into dist/ there, for the same reason.
    ".claude/skills/sssf/apps/visualizer/dist/",
]


STAMP = Path("adws/adw_sssf_config/stamp.json")
DB = "adws/adw_data/sssf.db"


# What a tool leaves in the skill's own folders while someone works on it. A
# ruff check in templates/ once stamped its cache into a repo as SSSF files.
TOOL_CACHES = {"__pycache__", ".ruff_cache", ".pytest_cache", ".mypy_cache"}


def targets(root: Path, roster: Path, container: bool = False,
            added: list[tuple[Path, str]] = ()) -> list[tuple[Path, Path]]:
    """Every (template, destination) pair the factory is made of."""
    pairs: list[tuple[Path, Path]] = []

    def add(src: Path, dest: Path) -> None:
        if src.is_dir():
            for child in sorted(src.iterdir()):
                if child.name not in TOOL_CACHES:
                    add(child, dest / child.name)
        else:
            pairs.append((src, dest))

    add(TEMPLATES / "adws", root / "adws")
    add(TEMPLATES / "prompt_engineering", root / "adws" / "adw_data" / "prompt_engineering")
    add(TEMPLATES / "harness_engineering", root / "adws" / "adw_data" / "harness_engineering")
    add(roster, root / "adws" / "adw_sssf_config" / "sssf.config.yaml")
    for src, rel in added:
        add(src, root / rel)
    add(TEMPLATES / "repo.yaml", root / "adws" / "adw_sssf_config" / "repo.yaml")
    add(TEMPLATES / "env.sample", root / ".env.sample")
    # The recipes are part of the operating experience, and several cookbooks
    # plus the run banner tell you to use them, so a stamped repo has to have
    # them. A repo with its own justfile loads them as a module, and then they
    # are stamped into sssf.just. Otherwise they are the justfile, skipped like
    # any other file if the repo already has one.
    add(TEMPLATES / "justfile", root / (MODULE if loads_module(root) else "justfile"))
    # A gitleaks scan of every push, and a refusal of any push from an agent.
    # Tracked, so it travels with the repo; git runs it only once the clone
    # opts in, which is the engineer's step (hook_steps).
    add(TEMPLATES / "githooks", root / ".githooks")
    if container:
        add(TEMPLATES / "container", root / "container")
    return pairs


def hook_steps(root: Path) -> list[str]:
    """What the engineer has to do before git runs .githooks/pre-push here.

    install.py doesn't set core.hooksPath itself: it changes what git runs on
    every push from this clone, so a person decides it, and an agent's
    permission check refuses it anyway. Setting it also switches off any hook
    in .git/hooks, so those are named first."""
    def git(*args: str) -> str:
        result = subprocess.run(["git", "-C", str(root), *args],
                                capture_output=True, text=True, check=False)
        return result.stdout.strip() if result.returncode == 0 else ""

    if not (root / ".githooks" / "pre-push").is_file() or not git("rev-parse", "--git-dir"):
        return []
    lines = []
    current = git("config", "--get", "core.hooksPath")
    if current == ".githooks":
        lines.append("pre-push secret scan: on (core.hooksPath is .githooks)")
    else:
        lines.append("git config core.hooksPath .githooks   # turns on the pre-push secret scan;")
        lines.append("   you run this, not an agent")
        if current:
            lines.append(f"   core.hooksPath is {current} now; this replaces it, so move its hooks over first")
        else:
            common = Path(git("rev-parse", "--path-format=absolute", "--git-common-dir"))
            own = sorted(h.name for h in (common / "hooks").glob("*")
                         if h.is_file() and not h.name.endswith(".sample"))
            if own:
                lines.append(f"   it switches off .git/hooks/{', .git/hooks/'.join(own)}:")
                lines.append("   merge what they do into .githooks first")
    if not shutil.which("gitleaks"):
        lines.append("install gitleaks 8.30.1 or later: until then the hook refuses every push")
    return lines


def added_rosters(record: dict) -> list[tuple[Path, str]]:
    """The rosters --add-roster stamped, kept current like any stamped file."""
    return [(TEMPLATES / entry["source"], rel) for rel, entry in sorted(record["files"].items())
            if ADDED_ROSTER.match(rel)]


def add_roster(root: Path, name: str) -> int:
    """Stamp a starter roster as sssf.config.<name>.yaml, beside the repo's own."""
    if not (root / STAMP).is_file():
        print(f"no SSSF install in {root}: run install.py first", file=sys.stderr)
        return 1
    rel = f"adws/adw_sssf_config/sssf.config.{name}.yaml"
    dest = root / rel
    if dest.exists():
        print(f"{rel} is already here; --update keeps it current", file=sys.stderr)
        return 1
    record = load_stamp(root)
    src = STARTERS[name]
    copy(src, dest)
    record["files"][rel] = {"source": src.relative_to(TEMPLATES).as_posix(), "sha256": sha256(src)}
    save_stamp(root, record)
    print(f"added roster {name}: {rel}")
    if name == "chatgpt":
        print("  sign Pi into ChatGPT: pi, then /login, pick openai; and set "
              "SSSF_PI_AUTH=subscription in .env")
    elif name == "claude_code":
        print("  claude auth status   # must be logged in")
    print(f"  race it against the repo's own: just trial \"<request>\" main {name}")
    print("  a third attempt needs max_worktree_runs: 3 in adws/adw_sssf_config/repo.yaml")
    return 0


def has_container(record: dict) -> bool:
    """A repo gets container/ only by asking for it, and keeps it current from then on."""
    return any(rel.startswith("container/") for rel in record["files"])


MODULE = "sssf.just"
MOD_LINE = re.compile(r"^\s*mod\s+sssf(\s+['\"]sssf\.just['\"])?\s*$", re.MULTILINE)


def loads_module(root: Path) -> bool:
    """True when the repo's own justfile loads SSSF's recipes with `mod sssf`."""
    justfile = root / "justfile"
    return justfile.is_file() and MOD_LINE.search(justfile.read_text()) is not None


REPO_SCRIPT = ".claude/skills/sssf/scripts/install.py"


def _in_repo(root: Path) -> bool:
    return Path(__file__).resolve() == (root / REPO_SCRIPT).resolve()


def own_launch(root: Path) -> str:
    """How to launch this install.py from `root` with no uv config read."""
    here = Path(__file__).resolve()
    in_repo = _in_repo(root)
    script = REPO_SCRIPT if in_repo else shlex.quote(str(here))
    if (root / "adws/sssf_run.sh").is_file():
        launcher = "adws/sssf_run.sh"
    elif in_repo:
        launcher = ".claude/skills/sssf/scripts/sssf_run.sh"
    else:
        launcher = shlex.quote(str(here.parent / "sssf_run.sh"))
    return f"sh {launcher} {script}"


def review_commands(root: Path) -> tuple[str, str]:
    """The take and keep lines the update prints for a file left to review.

    Never raises on the recipe file: one it can't read or decode gets the launcher
    form, as when the recipes are missing. Only this function reads leniently."""
    module = loads_module(root)
    recipes = root / (MODULE if module else "justfile")
    try:
        text = recipes.read_text() if _in_repo(root) and recipes.is_file() else ""
    except (OSError, UnicodeError):
        text = ""
    if (re.search(r"^take PATH:", text, re.MULTILINE)
            and re.search(r"^keep PATH:", text, re.MULTILINE)):
        j = "just sssf" if module else "just"
        return f"{j} take <path>", f"{j} keep <path>"
    launch = own_launch(root)
    return f"{launch} --update --take <path>", f"{launch} --update --keep <path>"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def is_sssf_code(rel: str) -> bool:
    """Code a repo is not meant to edit. quality.py is the exception: it holds
    the repo's own test, lint, and typecheck commands."""
    if rel == "adws/adw_modules/quality.py":
        return False
    if rel == MODULE:
        return True        # SSSF's recipes; the repo's own go in its justfile
    parts = rel.split("/")
    return (rel.startswith("adws/adw_modules/")
            or (len(parts) == 2 and parts[0] == "adws" and parts[1].startswith("adw_")
                and parts[1].endswith(".py")))


def retire(root: Path, rel: str, digest: str) -> str:
    """Delete a retired file whose hash still matches its record, walking from the repo
    root by open directory handles so nothing is re-resolved between check and unlink.
    Returns "removed", "absent" (nothing there: drop the record) or "keep"."""
    rel_path = Path(rel)
    if rel_path.is_absolute() or ".." in rel_path.parts or "." in rel_path.parts[:-1]:
        return "keep"
    *parents, name = rel_path.parts
    fds = []
    try:
        fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
        fds.append(fd)
        for part in parents:
            fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=fd)
            fds.append(fd)
        try:
            kind = os.lstat(name, dir_fd=fd).st_mode
        except FileNotFoundError:
            return "absent"
        flags = os.O_RDONLY | os.O_NONBLOCK
        if not stat.S_ISLNK(kind):
            flags |= os.O_NOFOLLOW
        # A link to a regular file is judged by its content; only the link is unlinked.
        leaf = os.open(name, flags, dir_fd=fd)
        try:
            if not stat.S_ISREG(os.fstat(leaf).st_mode):
                return "keep"
            with os.fdopen(os.dup(leaf), "rb") as handle:
                if hashlib.sha256(handle.read()).hexdigest() != digest:
                    return "keep"
        finally:
            os.close(leaf)
        os.unlink(name, dir_fd=fd)
        return "removed"
    except FileNotFoundError:
        return "absent"
    except OSError:
        return "keep"
    finally:
        for open_fd in fds:
            os.close(open_fd)


def load_stamp(root: Path) -> dict:
    path = root / STAMP
    return json.loads(path.read_text()) if path.is_file() else {"files": {}}


CONFIG = "adws/adw_sssf_config/sssf.config.yaml"
SHA256_HEX = re.compile(r"[0-9a-f]{64}")
SURROGATE = re.compile("[\ud800-\udfff]")   # the only str a UTF-8 encode rejects
# Every roster template an install has ever recorded; all still ship.
STARTER_SOURCES = frozenset(p.relative_to(TEMPLATES).as_posix() for p in STARTERS.values())


def read_stamp(root: Path) -> tuple[dict, list[str]]:
    """Read and check stamp.json for --update. Returns (record, problems).

    The file is read and parsed once, in one try, and the caller uses the returned
    dict for everything after, so an agent rewriting the file mid-update can't make
    the check and a later read disagree. Roster records are narrowed to a shipped
    starter as their `source`, because that source becomes a path under TEMPLATES
    that the copy loop reads; any other value would crash it partway through.
    The record is encoded the way save_stamp will encode it, inside the same try,
    so a stamp nested too deeply to save is refused before anything is written.
    Everything that read_stamp accepts saves.
    """
    try:
        record = json.loads((root / STAMP).read_text(encoding="utf-8"))
        stamp_text(record)   # what save_stamp will write: a stamp that can't save is malformed
    except FileNotFoundError:
        return {"files": {}}, []
    except OSError:
        return {}, ["stamp.json can't be read"]
    except ValueError:
        return {}, ["stamp.json is not valid UTF-8 JSON"]
    except RecursionError:
        return {}, ["stamp.json is nested too deeply"]
    if not isinstance(record, dict):
        return {}, ["stamp.json is not a JSON object"]
    files = record.get("files")
    if not isinstance(files, dict):
        return {}, ['stamp.json has no "files" object']
    problems = []
    if "skill" in record:
        skill = record["skill"]
        if not isinstance(skill, str) or SURROGATE.search(skill):
            problems.append('"skill" is not text')
    for rel, entry in sorted(files.items()):
        reasons = []
        if not isinstance(rel, str):
            reasons.append("key is not text")
        else:
            if "\x00" in rel:
                reasons.append("key holds a null byte")
            if SURROGATE.search(rel):
                reasons.append("key is not UTF-8 text")
        if not isinstance(entry, dict):
            reasons.append("not an object")
        else:
            source = entry.get("source")
            if not isinstance(source, str):
                reasons.append('"source" missing or not text')
            digest = entry.get("sha256")
            if not isinstance(digest, str) or not SHA256_HEX.fullmatch(digest):
                reasons.append('"sha256" missing or not 64 lowercase hex characters')
            if (isinstance(source, str) and source not in STARTER_SOURCES
                    and isinstance(rel, str) and (rel == CONFIG or ADDED_ROSTER.match(rel))):
                reasons.append('"source" is not a starter roster')
        if reasons:
            problems.append(f"record {json.dumps(rel)}: {'; '.join(reasons)}")
    return record, problems


def differs_from_commit(source: Path, pairs: list) -> bool:
    """True when a template this run read is not the one `source`'s HEAD holds,
    or a template HEAD holds is missing from the skill folder this script is in.
    A failed git call counts as differing."""
    ls = subprocess.run(["git", "-C", str(source), "ls-tree", "-r", "-z", "HEAD", "--", "templates"],
                        capture_output=True, text=True, check=False)
    if ls.returncode != 0:
        return True
    committed: dict[str, str] = {}
    for entry in ls.stdout.split("\0"):
        meta, _, path = entry.partition("\t")
        if path:
            committed[path] = meta.split()[2]
    if any(not (TEMPLATES.parent / path).exists() for path in committed):
        return True
    srcs = [src for src, _dst in pairs]
    rels = []
    for src in srcs:
        try:
            # the path install.py read, not where a link points: TEMPLATES is already resolved
            rels.append(Path(src).relative_to(TEMPLATES.parent).as_posix())
        except ValueError:
            return True
    if not srcs:
        return False
    hashed = subprocess.run(["git", "-C", str(source), "hash-object", "--no-filters", "--stdin-paths"],
                            input="".join(f"{src}\n" for src in srcs),
                            capture_output=True, text=True, check=False)
    ids = hashed.stdout.split()
    if hashed.returncode != 0 or len(ids) != len(srcs):
        return True
    return any(committed.get(rel) != blob for rel, blob in zip(rels, ids))


def skill_version(root: Path, pairs: list) -> str | None:
    """The last commit that changed the skill this install or update came
    from, "+dirty" when a template this run read is not that commit's. A later
    commit outside the skill folder, a hub doc, would name a skill the repo
    didn't get anything from. Without it, a docs-only update leaves stamp.json
    as it was, and only a commit message says which skill the repo is on.

    "+dirty" happens when install.py runs from a working tree with uncommitted
    template changes (the hub's hub-update, or a first install run straight
    from a checkout). The source's own uncommitted changes don't count:
    `just sssf-update` leaves them out.

    The source is SSSF_SOURCE when set, else the skill this script lives in.
    A copy inside the repo being stamped is not a source: its git history is
    the repo's, not the skill's.
    """
    source = Path(os.environ.get("SSSF_SOURCE") or TEMPLATES.parent).expanduser().resolve()
    if source == root.resolve() or root.resolve() in source.parents:
        return None

    log = subprocess.run(["git", "-C", str(source), "log", "-1", "--format=%h", "--", "."],
                         capture_output=True, text=True, check=False)
    sha = log.stdout.strip() if log.returncode == 0 else ""
    if not sha:
        return None
    return sha + ("+dirty" if differs_from_commit(source, pairs) else "")


def skill_change(root: Path, src: Path, base_sha256: str) -> str | None:
    """A git command that shows the skill's own change to `src`: from the
    template a repo was stamped with, to the template now.

    The printed `compare` diff is the repo's file against the new template,
    which mixes that change with every edit the repo made. To merge the
    change by hand, this is the diff to read. It looks back through the
    history of whichever git repo holds the template (the skill source, or
    the repo's own copy of the skill) for the version the stamp recorded.
    HEAD comes first: when HEAD has that version, the diff from HEAD is the same
    one, and a session reads an older commit's hash as a stale hint.
    """
    def git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, check=False)

    top = git(src.parent, "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return None
    top_dir = Path(top.stdout.decode().strip()).resolve()
    rel = src.resolve().relative_to(top_dir).as_posix()
    commits = ["HEAD"] + git(top_dir, "log", "--format=%h", "-n", "200", "--", rel).stdout.decode().split()
    for commit in commits:
        blob = git(top_dir, "show", f"{commit}:{rel}")
        if blob.returncode == 0 and hashlib.sha256(blob.stdout).hexdigest() == base_sha256:
            where = "" if top_dir == root.resolve() else f"-C {top_dir} "
            return f"git {where}diff {commit} -- {rel}"
    return None


def stamp_text(record: dict) -> str:
    return json.dumps(record, indent=2, sort_keys=True) + "\n"


def save_stamp(root: Path, record: dict) -> None:
    path = root / STAMP
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(stamp_text(record))


def copy(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def ensure_gitignore(root: Path, stamped: list) -> None:
    gitignore = root / ".gitignore"
    existing = gitignore.read_text().splitlines() if gitignore.exists() else []
    missing = [e for e in GITIGNORE_ENTRIES if e not in existing]
    if not missing:
        return
    if GITIGNORE_HEADER in existing:
        # Join the block an earlier install wrote, at its last line, rather
        # than start another one: each update used to add its own header.
        end = existing.index(GITIGNORE_HEADER) + 1
        while end < len(existing) and existing[end].strip() and not existing[end].startswith("#"):
            end += 1
        lines = existing[:end] + missing + existing[end:]
    else:
        lines = existing + ["", GITIGNORE_HEADER] + missing
    gitignore.write_text("\n".join(lines) + "\n")
    stamped.append(f"{gitignore} (+{len(missing)} entries)")


def registry_path() -> Path:
    if os.environ.get("SSSF_REGISTRY"):
        return Path(os.environ["SSSF_REGISTRY"])
    config = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(config) / "sssf" / "projects.json"


def register(root: Path) -> None:
    """Record the repo for `just obs-all`. A repo keeps its name once it has one;
    a second repo with the same folder name gets its parent folder's name too."""
    path = registry_path()
    try:
        data = json.loads(path.read_text()) if path.is_file() else {}
        projects = data.setdefault("projects", {})
        listed = [n for n, entry in projects.items() if entry.get("root") == str(root)]
        if listed:
            print(f"  dashboard: listed as {listed[0]} in {path}")
            return
        name, n = root.name, 1
        if name in projects:
            name = f"{root.parent.name}-{root.name}"
        while name in projects:
            n += 1
            name = f"{root.parent.name}-{root.name}-{n}"
        projects[name] = {"root": str(root), "db": DB}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
        print(f"  dashboard: registered as {name} in {path}")
    except (OSError, ValueError) as err:
        # The dashboard is a convenience; an install must not fail over it.
        print(f"  could not record this repo in {path}: {err}")


def keep_executable(root: Path, pairs) -> int:
    """Every adws/adw_*.py runs by its first line, so it must be executable. copy2 keeps
    the template's mode, but an update never copies a file that is already current or
    that the repo changed, so a copy installed at 100644 would stay that way. A mode is
    not content: the stamp's hashes are of the bytes. Returns how many it changed."""
    changed = 0
    for _, dest in pairs:
        if dest.parent == root / "adws" and dest.name.startswith("adw_") \
                and dest.suffix == ".py" and dest.is_file() and not dest.is_symlink():
            mode = dest.stat().st_mode
            if mode & 0o111 != 0o111:
                dest.chmod(mode | 0o111)
                changed += 1
    return changed


def install(root: Path, roster: Path, force: bool, container: bool = False) -> int:
    record = load_stamp(root)
    stamped, skipped = [], []
    pairs = targets(root, roster, container or has_container(record), added_rosters(record))
    for src, dest in pairs:
        rel = dest.relative_to(root).as_posix()
        entry = {"source": src.relative_to(TEMPLATES).as_posix(), "sha256": sha256(src)}
        if dest.exists() and not force:
            skipped.append(str(dest))
            if sha256(dest) == entry["sha256"]:
                record["files"][rel] = entry
            elif rel not in record["files"] and not rel.startswith("adws/"):
                # The repo's own justfile or .env.sample, there before SSSF.
                # Record it as kept, as `--update --keep` would, so the first
                # update does not flag a file SSSF never wrote. Files under
                # adws/ stay unrecorded: a leftover from an older install is
                # SSSF's, and an update still needs to replace it.
                record["files"][rel] = entry
            continue
        copy(src, dest)
        record["files"][rel] = entry
        stamped.append(str(dest))
    keep_executable(root, pairs)
    version = skill_version(root, pairs)
    if version:
        record["skill"] = version
    save_stamp(root, record)
    ensure_gitignore(root, stamped)

    print(f"sssf installed into {root}")
    register(root)
    print(f"  skill: {version or 'unknown (no git source)'}")
    print(f"  stamped: {len(stamped)} file(s)")
    for s in stamped:
        print(f"    + {s}")
    if skipped:
        print(f"  skipped (already exist, use --force to overwrite): {len(skipped)}")
    return 0


def update(root: Path, default_roster: Path, take: set[str], keep: set[str]) -> int:
    if not (root / "adws" / "adw_modules").is_dir():
        print(f"no SSSF install in {root}: run install.py first", file=sys.stderr)
        return 1
    record, problems = read_stamp(root)
    if problems:
        print(f"refusing to update: {STAMP} is malformed, and nothing was written",
              file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print("restore it from git, see who changed it, then run the update again:\n"
              f"  git checkout -- {STAMP}\n"
              f"  git log -- {STAMP}\n"
              f"  {own_launch(root)} --update", file=sys.stderr)
        return 1
    files = record["files"]
    config = CONFIG
    config_text = (root / config).read_text() if (root / config).is_file() else ""
    if config in files:
        roster = TEMPLATES / files[config]["source"]
    elif "coding_agent: claude_code" in config_text:
        roster = ROSTERS["claude_code"]     # stamped before stamp.json recorded the roster
    else:
        roster = default_roster

    pairs = targets(root, roster, has_container(record), added_rosters(record))
    if loads_module(root) and files.get("justfile", {}).get("source") == "justfile":
        # The repo's own justfile, recorded as kept before sssf.just was
        # tracked. SSSF's recipes are in sssf.just now, so it has no claim on it.
        del files["justfile"]
    unknown = (take | keep) - {dest.relative_to(root).as_posix() for _, dest in pairs}
    if unknown:
        print(f"not a stamped file: {', '.join(sorted(unknown))}", file=sys.stderr)
        return 1
    if take & keep:
        print(f"both --take and --keep: {', '.join(sorted(take & keep))}", file=sys.stderr)
        return 1

    added, updated, review, reviewed, customized, current = [], [], [], [], [], 0
    for src, dest in pairs:
        rel = dest.relative_to(root).as_posix()
        entry = {"source": src.relative_to(TEMPLATES).as_posix(), "sha256": sha256(src)}
        base = files.get(rel)
        if not dest.exists():
            copy(src, dest)
            added.append(rel)
        elif sha256(dest) == entry["sha256"]:
            current += 1
        elif rel in take or (base and base["sha256"] == sha256(dest)):
            # Unchanged since the last stamp, or the user asked for it.
            copy(src, dest)
            updated.append(rel)
        elif base is None and is_sssf_code(rel):
            copy(src, dest)
            updated.append(f"{rel}  (SSSF code, no stamp record yet)")
        elif rel in keep:
            # Reviewed: the repo's version stays, measured against this template.
            reviewed.append(rel)
        elif base and base["sha256"] == entry["sha256"]:
            # Changed in this repo, but the skill's version has not moved since
            # the stamp, so there is nothing new to merge. quality.py lives here.
            customized.append(rel)
            continue
        else:
            # Changed in this repo, and the skill's version moved (or was never
            # recorded). Keep the old record so the next update still knows the base.
            review.append((rel, src, skill_change(root, src, base["sha256"]) if base else None))
            continue
        files[rel] = entry
    made_executable = keep_executable(root, pairs)
    version = skill_version(root, pairs)
    if version:
        record["skill"] = version
    sources = {src.relative_to(TEMPLATES).as_posix() for src, _ in pairs}
    gone = sorted(rel for rel, entry in files.items() if entry["source"] not in sources)
    removed = []
    for rel in list(gone):
        path = root / rel
        if not is_sssf_code(rel):
            continue
        outcome = retire(root, rel, files[rel]["sha256"])
        if outcome == "keep":
            continue
        del files[rel]
        gone.remove(rel)
        if outcome == "removed":
            removed.append(rel)
    save_stamp(root, record)
    gitignore: list = []
    ensure_gitignore(root, gitignore)

    print(f"sssf updated in {root}")
    register(root)
    if made_executable:
        print(f"  made executable: {made_executable}")
    if version:
        print(f"  skill: {version}")
    elif record.get("skill"):
        # Run by hand from the repo's copy, e.g. for --keep: there is no skill
        # source to read, and the recorded version still stands.
        print(f"  skill: {record['skill']} (as recorded; this run read the repo's own copy)")
    else:
        print("  skill: unknown (no git source)")
    print(f"  updated: {len(updated)}")
    for rel in updated:
        print(f"    ~ {rel}")
    print(f"  added: {len(added)}")
    for rel in added:
        print(f"    + {rel}")
    print(f"  up to date: {current}")
    # A run.sh change takes effect at the next container start; only a new
    # Containerfile needs a new image.
    container = [rel.split()[0] for rel in updated + added if rel.startswith("container/")]
    container += [rel for rel, _, _ in review if rel.startswith("container/")]
    if container:
        rebuild = any(rel.endswith("Containerfile") for rel in container)
        print("  container: " + ("the Containerfile changed: run container/build.sh, then "
                                 "restart the container session" if rebuild else
                                 "no rebuild needed; restart the container session to use it"))
    print(f"  customized: {len(customized)} (changed in this repo; nothing new in the skill's version)")
    for rel in customized:
        print(f"    = {rel}")
    if reviewed:
        print(f"  kept as reviewed: {len(reviewed)}")
        for rel in reviewed:
            print(f"    = {rel}")
    print(f"  to review: {len(review)} (changed in this repo, and the skill's version is "
          "newer or was never recorded)")
    for rel, src, change in review:
        print(f"    ! {rel}")
        if change:
            print(f"        the skill's change, to copy in: {change}")
        print(f"        yours against the skill's: diff {src} {rel}")
    if review:
        print("  for each, one of:")
        take_cmd, keep_cmd = review_commands(root)
        print(f"    {take_cmd}   # use the skill's version")
        print(f"    {keep_cmd}   # keep yours, after copying in any skill change you want")
    for line in gitignore:
        print(f"  + {line}")
    if removed:
        print(f"  removed: {len(removed)} (SSSF code the skill no longer ships)")
        for rel in removed:
            print(f"    - {rel}")
    if gone:
        print(f"  no longer in the skill (left in place): {len(gone)}")
        for rel in gone:
            print(f"    - {rel}")
    for line in hook_steps(root):
        print(f"  {line}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--force", action="store_true", help="overwrite existing files")
    mode.add_argument("--update", action="store_true",
                      help="bring an installed repo up to this skill's version, "
                           "keeping files the repo changed")
    parser.add_argument("--take", action="append", default=[], metavar="PATH",
                        help="with --update: replace this kept file anyway (repeatable)")
    parser.add_argument("--keep", action="append", default=[], metavar="PATH",
                        help="with --update: keep this file and mark it reviewed (repeatable)")
    parser.add_argument("--coding-agent", choices=sorted(ROSTERS), default="pi",
                        help="which starter roster to stamp (default: pi)")
    parser.add_argument("--chatgpt", action="store_true",
                        help="stamp the Pi roster for a ChatGPT subscription sign-in")
    parser.add_argument("--add-roster", choices=sorted(STARTERS), metavar="NAME",
                        help="stamp a starter roster as sssf.config.<NAME>.yaml beside the "
                             f"repo's own, for `just trial`: {', '.join(sorted(STARTERS))}")
    parser.add_argument("--container", action="store_true",
                        help="also stamp container/, to run the operator session in a "
                             "Podman container")
    args = parser.parse_args()
    if (args.take or args.keep) and not args.update:
        parser.error("--take and --keep need --update")
    if args.chatgpt and args.coding_agent != "pi":
        parser.error("--chatgpt runs on Pi; leave out --coding-agent")
    roster = CHATGPT_ROSTER if args.chatgpt else ROSTERS[args.coding_agent]

    root = Path.cwd().resolve()
    if args.add_roster:
        if args.update or args.force or args.container:
            parser.error("--add-roster runs on its own")
        return add_roster(root, args.add_roster)
    if args.update:
        return update(root, roster,
                      {Path(p).as_posix() for p in args.take},
                      {Path(p).as_posix() for p in args.keep})

    if args.container and args.update:
        parser.error("--container is an install option; run install.py --container to add it")
    adding = args.container and (root / STAMP).is_file()
    code = install(root, roster, args.force, args.container)
    if adding:
        # Added to a repo that is already set up: the rest of the steps were done.
        print("\nnext steps (container only; the rest of the install is unchanged):")
        print("  keep container/ out of package builds, as with adws/ and .claude/")
        print("  claude setup-token, then save it as described in cookbooks/install.md;")
        print("     skip this if ~/.config/sssf-container/token.env exists: every repo shares it")
        print("  a pi roster also needs the host signed in to pi: run `pi`, then /login (openai)")
        print("  container/run.sh          # builds the image on first use, then starts claude")
        return code
    # The recipes are `just demo` when SSSF's justfile is the repo's, and
    # `just sssf demo` when the repo's own justfile loads them as a module.
    j = "just sssf" if loads_module(root) else "just"
    own = not loads_module(root) and load_stamp(root)["files"].get("justfile", {}).get(
        "sha256") != sha256(root / "justfile")
    print("\nnext steps:")
    if args.coding_agent == "claude_code":
        print("  1. claude auth status    # must be logged in; no API key needed")
    elif args.chatgpt:
        print("  1. pi, then /login, pick openai     # sign Pi into ChatGPT; no API key needed")
        print("     pi auth check --provider openai --json   # must say \"authType\": \"oauth\"")
        print("     cp .env.sample .env, then set SSSF_PI_AUTH=subscription")
    else:
        print("  1. cp .env.sample .env   # then set the key(s) your roster needs")
    if own:
        print("     this repo has its own justfile, so SSSF's recipes are not in it:")
        print("     add  mod sssf 'sssf.just'  to it and run install.py again")
    print(f"  2. {j} demo".ljust(27) + "# two cheap read-only runs, end to end")
    print(f"  3. {j} sessions".ljust(27) + "# what just happened")
    print(f"  4. {j} obs".ljust(27) + "# the trace UI, needs bun")
    print(f"     {j} obs-all".ljust(27) + "# every repo SSSF is installed in, one dashboard")
    dirs = ("adws/, .claude/ and container/" if (root / "container/run.sh").is_file()
            else "adws/ and .claude/")
    print(f"  5. exclude {dirs} from repo-wide lint, format, typecheck,")
    print("     and package builds, and .githooks/ from package builds")
    print("     (see cookbooks/install.md, post-install checklist)")
    hooks = hook_steps(root)
    if hooks:
        print(f"  6. {hooks[0]}")
        for line in hooks[1:]:
            print(f"     {line}")
    if (root / "container/run.sh").is_file():
        print("  container: the operator session can run in Podman, with no permission prompts")
        print("     claude setup-token, then save it as described in cookbooks/install.md")
        print("     a pi roster also needs the host signed in to pi: run `pi`, then /login (openai)")
        print("     container/run.sh          # builds the image on first use, then starts claude")
    print("\n  no just? the raw form of step 2 is:")
    print("     sh adws/sssf_run.sh adws/adw_prompt.py \"say hello\" --agent scout")
    return code


if __name__ == "__main__":
    sys.exit(main())
