# Plan: an update ships only the skill's committed files

Brief: `specs/tasks/update-tracked-files.md`. Baseline: `main` at 7871e43.

## Summary

`just sssf-update` copies the skill from `SSSF_SOURCE` with `rsync` from the folder on disk, so ignored files, untracked files and uncommitted edits ship to every project. Change the recipe to ship the source's `HEAD` commit and nothing else: export the skill folder's tree from git into a temporary folder and sync that. Refuse a source that isn't a git checkout. Say when uncommitted changes were left out. Bring the two cookbooks in line.

No guard file changes. One follow-up for a guard file (`scripts/install.py`) is under "For the engineer" at the end.

## Files to touch

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/justfile` | the `sssf-update` recipe (about lines 337 to 395) |
| `.claude/skills/sssf/tests/test_sssf_update.py` | new tests, one skip-condition change, docstring |
| `.claude/skills/sssf/cookbooks/install.md` | "Update an installed repo": the paragraph at about line 62 and the by-hand step 1 at about line 65 |
| `.claude/skills/sssf/cookbooks/onboard.md` | the first copy at about line 36, and the sentence at about line 118 |
| `.claude/skills/sssf/templates/env.sample` | the `SSSF_SOURCE` comment at line 48 |

Do not touch: `.claude/skills/sssf/scripts/install.py`, any path in `protected_files`, the root `justfile`, `adws/`, `docs/open.md`, `app_docs/`.

`.claude/skills/sssf/SKILL.md` line 55 and `.claude/skills/sssf/references/` were checked: neither says what an update copies, so neither changes.

## Two traps found while planning (both checked with git 2.43 and rsync)

1. **The brief's example command ships an empty tree.** `git -C "$src" archive "HEAD:<prefix>"`, run with `-C` at the skill folder, exits 0 and writes an empty archive: git applies the current folder as a path filter inside a tree that is already the skill folder, and nothing matches. With `rsync --delete` that would empty the project's skill copy. Run the archive from the repo's top level instead: `git -C "$top" archive "<commit>:<prefix>"`, where `top` is `git -C "$src" rev-parse --show-toplevel`. That form was checked and gives the folder's files with relative paths. The trailing `/` that `--show-prefix` prints is fine, and an empty prefix (source is the repo root) works too.
2. **`mktemp -d` makes a folder with mode 700, and `rsync -a "$tmp/" "$dest/"` copies that mode onto `$dest`.** Extract into a subfolder made with `mkdir` (so it gets the normal mode) and sync from the subfolder.

## Step 1: the recipe

In `.claude/skills/sssf/templates/justfile`, recipe `sssf-update`. Keep the order of the existing checks and every existing message. The new lines:

**a. After the "points at this repo's own copy" check and before the off-`main` check**, add the git checks and resolve the commit once:

```bash
# An update ships the source's last commit, not its folder on disk: a file
# git ignores, or one nobody committed, is in no commit and no `git status`,
# and Python would import it in a project all the same.
if ! top="$(git -C "$src" rev-parse --show-toplevel 2>/dev/null)"; then
    echo "SSSF_SOURCE=$src is not a git checkout. SSSF_SOURCE must be one: an update ships the skill's last commit" >&2
    exit 1
fi
prefix="$(git -C "$src" rev-parse --show-prefix)"
commit="$(git -C "$src" rev-parse --verify -q HEAD || true)"
if [ -z "$commit" ] || ! git -C "$top" cat-file -e "$commit:${prefix}scripts/install.py" 2>/dev/null; then
    echo "SSSF_SOURCE=$src has no committed scripts/install.py. SSSF_SOURCE must be a git checkout with the skill committed" >&2
    exit 1
fi
```

The exact words can differ, but the first message must contain `SSSF_SOURCE` and `git checkout`, and the second `SSSF_SOURCE` and `committed` (the tests match those). The existing on-disk check `[ ! -f "$src/scripts/install.py" ]` stays where it is, before these.

**b. The off-`main` check** keeps its messages and `SSSF_ALLOW_UNMERGED`. Change only what it tests: `merge-base --is-ancestor "$commit" main` in place of `HEAD`, so the commit it checks is the commit that ships even if the source's `HEAD` moves mid-recipe. Rewrite the comment above it: the source no longer "ships whatever branch it has checked out" from disk; it ships the checked-out branch's last commit.

**c. Replace the `rsync` line** (after the dirty-project and running-chain checks, so a refusal makes no temp folder):

```bash
# The skill folder as $commit holds it. Run from the top level: from the skill
# folder, `git archive <commit>:<prefix>` writes an empty archive and exits 0.
# The export goes into a subfolder because mktemp's folder is mode 700 and
# rsync would copy that mode onto $dest.
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
mkdir "$tmp/skill"
git -C "$top" archive --format=tar "$commit:$prefix" | tar -x -C "$tmp/skill"
if [ ! -f "$tmp/skill/scripts/install.py" ]; then
    echo "the export of the skill at $commit is missing scripts/install.py; nothing was copied" >&2
    exit 1
