# Plan: one bundle script for the hub and its two companions, and a step-by-step guide

## Goal

`./sssf-bundle.sh make`, `receive` and `list` at the hub root work on the hub, the agentsh fork and `sssf-private` in one call. `receive` refuses a dirty tree. The damage message names Google Drive. The HTML copy of the guide gets light and dark colours, wrapped code, scrolling tables and nested lists. `docs/moving-machines.md` is rewritten as strict numbered steps.

Nothing has been bundled for real, so no old bundle or old output has to keep working. Everything the script does today stays unless a step below changes it.

## Files

| File | Change |
|---|---|
| `sssf-bundle.sh` | New, executable. Runs `tools/hub_bundle.py` from the hub |
| `tools/hub_bundle.py` | All-repos mode, companion paths, exit code, dirty-tree refusal, damage message, `--help`, docstring |
| `tools/md_html.py` | New CSS, table wrapper, nested lists, docstring |
| `tools/tests/test_hub_bundle.py` | New tests, one existing test split |
| `tools/tests/test_md_html.py` | New tests for the HTML and for the guide |
| `docs/moving-machines.md` | Rewritten |
| `docs/designs/hub-on-mac.md` | Step 1 and the two paragraphs that describe the script |
| `docs/README.md` | The guide's row: new title and description |
| `docs/open.md` | The two rows that name `tools/hub_bundle.py` |

Do not touch `adws/`, `.claude/`, `CLAUDE.md`, `local.just`, `justfile`, `specs/` or `app_docs/`.

## Step 1: `sssf-bundle.sh`

Create `sssf-bundle.sh` at the repo root:

```bash
#!/usr/bin/env bash
# Move the hub, the agentsh fork and sssf-private between the PC and the Mac.
# Usage: ./sssf-bundle.sh make | receive | list | --help
# The how-to is docs/moving-machines.md.
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
exec python3 -I tools/hub_bundle.py "$@"
```

- Run `chmod +x sssf-bundle.sh` so the file mode is 755. `core.fileMode` is true in this repo, so the commit records it.
- `exec` passes the exit code through.
- The script changes to the hub first, so a relative `--repo` path is relative to the hub (`--repo ../agentsh`).

## Step 2: `tools/hub_bundle.py`

### 2a. Constants and `--help`

- `SCRIPT = "./sssf-bundle.sh"`. Every printed hint uses it (`Receive and merge them first: ./sssf-bundle.sh receive`, `Then on the mac run: ...`).
- `build_parser()`: give the top parser `description=__doc__` and `formatter_class=argparse.RawDescriptionHelpFormatter`, and `prog="sssf-bundle.sh"`. Then `--help` prints the module's header comment and exits 0. It runs before the Linux check and needs no settings file, as now.
- Rewrite the module docstring. It is the `--help` text, so it must say:
  - run as `./sssf-bundle.sh <command>` in the hub (and that this runs `python3 -I tools/hub_bundle.py`);
  - with no `--repo`, each command works on the hub, then the agentsh fork, then `sssf-private`;
  - where the companions are, and the `"repos"` setting;
  - `receive` refuses a repo with uncommitted changes to tracked files;
  - the exit codes, with "the worst result across the repos wins";
  - `--dir`, `--folder`, `--name` and `--bundle` need `--repo`;
  - the test seams and the how-to path, as now.

### 2b. Companions

Add a table of the two companions:

| Key | Default path | Folder under the root | Bundle name |
|---|---|---|---|
| `agentsh` | `<hub's parent>/agentsh` | `agentsh` | `agentsh` |
| `private` | `<hub's parent>/sssf-private` | `private` | `sssf-private` |

The folder and the bundle name are fixed per key. They do not follow the folder name of a path given in `"repos"`.

Settings: `bundle.json` may hold `"repos": {"agentsh": "<path>", "private": "<path>"}`. Either key may be absent. Validate when the file is read:

- `repos` must be an object, its keys only `agentsh` and `private`, its values non-empty strings;
- after `expanduser()` each path must be absolute;
- anything else raises `Fail(..., 2)` with a message that names `bundle.json` and shows an example.

