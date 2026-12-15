# Move between machines

The hub, the agentsh fork and `sssf-private` move between the PC and the Mac in git bundles. The command `./sssf-bundle.sh make` writes a copy of this guide beside the bundles, as `moving-machines.md` and `moving-machines.html`. The script runs on Linux only: WSL2 on the PC, the Lima VM on the Mac. Run every command in this guide in that Linux shell, except steps Mac 1 to Mac 5 of "The first time on a machine", which run on macOS. Copying files with Google Drive or a USB drive is done in Windows or macOS. The plan is in [hub-on-mac.md](designs/hub-on-mac.md).

**The daily rule.** Receive and merge when you arrive at a machine, before you change anything. Make a bundle when you leave it. Then only one machine at a time has new work.

If a tool is missing, go to "The first time on a machine" at the end of this guide.

| Item | Value |
|---|---|
| Root | The folder on each machine that holds the bundles and this guide. Google Drive syncs it |
| Root on the PC | `/mnt/c/Users/gpaul/projects/sssf` in WSL, which Windows shows as `C:\Users\gpaul\projects\sssf`. The root is under the Windows home because Google Drive for Windows syncs it |
| Root on the Mac | `/Users/georgepaul/projects/sssf` in the Lima VM, which macOS shows as `~/projects/sssf`. The VM sees it through a writable mount |
| Folders under the root | `hub`, `agentsh` and `private` |
| Bundle name | `<name>-<UTC time>-<pc|mac>-<commit>.bundle`. The name is `sssf-hub`, `agentsh` or `sssf-private` |
| Example name | `sssf-hub-20261214T200415Z-pc-1bed155.bundle` is the hub, made on 14 December 2026 at 20:04:15 UTC, on the PC, with `main` at commit `1bed155` |
| Machine names | `pc` and `mac` |
| Settings file | `~/.config/sssf/bundle.json` |
| Record of each move | The merge commits |

## When you leave a machine

1. Save the local files into `sssf-private`. Git does not carry these files, so a bundle does not carry them. `sssf-private` keeps a copy in `machine-local/`, and its bundle takes them to the other machine. Never copy `.env`. It comes from the password manager.
   1. Run this:

      ```bash
      L=~/github/sssf-private/machine-local
      mkdir -p "$L/hub" "$L/agentsh"
      cp ~/github/super-simple-software-factory/CLAUDE.local.md "$L/hub/"
      cp ~/github/super-simple-software-factory/.git/sssf-private-names "$L/hub/"
      cp ~/github/super-simple-software-factory/.git/info/exclude "$L/hub/info-exclude"
      cp ~/github/agentsh/CLAUDE.local.md "$L/agentsh/"
      cp ~/github/agentsh/.git/info/exclude "$L/agentsh/info-exclude"
      git -C ~/github/sssf-private add machine-local
      git -C ~/github/sssf-private -c user.email=g5paul@users.noreply.github.com commit -m "Save the machine-local files"
      ```

   2. If git prints `nothing to commit`, the files did not change. That is correct.

   Check: `git -C ~/github/sssf-private status --short` prints nothing.
2. Make the bundles.
   1. In Claude Code, in the hub, on the machine you leave, type:

      ```text
      Commit what is done, save the local files, then run ./sssf-bundle.sh make and tell me what to copy.
      ```

   2. To do it yourself, run this:

      ```bash
      cd ~/github/super-simple-software-factory
      ./sssf-bundle.sh make
      ```

   3. The command refuses while a run is going. It refuses while a worktree under `adws/adw_data/worktrees/` has uncommitted changes. It refuses while tracked files have uncommitted changes. Untracked files do not count.

   Check: the command prints one block for each repo, under the header `=== hub`, `=== agentsh` and `=== private`.
