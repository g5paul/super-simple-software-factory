# Move between machines

The hub, the agentsh fork and `sssf-private` move between the PC and the Mac in git bundles. The command `./sssf-bundle.sh make` writes a copy of this guide beside the bundles, as `moving-machines.md` and `moving-machines.html`. The script runs on Linux only: WSL2 on the PC, the Lima VM on the Mac. The plan is in [hub-on-mac.md](designs/hub-on-mac.md).

**The daily rule.** Receive and merge when you arrive at a machine, before you change anything. Make a bundle when you leave it. Then only one machine at a time has new work.

If a tool is missing, go to "The first time on a machine" at the end of this guide.

| Item | Value |
|---|---|
| Root on the Mac | `~/projects/sssf` on macOS. The Lima VM sees it through a writable mount |
| Root on the PC | Windows path `C:\Users\<Windows user>\projects\sssf`. WSL path `/mnt/c/Users/<Windows user>/projects/sssf`. The root is under the Windows home because a bundle from the Mac arrives on the Windows side |
| Folders under the root | `hub`, `agentsh` and `private` |
| Bundle name | `<name>-<UTC time>-<pc|mac>-<commit>.bundle`. The name is `sssf-hub`, `agentsh` or `sssf-private` |
| Example name | `sssf-hub-20261214T200415Z-pc-1bed155.bundle` is the hub, made on 14 December 2026 at 20:04:15 UTC, on the PC, with `main` at commit `1bed155` |
| Machine names | `pc` and `mac` |
| Settings file | `~/.config/sssf/bundle.json` |
| Record of each move | The merge commits |

## When you leave a machine

1. Make the bundles.
   1. In Claude Code, in the hub, on the machine you leave, type:

      ```text
      Commit what is done, then run ./sssf-bundle.sh make and tell me what to copy.
      ```

   2. To do it yourself, run this in the hub:

      ```bash
      ./sssf-bundle.sh make
      ```

   3. The command refuses while a run is going. It refuses while a worktree under `adws/adw_data/worktrees/` has uncommitted changes. It refuses while tracked files have uncommitted changes. Untracked files do not count.

   Check: the command prints one block for each repo, under the header `=== hub`, `=== agentsh` and `=== private`.
2. Read the result for each repo.
   1. A correct result has a `made` line and a `commit` line.
   2. `no new commits` is also correct. It means your newest bundle already holds every branch as it is now.
   3. `nothing to send` is also correct. It means the last bundle from the other machine has the same files as your `main`. Your other branches are where its branches are.
   4. `skipped: <repo> is not on this machine` is correct for a repo that this machine does not have.

   Check: each repo shows a `made` line and a `commit` line, or `no new commits`, or `nothing to send`.
3. Copy the new files.
   1. Open the folder of each repo under the root: `hub`, `agentsh` and `private`.
   2. Copy each new `.bundle` file to the same folder under the root of the other machine. Use Google Drive or a USB drive.
   3. Keep each file name.
   4. Google Drive also moves the folder `private/` when it syncs the whole root.

   Check: each new `.bundle` file is in the same folder on the other machine, with the same name and size.

## When you arrive at a machine

1. Wait until Google Drive has finished syncing the root.

   Check: Google Drive shows no file in progress.
2. Receive the bundles.
   1. In Claude Code, in the hub, on the machine you arrive at, type:

      ```text
      Run ./sssf-bundle.sh receive and show me what comes in. Do not merge before I say yes.
      ```

   2. To do it yourself, run this in the hub:

      ```bash
      ./sssf-bundle.sh receive
      ```

   3. The command changes no file, no local branch and no index entry. It fetches into `refs/remotes/<other>/*`.

   Check: each repo shows a `received <file>` line.
3. Read what comes in.
   1. For each repo, read the commits and the files.
   2. If `main has it already` or `the files are the same as in main` shows, there is nothing to merge.
   3. If the command prints `STOP`, the other machine changed `sandbox` or `local_guard` in `adws/adw_sssf_config/repo.yaml` in the hub. The hub keeps `sandbox: none` with `local_guard: agentsh` on both machines. Find out why before you merge. The exit code is then 3.

   Check: you can say what comes in for each repo, and `STOP` did not show or you know the reason.
4. Handle a refusal for uncommitted changes.
   1. If the command refuses a repo because of uncommitted changes, commit them in that repo.
   2. Run `./sssf-bundle.sh receive` again.
   3. The other repos were received the first time.

   Check: no repo shows a refusal.
5. Merge.
   1. Run the merge command that the command prints, in each repo that has one.
   2. The command looks like this on the PC:

      ```bash
      git merge --no-ff -m 'Merge <name>.bundle' mac/main
      ```

   3. On the Mac the end of the command is `pc/main`.
   4. If `main` is not checked out, run `git checkout main` first. The command says so.

   Check: `git log -1` shows the merge commit in each repo that had a merge command.
6. Test the hub after a merge.
   1. Run the hub's tests:

      ```bash
      just quality
      ```

   2. Run the tests of the scripts:

      ```bash
      uv run --with pytest pytest tools/tests -q -p no:cacheprovider
      ```

   Check: both pass.
7. Check `docs/fork.md`.
   1. Find a row for each run that was merged on the other machine.
   2. The rows come with the merge.
   3. Add any row that is missing.

   Check: each merged run has a row.
8. Take the other branches.
   1. Branches other than `main` come as branch commands in the output of `receive`.
   2. Run the branch commands only for the branches you want on this machine.

   Check: `git branch` lists each branch that you took.

## If something goes wrong

**The merge has a conflict.** Keep the facts of both sides. Commit the result as for any merge. To leave the merge, run `git merge --abort`. The bundle and `<other>/main` stay.