Update `EXAMPLE` only if it stays one line; the `"repos"` example can be a second constant.

Refactor `resolve_settings` so the settings file is read once per call of the script: one function returns `machine`, `other`, `root` and the `repos` map, and a second small function gives the bundle folder for one repo. Keep every message and exit code that `resolve_settings` gives today (`test_settings`, `test_missing_root` and `test_layout` must pass unchanged).

A companion "is on this machine" when its path is a directory and `git -C <path> rev-parse --show-toplevel` succeeds and resolves to that same path. Otherwise it is "not there".

### 2c. Which repos a command works on

In `run()`:

1. `--repo <path>` given: that one repo only, as today. No header line. One addition: when `--repo` resolves to a path listed in `"repos"`, use that key's fixed folder and name. Otherwise derive them as today. `--folder` and `--name` still override.
2. No `--repo`, and the git top level of the current folder is not a hub (`is_hub` false): that one repo, as today. No header line.
3. No `--repo`, and the git top level of the current folder is a hub: **all-repos mode**. The repos are the hub, then `agentsh`, then `private`.
   - `--dir`, `--folder`, `--name` or `--bundle` in this mode: `Fail("--dir, --folder, --name and --bundle work on one repo; add --repo <path>", 2)`. Check this before any repo is touched.
   - Settings problems (bad file, missing root) still end the whole call with their code, before any repo is touched.

All-repos mode, for each repo in order:

1. Print a header to stdout: `=== hub: <path>`, `=== agentsh: <path>`, `=== private: <path>`. Print an empty line before the second and third header. Call `sys.stdout.flush()` after the header and after the repo, so stdout and stderr stay in order when both go to one pipe.
2. If a companion is not there:
   - `make` and `list` print `skipped: <key> is not on this machine`.
   - `receive` prints the same line. If `bundles(<root>/<folder>, <name>, other)` is not empty it prints `newest bundle for it: <full path of the newest>`. Then it prints `See "The first time on a machine" in docs/moving-machines.md.`
   - The result for that repo is 0. Nothing is cloned and no folder is created.
3. Otherwise call `cmd_make`, `cmd_receive` or `cmd_list` with the repo's path, fixed folder (`<root>/hub`, `<root>/agentsh`, `<root>/private`) and fixed name (`sssf-hub`, `agentsh`, `sssf-private`). Catch `Fail` per repo: print its message to stderr and take its code as the repo's result. One repo's refusal does not stop the next repo.
4. Exit code: 3 if any repo's result is 3, else 1 if any result is not 0, else 0.

In `cmd_make`, the line `Then on the <other> run: ...` today adds `--repo <the other's copy of ...>` for a repo that is not the hub. In all-repos mode print `Then on the <other> run, in the hub: ./sssf-bundle.sh receive` for every repo. With `--repo` keep today's form. Pass a flag into `cmd_make` for this rather than reading `args` deeper.

The guide copies stay as now: the hub's `make` writes them at the root when it makes a bundle.

A repo with no bundle from the other machine in its folder stays a refusal (exit 1) in `receive`, in both modes.

### 2d. `receive` refuses a dirty tree

In `cmd_receive`, directly after `require_main(repo)` and before the bundle is looked up, copied or fetched:

```python
dirty = dirty_tracked(repo)
if dirty:
    print(f"Refusing: {repo} has uncommitted changes to tracked files:", file=sys.stderr)
    print(dirty, file=sys.stderr)
    print("Commit them first, then run receive again.", file=sys.stderr)
    return 1
```

Remove the later block that prints `== uncommitted changes here: commit them before merging`. Untracked files still do not count.

### 2e. The damage message

`damaged()` prints exactly:

```text
<path> is damaged or incomplete. The copy did not finish. Wait for Google Drive to finish, or copy the file again. Then run receive again.
```

The git stderr lines after it stay.

## Step 3: `tools/md_html.py`

