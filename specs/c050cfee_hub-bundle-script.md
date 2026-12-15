# Plan: `tools/hub_bundle.py`, moving the hub between machines with git bundles

Step 1 of `docs/designs/hub-on-mac.md`. The brief is `specs/tasks/hub-bundle.md`; read it, and the design's "What moves, and how" section, before you start. This plan settles what the brief leaves open.

## Files

| Path | Change |
|---|---|
| `tools/hub_bundle.py` | New. The script: one file, standard library only |
| `tools/tests/test_hub_bundle.py` | New. The pytest tests |
| `docs/moving-machines.md` | New. The how-to |
| `docs/README.md` | One new row under "This hub's records" |
| `docs/designs/hub-on-mac.md` | Name the script, mark step 1 built |
| `docs/open.md` | The "Hub on the Mac" row names `hub-bundle.sh`; update it |

Touch nothing else. `adws/`, `.claude/`, `specs/`, `justfile`, `local.just`, `pytest.ini`, `CLAUDE.md` and `app_docs/` are closed. Add no `conftest.py`, no `tools/__init__.py` and no `tools/tests/__init__.py`: the root `pytest.ini` already makes the repo root pytest's rootdir, and the tests run the script as a subprocess.

## Two facts about git, tried on this machine (git 2.43)

1. **`git bundle verify` passes a truncated bundle.** It reads the header and checks prerequisites; it doesn't read the pack. A bundle cut to 300 KB of 600 KB verified with exit 0, and so did one cut to 20 bytes (it then lists no refs). `git fetch` from the 300 KB one failed with `fatal: early EOF`, exit 1, and created no ref. So `receive` can't rely on `verify` alone: see `receive` step 2 below.
2. `git for-each-ref --format='%(refname)' ... | git bundle create <file> --stdin` works, and `git fetch --no-tags --no-write-fetch-head <bundle> '+refs/heads/*:refs/remotes/mac/*'` creates `refs/remotes/mac/main` and writes no `FETCH_HEAD`.

## `tools/hub_bundle.py`

Run as `python3 -I tools/hub_bundle.py <command>`. Start the file with `#!/usr/bin/env python3` and a module docstring that gives the three commands, the settings file and a pointer to `docs/moving-machines.md`. Keep it working on Python 3.10 and later. Use `argparse` with subcommands `make`, `receive` and `list`; the docstring and each option's `help=` are the help text.

### Conventions