3. Read the result for each repo.
   1. A correct result has a `made` line and a `commit` line. For example:

      ```text
      === hub: /home/gpaul/github/super-simple-software-factory
      made /mnt/c/Users/gpaul/projects/sssf/hub/sssf-hub-20261215T042320Z-pc-b20083b.bundle
      commit b20083b7c73d783cc205c0e93c2a6ee9a266f534
      ```

   2. `no new commits` is also correct. It means your newest bundle already holds every branch as it is now.
   3. `nothing to send` is also correct. It means the last bundle from the other machine has the same files as your `main`. Your other branches are where its branches are.
   4. `skipped: <repo> is not on this machine` is correct for a repo that this machine does not have.

   Check: each repo shows a `made` line and a `commit` line, or `no new commits`, or `nothing to send`.
4. Copy the new files.
   1. The new files are in the folders `hub`, `agentsh` and `private` under the root. The root is `/mnt/c/Users/gpaul/projects/sssf` on the PC, and `~/projects/sssf` in macOS on the Mac.
   2. Google Drive syncs the whole root, the guide and `private/` too. With a USB drive, copy each new `.bundle` file to the same folder under the root of the other machine.
   3. Keep each file name.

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
8. Take the other branches, so that this machine has every branch of the other machine.
   1. Branches other than `main` come under the header `== other branches that come in or move` in the output of `receive`. For example:

      ```text
      == other branches that come in or move
        git branch factory-page pc/factory-page
        git branch -f keep/9497dc7f-round2 pc/keep/9497dc7f-round2
      ```

   2. Run each line under the header in the folder of the repo that printed it, for example after `cd ~/github/agentsh` for the block `=== agentsh`. `git branch <name> pc/<name>` makes a new branch. `git branch -f <name> pc/<name>` moves a branch forward to the commit of the other machine.
   3. A line `<name> has diverged from pc/<name>` means that both machines changed that branch. Run the command that the line gives, `git checkout <name> && git merge pc/<name>`. Then run `git checkout main`.
   4. On the PC, the lines say `mac/` in place of `pc/`.

   Check: run `./sssf-bundle.sh receive` again. No repo prints the header `== other branches that come in or move`.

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

This section copies the three repos to a machine that does not have them, as they are on the PC. The copy has every branch and tag, the same remotes, the same git settings and the local files that git does not carry. The new machine is the Mac.

The repos never go into macOS itself. They go into a Linux VM on the Mac, made with Lima. So this section has two parts:

- **Steps Mac 1 to Mac 5 run on macOS, in Terminal.** They install Lima and make the VM. Skip them on the PC: there, WSL is the Linux.
- **Steps 1 to 8 run in Linux.** On the Mac that is a shell in the VM, which `limactl shell sssf` opens. On the PC it is a WSL2 Ubuntu terminal. The commands are the same on both. `apt`, `sudo` and `uname` there are Linux commands, and do not work in Terminal on macOS.

How to use this section:

- Do the steps in order. A later step uses what an earlier step made.
- The first line of each step says where to run it: **On macOS, in Terminal** or **In Linux**.
- Each tool has a **Check** command. If the check passes, go to the next item. If it fails, do the **If missing** commands, then run the check again.
- In the VM, `~` is the home folder of the VM, `/home/georgepaul.guest` or `/home/georgepaul.linux`, not the home folder of the Mac.
- If a check fails and this guide does not say what to do, stop and ask Claude.

| Item | On the PC, as it is | On the Mac |
|---|---|---|
| Where steps 1 to 8 run | A WSL2 Ubuntu terminal | The Lima VM `sssf`: run `limactl shell sssf` in Terminal or in a cmux-tui pane |
| User name | `gpaul` in WSL. The Windows user is `gpaul` too | `georgepaul` on macOS. Lima gives the VM user the same name |
| Linux system | Ubuntu 24.04, `x86_64` | Ubuntu 24.04, `aarch64` |
| Root: the folder with the bundles and this guide | `/mnt/c/Users/gpaul/projects/sssf` in WSL. Windows shows it as `C:\Users\gpaul\projects\sssf` | `~/projects/sssf` on macOS. The VM sees the same folder at `/Users/georgepaul/projects/sssf`, through a writable mount |
| The hub | `~/github/super-simple-software-factory` | `~/github/super-simple-software-factory` in the VM |
| The agentsh fork | `~/github/agentsh` | `~/github/agentsh` in the VM |
| `sssf-private` | `~/github/sssf-private` | `~/github/sssf-private` in the VM |
| Settings file | `~/.config/sssf/bundle.json` | `~/.config/sssf/bundle.json` in the VM |

