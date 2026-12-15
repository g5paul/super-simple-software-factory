# Hub bundle script follows the cmux routine

`tools/hub_bundle.py` now moves the hub, the agentsh fork and `sssf-private` in the same shape as the engineer's other bundle routine: one root folder per machine, one subfolder per repo, a guide copy beside the hub's bundles, and a stricter `receive`. `make` also warns about every unmerged bundle from the other machine and skips a bundle when there is nothing new to send.

Nothing has been bundled for real yet, so there is no old settings file or bundle to keep working. Unchanged: every local branch except `sssf/*` (and every tag) is bundled, the machine comes from settings, `receive` never merges or changes a local branch, file or index entry, and the hub's STOP (exit 3) on a `sandbox:` or `local_guard:` change stays.

## Settings and folder layout

`~/.config/sssf/bundle.json` is now:

```json
{"machine": "pc", "root": "/path/to/sssf"}
```

- `dir` is gone from the file. A file with only `dir` exits 2.
- `root` has no default and must already exist. Every command refuses a missing root with a message containing `does not exist` (and, for the Mac, a hint that the Lima mount is probably absent). The script never creates the root.
- Each repo gets a subfolder under the root: `hub` for the hub, otherwise the repo folder's name with one leading `sssf-` removed (`agentsh`, `private`). `make` creates that subfolder (one level) when the root exists.
- `--folder <name>` overrides the subfolder name. It must be one path component; an empty value, `.`, `..` or anything with a slash exits 2. `--folder` with `--dir` is a usage error (exit 2).
- `--dir <path>` names the whole bundle folder. The root isn't read, the folder must already exist, and no guide copies are written.

Helpers: `subfolder()` and `resolve_settings()` (now returns `machine, other, root, folder`) in `tools/hub_bundle.py`. `bundles()` returns `[]` for a folder that doesn't exist.

## Guide copies (hub only)

On a successful `make` for the hub, when `docs/moving-machines.md` exists, the script writes `moving-machines.md` (same bytes) and `moving-machines.html` at the root, then prints one line naming both. Each is written to a temp file and moved into place with `os.replace`. If a copy fails, the reason goes to stderr and `make` still exits 0, because the bundle exists.

The HTML comes from `tools/md_html.py`, a stdlib-only converter. It is loaded by file path (`importlib`) because `python3 -I` does not put the script's folder on `sys.path`. It handles headings (with slug ids), paragraphs, `-`/`*` and `1.` lists, pipe tables, fenced code blocks, inline code, bold and links. All text is HTML-escaped first, and code spans and fenced blocks are never treated as Markdown. The page has a `<title>`, a `<style>` block, and no script.

Guide copies are written only when `make` actually makes a bundle. A `no new commits` or `nothing to send` run leaves the root copies as they were.

Links in the copy are left as written, so the how-to's link to `designs/hub-on-mac.md` does not resolve from the root. This is accepted by the change.

## `receive`

Before fetching, `receive` now:

1. Takes the file given by `--bundle`, or the other machine's newest bundle in the folder.
2. Refuses any name that `BUNDLE_RE` doesn't match for this repo (`<name>-<UTC time>-<pc|mac>-<commit>.bundle`). The commit group is now `[0-9a-f]{7,40}` (was 4 to 40).
3. Refuses a bundle whose machine is this machine (`... was made here, on the <machine>`).
4. Verifies the bundle, as before.
5. Refuses when the commit in the name doesn't prefix the bundle's `refs/heads/main`, naming both.
6. If `--bundle` points outside the folder, copies it in under the same name (`copied <name> into <folder>`). An existing file with identical bytes is reused; one with different bytes is refused and not overwritten.
7. Fetches as before. If the fetch fails and this call made the copy, the copy is removed before reporting damage.

Report changes:

- `main has it already` when local `main` contains the bundle's `main`. No diffstat, no merge command.
- `the files are the same as in main` when the trees match but the commits differ. The incoming commits print, then that line. No merge command.
- Otherwise, before the merge command, `git merge-tree --write-tree --name-only --no-messages main <other>/main` is run as a preview. Exit 1 prints `the merge will have conflicts in:` and the files. Any other failure prints one line saying the preview couldn't run. The merge command is printed in all three cases.
- The STOP check runs only when a merge is proposed. The uncommitted-changes section is unchanged.

