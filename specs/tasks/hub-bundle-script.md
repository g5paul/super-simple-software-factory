# One bundle script for the hub and its two companions, and a step-by-step guide

`tools/hub_bundle.py` (runs c050cfee and 5e7459a4) moves the hub between the PC and the Mac in git bundles, and `docs/moving-machines.md` is its how-to. The engineer moves another repo with a routine that has gone back and forth between the PC and the Mac and works. The engineer's session for that repo described it step by step, and this change brings the hub's version the rest of the way to it. The routine is described below, because a builder can't see that repo.

Nothing has been bundled for real yet, so no bundle needs to keep working. Keep what the script does now unless a point below changes it:

- settings in `~/.config/sssf/bundle.json`, with `machine` and `root`;
- one folder per repo under the root: `hub`, `agentsh` and `private`;
- the bundle names, and every local branch except `sssf/*` bundled;
- the guide copies at the root;
- every check `receive` makes, and the hub's STOP on a `sandbox:` or `local_guard:` change in its `repo.yaml`;
- `receive` never merges.

## What to change

### 1. `./sssf-bundle.sh` at the hub root

Add `sssf-bundle.sh` at the hub's root, committed as executable. It's a short bash script that runs `python3 -I tools/hub_bundle.py` from the hub, so the engineer types `./sssf-bundle.sh make`, `./sssf-bundle.sh receive`, `./sssf-bundle.sh list` or `./sssf-bundle.sh --help`. `--help` prints the module's header comment. The script lives in the hub, so every bundle carries the version that made it.

### 2. One `make` and one `receive` cover all three repos

With no `--repo`, `make`, `receive` and `list` work on the hub first, then on the agentsh fork, then on `sssf-private`, in that order, under a header line naming each repo.

- **Where the two companions are.** By default they're the hub's siblings: `<hub's parent>/agentsh` and `<hub's parent>/sssf-private`. `bundle.json` may name other paths in `"repos": {"agentsh": "<path>", "private": "<path>"}`. Each is bundled into its own folder under the root, `agentsh` and `private`, as now.
- **A companion that isn't on this machine.** `make` says it skipped that repo because it isn't there. `receive` says the same, names the newest bundle for it in the folder if there is one, and points to "The first time on a machine" in the guide. Nothing is cloned for the engineer.
- **`--repo <path>`** still works on that one repo only.
- **Exit code.** The worst result across the repos wins: 3 if any repo printed STOP, else 1 if any repo was refused or failed, else 0. One repo's refusal doesn't stop the others.

### 3. `receive` refuses a dirty tree, and the damage message names Google Drive

- **Dirty tree.** When a repo has uncommitted changes to tracked files, `receive` refuses that repo before it fetches anything. It lists the files and says to commit them first. Today it only warns.
- **A damaged or incomplete bundle.** The message says: `The copy did not finish. Wait for Google Drive to finish, or copy the file again. Then run receive again.` The engineer moves bundles with Google Drive, and a file that hasn't finished syncing looks damaged.

### 4. The HTML copy looks like the other routine's

`tools/md_html.py` stays stdlib only and makes one self-contained page: inline CSS, no scripts and no external fonts. Add what it lacks:

- light and dark, following `prefers-color-scheme`;
- a centered column about 46rem wide, in a system-ui font;
- code blocks that wrap their lines;
- tables inside a wrapper that scrolls sideways;
- a rule above each h2;
- nested lists, from items indented under a list item.

Keep the id slugs on headings, the `<title>` and everything it handles now.

### 5. Rewrite `docs/moving-machines.md` as strict steps

The engineer asked for the other routine's guide to be "clear and precise and detailed", and it's the model here. Write in ASD-STE100 style: short sentences, one instruction per sentence, sentence-case headings, no em dashes and no parentheses used as dashes. Each step is numbered, sub-steps are numbered under it, and each step ends with a `Check:` line saying what correct output looks like. When a step needs a tool, give an "if missing" step for it: git, python3, and Claude Code.

Each step that a Claude session can do first gives the exact text to type, in its own `text` block. It says where and when to type it: in Claude Code, in the hub, on which machine. Then it gives "To do it yourself" and the command in a `bash` block.

Sections, in this order:

1. **`# Move between machines`.**
   - An intro: the three repos move in git bundles, and `make` writes a copy of this guide beside them as Markdown and HTML.
   - "**The daily rule.**": receive and merge when you arrive at a machine, before you change anything, and make a bundle when you leave it. Then only one machine at a time has new work.
   - An Item | Value table:
     - the root on the Mac and on the PC, with the PC's Windows path and its WSL path;
     - the three folders under the root;
     - the bundle name, and an example name read out in words;
     - the machine names;
     - the settings file;
     - "Record of each move: the merge commits".