### Mac 1. Check the Mac

On macOS, in Terminal.

1. Get the macOS version, the chip, the memory in GiB and the number of cores:

   ```bash
   sw_vers -productVersion
   sysctl -n machdep.cpu.brand_string
   echo $(( $(sysctl -n hw.memsize) / 1073741824 ))
   sysctl -n hw.ncpu
   ```

   Check: macOS `15` or later, and `Apple M3` or later. The MacBook Air shows `Apple M5`. Lima needs both for nested virtualization, which OpenShell runs need inside the VM. Write down the memory and the cores for step Mac 4.

### Mac 2. Install Homebrew and Lima

On macOS, in Terminal.

1. **Homebrew.**
   - Check: `brew --version`. Expect `Homebrew 4` or later.
   - If missing:
     1. Run the installer. It asks for your password:

        ```bash
        /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
        ```

     2. Put `brew` on PATH, now and in new windows:

        ```bash
        echo 'eval "$(/opt/homebrew/bin/brew shellenv)"' >> ~/.zprofile
        eval "$(/opt/homebrew/bin/brew shellenv)"
        ```

2. **Lima.**
   - Check: `limactl --version`.
   - If missing: `brew install lima`.

### Mac 3. Make the root folder

On macOS, in Terminal.

1. Make the folder:

   ```bash
   mkdir -p ~/projects/sssf
   ```

2. Copy the contents of the root of the PC into it: the folders `hub`, `agentsh` and `private`, and `moving-machines.md` and `moving-machines.html`. Use Google Drive or a USB drive. Keep each file name.

   Check:

   ```bash
   ls ~/projects/sssf ~/projects/sssf/hub ~/projects/sssf/agentsh ~/projects/sssf/private
   ```

   Expect the three folders and the two guide files, and at least one `.bundle` file in each folder.

### Mac 4. Make the VM

On macOS, in Terminal.

1. See whether the VM exists:

   ```bash
   limactl list
   ```

   - A row named `sssf`: the VM exists. Go to step Mac 5.
   - No row named `sssf`: go to item 2.
2. Check that Lima has the Ubuntu 24.04 template:

   ```bash
   limactl create --list-templates | grep ubuntu-24.04
   ```

   Check: the output shows `ubuntu-24.04`.
3. Make the VM. Each option does this:
   - `--nested-virt` turns on nested virtualization, so OpenShell can start its own small VMs inside this one.
   - `--mount-only` gives the VM only the root, writable. The VM does not see the rest of your Mac home.
   - `--cpus` and `--memory` (GiB): use about half of what step Mac 1 showed. The example is for a Mac with 10 cores and 16 GiB. `--disk` is in GiB.

   ```bash
   limactl create --name=sssf --vm-type=vz --nested-virt --cpus=5 --memory=8 --disk=100 \
     --mount-only "$HOME/projects/sssf:w" template:ubuntu-24.04
   limactl start sssf
   ```

   Check: `limactl list` shows `sssf` with the status `Running`.

### Mac 5. Open a shell in the VM

On macOS, in Terminal or in a cmux-tui pane.

1. Open the shell:

   ```bash
   limactl shell sssf
   ```

   The prompt changes. From here on you are in Linux. To go back to macOS, type `exit`.
2. Check that nested virtualization works. In Linux:

   ```bash
   ls -l /dev/kvm
   ```

   Check: one line that starts with `crw`. If it says `No such file or directory`, stop and ask Claude: OpenShell runs cannot work in this VM.

Go on with step 1, in this shell.

### 1. Check the machine

In Linux.

1. Get the CPU and the system:

   ```bash
   uname -m
   . /etc/os-release && echo "$PRETTY_NAME"
   ```

   Check: `Ubuntu 24.04` with a point release, and `aarch64` in the VM on the Mac or `x86_64` on the PC.
