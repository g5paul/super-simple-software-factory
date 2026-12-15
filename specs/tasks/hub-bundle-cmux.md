# Bring `tools/hub_bundle.py` in line with the engineer's other bundle routine

`tools/hub_bundle.py` (run c050cfee) moves the hub, the agentsh fork and the private records repo between the PC and the Mac in git bundles. `docs/moving-machines.md` is its how-to, and `docs/designs/hub-on-mac.md` is the plan. The engineer already moves another repo with a script of their own. This change makes the hub's script follow that routine in the places listed below. Nothing has been bundled for real yet, so no existing bundle or settings file needs to keep working.

Keep what the script does now unless a point below changes it: every local branch except `sssf/*` is bundled, the machine comes from settings (in the Mac's Lima VM `uname` says Linux, as on the PC), `receive` never merges, and the hub's STOP on a `sandbox:` or `local_guard:` change stays.

## What to change

### 1. One folder per repo, under one root

`~/.config/sssf/bundle.json` becomes `{"machine": "pc", "root": "/path/to/sssf"}`. `dir` goes away.

- **Each repo has its own folder under the root.** The hub's is `hub`. Any other repo uses its folder name with a leading `sssf-` removed: the agentsh fork's is `agentsh`, and `sssf-private`'s is `private`. `--folder` overrides the subfolder name, and `--dir` still names the whole bundle folder.
- **The root must already exist.** It's a Windows folder on the PC and a Lima mount on the Mac, and a missing root usually means the mount isn't there. `make` refuses a missing root and says so. It creates the repo's subfolder when the root exists.
- **The root is a setting with no default.** The how-to gives the two usual values: `/mnt/c/Users/<Windows user>/projects/sssf` on the PC, and on the Mac the path where the VM sees the Mac's `~/projects/sssf`. A bundle from the Mac lands on the Windows side, which is why the PC's folder is under the Windows home.

### 2. The guide goes beside the bundles

`make` writes `moving-machines.md` and `moving-machines.html` at the root, from the repo's `docs/moving-machines.md`. That way the steps can be read on a machine that doesn't have the repo yet. Only the hub has that file; for other repos, skip this.

The HTML comes from a small stdlib converter in `tools/`. It has to handle what the how-to uses: headings, paragraphs, bullet and numbered lists, tables, fenced code blocks, inline code, bold and links. Give the page a plain readable style and a `<title>`.

### 3. `receive` checks more before it fetches

- **It takes only names that `make` writes.** It refuses any other name, and it refuses a bundle from this machine, saying it was made here.
- **The name has to match the content.** The commit in the name must be the bundle's `main`. Otherwise refuse, naming both commits.
- **A bundle given with `--bundle` from another folder** is copied into the repo's bundle folder first, keeping its name, so the folder holds every bundle received.
- **It says when there's nothing to merge,** and prints no merge command:
  - `main has it already` when local `main` contains the bundle's `main`;
  - `the files are the same as in main` when the trees match.
- **It previews conflicts.** Before printing the merge command, run `git merge-tree --write-tree main <other>/main`. If it reports conflicts, say the merge will have conflicts and list the files.
- **It tells you to commit first.** When the tree has uncommitted changes to tracked files, it says to commit them before merging, as it does now.

### 4. `make` warns about every unmerged bundle, and knows when there's nothing to send

- **Unmerged bundles.** Warn about each of the other machine's bundles in the folder whose `main` local `main` doesn't contain, not only the newest one. The bundle is still made.
- **Nothing to send.** Print `nothing to send: the last bundle from the <other> has the same files`, and write nothing, when two things hold:
  - `<other>/main`, from the last `receive`, has the same tree as local `main`;
  - every other branch `make` would bundle points at the same commit as `<other>/<branch>`.
- **After a bundle is made,** print where to copy it (the other machine's folder for this repo) and the `receive` command to run there.

### 5. Docs

- **`docs/moving-machines.md`:**
  - the new settings and the folder layout;
  - the new `receive` messages, added to its "What goes wrong" table;
  - a note that copying the guide to the root is how the other machine reads it.
- **`docs/designs/hub-on-mac.md`:**
  - the folder layout;
  - that Lima mounts the Mac home read-only by default, so step 3 needs a writable mount of `~/projects/sssf`, checked by making a bundle from inside the VM.

## Tests

Extend `tools/tests/test_hub_bundle.py`, keeping its temporary-repo style and the `HUB_BUNDLE_PROC` and `HUB_BUNDLE_NOW` seams. Add tests for each of these:

- **Folders:**
  - the root and subfolder layout for the hub, a repo named `agentsh`, and a repo named `sssf-private`;
  - `make` refusing a missing root and creating a missing subfolder.
- **Guide copies:** `make` writing both guide copies for the hub and none for another repo. The HTML has a `<table>` for a Markdown table and a `<pre>` for a fenced block.
- **`receive` refusing:**
  - a foreign name;
  - this machine's own bundle;
  - a name whose commit doesn't match the bundle's `main`.
- **`receive` with `--bundle`** copying a file from elsewhere into the folder.
- **`receive` with nothing to merge:** `main has it already`, and the files-are-the-same case.
- **The conflict preview** naming a conflicting file.
- **`make` warning** about an older unmerged bundle, not only the newest.
- **`make` printing `nothing to send`** when the other machine's last bundle has the same files and branch tips, and making a bundle when a `keep/*` branch moved.

## Done when

- `uv run --with pytest pytest tools/tests -q -p no:cacheprovider` passes, with the old tests updated for the new settings and none dropped.
- The existing hub checks pass unchanged.
- `docs/moving-machines.md` and `docs/designs/hub-on-mac.md` match the script.

## Out of scope

- Any change under `.claude/` or `adws/`.
- A `just` recipe.
- Moving the project repos.