Stdlib only, one self-contained page, inline CSS, no `<script>`, no `@import`, no `url(`, no `<link>`.

### 3a. CSS

Replace `STYLE`. Use CSS custom properties on `:root` for the colours, and override them in one dark block. The tests look for these exact pieces, so keep their spelling:

- `:root { color-scheme: light dark; --bg: ...; --fg: ...; --muted: ...; --rule: ...; --code-bg: ...; --link: ...; }`
- `@media (prefers-color-scheme: dark) { :root { ... } }` with dark values for every variable.
- `body`: `font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif; max-width: 46rem; margin: 2rem auto; padding: 0 1rem; line-height: 1.6; color: var(--fg); background: var(--bg);`
- `h2 { border-top: 1px solid var(--rule); padding-top: 1.2rem; margin-top: 2.5rem; }`
- `pre { white-space: pre-wrap; overflow-wrap: anywhere; padding: 0.8rem 1rem; background: var(--code-bg); border-radius: 3px; }`. Drop `overflow-x: auto` from `pre`.
- `.table-wrap { overflow-x: auto; margin: 1rem 0; }`, and `table` without its own margin.
- `th`, `td`, `code`, `a` as today but with the variables.
- `li > p { margin: 0.4rem 0; }`, `li > pre { margin: 0.5rem 0; }`, `li { margin: 0.25rem 0; }`.

### 3b. Table wrapper

Emit `<div class="table-wrap">` on the line before `<table>` and `</div>` on the line after `</table>`. The `<table>`, `<thead>` and `<tbody>` tags stay as they are.

### 3c. Lists with nested content

The guide puts code blocks, `Check:` lines and sub-steps under a numbered step. Today a blank line ends a list, so the next step would start again at 1. Rebuild the list code this way:

1. Move the block loop of `convert()` into `blocks(lines) -> tuple[list[str], str | None]` (or keep `first_h1` in a small holder). `convert()` calls it once and wraps the page. `blocks` calls itself for the content of a list item.
2. Measure indent with tabs expanded to 4 spaces. `BULLET` and `NUMBER` still match only at column 0 of the lines that `blocks` gets; change `NUMBER` to capture the number: `^(\d+)[.)]\s+(.*)$`.
3. A list starts at a marker line. For each item:
   - the content column is the length of the marker and the spaces after it (`- ` is 2, `1. ` is 3, `10. ` is 4);
   - the item owns the marker line's text, then every following line that is indented (one space or more), and every blank line whose next non-blank line is indented;
   - the item ends at the first non-blank line at column 0, or at a blank line whose next non-blank line is at column 0;
   - remove up to "content column" leading spaces from each owned line (all of them when the line has fewer), keep deeper indent, and pass the lines to `blocks`.
4. After an item, skip blank lines. If the next line is a marker of the same kind (bullet or number) at column 0, it is the next item of the same list. Otherwise the list ends.
5. Output of one item: if its first block is a paragraph, emit that block without its `<p>` wrapper. Join the item's blocks with `\n`. So an item with one paragraph is `<li>text</li>`, exactly as today, and `2. y\n   more` is still `<li>y more</li>`.
6. `<ol>` whose first number is not 1 gets `start="<n>"`.
7. The paragraph loop keeps stopping at a fence, heading, marker or table start, as today.

Expected output for `- a\n  - b\n  - c\n- d\n`:

```html
<ul>
<li>a
<ul>
<li>b</li>
<li>c</li>
</ul></li>
<li>d</li>
</ul>
```

Keep heading id slugs, the `<title>` rule, tables with pipes in code, literal fenced blocks, inline code, bold and links. Update the module docstring: remove "Nested lists are not supported" and say what an item may hold.

## Step 4: `docs/moving-machines.md`

Rewrite the whole file. Style rules, all checked by eye and the last by a test:

- ASD-STE100 style: short sentences, one instruction per sentence, active voice, the same word for the same thing each time.
- Sentence-case headings.
- No em dash anywhere. No parentheses used as dashes.
- Every step is a numbered list item. Sub-steps are a numbered list indented under it. Every step ends with a line that starts `Check:` and says what correct output looks like.
- Indent everything that belongs to a step (code blocks, `Check:`, sub-steps) by 3 spaces under the step, so `tools/md_html.py` keeps one list per section. Put nothing at column 0 between two steps of one section.
- A step that a Claude session can do gives first the exact text to type in a `text` fenced block, with where and when: "In Claude Code, in the hub, on the machine you leave, type:". Then the line `To do it yourself:` and the command in a `bash` fenced block.
- When a step needs a tool, give an "If `<tool>` is missing" sub-step: git (`sudo apt install git`, check `git --version`), python3 (`sudo apt install python3`, check `python3 --version`), Claude Code (`curl -fsSL https://claude.ai/install.sh | bash`, check `claude --version`, and a link to `https://code.claude.com/docs/en/setup`). Put them where the tool is first needed in "The first time on a machine", and refer to that section from the daily steps in one sentence.

The headings, exactly and in this order:

```text
# Move between machines
## When you leave a machine
## When you arrive at a machine
## If something goes wrong
## See the moves
## The first time on a machine
```

### `# Move between machines`

- Intro: the hub, the agentsh fork and `sssf-private` move between the PC and the Mac in git bundles. `./sssf-bundle.sh make` writes a copy of this guide beside the bundles as `moving-machines.md` and `moving-machines.html`. The script runs on Linux only: WSL2 on the PC, the Lima VM on the Mac. Link to `designs/hub-on-mac.md`.
- A paragraph that starts `**The daily rule.**`: receive and merge when you arrive at a machine, before you change anything. Make a bundle when you leave it. Then only one machine at a time has new work.
- One table with the header `| Item | Value |` and these rows:
  - Root on the Mac: `~/projects/sssf` on macOS. The Lima VM sees it through a writable mount.
  - Root on the PC: Windows path `C:\Users\<Windows user>\projects\sssf`, WSL path `/mnt/c/Users/<Windows user>/projects/sssf`. It is under the Windows home because a bundle from the Mac arrives on the Windows side.
  - Folders under the root: `hub`, `agentsh`, `private`.
  - Bundle name: `<name>-<UTC time>-<pc|mac>-<commit>.bundle`, where `<name>` is `sssf-hub`, `agentsh` or `sssf-private`. In a table cell write the pipe inside the code span; `md_html.py` handles it.
  - Example: `sssf-hub-20261214T200415Z-pc-1bed155.bundle` is the hub, made on 14 December 2026 at 20:04:15 UTC, on the PC, with `main` at commit `1bed155`.
  - Machine names: `pc` and `mac`.
  - Settings file: `~/.config/sssf/bundle.json`.
  - Record of each move: the merge commits.

### `## When you leave a machine`

1. In Claude Code, in the hub, on the machine you leave, type `Commit what is done, then run ./sssf-bundle.sh make and tell me what to copy.` in a `text` block. To do it yourself: `./sssf-bundle.sh make` in a `bash` block. Say that `make` refuses while a run is going, while a worktree under `adws/adw_data/worktrees/` has uncommitted changes, or while tracked files have uncommitted changes, and that untracked files do not count.
2. Check the output for each of the three repos, under its `=== <repo>: <path>` header. Correct: a `made <path>` line and a `commit <sha>` line. Also correct: `no new commits`, which means your newest bundle already holds every branch as it is now; and `nothing to send`, which means the other machine's last bundle has the same files as your `main` and your other branches are where its are. Also correct: `skipped: <repo> is not on this machine`.
3. Copy the new files in each repo's folder to the same folder under the other machine's root, with Google Drive or a USB drive. Keep each file name. Say that `private/` goes to Google Drive too when Drive syncs the whole root. Check: each new `.bundle` file is in the same folder on the other machine, with the same name and size.

### `## When you arrive at a machine`