2. Check that you see the root and can write to it. The commands show the path in the VM on the Mac. On the PC, use `/mnt/c/Users/gpaul/projects/sssf`:

   ```bash
   ls /Users/georgepaul/projects/sssf
   touch /Users/georgepaul/projects/sssf/.write-test && rm /Users/georgepaul/projects/sssf/.write-test && echo writable
   ```

   Check: `ls` shows `agentsh`, `hub`, `moving-machines.html`, `moving-machines.md` and `private`, then the second line prints `writable`.
   - `No such file or directory`: the VM has no mount of the root. On macOS, run `limactl stop sssf`, then `limactl delete sssf`, then do step Mac 4 again.
   - `Read-only file system`: the mount is not writable. Do the same as for `No such file or directory`.
3. Check that the repos are not here yet:

   ```bash
   ls ~/github
   ```

   Check: `No such file or directory`, or a list without `super-simple-software-factory`, `agentsh` and `sssf-private`. If one of them is there, do not clone it again. Follow "When you arrive at a machine" for it.

### 2. Install the tools

In Linux.

1. **git, python3, curl, Node.js and npm.**
   - Check: `git --version && python3 --version && curl --version | head -1 && node --version && npm --version`. Expect five versions.
   - If missing:

     ```bash
     sudo apt update && sudo apt install -y git python3 curl nodejs npm
     ```

2. **Your git name.** Each repo sets its own email in step 6.
   - Check: `git config --global user.name`. Expect your name.
   - If missing: `git config --global user.name "Your Name"`, with your own name.
3. **uv.** It runs the Python of the hub.
   - Check: `uv --version`.
   - If missing:

     ```bash
     curl -LsSf https://astral.sh/uv/install.sh | sh
     ```

     Then open a new shell and run the check again.
4. **just 1.59.0 or later.** It runs the recipes of the hub and the agentsh fork. Both justfiles use `dotenv-command`, which older versions do not know. The `just` of Ubuntu 24.04's apt is too old, so do not install it with apt.
   - Check: `just --version`. Expect `just 1.59.0` or later. The PC has 1.59.0.
   - If missing, or older: run this. It puts the newest `just` in `~/.local/bin`:

     ```bash
     mkdir -p ~/.local/bin
     curl --proto '=https' --tlsv1.2 -sSf https://just.systems/install.sh | bash -s -- --to ~/.local/bin
     ```

     Then open a new shell and run the check again. If `just --version` still shows an old version, run `sudo apt remove -y just`.
5. **bun.** It runs the dashboard and its tests.
   - Check: `bun --version`.
   - If missing:

     ```bash
     curl -fsSL https://bun.sh/install | bash
     ```

     Then open a new shell and run the check again.
6. **gitleaks 8.30.1 or later.** The pre-push hook of each repo refuses a push without it. [secret-scan.md](secret-scan.md) says why.
   - Check: `gitleaks version`. Expect `8.30.1` or later.
   - If missing: run this. It checks the SHA-256 of the download before it installs. Set `A=arm64` in the VM on the Mac, or `A=x64` on the PC:

     ```bash
     V=8.30.1; A=arm64
     cd "$(mktemp -d)"
     curl -fsSLO "https://github.com/gitleaks/gitleaks/releases/download/v$V/gitleaks_${V}_linux_$A.tar.gz"
     curl -fsSLO "https://github.com/gitleaks/gitleaks/releases/download/v$V/gitleaks_${V}_checksums.txt"
     grep " gitleaks_${V}_linux_$A.tar.gz\$" "gitleaks_${V}_checksums.txt" | sha256sum -c -
     mkdir -p ~/.local/bin && tar -xzf "gitleaks_${V}_linux_$A.tar.gz" -C ~/.local/bin gitleaks
     ```

     Check: `sha256sum` prints `OK`. Then open a new shell, so that `~/.local/bin` is on PATH, and run the check again.
7. **Claude Code.**
   - Check: `claude --version`.
   - If missing:
     1. Run `curl -fsSL https://claude.ai/install.sh | bash`.
     2. Open a new shell, and run `claude --version` again.
     3. Run `claude` once and log in. Then type `/exit`.

   This is a second Claude Code, in Linux. The one that cmux-tui runs on macOS stays as it is.