**A test fails after the merge.** Check that `git status --short` prints nothing. Check that the merge is the newest commit with `git log -1`. Then run `git reset --keep ORIG_HEAD`.

**`receive` says the bundle is damaged or incomplete.** The copy did not finish. Wait for Google Drive to finish, or copy the file again. Then run `receive` again. Nothing local changed. A truncated bundle can pass `git bundle verify`, so `receive` also counts a failed fetch as damage.

**`make` warns that `main` does not have a bundle.** Each bundle that the warning names holds a `main` that you have not merged. The bundle is still made. Receive and merge first, then make again.

**The root does not exist.** The message says `does not exist`. Create the folder. On the Mac, check that the Lima mount is there. The script never creates the root.

**`receive` refuses a name.** The message says `is not a name this script writes`. Only `<name>-<UTC time>-<pc|mac>-<commit>.bundle` is taken. Use the file that `make` wrote, with its own name.

**`receive` says the name and the content differ.** The commit in the name is not the `main` of the bundle. The file was renamed, or it is the wrong file. Copy the original again.

**`receive` says the bundle was made here.** That bundle is from this machine. Receive the bundle from the other machine.

**`make` prints `nothing to send`.** The last bundle from the other machine has the same files as your `main`. Nothing was written and nothing is wrong.

**`receive` prints `the merge will have conflicts in:`.** The files in the list will conflict. The merge command is still printed. Resolve the files as for any merge.

## See the moves

1. To list the bundles of each repo, newest first, run this in the hub:

   ```bash
   ./sssf-bundle.sh list
   ```

   Each row shows the machine, the time, the commit, `merged` or `not merged`, and the file name.

   Check: each repo shows its header and one row for each bundle.
2. To see the merges, run this in a repo:

   ```bash
   git log --merges --format='%ad %s' --date=iso
   ```

   Check: each merge of a bundle shows one line with its date and its `Merge <name>.bundle` subject.

**Pruning.** The command `make` keeps the newest 10 bundles of each machine for each repo. It deletes an older bundle of this machine only if `main` has its commit. It never touches the bundles of the other machine.

**One repo.** To work on one repo, add `--repo <path>`. With `--repo` you can also use `--folder`, `--name`, `--dir`, `--bundle` and `--machine`. Run `./sssf-bundle.sh --help` for the details.

## The first time on a machine

**The machine has no copy of a repo.** Do these steps for each repo. Do the hub first, because it holds the script for the other two. On the Mac, the hub goes into the Lima VM.

1. Install the tools.
   1. If git is missing, run `sudo apt install git`. Check: `git --version` prints a version.
   2. If python3 is missing, run `sudo apt install python3`. Check: `python3 --version` prints a version.
   3. If Claude Code is missing, run `curl -fsSL https://claude.ai/install.sh | bash`. The steps are at <https://code.claude.com/docs/en/setup>. Check: `claude --version` prints a version.

   Check: the three commands print a version.
2. Read `moving-machines.html` at the root. The command `make` on the other machine put it there.

   Check: the page opens in a browser.
3. Clone the newest bundle of the repo from the other machine.
   1. For the hub, run this:

      ```bash
      git clone <root>/hub/<newest bundle> ~/github/super-simple-software-factory
      git -C ~/github/super-simple-software-factory checkout main
      ```

   2. For the agentsh fork, clone `<root>/agentsh/<newest bundle>` into `~/github/agentsh`. Then run `git -C ~/github/agentsh checkout main`.
   3. For `sssf-private`, clone `<root>/private/<newest bundle>` into `~/github/sssf-private`. Then run `git -C ~/github/sssf-private checkout main`.
   4. The script expects both companions beside the hub. To use other paths, add `"repos"` to the settings file.

   Check: `git log -1` shows the commit in the name of the bundle.
4. Make the local branches from the other branches of the bundle.
   1. Run `git branch -r` to list them.
   2. Run `git branch <name> origin/<name>` for each branch you want.
   3. Do this before the next step.

   Check: `git branch` lists each branch you want.
5. Set `origin` to the GitHub URL of the repo. The `origin` of the clone points at one fixed file.
   1. For the hub, run `git remote set-url origin https://github.com/g5paul/super-simple-software-factory.git`.
   2. For the agentsh fork, run `git remote set-url origin https://github.com/g5paul/agentsh.git`.
   3. For `sssf-private`, run `git remote set-url origin https://github.com/g5paul/sssf-private.git`.

   Check: `git remote get-url origin` prints the URL of the repo.

**The settings file.** Write `~/.config/sssf/bundle.json`. Set `machine` to `pc` or `mac`. Set `root` to the root of this machine.

```json
{"machine": "mac", "root": "/path/to/sssf"}
```

To use other paths for the two companions, add `"repos"`:

```json
{"machine": "mac", "root": "/path/to/sssf", "repos": {"agentsh": "/path/to/agentsh", "private": "/path/to/sssf-private"}}
```

Then create the root. The script never creates it.

```bash
mkdir -p /path/to/sssf
```

Check: `./sssf-bundle.sh list` runs and exits with 0.

**What never moves.** These stay on the machine where they are.

| What | How it gets there |
|---|---|
| `.env` | The password manager |
| `~/.claude` | Each machine has its own Claude Code login, settings and transcripts |
| The agentsh build | Built on each machine: x86-64 on the PC, arm64 in the VM |
| `adws/adw_data`, `scratch/` | It does not move. Each machine keeps its own |
| `sssf-install` | A fresh clone |
| `sssf/*` branches and run worktrees | They stay on the machine that started the run |
| Untracked files such as `CLAUDE.local.md` and `.git/sssf-private-names` | Copied by hand into `sssf-private` |
| `~/.config/sssf/bundle.json` | Written on each machine |