1. Wait until Google Drive has finished syncing the root. Check: Drive shows no file in progress.
2. In Claude Code, in the hub, on the machine you arrive at, type `Run ./sssf-bundle.sh receive and show me what comes in. Do not merge before I say yes.` in a `text` block. To do it yourself: `./sssf-bundle.sh receive`. Say that it changes no file, no local branch and no index entry; it fetches into `refs/remotes/<other>/*`. Check: a `received <file>` line for each repo.
3. Read the commits and the files that come in for each repo. If it prints `STOP`, the other machine changed `sandbox` or `local_guard` in the hub's `adws/adw_sssf_config/repo.yaml`. The hub keeps `sandbox: none` with `local_guard: agentsh` on both machines. Find out why before you merge. The exit code is then 3. Say what `main has it already` and `the files are the same as in main` mean: there is nothing to merge.
4. If it refuses a repo because of uncommitted changes, commit them and run `receive` again. The other repos were still received.
5. Run the merge command it prints, in each repo that has one. It looks like `git merge --no-ff -m 'Merge <name>.bundle' mac/main`. On the Mac the end is `pc/main`. If `main` is not checked out, run `git checkout main` first; `receive` says so.
6. Test the hub after a merge: `just quality`, which runs the hub's tests, and `uv run --with pytest pytest tools/tests -q -p no:cacheprovider`. Check: both pass.
7. Check that `docs/fork.md` has a row for each run that was merged on the other machine. The rows come with the merge. Add any that are missing.
8. Branches other than `main`: run the branch commands that `receive` prints, only for the branches you want here.

### `## If something goes wrong`

Each item is a paragraph or bullet with a bold lead-in, not a table:

- **The merge has a conflict.** Keep the facts of both sides. `git merge --abort` leaves the merge. The bundle and `<other>/main` stay.
- **A test fails after the merge.** Check that `git status --short` prints nothing and that the merge is the newest commit (`git log -1`). Then `git reset --keep ORIG_HEAD`.
- **`receive` says the bundle is damaged or incomplete.** Wait for Google Drive, or copy the file again. Then run `receive` again. Nothing local changed.
- **`make` warns that `main` does not have a bundle.** The bundle is still made. Receive and merge first, then make again.
- **The root does not exist.** Create the folder, or on the Mac check the Lima mount. The script never creates the root.
- **`receive` refuses a name.** Only names that `make` writes are taken. Use the file with its own name.
- **`receive` says the name and the content differ.** The file was renamed or is the wrong one. Copy the original again.
- **`receive` says the bundle was made here.** Receive the other machine's bundle.
- **`make` prints `nothing to send`.** Nothing was written and nothing is wrong.
- **`receive` lists files that will conflict.** The merge command is still printed. Resolve the files as for any merge.

### `## See the moves`

- `./sssf-bundle.sh list` in a `bash` block, and what a row shows: machine, time, commit, `merged` or `not merged`, file name.
- `git log --merges --format='%ad %s' --date=iso` in a `bash` block.
- **Pruning.** `make` keeps the newest 10 bundles of each machine per repo. It deletes an older one of this machine only if `main` has its commit. It never touches the other machine's bundles.
- One short paragraph on one repo at a time: `--repo <path>`, with `--folder`, `--name`, `--dir`, `--bundle` and `--machine`, and `./sssf-bundle.sh --help` for the details.

### `## The first time on a machine`

- **The machine has no copy of a repo.** Numbered steps, for each repo, hub first because it holds the script for the other two. On the Mac the hub goes into the Lima VM.
  1. If git, python3 or Claude Code is missing, install it (the "if missing" sub-steps above).
  2. Read `moving-machines.html` at the root.
  3. `git clone <root>/hub/<newest bundle> ~/github/super-simple-software-factory`, then `git checkout main`. Check: `git log -1` shows the commit in the bundle's name.
  4. Make the local branches from the bundle's other branches: `git branch -r` lists them, `git branch <name> origin/<name>` makes one. Do this before the next step.
  5. Set `origin` to the GitHub URL, because the clone's `origin` points at one fixed file: `git remote set-url origin https://github.com/g5paul/super-simple-software-factory.git`. Check: `git remote get-url origin` prints it.
  6. The same for `<root>/agentsh/` into `~/github/agentsh` with `https://github.com/g5paul/agentsh.git`, and `<root>/private/` into `~/github/sssf-private` with `https://github.com/g5paul/sssf-private.git`. The script expects both beside the hub. `"repos"` in the settings file names other paths.