8. **The deny rules of Claude Code.** On the PC, `~/.claude/settings.json` stops every session from pushing and from some `gh` commands. The engineer runs each push. [secret-scan.md](secret-scan.md) says why.
   - Check:

     ```bash
     python3 -I -c "import json,os; print(json.load(open(os.path.expanduser('~/.claude/settings.json'))).get('permissions', {}).get('deny'))"
     ```

     Expect a list with the seven rules below.
   - If missing: run this. It adds the seven rules and keeps every other setting:

     ```bash
     python3 -I - <<'PY'
     import json, os
     p = os.path.expanduser("~/.claude/settings.json")
     os.makedirs(os.path.dirname(p), exist_ok=True)
     d = json.load(open(p)) if os.path.exists(p) else {}
     deny = d.setdefault("permissions", {}).setdefault("deny", [])
     for r in ["Bash(git push *)", "Bash(git * push *)", "Bash(gh pr create *)", "Bash(gh pr merge *)",
               "Bash(gh repo create *)", "Bash(gh release create *)", "Bash(gh api *)"]:
         if r not in deny:
             deny.append(r)
     json.dump(d, open(p, "w"), indent=2)
     PY
     ```

### 3. Write the settings file

In Linux.

The settings file tells the script two things. `machine` is the name of this machine: `pc` or `mac`. `root` is the folder on this machine that holds the bundles and the copy of this guide. It is the folder that Google Drive syncs.

1. On the PC, the file is this. Nothing to do there:

   ```json
   {"machine": "pc", "root": "/mnt/c/Users/gpaul/projects/sssf"}
   ```

2. In the VM on the Mac, write it with this command:

   ```bash
   mkdir -p ~/.config/sssf
   cat > ~/.config/sssf/bundle.json <<'EOF'
   {"machine": "mac", "root": "/Users/georgepaul/projects/sssf"}
   EOF
   ```

3. The script finds the agentsh fork and `sssf-private` beside the hub, in `~/github`. Only if you put them in other folders, add `repos`, for example:

   ```json
   {"machine": "mac", "root": "/Users/georgepaul/projects/sssf", "repos": {"agentsh": "/home/you/src/agentsh", "private": "/home/you/src/sssf-private"}}
   ```

Check: `cat ~/.config/sssf/bundle.json` prints the line for this machine.

### 4. Clone the three repos

In Linux.

1. Set the root, and the machine that the bundles come from. These values are for the VM on the Mac. On the PC, use `ROOT=/mnt/c/Users/gpaul/projects/sssf` and `FROM=mac`:

   ```bash
   ROOT=/Users/georgepaul/projects/sssf
   FROM=pc
   mkdir -p ~/github
   ```

2. Clone the hub. The `ls ... | tail -1` picks the newest bundle, because the names sort by time:

   ```bash
   B=$(ls "$ROOT"/hub/sssf-hub-*-"$FROM"-*.bundle | tail -1); echo "$B"
   git clone -b main "$B" ~/github/super-simple-software-factory
   ```

   From here, Claude Code can do the rest of the steps with you. See "Let Claude do the rest" after this step.
3. Clone the agentsh fork:

   ```bash
   B=$(ls "$ROOT"/agentsh/agentsh-*-"$FROM"-*.bundle | tail -1); echo "$B"
   git clone -b main "$B" ~/github/agentsh
   ```

4. Clone `sssf-private`:

   ```bash
   B=$(ls "$ROOT"/private/sssf-private-*-"$FROM"-*.bundle | tail -1); echo "$B"
   git clone -b main "$B" ~/github/sssf-private
   ```

Check: run this. Each line shows the commit that is in the name of its bundle:

```bash
for r in super-simple-software-factory agentsh sssf-private; do git -C ~/github/$r log --oneline -1; done
```

For example, the bundle `sssf-hub-20261215T042320Z-pc-b20083b.bundle` gives a first line that starts with `b20083b`.

### Let Claude do the rest

You can do every step by hand. Or, from here, a Claude Code session in the hub can do items 3 and 4 of step 4 and steps 5 to 8 with you. It runs each command and each check, and you approve each one.