fi
# The excludes keep this repo's visualizer packages and built page, so a
# running `just obs` keeps working. -rlpgoD is -a without -t: the export's
# files all carry the time of the export, so --checksum decides what changed
# and an unchanged file keeps its time.
rsync -rlpgoD --checksum --delete --exclude apps/visualizer/node_modules --exclude apps/visualizer/dist "$tmp/skill/" "$dest/"
```

Notes:
- `set -euo pipefail` is already on, so a failing `git archive` stops the recipe before `rsync`. The `install.py` test after extraction is the second stop against an empty export.
- The `trap ... EXIT` removes the temp folder on success, on any refusal after it, and on a failing `install.py --update`.
- Do not pass `-p` to `tar`. git writes modes 664/775 into the archive and the user's umask brings them to what a checkout would have. The executable bit and links come through as git holds them.
- Keep the `find "$dest" -name __pycache__ ...` line.
- If `--checksum` without `-t` gives trouble, `rsync -a --checksum --delete` with the same excludes is acceptable; `--delete` and the two excludes are not negotiable.

**d. Replace the label lines.** Today:

```bash
rev=$(git -C "$src" log -1 --format=%h -- . 2>/dev/null || echo unknown)
if [ -n "$(git -C "$src" status --porcelain -- . 2>/dev/null)" ]; then rev="$rev+uncommitted"; fi
echo "skill copy refreshed from $src (skill $rev)"
```

After:

```bash
rev="$(git -C "$src" log -1 --format=%h "$commit" -- .)"
echo "skill copy refreshed from $src (skill $rev)"
left="$(git -C "$src" status --porcelain -- .)"
if [ -n "$left" ]; then
    echo "shipped commit $rev; the source's uncommitted and untracked changes were left out:"
    printf '%s\n' "$left"
fi
```

`rev` never carries `+uncommitted` and is never `unknown` now. The message must contain `shipped commit <rev>` and `left out` (the tests match those). `git status --porcelain` doesn't list ignored files, so they go unmentioned, as the brief asks. The later lines that print `$rev` ("nothing to commit: ... skill $rev", "Update SSSF to skill $rev") stay as they are.

**e. The comment above the recipe** (`# update SSSF from the skill source in SSSF_SOURCE`): `just --list` shows only the last comment line, so keep it one line, for example `# update SSSF from the last commit of the skill source in SSSF_SOURCE`.

Check for `{{` in anything you add: `just` reads `{{...}}` as its own interpolation. None of the lines above has one.

## Step 2: the tests

In `.claude/skills/sssf/tests/test_sssf_update.py`:

- Add `tar` to the `skipif` tool list and its reason.
- Update the module docstring: the copy now comes from the source's last commit, and why.
- Every new test uses the existing `repo` and `source` fixtures and the existing `run`, `run_env` and `git` helpers. Mark each `@pytest.mark.host_only` with the same comment line the existing tests carry (`# host_only, the error names the sandbox: writes or links a file that agentsh denies.`), because they run the same recipe.
- `factory = source.parent.parent.parent` is the source repo's root, as `test_update_refuses_a_source_off_main` already does.
- `dest = repo / ".claude/skills/sssf"`.

New tests (names can differ; the assertions are the bar):