- **The settings file.** Write `~/.config/sssf/bundle.json` with `{"machine": "mac", "root": "<path>"}` in a `json` block, and the optional `"repos"` form. Create the root: `mkdir -p <root>`. `machine` is `pc` or `mac`. Check: `./sssf-bundle.sh list` runs and exits 0.
- **What never moves.** A list or table: `.env` (the password manager); `~/.claude` (each machine has its own Claude Code login, settings and transcripts); the agentsh build (built on each machine: x86-64 on the PC, arm64 in the VM); `adws/adw_data` and `scratch/`; `sssf-install` (a fresh clone); `sssf/*` branches and run worktrees (they stay on the machine that started the run); untracked files such as `CLAUDE.local.md` and `.git/sssf-private-names` (kept as copies in `sssf-private`); `~/.config/sssf/bundle.json`.

Drop today's "Set up once per machine", "What goes wrong" table and "Pruning" section: their facts now live in the sections above.

## Step 5: other docs

- `docs/designs/hub-on-mac.md`:
  - the status line: add that one script, `./sssf-bundle.sh`, now covers the hub, the agentsh fork and `sssf-private`, and that `receive` refuses a dirty tree;
  - "Two rules `tools/hub_bundle.py` enforces": name `./sssf-bundle.sh` as the way to run it;
  - plan row 1: `./sssf-bundle.sh` (which runs `tools/hub_bundle.py`, with `tools/md_html.py`) with `make`, `receive` and `list` over all three repos, and its how-to. Keep **Built.**
- `docs/README.md` line 49: link text `Move between machines`, description: move the hub, the agentsh fork and `sssf-private` between the PC and the Mac with `./sssf-bundle.sh`: leaving, arriving, what goes wrong, the first time.
- `docs/open.md`:
  - the "Hub on the Mac" row: step 1 is built as `./sssf-bundle.sh`;
  - the "`tools/tests` isn't in the hub's quality checks" row: drop the "20 tests" count and the sentence about a `just` recipe in `local.just`, because `./sssf-bundle.sh` now gives the three commands. Keep the rest.
- No link in the repo points at an anchor inside `docs/moving-machines.md`, so the renamed headings break nothing.
- The repo has no CHANGELOG. `docs/fork.md` gets its row from the engineer after the merge, because the row needs the merge commit.

For the documenter: `app_docs/c050cfee_hub-bundle-script.md` and `app_docs/5e7459a4_hub-bundle-cmux-routine.md` describe the old behaviour in three places: `receive` only warned on a dirty tree, each repo needed its own call with `--repo`, and the command was `python3 -I tools/hub_bundle.py`. The builder does not edit `app_docs/`.

## Step 6: tests

Keep the temporary-repo style, the `HUB_BUNDLE_PROC` and `HUB_BUNDLE_NOW` seams, and every existing test, with one exception.

**The exception.** `test_receive_changes_nothing` receives into a tree with a modified and a staged tracked file and expects exit 0 and the old warning. That is the behaviour this change removes. Change it so the tree has only the untracked file, keep the snapshot and `FETCH_HEAD` assertions, and drop the last assertion (`"README" in r.stdout and "commit them" in r.stdout`). The dirty case moves to the new test below.

### `tools/tests/test_hub_bundle.py`

Add a helper to `Ctx`, for example `trio(side, origins)`, that makes `tmp/<side>/hub`, `tmp/<side>/agentsh` and `tmp/<side>/sssf-private`. Build three origin repos once (the hub origin with the marker files, `repo.yaml` and the guide, as `repos(hub=True)` does) and clone each into both sides, so the PC and the Mac share history. Add `run_all(hub, machine, *args, settings=None)`: it writes `bundle.json` (machine, root, and `repos` when given) and runs `[sys.executable, "-I", str(SCRIPT), *args]` with `cwd=hub` and no `--repo`.