1. Make sure that these are done. Do them by hand:
   - Item 7 of step 2: Claude Code is installed in Linux, and you are logged in.
   - Item 8 of step 2: the deny rules are in `~/.claude/settings.json`. Then the session cannot push, even once.
   - Step 3: the settings file is written.
   - Item 2 of step 4: the hub is cloned.
2. Open a cmux-tui pane, and start Claude Code in the hub. On the Mac:

   ```bash
   limactl shell sssf
   cd ~/github/super-simple-software-factory
   claude
   ```

   On the PC, start `claude` in the hub, in WSL.
3. In the Claude window, type:

   ```text
   Read docs/moving-machines.md. This is the first time on this machine. Steps Mac 1 to Mac 5, steps 1 to 3 and item 2 of step 4 are done. Do items 3 and 4 of step 4, then steps 5 to 8, one step at a time, and run each check. At item 3 of step 7, tell me which lines to paste into each .env and do not write the secrets yourself. Do not push anything.
   ```

4. When Claude Code asks for permission to run a command, read it, and choose Yes if it matches the step.
5. After step 7, type `/exit`, and start `claude` again in the hub. Claude Code reads `CLAUDE.local.md` only when a session starts, and that file comes in item 1 of step 7. Until then the session does not have the rules of this machine, for example to never name the private repos. Then type:

   ```text
   Read docs/moving-machines.md. Steps up to 7 are done. Do step 8 and run each check.
   ```

In the VM, `sudo` asks for no password, so Claude Code can run `sudo apt install` with only your Yes. The VM sees only the root of the Mac, not the rest of your home folder.

Check: step 8 passes.

### 5. Make every branch

In Linux.

The bundle carries each branch of the PC as `origin/<branch>`. After the clone, only `main` is a local branch. This step makes every other branch local too, as on the PC. Do it before step 6.

1. Run this:

   ```bash
   for r in super-simple-software-factory agentsh sssf-private; do
     for b in $(git -C ~/github/$r for-each-ref --format='%(refname:strip=3)' refs/remotes/origin/); do
       [ "$b" = HEAD ] || [ "$b" = main ] || git -C ~/github/$r branch --no-track "$b" "origin/$b"
     done
   done
   ```

2. List the branches:

   ```bash
   for r in super-simple-software-factory agentsh sssf-private; do echo "== $r"; git -C ~/github/$r branch --format='%(refname:short)'; done
   ```

Check: each repo has the branches that the PC has. In the bundles of 2026-12-15, they are these:

| Repo | Branches |
|---|---|
| The hub | `main`, `factory-page`, `guard-agentsh-drops`, `guard-agentsh-hardlinks`, `guard/refuse-files-r2`, `guard/refuse-files-r3`, `keep/9497dc7f-round1`, `keep/9497dc7f-round2` |
| The agentsh fork | `main`, `debug/tracer-faults`, `debug/tracer-idle`, `export/3c724f0e`, `export/ae304995`, `export/c948cb31`, `fix/proxy-sni-and-self-allow`, `fix/ptrace-argv-limits`, `fix/ptrace-exec-fail-closed`, `fix/ptrace-proc-self`, `fix/ptrace-thread-session`, `fix/ptrace-wait-spin` |
| `sssf-private` | `main` |

The tags come with the clone. Check: `git -C ~/github/agentsh tag | wc -l` prints 116 or more. The hub and `sssf-private` have no tags.

### 6. Set the remotes and the git settings

In Linux.

1. Set the remotes as on the PC. The clone set `origin` to the bundle file, which never gets newer. `upstream` is for reading only. Nothing is pushed there.

   ```bash
   cd ~/github
   git -C super-simple-software-factory remote set-url origin https://github.com/g5paul/super-simple-software-factory.git
   git -C super-simple-software-factory remote add upstream https://github.com/disler/super-simple-software-factory.git
   git -C agentsh remote set-url origin https://github.com/g5paul/agentsh.git
   git -C agentsh remote add upstream https://github.com/canyonroad/agentsh.git
   git -C sssf-private remote set-url origin https://github.com/g5paul/sssf-private.git
   ```

   Check: `for r in super-simple-software-factory agentsh sssf-private; do git -C ~/github/$r remote -v; done` shows these URLs, each twice.