1. **An ignored file doesn't ship.** Write `factory/.gitignore` holding `*.pyc`, commit it. Create `source/templates/adws/adw_modules/rules/__init__.pyc` with any bytes (this is under `tmp_path`, not in the repo). Assert `git status --porcelain` in `factory` is empty, so the test proves the file is ignored. Run `just sssf-update`; exit 0. Assert neither `dest/templates/adws/adw_modules/rules` nor `repo/adws/adw_modules/rules` exists, and `left out` is not in the output.
2. **A folder that ignores itself doesn't ship.** Create `source/templates/adws/adw_modules/standin/` holding `.gitignore` with `*` and an `__init__.py`. Run the update; exit 0. Assert neither `dest/templates/adws/adw_modules/standin` nor `repo/adws/adw_modules/standin` exists.
3. **Uncommitted and untracked changes don't ship, and the output says so.** Read `source/cookbooks/install.md` as `committed`. Write `uncommitted edit\n` to it and create `source/cookbooks/new.md`. Take `rev` from `git -C factory log -1 --format=%h -- .claude/skills/sssf` (use `run`, read `stdout.strip()`). Run the update; exit 0. Assert `dest/cookbooks/install.md` reads `committed`, `dest/cookbooks/new.md` doesn't exist, `f"shipped commit {rev}"` and `left out` are in stdout, `+uncommitted` is not, and the source's own edit is still on disk.
4. **A source that isn't a git checkout is refused.** `shutil.copytree(SKILL, tmp_path / "plain", ignore=...)` with the same ignore patterns, write `different\n` to its `cookbooks/install.md`, point `repo/.env` at it and commit that in `repo` (the recipe refuses a dirty project first). Run with `run_env(repo, {"GIT_CEILING_DIRECTORIES": str(tmp_path)}, "just", "sssf-update")` so the test still holds when pytest's temp folder sits inside some git checkout. Assert non-zero exit, `SSSF_SOURCE` and `git checkout` in stderr, `git status --porcelain` in `repo` empty, and `dest/cookbooks/install.md` is not `different\n`.
5. **A source whose skill isn't committed is refused.** A new repo under `tmp_path` with one committed file and the skill copied in but never added. Point `.env` at the skill folder, commit `.env`. Assert non-zero exit, `SSSF_SOURCE` and `committed` in stderr, `repo` clean.
6. **Stays green: what a commit holds ships as git holds it.** In `factory`, in one commit: change `cookbooks/install.md` to `a committed change\n`, `git rm -q` `.claude/skills/sssf/cookbooks/tickets.md` (or any cookbook other than `install.md`; `install.py` reads none of them), and add a link `cookbooks/link.md` pointing at `install.md`. Before the update, record `stat.S_IMODE` of `dest`. Run the update; exit 0. Assert the change arrived, the removed file is gone from `dest`, `dest/cookbooks/link.md` is a link (`is_symlink()`) whose `os.readlink` is `install.md`, `dest/templates/adws/adw_build.py` is executable (`os.access(..., os.X_OK)`; git holds it at 100755), and the mode of `dest` is what it was.
7. **Stays green: the visualizer's packages and built page survive.** Create `dest/apps/visualizer/node_modules/x/index.js` and `dest/apps/visualizer/dist/index.html` in the project (the installed `.gitignore` ignores both; assert `git status --porcelain` in `repo` is empty before the update so a wrong assumption fails loudly). Run the update; exit 0. Assert both files still exist.
8. **The temp folder is removed.** Run the update with `TMPDIR` set to an empty folder under `tmp_path` (`run_env`); exit 0; assert that folder is empty afterwards. If `uv` leaves files of its own there, narrow the assertion to "no entry holds a `skill` subfolder".

Existing tests stay unchanged and must pass: the refusals for no source, a dirty project, a running chain and a source off `main`, and the two happy-path tests. `test_update_with_nothing_new_says_so` must still print `nothing to commit` on the second update.

Tests 1 to 5 are red on `main` and green after. Tests 6 to 8 pass on both, apart from the mode assertion in 6, which holds on `main` and must keep holding.

## Step 3: the docs

`.claude/skills/sssf/cookbooks/install.md`, section "Update an installed repo":

- In the paragraph at about line 62, replace "because it copies whatever the source has checked out" with wording that says the update ships the source's last commit: files git ignores, untracked files and uncommitted edits in the source don't ship; when the source has uncommitted or untracked changes the recipe says it shipped the commit without them; and a source that isn't a git checkout is refused. Keep the rest of the paragraph (the `main` check, `SSSF_ALLOW_UNMERGED`).
- Replace by-hand step 1 with the committed-tree copy:

```bash
# 1. refresh the repo's copy of the skill from the source's last commit, not
#    its folder on disk: a file git ignores or nobody committed must not reach
#    a project. Run `git archive` at the source repo's top level, as here; from
#    inside the skill folder it writes an empty archive. The excludes keep each
#    repo's own visualizer packages and built page, so a running `just obs`
#    keeps working.
tmp="$(mktemp -d)" && mkdir "$tmp/skill"
git -C /path/to/super-simple-software-factory archive HEAD:.claude/skills/sssf | tar -x -C "$tmp/skill"
rsync -rlpgoD --checksum --delete --exclude apps/visualizer/node_modules --exclude apps/visualizer/dist \
  "$tmp/skill/" .claude/skills/sssf/
rm -rf "$tmp"
```