New tests:

1. **`test_all_repos_make_and_receive`.** `make` on the PC side: exit 0; one bundle in each of `root/hub`, `root/agentsh`, `root/private`, named `sssf-hub-*`, `agentsh-*`, `sssf-private-*`; stdout has `=== hub:`, `=== agentsh:` and `=== private:` in that order. Commit in all three first on the PC, then `receive` on the Mac side: exit 0, three headers, three `received` lines, and `refs/remotes/pc/main` in all three Mac repos.
2. **`test_all_repos_missing_companion`.** No `sssf-private` on the Mac side. `make` there: exit 0, `skipped: private is not on this machine`, no `root/private` folder made by it. After a PC `make`, `receive` on the Mac: exit 0, the skip line, `newest bundle for it:` with the PC's `sssf-private-*` file name, and `The first time on a machine`. The folder `tmp/mac/sssf-private` still does not exist.
3. **`test_all_repos_settings_paths`.** The agentsh repo lives at `tmp/elsewhere/fork`, and `"repos": {"agentsh": "<that path>"}`. `make`: the bundle is `root/agentsh/agentsh-*.bundle`. A bad `repos` value (a list, an unknown key, a relative path) gives exit 2 and names `bundle.json`.
4. **`test_all_repos_one_refusal`.** PC `make` with new commits in all three. On the Mac, modify a tracked file in `agentsh`. `receive`: exit 1; the hub and `sssf-private` have `refs/remotes/pc/main`; `agentsh` has no `refs/remotes/pc`.
5. **`test_all_repos_stop`.** The PC hub changes `sandbox:` in `repo.yaml` (reuse what `_stop_case` does). `receive` on the Mac: exit 3, `STOP` in stdout, and the two companions are still received. Add a second case where a companion is also dirty: still 3.
6. **`test_all_repos_one_repo_flags`.** In the hub with no `--repo`, `make --name x` (and `--dir`, `--folder`, `receive --bundle`) gives exit 2 and no bundle.
7. **`test_receive_refuses_dirty_tree`.** With `--repo` and `--dir` (the `ctx.run` style): a modified tracked file, then `receive`: exit 1, the file name and `Commit them first` in the output, `for-each-ref refs/remotes/pc` is empty. A second case with only a staged new file: also refused. An untracked file alone: received.
8. **`test_damage_message_names_google_drive`.** Truncate a bundle as `test_truncated_bundle` does; the output holds `The copy did not finish. Wait for Google Drive to finish, or copy the file again. Then run receive again.`
9. **`test_wrapper_script`.** Build a temporary hub trio. Copy the real `sssf-bundle.sh`, `tools/hub_bundle.py` and `tools/md_html.py` into the temporary hub with `shutil.copy2` and commit them. Run `<temp hub>/sssf-bundle.sh` through `subprocess.run` with `cwd` set to a folder outside the hub:
   - `--help`: exit 0, stdout holds a line from the module docstring (for example `Exit codes:`);
   - `make`: exit 0, three headers, bundles under the root;
   - `list`: exit 0, a `.bundle` row under each header;
   - `receive` on the other side: exit 0; with a dirty companion: exit 1; with the STOP case: exit 3;
   - no command: exit 2.
   Also assert `os.access(<repo root>/sssf-bundle.sh, os.X_OK)` for the real file.
10. **Hints.** One assertion in an existing or new test that `make`'s output names `./sssf-bundle.sh receive`.

### `tools/tests/test_md_html.py`