2. Set the git settings as on the PC. Each repo runs its push hook from `.githooks`. The hub and the agentsh fork commit with the GitHub noreply email:

   ```bash
   for r in super-simple-software-factory agentsh sssf-private; do git -C ~/github/$r config core.hooksPath .githooks; done
   git -C ~/github/super-simple-software-factory config user.email g5paul@users.noreply.github.com
   git -C ~/github/agentsh config user.email g5paul@users.noreply.github.com
   ```

   Check: `for r in super-simple-software-factory agentsh sssf-private; do git -C ~/github/$r config --local --get core.hooksPath; done` prints `.githooks` three times.

### 7. Copy the local files

In Linux.

Git does not carry these files. Step 1 of "When you leave a machine" saved them in `sssf-private`, in `machine-local/`.

1. Copy them into place:

   ```bash
   L=~/github/sssf-private/machine-local
   cp "$L/hub/CLAUDE.local.md" ~/github/super-simple-software-factory/
   cp "$L/hub/sssf-private-names" ~/github/super-simple-software-factory/.git/
   cp "$L/hub/info-exclude" ~/github/super-simple-software-factory/.git/info/exclude
   cp "$L/agentsh/CLAUDE.local.md" ~/github/agentsh/
   cp "$L/agentsh/info-exclude" ~/github/agentsh/.git/info/exclude
   ```

   Check: `git -C ~/github/super-simple-software-factory status --short` and `git -C ~/github/agentsh status --short` print nothing. If one prints `?? CLAUDE.local.md`, its `info-exclude` copy is missing.
2. Make the clone that the hub installs its own SSSF from. The `.env` of the agentsh fork points at it, in item 3:

   ```bash
   git clone ~/github/super-simple-software-factory ~/github/sssf-install
   ```

   Check: `git -C ~/github/sssf-install log --oneline -1` shows the same commit as the hub.
3. Write each `.env`. Open the file, paste the lines, and save:

   ```bash
   nano ~/github/super-simple-software-factory/.env
   nano ~/github/agentsh/.env
   ```

   | File | Lines |
   |---|---|
   | The hub's `.env` | `OPENROUTER_API_KEY`, `FIREWORKS_API_KEY`, `OPENAI_API_KEY` and `SSSF_CODEX_LIMITS`, from the password manager |
   | The agentsh fork's `.env` | `OPENROUTER_API_KEY`, `FIREWORKS_API_KEY` and `OPENAI_API_KEY`, from the password manager, and the line below |

   The agentsh fork's `SSSF_SOURCE` is a path, not a secret. Write it with `~`, so the same line works on the PC and in the VM. The recipes `just sssf-update` and `just agentsh-install` change a leading `~` to the home folder:

   ```text
   SSSF_SOURCE=~/github/sssf-install/.claude/skills/sssf
   ```

   On the PC the line has the full path `/home/gpaul/github/sssf-install/.claude/skills/sssf`. That works only on the PC. Do not copy it to the Mac.

   Check: `ls -l ~/github/super-simple-software-factory/.env ~/github/agentsh/.env` shows two files, and `ls ~/github/sssf-install/.claude/skills/sssf/scripts/install.py` shows the file. Do not print the contents of `.env`.

### 8. Check the script and the tests

In Linux.

1. List the bundles:

   ```bash
   cd ~/github/super-simple-software-factory
   ./sssf-bundle.sh list; echo "exit $?"
   ```

   Check: three blocks, `=== hub`, `=== agentsh` and `=== private`. In each block the newest bundle from the PC shows `merged`. The last line is `exit 0`.
2. If the newest bundle of a repo shows `not merged`, a newer bundle came after the one you cloned. Take it the usual way:
   1. Run this. It fetches the newest bundle of each repo and prints a merge command for each repo that is behind:

      ```bash
      ./sssf-bundle.sh receive
      ```

   2. Run the merge command that it prints, in the folder of that repo. For the hub it looks like this:

      ```bash
      cd ~/github/super-simple-software-factory
      git merge --no-ff -m 'Merge sssf-hub-20261215T155107Z-pc-00647d5.bundle' pc/main
      ```

   3. If the hub got a merge, move `sssf-install` to the new `main` too:

      ```bash
      git -C ~/github/sssf-install pull --ff-only
      ```

   4. If `receive` also printed lines under `== other branches that come in or move`, do item 8 of "When you arrive at a machine".

   Check: `./sssf-bundle.sh list` shows the newest bundle of each repo as `merged`.