- **Exit codes.** 0 done; 1 a refusal or an error (the message goes to stderr); 2 a usage or settings problem (argparse's own code); 3 `receive` printed STOP. Everything `receive`, `make` and `list` report normally goes to stdout.
- **Linux only.** If `sys.platform` isn't `linux`, print that the hub lives in Linux on both machines (WSL2 on the PC, the Lima VM on the Mac) and exit 1.
- **Git calls.** One helper runs `git -C <repo> ...` with `subprocess.run`, a list argv, never a shell. It removes `GIT_DIR`, `GIT_WORK_TREE` and `GIT_INDEX_FILE` from the environment, so `--repo` decides the repo. Judge each call by its exit status.
- **Two seams for the tests,** both environment variables, both named in the docstring as test seams:
  - `HUB_BUNDLE_PROC`: the folder to read instead of `/proc`.
  - `HUB_BUNDLE_NOW`: a time in the bundle-name format (`20261214T200415Z`) to use instead of the clock. Bundle names have one-second resolution, so the tests need it to make several bundles quickly.

### Options (all three commands)

- `--repo PATH`: default `git rev-parse --show-toplevel` of the current folder. Not a git repo: exit 2 with a message.
- `--machine pc|mac` and `--dir PATH`: override `~/.config/sssf/bundle.json` (`Path.home()`, so `HOME` moves it). Read the file only for a value the flags didn't give. If a value is still missing, or `machine` isn't `pc` or `mac`, or the file isn't valid JSON, exit 2 and print the path and an example: `{"machine": "pc", "dir": "/path/to/bundle/folder"}`. The other machine is the other of the two.
- The bundle folder must already exist. If it doesn't, exit 1 and say so; don't create it. On the Mac it's a Lima mount, and creating it would hide a mount that isn't there.
- `--name NAME`: default `sssf-hub` when `<repo>/adws/adw_guard_change.py` is a file and `<repo>/.claude/skills/sssf/` is a folder (call this "the repo is the hub"), else the repo folder's name.
- `receive` only: `--bundle FILE`.

### Shared helpers

- **Bundle names.** `<name>-<%Y%m%dT%H%M%SZ>-<machine>-<short sha>.bundle`. Parse with a full match of `^(?P<name>.+)-(?P<time>\d{8}T\d{6}Z)-(?P<machine>pc|mac)-(?P<sha>[0-9a-f]{4,40})\.bundle$`, and keep only entries whose `name` group equals the name exactly (so `sssf-hub` never picks up another repo's bundles). Anything that doesn't match in full is ignored: the script's own temporary file, git's `.lock`, and a sync tool's `.part` or `.tmp` file. "Newest" means the latest time in the name.
- **A bundle's refs.** `git bundle list-heads <file>` gives `<sha> <refname>` lines. A failed call, or no `refs/heads/main` line, means the bundle is unreadable.
- **"Local `main` contains X".** `git cat-file -e X^{commit}` succeeds and `git merge-base --is-ancestor X main` exits 0. A missing object means "doesn't contain".
- **`main` is required.** If the repo has no `refs/heads/main`, exit 1 and say the script works from `main`.

### `make`

In this order:

1. **Runs, only if `<repo>/adws/` is a folder.**
   - **Processes.** For each numeric folder under the proc root except the script's own pid, read `cmdline` and split it on NUL. For each argument whose base name matches `adw_*.py`, resolve it against the target of that folder's `cwd` link when it's relative, then `os.path.realpath` it. It counts when its parent folder is `<repo>/adws` or `<repo>/adws/adw_data/worktrees/<any>/adws` (compare real paths). Skip a process whose files can't be read (`OSError`). Report each as `pid <n>: <the command line>`.
   - **Worktrees.** Take the paths from `git worktree list --porcelain` that lie under `<repo>/adws/adw_data/worktrees/` and still exist. One is dirty when `git -C <path> status --porcelain` prints anything; here untracked files count, because a builder's new files are untracked until SSSF commits them. Ignored files don't count.
   - If either list is non-empty, print every entry, say that a run's worktree and its `sssf/<id>` branch stay on this machine and to let the run end first, and exit 1.
2. **The repo's own tree.** `git status --porcelain --untracked-files=no`. If it prints anything, list the lines, say to commit or stash them, and exit 1.
3. **The refs.** `git for-each-ref --format='%(objectname) %(refname)' refs/heads refs/tags`, minus `refs/heads/sssf/*`.
4. **The unmerged-work check.** Find the other machine's newest bundle under this name. If it's unreadable, or local `main` doesn't contain its `main`, remember a warning. It is printed last in every case, the skip in step 5 included: `WARNING: <file> holds a main that local main doesn't contain. Receive and merge it first: python3 -I tools/hub_bundle.py receive`.
5. **Skip an unchanged bundle.** If this machine's newest bundle under this name is readable and its `list-heads` output equals step 3's refs exactly (branches and tags), print `no new commits` and `newest bundle: <path>`, write nothing, prune nothing, print the warning if there is one, and exit 0.
6. **Write it.** Final name from the time (or `HUB_BUNDLE_NOW`), the machine and `git rev-parse --short main`. If that path exists already, exit 1 rather than overwrite. Write to `.<final name>.tmp-<pid>` in the same folder with `git bundle create <tmp> --stdin`, the refnames on stdin. A full bundle, no prerequisites. Run `git bundle verify <tmp>`, `fsync` the file, then `os.replace` it onto the final name. Remove the temporary file in a `finally` if anything fails. Print `made <path>` and `commit <full sha of main>`.
7. **Prune.** Sort this machine's bundles under this name newest first and keep the first 10. Delete an older one only if it's readable and local `main` contains its `main`; print `pruned <file name>` for each. Never touch the other machine's bundles.
8. Print the warning from step 4, if any. Exit 0.

### `receive`

1. **Pick.** `--bundle FILE` if given, else the other machine's newest bundle under this name. None: exit 1 and say no bundle from `<other>` named `<name>-*` is in the folder.
2. **Check.** Run `git bundle verify <file>`, then `list-heads`. If `verify` fails, or the bundle has no `refs/heads/main`, or the fetch in step 3 fails, print `<file> is damaged or incomplete. The copy may not have finished: copy it again, then run receive again.` with git's own stderr under it, and exit 1. The fetch is part of the check because `verify` doesn't read the pack (fact 1 above). A failed fetch creates and moves no ref.
3. **Fetch.** One call: `git fetch --atomic --no-tags --no-write-fetch-head <file> '+refs/heads/*:refs/remotes/<other>/*'`, plus one `refs/tags/<t>:refs/tags/<t>` refspec for each tag in the bundle that this repo doesn't have. A tag both sides have at different commits is left alone and reported in step 4. Never run `merge`, `checkout`, `reset`, `branch` or `pull`. Stale `refs/remotes/<other>/*` refs for branches the other machine deleted are left alone.
4. **Print,** in this order, each part under a short heading line:
   - `received <file name>`.
   - **`main`.** `git log --oneline main..<other>/main`, then `git diff --stat main...<other>/main`. If the log is empty, print `main: nothing new from <other>` instead. If the two have no common commit, the three-dot diff fails: say so and carry on.
   - **Other branches.** For each bundle branch `b` other than `main`, compare `refs/heads/b` with `<other>/b`:
     - no local branch: `git branch b <other>/b`;
     - the same commit, or theirs is already contained in the local one: print nothing;
     - local is an ancestor of theirs: `git branch -f b <other>/b`, or `git merge --ff-only <other>/b` when `b` is the branch checked out here;
     - diverged: say so, with `git checkout b && git merge <other>/b`.
   - **Tags** that differ on the two sides, as a note, if any.
   - **Uncommitted changes.** `git status --porcelain --untracked-files=no`; if any, list them and say to commit them before merging.
   - **The merge command,** when the log wasn't empty: `git merge --no-ff -m 'Merge <bundle file name>' <other>/main`. If `HEAD` isn't `main`, first a line saying which branch is checked out and `git checkout main`.
5. **STOP, only when the repo is the hub.** Run `git diff -U0 main...<other>/main -- adws/adw_sssf_config/repo.yaml`. A changed line is one starting with `+` or `-` but not `+++` or `---`. If the text after the sign starts with `sandbox:` or `local_guard:` (no leading space, so comments and `sandbox_python:` don't count), print last, after everything in step 4: a `STOP` line, each changed line, that the hub keeps `sandbox: none` with `local_guard: agentsh` on both machines, and to find out why it changed before merging. Exit 3. Otherwise exit 0.

### `list`

Bundles under this name from both machines, newest first, one line each: machine, UTC time, the short `main` commit from `list-heads` (`unreadable` if that fails), and `merged` or `not merged` for whether local `main` contains it. Print `no bundles` when there are none.

## `tools/tests/test_hub_bundle.py`

Start with a docstring that gives the run command: `uv run --with pytest pytest tools/tests -q -p no:cacheprovider`. Find the script as `Path(__file__).resolve().parents[1] / "hub_bundle.py"` and run it with `[sys.executable, "-I", script, ...]`. No network, no real `~/.config`.

**Fixtures and helpers**

- An environment for every subprocess, git included: start from `os.environ`, drop every `GIT_*` variable (the checks run inside a git worktree), then set `HOME` to a temporary folder, `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`, and `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL`. Point `HUB_BUNDLE_PROC` at an empty temporary folder by default, so the real `/proc` never decides a test.
- `origin`: `git init -b main`, one commit. `pc` and `mac`: clones of it. A `bundles` folder. All under `tmp_path`.
- `hubify(repo)`: commit `adws/adw_guard_change.py`, `.claude/skills/sssf/.keep` and `adws/adw_sssf_config/repo.yaml` (with `merge: any`, `sandbox: none`, `local_guard: agentsh`) in `origin` before the clones are made, and add `adws/adw_data/` to `.gitignore` there.
- `run(repo, machine, *args, now=None)`: calls the script with `--repo`, `--machine`, `--dir`, sets `HUB_BUNDLE_NOW` from `now`, and returns the completed process. A counter that hands out rising times keeps bundle names apart.
- `snapshot(repo)`: `git for-each-ref refs/heads refs/tags`, `git rev-parse HEAD`, `git symbolic-ref HEAD`, `git status --porcelain`, the bytes of `.git/index`, and the bytes of every working tree file.

**Tests,** one or more per line of the brief's list:

1. **Round trip.** On `pc`: commit on `main`, make `keep/x` and `sssf/abc123` with a commit each. `pc make`. `mac receive`: `refs/remotes/pc/main` and `pc/keep/x` exist, no `pc/sssf/abc123`, and the output has the commit's subject, `git branch keep/x pc/keep/x` and the merge command naming the bundle file. Run that merge command's argv on `mac` and the branch command. Commit on `mac`'s `main` and on `keep/x`, `mac make`, `pc receive`: output offers `git branch -f keep/x mac/keep/x`; merge; `pc`'s `main` contains `mac`'s. The second bundle's `list-heads` has no `sssf/` ref.
2. **`make` refuses during a fake run.** Hub repo. Under the fake proc root write `4242/cmdline` (`python3\0adws/adw_plan_build.py\0x\0`) and a `4242/cwd` link to the repo. Exit 1, output names `4242` and the script, and the folder holds no bundle. A second case with the same `cmdline` and `cwd` pointing at another folder makes the bundle.
3. **`make` refuses on a dirty worktree.** Hub repo. `git worktree add adws/adw_data/worktrees/r1 -b sssf/r1`, write a file in it. Exit 1, the output names the worktree, no bundle. With the worktree clean, `make` works.
4. **`make` refuses on uncommitted tracked changes,** lists the file, writes no bundle; and an untracked file alone doesn't stop it.
5. **`no new commits`.** `make` twice: the second prints `no new commits` and the first bundle's path, and the folder still holds one bundle and no temporary file. After a new commit, a third `make` writes a second bundle.
6. **Output and name.** `make` prints `made <path>` and `commit <full sha>`, and the file name matches `<name>-<time>-pc-<short sha>.bundle` with the `HUB_BUNDLE_NOW` time.
7. **The unmerged-work warning.** `mac` commits and makes; `pc`, without receiving, commits and makes: exit 0, a bundle is written, and the output has `WARNING` and `receive`. After `pc` receives and merges, `make` prints no warning.
8. **Pruning.** On `pc`, make bundle A, then commit X on `main` and make bundle B, then `git reset --hard HEAD~1` (so local `main` no longer contains B's `main`), then 11 more commits with a `make` after each. At the end: B is still there, A is gone, and `pc` has 11 bundles (the newest 10 and B). A `mac`-named bundle placed in the folder is never deleted.
9. **`receive` changes nothing local.** `pc` has a local commit on `main`, a branch, a modified tracked file, a staged file and an untracked file. `snapshot` before and after `receive` are equal, and no `.git/FETCH_HEAD` and no `MERGE_HEAD` appear. The output lists the uncommitted changes with the commit-first note.
10. **A truncated bundle.** Cut `pc`'s bundle to half its bytes, keeping its name (make the commit hold a few hundred KB of `os.urandom` so the cut lands in the pack). `mac receive` exits 1, says `damaged or incomplete`, and `mac` gets no `refs/remotes/pc/*` ref. The same with the file cut to 20 bytes.
11. **A partial file is ignored.** Beside the good bundle put `<name>-<a later time>-pc-abc1234.bundle.part` and `.<name>-<a later time>-pc-abc1234.bundle.tmp-1`, both garbage. `receive` picks the good one, and `list` shows one bundle.
12. **`--bundle`.** `receive --bundle <path>` takes a file whose name doesn't follow the pattern.
13. **STOP.** Hub repos. `mac` changes `sandbox: none` to `sandbox: openshell` in `repo.yaml`, commits, makes. `pc receive`: exit 3, `STOP` in the output, and the commit list and the merge command still there. A second test for `local_guard:`. A third where `mac` changes only `merge: any` to `merge: ff_only`: exit 0, no `STOP`. A fourth where a non-hub repo changes the same `sandbox:` line: no `STOP`.
14. **A non-hub repo.** A plain repo in a folder named `agentsh` with an `adws`-free tree: the bundle is named `agentsh-...`, and `make` works with a fake proc entry present. `--name other` gives `other-...`.
15. **`list`.** After a round trip: both machines' bundles, newest first, with `merged` for a contained one and `not merged` for one made after a new commit on the other side.
16. **Settings.** With no flags and no file: exit 2 and the output names `bundle.json`. With `$HOME/.config/sssf/bundle.json` written: `make` works with no `--machine` or `--dir`, and `--machine` overrides the file. A bundle folder that doesn't exist: exit 1.

## Docs

Follow the plain style of the pages beside each file: short sentences, tables for look-ups, no em dashes.

### `docs/moving-machines.md` (new)

A how-to. Sections:

1. **The rule.** Receive and merge when you arrive, before you change anything; make a bundle when you leave. Only one machine has new work at a time. Link `designs/hub-on-mac.md`.
2. **Set up once per machine.** The `~/.config/sssf/bundle.json` file with an example, the bundle folder (on the Mac, a writable Lima mount), and that the folder must exist.
3. **When you leave a machine.** `python3 -I tools/hub_bundle.py make`; what `made` and `commit` mean; `no new commits`; the two refusals (a run going or a dirty run worktree, and uncommitted tracked changes) and what to do about each; the same command with `--repo` for the agentsh fork and `sssf-private`; then copy or sync the folder.
4. **When you arrive.** `receive`, read what it prints, run the merge command it prints, then the branch commands. It never merges for you.
5. **The first time on a machine.** `git clone <bundle file> <folder>`, then `git checkout main`. Then point `origin` back at GitHub: on the PC run `git remote get-url origin` and, on the new machine, `git remote set-url origin <that value>`. Don't write the URL in the page. The clone's other branches arrive as `origin/<branch>` from the bundle; show `git branch <name> origin/<name>` for the ones wanted, done before `origin` is changed. Then write `bundle.json`, and get `.env` from the password manager.
6. **What goes wrong.** A table: a merge conflict (resolve and commit as any merge, or `git merge --abort`; the bundle and `<other>/main` stay); a damaged bundle (the copy didn't finish: copy again, receive again; nothing local changed); the unmerged-work warning (the other machine's newest bundle isn't merged here: receive and merge, then make again); STOP (the other machine changed `sandbox:` or `local_guard:`; find out why before merging); `list` to see what the folder holds.
7. **What never moves in a bundle.** From the design's table: `.env` (password manager), `adws/adw_data`, `scratch/`, Claude's transcripts, `sssf-install` (a fresh clone), `sssf/*` branches and run worktrees, and untracked files such as `CLAUDE.local.md` and `.git/sssf-private-names` (the engineer copies those into `sssf-private` by hand).
8. **Pruning.** The newest 10 per machine are kept; an older one goes only once local `main` contains it.

### `docs/README.md`

Under "This hub's records", add: `| [Moving between machines](moving-machines.md) | carry the hub's branches between the PC and the Mac in git bundles: leaving, arriving, the first time, and what goes wrong |`.

### `docs/designs/hub-on-mac.md`

- Status line: replace "Nothing is built yet." with a sentence saying step 1 is built, `tools/hub_bundle.py`, with a link to `../moving-machines.md`.
- "Two rules the script enforces": name `tools/hub_bundle.py` in the heading sentence. In the second rule, say what the script does now: `receive` fetches, prints STOP and exits 3, and never merges.
- The plan table, step 1: `` `tools/hub_bundle.py` with `make`, `receive` and `list`, and its how-to ([moving-machines.md](../moving-machines.md)). **Built.** ``
- Add one line where it fits under "What moves, and how": `git bundle verify` passes a truncated bundle, so `receive` also treats a failed fetch as a damaged copy.

### `docs/open.md`

In the "Hub on the Mac" row, change `a hub-bundle.sh script` to say step 1 is built as `tools/hub_bundle.py` and link `moving-machines.md`. Leave the row open: steps 2 to 5 remain.

### For the documenter

No write-up in `app_docs/` describes this script, so none goes out of date.

## Verification

Run from the repo root:

1. `uv run --with pytest pytest tools/tests -q -p no:cacheprovider` passes.
2. `python3 -I tools/hub_bundle.py --help` exits 0 and lists `make`, `receive` and `list`.
3. `python3 -I tools/hub_bundle.py list --machine pc --dir "$(mktemp -d)"` exits 0 and prints `no bundles`. Don't run `make` or `receive` against the hub itself: a run is going, and the tests cover both.
4. The hub's own checks pass unchanged (SSSF runs them).
5. `docs/moving-machines.md` exists; `grep -c 'moving-machines.md' docs/README.md docs/designs/hub-on-mac.md docs/open.md` shows a match in each; `grep -rn 'hub-bundle.sh' docs` finds nothing.
6. `git status --short` shows only the six paths in the table at the top.

## For the engineer

- `tools/tests` isn't in the hub's quality checks, because `adws/adw_modules/quality.py` is closed to the builder. Add it after the merge, or run `uv run --with pytest pytest tools/tests -q -p no:cacheprovider` by hand.
- A `just` recipe for the three commands belongs in `local.just`, also closed.
- The script works from a branch named `main` and refuses a repo without one. Check the agentsh fork's branch name before its first bundle; a `--main` option is a small follow-up if it's needed.
- `specs/tasks/hub-bundle.md` says to check a bundle with `git bundle verify`. That command doesn't read the pack, so this plan also counts a failed fetch as a damaged bundle.