## `make`

- **Warnings:** every bundle from the other machine in the folder is checked, not just the newest. Each one whose `main` local `main` doesn't contain gets a `WARNING:` line naming the file. An unreadable bundle gets a `can't be read` line. The `receive` hint prints once after them. Warnings print on every outcome that passes the refusals, and the bundle is still made.
- **Nothing to send:** before creating a bundle, `make` prints `nothing to send: the last bundle from the <other> has the same files` and exits 0 without writing a bundle, guide copies or pruning, when both hold: `refs/remotes/<other>/main^{tree}` equals local `main^{tree}`, and every other branch (not `main`, not `sssf/*`) is at the same commit as `refs/remotes/<other>/<branch>`. Tags are not compared.
- **After a bundle:** prints where to copy it (the other machine's folder for this repo, or the bundle folder with `--dir`) and the `receive` command to run there. `--repo <that machine's copy of the repo>` is added for non-hub repos, and `--folder`/`--name` are echoed when they were given.
- Pruning is unchanged apart from reading from the repo's folder; the unused `mine_after` wrapper is removed.

## Files

| File | What it carries |
|---|---|
| `tools/hub_bundle.py` | Settings, folders, guide copies, `receive` checks, `make` warnings and nothing-to-send. Docstring and `--help` updated |
| `tools/md_html.py` | New: stdlib Markdown-to-HTML converter, also runnable as a CLI |
| `tools/tests/test_hub_bundle.py` | Old tests moved to `root`; new tests for layout, missing root, subfolder creation, guide copies, refusals, `--bundle` copy, nothing-to-merge, conflict preview, warnings, nothing-to-send |
| `tools/tests/test_md_html.py` | New: converter tests, including the repo's real `docs/moving-machines.md` |
| `docs/moving-machines.md` | Settings and layout, `receive` messages in "What goes wrong", guide copies, first-time-on-a-machine points at the HTML |
| `docs/designs/hub-on-mac.md` | Status line, layout, and the writable Lima mount needed for step 3 (checked by making a bundle from inside the VM) |
| `specs/5e7459a4_hub-bundle-cmux-routine.md` | The plan this change followed |

## How to use it

On each machine, once:

1. Write `~/.config/sssf/bundle.json` with `machine` and `root`. Usual values: `/mnt/c/Users/<Windows user>/projects/sssf` on the PC; on the Mac, the path where the Lima VM sees `~/projects/sssf` (a writable mount).
2. Create the root folder. The script won't.

Then, as before: `make` when leaving, copy the repo's subfolder (or the whole root) across, and `receive` when arriving.

## How to verify

- `uv run --with pytest pytest tools/tests -q -p no:cacheprovider`. The new and updated tests are in the two test files above. This document was written from the diff; the test run was not repeated for it.
- `python3 -I tools/hub_bundle.py --help` and `... make --help` (the second lists `--folder`).
- `python3 -I tools/md_html.py docs/moving-machines.md` prints a page.

## Behaviour to know

- A bundle with the same files as local `main` but a `main` commit that isn't contained still produces a `WARNING` from `make` until it's merged. The warning goes by commits; `nothing to send` goes by files.
- `nothing to send` ignores tags.
- `git merge-tree --write-tree` needs git 2.38 or later. On an older git the preview prints its "couldn't be previewed" line and the merge command still prints.
- The bundle-name pattern now needs at least 7 hex characters for the commit. A bundle named with a shorter commit is no longer listed or accepted.
- The subfolder is created before the `no new commits` check, so a no-op `make` can still create an empty subfolder.

## Supersedes

- `app_docs/c050cfee_hub-bundle-script.md` (not edited) describes the earlier behaviour. Under this change it is out of date in these points: the `dir` setting (now `root` plus a per-repo subfolder); the unmerged warning, which covered only the newest bundle (now every bundle); `--bundle` accepting any file name (now only names `make` writes, and a copy into the folder); and the `main: nothing new from <other>` line (now `main has it already` or `the files are the same as in main`).
