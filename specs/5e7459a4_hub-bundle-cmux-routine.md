# Plan: bring `tools/hub_bundle.py` in line with the engineer's other bundle routine

## Goal

`tools/hub_bundle.py` keeps its three commands (`make`, `receive`, `list`) and changes in five places: the folder layout, guide copies beside the bundles, more checks in `receive`, more warnings and a "nothing to send" case in `make`, and the docs. Nothing has been bundled for real, so there is no old settings file or bundle to keep working.

Unchanged unless a step below says so: every local branch except `sssf/*` and every tag is bundled; the machine comes from settings; `receive` never merges and changes no local branch, file or index entry; the hub's STOP (exit 3) on a `sandbox:` or `local_guard:` change; the refusals in `make`; pruning; the exit codes; the `HUB_BUNDLE_PROC` and `HUB_BUNDLE_NOW` seams; the bundle name (`sssf-hub` for the hub, else the repo folder's name, or `--name`).

## Files

| File | Change |
|---|---|
| `tools/hub_bundle.py` | Steps 1 to 4 below, plus its docstring and `argparse` help |
| `tools/md_html.py` | New: the stdlib Markdown-to-HTML converter |
| `tools/tests/test_hub_bundle.py` | Old tests updated, new tests added |
| `tools/tests/test_md_html.py` | New: the converter's own tests |
| `docs/moving-machines.md` | New settings, layout, messages |
| `docs/designs/hub-on-mac.md` | Layout, and the writable Lima mount in step 3 |

Touch nothing else. In particular nothing under `.claude/`, `adws/`, `specs/` or `app_docs/`, and no `justfile`, `local.just` or `pytest.ini`.

## Two facts checked on this machine (git 2.43, Python 3.12)

- **`python3 -I` does not put the script's folder on `sys.path`.** `import md_html` from `tools/hub_bundle.py` fails under `-I`. Load the converter by file path with `importlib.util.spec_from_file_location("md_html", Path(__file__).resolve().parent / "md_html.py")`, inside the function that writes the guide, not at module top.
- **`git merge-tree --write-tree --name-only --no-messages main <other>/main`** prints the tree id on line 1 and then one conflicting file per line. It exits 0 for a clean merge, 1 for conflicts, and another code for an error such as unrelated histories. It writes objects only: no ref, index or file changes.

## Step 1: folders (`tools/hub_bundle.py`)

**Settings.** `~/.config/sssf/bundle.json` is `{"machine": "pc", "root": "/path/to/sssf"}`. Remove every read of `dir` from the file. Update `EXAMPLE` to the new shape. `root` has no default.

**Flags.** Keep `--repo`, `--machine`, `--name`, `--dir`. Add `--folder` to the `common` parser.

- `--dir` names the whole bundle folder, as today. With `--dir` the root is not read or needed, the folder must already exist (same message and exit 1 as today), and no guide copies are written.
- Without `--dir`, the folder is `<root>/<subfolder>`.
- `--folder` overrides the subfolder name. It must be one path component: refuse an empty value, `.`, `..`, or a value holding `/` with exit 2. `--folder` with `--dir` is a usage error, exit 2.

**Subfolder name** (a new function, e.g. `subfolder(repo)`): `hub` when `is_hub(repo)`; otherwise the repo folder's name with one leading `sssf-` removed. So `agentsh` gives `agentsh`, `sssf-private` gives `private`.

**Rewrite `resolve_settings`** to return `machine, other, root, folder`, where `root` is `None` with `--dir`:

- Machine missing or bad, or neither `--dir` nor a `root` setting: exit 2 with the message that shows `EXAMPLE` and names `--machine` and `--dir`.
- Root given but not a folder: exit 1 with a message that says the bundle root `<root>` doesn't exist, and that on the Mac this usually means the Lima mount isn't there. Every command refuses this. The message must contain `does not exist`.
- It never creates anything.

**Who creates the subfolder.**

- `make` creates `<root>/<subfolder>` with `folder.mkdir(exist_ok=True)` (one level, never `parents=True`) after its refusals pass and before it looks for bundles.
- `receive --bundle <file from elsewhere>` creates it the same way before copying (step 3).
- `receive` without `--bundle` and a missing subfolder: the existing "no bundle from <other>" refusal, naming the folder.
- `list` with a missing subfolder prints `no bundles`, exit 0.
- `bundles()` must return `[]` for a folder that doesn't exist.

## Step 2: guide copies

**`tools/md_html.py`** (new, stdlib only, runs under `python3 -I`):