`.claude/skills/sssf/cookbooks/onboard.md`:

- Section "2. Install", about line 36: replace the `rsync` from `<skill source>/` with the same export. The project has no copy yet, so no `rsync` is needed:

```bash
mkdir -p .claude/skills/sssf
# The source's last commit, not its folder on disk: a file git ignores or
# nobody committed must not reach a project.
git -C <the checkout that holds the skill source> archive HEAD:.claude/skills/sssf | tar -x -C .claude/skills/sssf
```

  Keep the two lines after it (`install.py --coding-agent claude_code`, `claude auth status`). The export holds no `node_modules` or `dist`, so the old excludes have nothing to exclude.
- About line 118: "It refreshes the skill copy from `SSSF_SOURCE`" becomes "from the last commit of `SSSF_SOURCE`".

`.claude/skills/sssf/templates/env.sample` line 48: extend the comment to say the folder must be in a git checkout and that its last commit is what ships. Keep it one line and keep the variable commented out.

No CHANGELOG exists in this repo. No README mentions how the update copies.

## For the documenter

Older write-ups in `app_docs/` that describe `just sssf-update` as an `rsync` of the source's working tree, or that mention the `+uncommitted` label, now describe old behaviour. Note it in the new write-up; nobody edits the old ones in this build.

## Verification

The update tests need `just`, and the build VM doesn't have it (checked: `just` is not on PATH there, so all six existing tests in the file skip). They are also `host_only`. So the builder can't watch these tests go red then green; the host's verify phase does that with the whole suite. What the builder runs:

1. From `.claude/skills/sssf`, the command the brief names. It must exit 0, with the update tests skipped or passing:

   ```bash
   uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_sssf_update.py tests/test_launch_modes.py -q -p no:cacheprovider -m 'not pushes and not host_only'
   ```

2. If `just` is on PATH, also run `tests/test_sssf_update.py` with no `-m`. All tests must pass. Say in the report whether this ran.
3. A hand check of the copy commands, which needs only git, tar and rsync. In a scratch folder under `mktemp -d` (not in the repo): make a repo with a skill-like subfolder holding a committed file, an executable, a link, an ignored file and an untracked file; run the recipe's `rev-parse`, `archive | tar`, and `rsync` lines against an existing destination that holds one extra file; confirm the committed files, the executable bit and the link arrive, the ignored and untracked files don't, the extra file is deleted, and the destination folder's mode is unchanged. Delete the scratch folder. Report the result.
4. Read the recipe once more for `{{`, and confirm with `git diff --stat` that only the five files in "Files to touch" changed.

The repo's own checks run the whole skill suite (`uv run --directory .claude/skills/sssf ... pytest tests -q -p no:cacheprovider`), which covers the new tests on the host. No extra check command is needed.

Acceptance, as the brief's bar states it:
- Red on `main`, green after: tests 1 to 5 above.
- Stays green: tests 6 to 8 and every existing test in the file.
- Every existing test in the suite passes.

## Out of scope

- `scripts/install.py`, the root `justfile`, `adws/`, and the second route in the `docs/open.md` row (a file named like a standard module).
- `docs/open.md` itself: the engineer updates the row.

## For the engineer

1. **`docs/open.md`, the row starting "A new file can still stand in for a guard module".** After this build the first route (an ignored stand-in shipped by `rsync`) is closed for `just sssf-update` and for both cookbook paths. The row is yours to narrow. One part of it stays open: `scripts/install.py` copies `templates/` from the project's skill copy on disk, so an ignored file placed in the project's own copy still reaches `adws/`.
2. **`scripts/install.py` still records `<sha>+dirty`.** Its skill-commit lookup (about line 404) appends `+dirty` to the commit in `stamp.json` whenever `git status` in `SSSF_SOURCE` shows changes. After this build an update from a source with uncommitted changes ships exactly `<sha>`, yet the stamp will say `<sha>+dirty`. The recipe's own messages say `<sha>`. Fixing the stamp is a change to a guard file, so it isn't in this build. A first install by hand (`install.py` run with `SSSF_SOURCE` set, after a copy made the old way) can still be genuinely dirty, so the fix probably belongs with an update-only signal rather than dropping `+dirty` outright.
3. **The brief's example command.** `git -C "$src" archive "HEAD:<prefix>"` writes an empty archive and exits 0 when `$src` is the skill folder. The plan runs it from the top level instead. Worth knowing if the same line is reused for `just hub-update`.