1. **`test_style`.** In `md.convert("# T\n")`: `@media (prefers-color-scheme: dark)`; `re.search(r"h2\s*\{[^}]*border-top", page)`; `re.search(r"pre\s*\{[^}]*white-space:\s*pre-wrap", page)`; `max-width: 46rem`; `system-ui`; no `<script`, `<link`, `@import` or `url(`.
2. **`test_table_wrapper`.** `<div class="table-wrap">\n<table>` and `</table>\n</div>` in the body, and `re.search(r"\.table-wrap\s*\{[^}]*overflow-x:\s*auto", page)`.
3. **`test_nested_list`.** `- a\n  - b\n  - c\n- d\n` gives `<li>a\n<ul>\n<li>b</li>` and exactly two `<ul>`. `1. one\n   1. sub\n2. two\n` gives an `<ol>` inside an `<li>` and exactly two `<ol`.
4. **`test_step_with_code_and_check`.** A step with an indented `text` fence, a blank line, an indented `Check: ok` line, then `2. next`: exactly one `<ol`, `<pre><code class="language-text">` comes before the first `</li>`, `<p>Check: ok</p>` is there, and no `start=`.
5. **`test_ol_start`.** `3. x\n4. y\n` gives `<ol start="3">`.
6. **`test_real_guide`** (extend). Keep its assertions. Add `<div class="table-wrap">` in the page.
7. **`test_guide_sections`.** Read `docs/moving-machines.md`. Outside fenced blocks, the lines that start with `# ` or `## ` are exactly the six headings above, in order.
8. **`test_guide_prompts`.** Collect the contents of every `text` fenced block (fence lines may be indented). `Commit what is done, then run ./sssf-bundle.sh make and tell me what to copy.` and `Run ./sssf-bundle.sh receive and show me what comes in. Do not merge before I say yes.` are each a line in one of them.
9. **`test_guide_style`.** No `\u2014` in the file. Each of the six sections' column-0 numbered lines, outside fences, count 1, 2, 3 and so on with no restart inside a run of steps: between two column-0 numbered lines of one list there is no non-blank column-0 line. "When you arrive at a machine" has 8 steps and "When you leave a machine" has 3. Each of those 11 steps holds a line that starts with `Check:` after stripping.
10. **`test_guide_renders_steps`.** In the page from the real guide, the part between `id="when-you-arrive-at-a-machine"` and the next `<h2` holds no `<ol start=`.

## Verification

Run from the repo root. Each must exit 0.

```bash
uv run --with pytest pytest tools/tests -q -p no:cacheprovider
bash -n sssf-bundle.sh
test -x sssf-bundle.sh
./sssf-bundle.sh --help
python3 -I tools/md_html.py docs/moving-machines.md /tmp/moving-machines.html
```

- The first command is not part of `just quality`, so it is this plan's extra check. Today it passes with 39 tests; after the build it passes with the new tests too.
- Open `/tmp/moving-machines.html` and read it once: one numbered list per section, code inside its step, no literal backticks or `**`.
- Read `docs/moving-machines.md` once against the style rules in step 4.
- No new dependency: bash, python3 and git are already needed.

## Behaviour worth knowing

- With no `--repo`, all-repos mode starts only when the current folder's repo is a hub. `./sssf-bundle.sh` always is, because it changes to the hub first. `python3 -I tools/hub_bundle.py make` typed inside another repo still works on that repo alone.
- In all-repos mode `--dir`, `--folder`, `--name` and `--bundle` are a usage error (exit 2). They need `--repo`.
- A companion's folder and bundle name are fixed by its key, so a path in `"repos"` with another folder name still bundles into `agentsh/` or `private/`.
- `receive` in a repo with no bundle from the other machine is still a refusal, so one such repo makes the whole call exit 1.
- `receive` now stops at a dirty tree before it copies a `--bundle` file into the folder.

## For the engineer

Nothing in the build needs a protected file. After the merge:

- `CLAUDE.md`: add the hub session's routine (`./sssf-bundle.sh make` on leaving, `receive` on arriving, no merge before a yes). Out of scope for the run by the request.
- `docs/fork.md`: add the row for this run's merge commit.
- `adws/adw_modules/quality.py` still does not run `tools/tests`. The `docs/open.md` row for that stays open.
- `local.just` needs no recipe for the bundle commands now.