- `convert(markdown: str, title: str | None = None) -> str` returns a whole HTML page.
- `main()` so `python3 -I tools/md_html.py <in.md> [<out.html>]` works (stdout when no output path). Exit 2 on a usage problem.
- Blocks it handles: ATX headings `#` to `######` (each with a GitHub-style `id` slug), paragraphs (adjacent lines joined with a space), bullet lists (`- ` and `* `), numbered lists (`1. `), an indented continuation line joined to its list item, pipe tables (header row, `|---|` separator row, body rows, giving `<table><thead>…<tbody>…`), and fenced code blocks (three backticks, optional language word) giving `<pre><code>`. Nested lists are not needed.
- Inline it handles: code spans, `**bold**`, `[text](url)` links. Escape all text with `html.escape` first. Nothing inside a code span or a fenced block is treated as Markdown.
- **Table cells split on `|` only outside code spans,** and `\|` is a literal pipe. The how-to will hold `<pc|mac>` in code inside a table.
- The page: `<!DOCTYPE html>`, `<html lang="en">`, `<meta charset="utf-8">`, a viewport meta, a `<title>` (the `title` argument, else the first `#` heading's text, else `Document`), and one inline `<style>` block: a system sans-serif font, a centred column about 46rem wide, comfortable line height, bordered tables with padded cells, a light background on `pre` and `code`, `pre` scrolling sideways. No script, no external file, no web font.
- Links are written as they are. The how-to's link to `designs/hub-on-mac.md` won't resolve from the copy at the root, and that is accepted.

**In `make`,** after a bundle is made and only then:

- When `root` is known, `is_hub(repo)` holds and `<repo>/docs/moving-machines.md` is a file, write `<root>/moving-machines.md` (the same bytes) and `<root>/moving-machines.html` (from `convert`). Write each to a `.`-prefixed temp file in the root and `os.replace` it, as the bundle is written.
- Print one line naming both files.
- For any other repo, or with `--dir`, write nothing and print nothing about the guide.
- If writing a copy fails, print the reason to stderr and still exit 0: the bundle exists.

## Step 3: `receive` checks more (`cmd_receive`)

Tighten `BUNDLE_RE`'s commit group to `[0-9a-f]{7,40}`.

Order of work. Each refusal exits 1 and changes nothing in the repo:

1. **Pick the file.** With `--bundle`, the given path (must be a file). Otherwise the other machine's newest bundle in the folder, as today.
2. **Name check.** The file name must match `BUNDLE_RE` with the name part equal to this repo's bundle name. Otherwise refuse, showing the name and the pattern `make` writes, `<name>-<UTC time>-<pc|mac>-<commit>.bundle`.
3. **Own bundle.** If the name's machine is this machine, refuse: `<file> was made here, on the <machine>`. The message must contain `made here`.
4. **Verify,** as today (`damaged or incomplete`).
5. **Name matches content.** Read the heads. If the bundle's `refs/heads/main` doesn't start with the commit in the name, refuse and name both: the commit from the name, and the bundle's `main` cut to 12 characters.
6. **Copy in.** If `--bundle` is outside the repo's bundle folder (compare resolved parents), create the subfolder as in step 1 and copy the file there under the same name, through a temp file and `os.replace`. Print `copied <name> into <folder>`. If a file of that name is already there with the same bytes (`filecmp.cmp(..., shallow=False)`), use it and copy nothing. If it is there with different bytes, refuse and don't overwrite. From here on use the copy in the folder.
7. **Fetch,** as today. If the fetch fails and this call made the copy in step 6, delete that copy before reporting damage, so a later plain `receive` doesn't pick up a broken file.

After the fetch, the printed report changes like this:

- **`main has it already`** when local `main` contains the bundle's `main` (the existing `contains`). This replaces `main: nothing new from <other>`. No diffstat, no merge section.
- **`the files are the same as in main`** when `main` doesn't contain it but `main^{tree}` equals `<other>/main^{tree}`. Print the incoming commits, then that line. No diffstat, no merge section.
- In both cases the "other branches", "tags that differ" and "uncommitted changes" sections still print when they apply, the STOP check is skipped (the merge would change no file), and the exit code is 0.
- **Otherwise** print as today, and in the `== merge` section, before the merge command, run the `merge-tree` command above:
  - exit 1: print `the merge will have conflicts in:` and each file, indented;
  - exit 0: print nothing extra;
  - any other exit: print one line saying the merge couldn't be previewed.
  
  The merge command is printed in all three cases.
- **Uncommitted changes.** Keep the `== uncommitted changes here: commit them before merging` section as it is.
- **STOP.** Unchanged when a merge command is printed.

## Step 4: `make` warnings and "nothing to send" (`cmd_make`)

**Unmerged bundles.** Loop over every bundle from the other machine in the folder, newest first. For each, print one line that starts `WARNING:` and names the file:

- its `main` isn't contained in local `main`: says it holds a `main` that local `main` doesn't contain;
- its heads can't be read: says it can't be read and to copy it again.

After the last warning print one line with the `receive` command. Warnings print in every outcome of `make` that gets past the refusals (bundle made, `no new commits`, `nothing to send`). The bundle is still made.

**Nothing to send.** After the refusals and the existing `no new commits` check, and before creating a bundle, print `nothing to send: the last bundle from the <other> has the same files` (`<other>` is `pc` or `mac`), write nothing (no bundle, no guide copies, no pruning), and exit 0 when both hold:

- `refs/remotes/<other>/main` exists and `refs/remotes/<other>/main^{tree}` equals `refs/heads/main^{tree}`;
- every other branch `make` would bundle (not `main`, not `sssf/*`) has a `refs/remotes/<other>/<branch>` at the same commit.

Tags are not part of this check: the brief names two conditions only.

**After a bundle is made,** following `made <path>` and `commit <sha>`, print two lines:

- where to copy it: the `<subfolder>` folder under the `<other>`'s bundle root (with `--dir`, "the `<other>`'s bundle folder for this repo");
- the command to run there: `python3 -I tools/hub_bundle.py receive` for the hub; for another repo add `--repo <that machine's copy of <repo folder name>>`. Add `--folder <value>` and `--name <value>` when this call used them.

Remove the pointless `mine_after` wrapper while there; call `bundles` directly.

**Docstring and help.** Rewrite the module docstring's settings paragraph for `root`, the subfolders, `--folder`, `--dir` and the guide copies. Give `--folder` and `--dir` accurate help text. Mention `tools/md_html.py`.

## Step 5: docs

**`docs/moving-machines.md`:**

- "Set up once per machine": the new `bundle.json`; `root` has no default and must already exist; the two usual values (`/mnt/c/Users/<Windows user>/projects/sssf` on the PC; on the Mac the path where the VM sees the Mac's `~/projects/sssf`, a writable Lima mount); one sentence on why the PC's is under the Windows home (a bundle from the Mac lands on the Windows side); the layout as a short table or tree (`hub/`, `agentsh/`, `private/`, and the two guide files at the root); `--folder` and `--dir`.
- "When you leave a machine": `make` creates the repo's subfolder; refuses a missing root; warns about every unmerged bundle; `nothing to send`; the two lines it prints after a bundle; the guide copies at the root, and that this is how a machine without the repo reads the steps. Replace "copy or sync the bundle folder" with copying the repo's subfolder (or the whole root).
- "When you arrive": the name checks, the copy made by `--bundle`, the two nothing-to-merge messages, the conflict preview.
- "The first time on a machine": point at `moving-machines.html` at the root; step 4 says `bundle.json` with `root`.
- "What goes wrong": change the unmerged-warning row to "each bundle", and add rows for: a missing root; a name `make` doesn't write; `made here`; the name's commit not matching the bundle's `main`; `main has it already`; `the files are the same as in main`; `the merge will have conflicts`; `nothing to send`.
- "Pruning": the folder is per repo now.

**`docs/designs/hub-on-mac.md`:**

- Status line: mention this change beside "Step 1 is built".
- "Where bundles go": one root per machine (the PC's under the Windows home, the Mac's `~/projects/sssf`), one folder per repo under it (`hub`, `agentsh`, `private`), the guide copies at the root.
- Lima mounts the Mac home read-only by default, so step 3 needs a writable mount of `~/projects/sssf`, checked by making a bundle from inside the VM. Say it in "Where bundles go" and in step 3's row of the plan table.
- Step 1's row: add `tools/md_html.py`.

**Not for the builder.** `app_docs/c050cfee_hub-bundle-script.md` will describe old behaviour once this ships: the `dir` setting, the warning for the newest bundle only, `--bundle` taking any file name, and `main: nothing new`. The documenter notes that in the new write-up. `docs/fork.md` and `docs/open.md` are the engineer's logs and stay as they are. The repo keeps no CHANGELOG, and `README.md` doesn't mention the script.

## Tests

### `tools/tests/test_hub_bundle.py`

Keep the temporary-repo style, the `env` fixture and both seams. Keep `Ctx.run` passing `--machine` and `--dir`, so most old tests run unchanged against `ctx.bundles`.

**Harness additions:**

- `Ctx.root` (`tmp/"root"`, created in `__init__`).
- `Ctx.run_root(repo, machine, *args, now=None)`: writes `$HOME/.config/sssf/bundle.json` with that machine and `root`, then runs the script with `--repo` only.
- `Ctx.repos(hub=True)` also commits `docs/moving-machines.md` holding a heading, a pipe table and a fenced block.

**Old tests to update (none dropped):**

- `test_settings`: the file holds `root`; the bundle lands in `<root>/pc` (the test repo's folder name); `--dir <missing>` still exits 1 with `does not exist`; a file holding only the old `dir` key exits 2.
- `test_bundle_option`: becomes the copy test below.
- Any assertion on `nothing new from` changes to `main has it already`.

**New tests:**

| Test | Asserts |
|---|---|
| layout | With `run_root`: a hub repo's bundle is in `<root>/hub`; a repo folder named `agentsh` in `<root>/agentsh`; one named `sssf-private` in `<root>/private`, with a file name that starts `sssf-private-`; `--folder x` puts it in `<root>/x` |
| missing root | `make` exits 1, the output contains `does not exist`, nothing is created |
| subfolder created | Root exists, subfolder doesn't: `make` exits 0 and the subfolder holds one bundle |
| guide copies, hub | `<root>/moving-machines.md` equals the repo's file; `<root>/moving-machines.html` holds `<table>`, `<pre>` and `<title>` |
| guide copies, other repo | Neither file exists at the root after `make` |
| foreign name | `receive --bundle <copy named odd-name.bin>` exits 1, no `refs/remotes/<other>` ref, nothing copied into the folder |
| own bundle | `receive --bundle <a bundle this machine made>` exits 1 with `made here` |
| name and content differ | A real bundle copied to a name with another 7-hex commit: exits 1, output holds both that commit and the start of the bundle's real `main` |
| `--bundle` copy | A rightly named bundle in another folder: exits 0, the file is now in the bundle folder with the same bytes, the output has `copied` and the merge command |
| `main has it already` | Receive, merge, receive again: that message, and no `git merge --no-ff` line |
| files the same | Both machines commit the same file content on top of the same base, one makes, the other receives: `the files are the same as in main`, no merge line, exit 0 |
| conflict preview | Both machines change `README` differently: output has `will have conflicts` and `README`, still has the merge command, and `snapshot` is equal before and after |
| every unmerged bundle | The mac makes two bundles with a commit between them, the pc makes: one `WARNING` line for each mac file name |
| nothing to send | Mac makes, pc receives and runs the merge command, pc makes: `nothing to send: the last bundle from the mac has the same files`, exit 0, no new file. Then `keep/x` (received, created locally with `git branch keep/x mac/keep/x`) gets a commit on the pc: `make` writes a bundle |
| after-make lines | `make` output names the `receive` command and the other machine |

### `tools/tests/test_md_html.py` (new)

Load `tools/md_html.py` by path with `importlib`, as the script does. Cases: each heading level; a paragraph of two lines; a bullet list; a numbered list; a table whose cell holds a code span with a pipe (`<pc|mac>` stays in one cell, escaped); a fenced block that keeps `**` and `|` literal and escapes `<`; inline code, bold and a link; `<title>` from the first heading; and the repo's real `docs/moving-machines.md` converting to a page with `<table>`, `<pre>`, no `**` outside `<pre>` and `<code>`, and no line of three backticks.

## Verification

Run from the repo root. Judge each by its exit status.

1. `uv run --with pytest pytest tools/tests -q -p no:cacheprovider` passes. It passes today with 20 tests; afterwards every old test is still there by name and the new ones are added.
2. `python3 -I tools/hub_bundle.py --help` and `python3 -I tools/hub_bundle.py make --help` exit 0, and the second lists `--folder`.
3. `python3 -I tools/md_html.py docs/moving-machines.md` exits 0 and prints a page.
4. The hub's own quality checks, which SSSF runs after the build, pass with no change to them.
5. Read `docs/moving-machines.md` and `docs/designs/hub-on-mac.md` against the script: every message quoted in the docs appears word for word in `tools/hub_bundle.py`, and no doc mentions the `dir` setting.

## Behaviour worth knowing

- A bundle whose files equal local `main` but whose `main` commit isn't contained keeps its `WARNING` from `make` until it's merged, because the warning goes by commits, as the brief says. `nothing to send` goes by files.
- `nothing to send` ignores tags.
- `git merge-tree --write-tree` needs git 2.38 or later. On an older git the preview line says it couldn't preview, and the merge command still prints.

## For the engineer

Nothing in this change needs a protected file. After the merge, on each machine:

- Write `~/.config/sssf/bundle.json` with `machine` and `root`, and create the root folder. The script won't create it.
- On the Mac, give the Lima VM a writable mount of `~/projects/sssf` (step 3 of `docs/designs/hub-on-mac.md`).
- `tools/tests` is still outside the hub's quality checks (`docs/open.md`), so SSSF runs it for this build only through this plan's check. A `just` recipe stays out of scope.