2. **`## When you leave a machine`.**
   1. Type, in Claude Code in the hub: `Commit what is done, then run ./sssf-bundle.sh make and tell me what to copy.` Then give the command.
   2. Check, for each repo: a `made` line and a `commit` line. `no new commits` and `nothing to send` are also correct, and say what each means.
   3. Copy the new files in each repo's folder to the same folder on the other machine's root, with Google Drive or a USB drive. Keep each name.
3. **`## When you arrive at a machine`.**
   1. Wait until Google Drive has finished syncing the root.
   2. Type, in Claude Code in the hub: `Run ./sssf-bundle.sh receive and show me what comes in. Do not merge before I say yes.` Then give the command. Say that it changes no files.
   3. Read the commits and the files that come in for each repo. If it prints `STOP`, the other machine changed the hub's `sandbox` or `local_guard`. Find out why before you merge.
   4. If it refuses a repo because of uncommitted changes, commit them and receive again.
   5. Run the merge command it prints, in each repo that has one. It looks like `git merge --no-ff -m 'Merge <name>.bundle' mac/main`. On the Mac the end is `pc/main`.
   6. Test the hub after a merge: `just quality`, which runs the hub's tests, and `uv run --with pytest pytest tools/tests -q -p no:cacheprovider`. Check: both pass.
   7. Check that `docs/fork.md` has a row for each run that was merged on the other machine. The rows come with the merge; add any that are missing.
   8. Branches other than `main`: run the branch commands `receive` prints, only for the branches you want here.
4. **`## If something goes wrong`.** Use bold lead-ins:
   - **The merge has a conflict.** Keep the facts of both sides. `git merge --abort` leaves the merge.
   - **A test fails after the merge.** Check that `git status --short` prints nothing and that the merge is the newest commit. Then `git reset --keep ORIG_HEAD`.
   - **`receive` says the bundle is damaged or incomplete.** Wait for Google Drive, or copy the file again.
   - **`make` warns that main does not have a bundle.** Receive and merge first, then make again.
   - Then the rest of today's "What goes wrong" table, as lead-ins: the missing root, the refused names, the name that doesn't match the content, the bundle made here, `nothing to send`, the conflict preview.
5. **`## See the moves`.**
   - `./sssf-bundle.sh list`.
   - `git log --merges --format='%ad %s' --date=iso`.
   - Pruning: `make` keeps the newest 10 bundles of each machine per repo, and deletes an older one only if `main` has its commit.
6. **`## The first time on a machine`.**
   - **The machine has no copy of a repo.** Clone its newest bundle from the other machine. For the hub this is the Lima VM on the Mac. Then set `origin` to the repo's GitHub URL, because the clone's `origin` points at one fixed file. The URLs are `g5paul/super-simple-software-factory`, `g5paul/agentsh` and `g5paul/sssf-private`, all on GitHub. Make the local branches from the bundle's other branches. Clone the hub first: it holds the script for the other two.
   - **The settings file.** Write `~/.config/sssf/bundle.json` and create the root.
   - **What never moves.** `.env`, `~/.claude`, the agentsh build and the other machine-local things today's guide lists.

Keep the facts in today's guide that the new layout still needs. Drop sections that repeat a step.

### 6. `docs/designs/hub-on-mac.md`

Step 1 says the hub moves with `./sssf-bundle.sh`, which covers all three repos.

## Tests

Extend `tools/tests/test_hub_bundle.py` and `tools/tests/test_md_html.py`. Keep the temporary-repo style and the `HUB_BUNDLE_PROC` and `HUB_BUNDLE_NOW` seams, and keep every existing test passing. Add tests for each of these:

- **`./sssf-bundle.sh`** runs `make`, `receive`, `list` and `--help` through a subprocess, and passes the exit code through.
- **Three repos in one `make` and one `receive`,** with a temporary hub and two sibling repos:
  - each bundle lands in its own folder;
  - each repo has its own header;
  - a missing companion is skipped and named;
  - `"repos"` in the settings file points at another path;
  - one repo's refusal leaves the others received and makes the exit code 1;
  - a STOP makes it 3.
- **`receive` refuses a dirty tree,** lists the files, and fetches nothing: the repo has no `refs/remotes/<other>` after the refusal.
- **The damage message** names Google Drive.
- **The HTML:**
  - the `prefers-color-scheme` rule;
  - the rule above h2;
  - code wrap;
  - a table inside its scrolling wrapper;
  - a nested list as a `<ul>` or `<ol>` inside an `<li>`.
- **The guide.** `docs/moving-machines.md` has the six sections in order, the two Claude Code prompts in `text` blocks, and no em dash.

## Out of scope

`.claude/`, `adws/`, `CLAUDE.md` and `local.just`. The engineer's session adds the hub session's routine to `CLAUDE.md` by hand after the merge.