3. Run the tests of the scripts and of the chains:

   ```bash
   uv run --with pytest pytest tools/tests -q -p no:cacheprovider
   uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider
   ```

   Check: each ends with `passed` and no `failed`. `just quality` runs the whole suite, and it needs agentsh in the VM. Run it after the later steps of [hub-on-mac.md](designs/hub-on-mac.md).

### What comes next

After step 8, the three repos are on this machine, and the move routine at the top of this guide works. This guide ends here.

On the Mac, the next work is in [hub-on-mac.md](designs/hub-on-mac.md), "The plan". Steps 1 to 8 of this guide did part of its step 3: the VM, the mount and the repos. Do the rest in this order:

| Order | Step of the plan | What | Where |
|---|---|---|---|
| 1 | The rest of 3. **Done on 2026-12-15** | Check that a bundle made in the VM lands in `~/projects/sssf` on macOS. Check that the hub session in the VM can send a message to a session on macOS. Build agentsh for arm64 three times, and record the SHA-256 | A Claude Code session in the hub, in the VM |
| 2 | 2b. **Under way:** "OpenShell in the VM" in [hub-on-mac.md](designs/hub-on-mac.md) says where it stopped | Run one small simple-sdlc run in OpenShell inside the VM, to check `/dev/kvm` and the OpenShell microVM | The same session |
| 3 | 4. **Done on 2026-12-15** by guard runs `da35f082` and `50d41528` | Add the arm64 pins, so that SSSF picks the agy version and the image's node by `uname -m`. The agentsh arm64 pin is held back until a working build exists | Guard runs on the PC |
| 4 | 5 | Fix the agentsh fork's arm64 ptrace engine and build it in the VM, until `deny-test.sh` and `corpus.sh` pass. Pin it with a guard run, install it in the VM, then run `just quality` and one guard run. Until then guard runs stay on the PC | You run the `sudo` lines. The session runs the rest |

Step 2 of the plan, the same spike on macOS without the VM, is needed only for the project repos, which stay on macOS. It can wait.

To start, in a cmux-tui pane, run `limactl shell sssf`, then `cd ~/github/super-simple-software-factory` and `claude`. In the Claude window, type:

```text
Read docs/designs/hub-on-mac.md and the "What comes next" part of docs/moving-machines.md. The repos are moved into the VM. Do the rest of step 3 of the plan, one check at a time, and stop before anything that needs sudo or a guard change.
```

Work on the hub on one machine at a time. Before you work on the PC again, make the bundles on the Mac and receive them on the PC. "When you leave a machine" and "When you arrive at a machine" say how.

### What stays on each machine

| What | What to do on a new machine |
|---|---|
| `~/.claude` | Each machine has its own Claude Code login, settings and transcripts. Items 7 and 8 of step 2 |
| `.env` | Item 3 of step 7 |
| `~/.config/sssf/bundle.json` | Step 3 |
| `~/github/sssf-install` | Item 2 of step 7 |
| The agentsh build | Build it on each machine: x86-64 on the PC, arm64 in the VM. Step 3 of [hub-on-mac.md](designs/hub-on-mac.md) |
| OpenShell, podman and `/dev/kvm` access | Install them on each machine, for `--sandbox openshell`. In the VM: "OpenShell in the VM" in [hub-on-mac.md](designs/hub-on-mac.md) |
| `~/.config/sssf-sandbox/token.env` | The Claude token for agents in a VM. Save it on each machine, from the password manager. "OpenShell in the VM" in [hub-on-mac.md](designs/hub-on-mac.md) has the line |
| `adws/adw_data` and `scratch/` | Nothing. Each machine keeps its own |
| `sssf/*` branches and run worktrees | Nothing. They stay on the machine that started the run |
