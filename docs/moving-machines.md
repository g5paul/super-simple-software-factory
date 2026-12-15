# Moving between machines

How to carry the hub's work between the PC and the Mac in git bundles. The plan is [hub-on-mac.md](designs/hub-on-mac.md). The script is `tools/hub_bundle.py`, and it runs on Linux only: WSL2 on the PC, the Lima VM on the Mac.

## The rule

Receive and merge when you arrive at a machine, before you change anything. Make a bundle when you leave it. Only one machine has new work at a time.

## Set up once per machine

Write `~/.config/sssf/bundle.json`:

```json
{"machine": "pc", "root": "/path/to/sssf"}
```

`machine` is `pc` or `mac`. `root` is the folder that holds every repo's bundles. It has no default, and it must already exist: the script never creates it, and a missing root usually means the Lima mount isn't there. The usual values:

| Machine | `root` |
|---|---|
| PC | `/mnt/c/Users/<Windows user>/projects/sssf` |
| Mac | the path where the Lima VM sees the Mac's `~/projects/sssf`, a writable mount |

The PC's root is under the Windows home because a bundle from the Mac lands on the Windows side.

Each repo has its own folder under the root. The hub's is `hub`. Another repo uses its folder name without a leading `sssf-`:

| Path under the root | Holds |
|---|---|
| `hub/` | The hub's bundles |
| `agentsh/` | The agentsh fork's bundles |
| `private/` | `sssf-private`'s bundles |
| `moving-machines.md`, `moving-machines.html` | A copy of this guide, written by the hub's `make` |

`--folder <name>` overrides the repo's subfolder name. `--dir <path>` names the whole bundle folder instead, and then the root isn't used and no guide copies are written. `--machine` overrides the file. `--repo` picks the repo (the default is the one you're in) and `--name` picks the bundle name (`sssf-hub` for the hub, else the folder's name).

## When you leave a machine

```
python3 -I tools/hub_bundle.py make
```

It creates the repo's subfolder under the root, and refuses a root that doesn't exist. It bundles every local branch except `sssf/*`, and every tag, with the full history. It prints `made <path>` and `commit <sha of main>`, then where to copy the bundle (the other machine's folder for this repo) and the `receive` command to run there. If nothing changed since your last bundle it prints `no new commits` and names that bundle. If the other machine's last bundle (as you last received it) has the same files as your `main` and every other branch is at the same commit, it prints `nothing to send: the last bundle from the <other> has the same files` and writes nothing.

It warns about each of the other machine's bundles whose `main` your `main` doesn't contain, not only the newest. The bundle is still made.

For the hub, `make` also writes `moving-machines.md` and `moving-machines.html` at the root, copied from this guide. Copying them to the other machine's root is how a machine that doesn't have the repo yet can read the steps.

It refuses in two cases:

| Refusal | What to do |
|---|---|
| A run is going, or a worktree under `adws/adw_data/worktrees/` has uncommitted changes | Let the run end. A run's worktree and its `sssf/<id>` branch stay on the machine that started them |
| Tracked files have uncommitted changes | Commit or stash them. Untracked files don't count |

Do the same for the other repos with `--repo`: the agentsh fork and `sssf-private`. Then copy the repo's subfolder (or the whole root) to the other machine. The engineer uses Google Drive. If Drive syncs the root, `private/` goes to Drive too.

## When you arrive

```
python3 -I tools/hub_bundle.py receive
```

It takes the other machine's newest bundle in the repo's folder, or the file you give with `--bundle`. It only takes names that `make` writes, `<name>-<UTC time>-<pc|mac>-<commit>.bundle`, refuses a bundle made on this machine, and refuses a bundle whose name has a different commit than the bundle's `main`. A `--bundle` file from another folder is copied into the repo's folder first, keeping its name.

It fetches the bundle into `refs/remotes/<other>/*`. It prints the new commits, a diffstat, the branch commands for other branches, and the merge command. Before the merge command it previews the merge, and if it will conflict it lists the files. Run the commands yourself. It never merges, and it changes no local branch, file or index entry. Commit any uncommitted work first.

When there's nothing to merge it says so and prints no merge command: `main has it already`, or `the files are the same as in main`.

`python3 -I tools/hub_bundle.py list` shows what the folder holds.

## The first time on a machine

Read `moving-machines.html` at the root first: `make` on the other machine put it there.

1. Clone from the newest bundle: `git clone <bundle file> <folder>`, then `git checkout main`.
2. Make the local branches you want from the clone's `origin/<branch>` refs: `git branch <name> origin/<name>`. Do this before the next step.
3. Point `origin` back at GitHub. On the PC run `git remote get-url origin`. On the new machine run `git remote set-url origin <that value>`.
4. Write `bundle.json` with `machine` and `root`, and get `.env` from the password manager.

## What goes wrong

| Problem | What to do |
|---|---|
| A merge conflict | Resolve it and commit as for any merge, or run `git merge --abort`. The bundle and `<other>/main` stay |
| A damaged bundle (`damaged or incomplete`) | The copy didn't finish. With Google Drive, wait until it has finished syncing the file, then receive again; otherwise copy it again. The message says to copy it again either way. Nothing local changed. `git bundle verify` alone passes a truncated bundle, so `receive` also counts a failed fetch as damage |
| The bundle root doesn't exist (`does not exist`) | Create the folder, or on the Mac check that the Lima mount is there. The script never creates the root |
| The unmerged-work warning from `make` | Each bundle named holds a `main` you haven't merged. The bundle is made anyway. Receive and merge, then make again |
| `nothing to send` from `make` | The other machine's last bundle has the same files as your `main`, and your other branches are where its are. Nothing was written |
| `receive` refuses a name (`is not a name this script writes`) | Only `<name>-<UTC time>-<pc|mac>-<commit>.bundle` is taken. Use the file `make` wrote, with its name |
| `receive` says `was made here` | That bundle is this machine's own. Receive the other machine's |
| `receive` says the name and the content differ | The commit in the name isn't the bundle's `main`. The file was renamed or is the wrong one. Copy the original again |
| `main has it already` from `receive` | Your `main` contains the bundle's `main`. There's nothing to merge |
| `the files are the same as in main` from `receive` | The bundle's `main` has the same files as yours, so a merge would change none. There's nothing to merge |
| `the merge will have conflicts in:` from `receive` | The files listed will conflict. The merge command is still printed. Resolve as for any merge |
| STOP from `receive` | The other machine changed `sandbox:` or `local_guard:` in the hub's `repo.yaml`. The hub keeps `sandbox: none` with `local_guard: agentsh` on both machines. Find out why before merging. The exit code is 3 |

## What never moves in a bundle

| What | How it gets there |
|---|---|
| `.env` | The password manager |
| `adws/adw_data`, `scratch/` | It doesn't move. Each machine keeps its own |
| Claude's transcripts | They don't move |
| `sssf-install` | A fresh clone |
| `sssf/*` branches and run worktrees | They stay on the machine that started the run |
| Untracked files such as `CLAUDE.local.md` and `.git/sssf-private-names` | Copied by hand into `sssf-private` |

## Pruning

`make` keeps this machine's newest 10 bundles per name in the repo's folder. An older one is deleted only once local `main` contains its `main`. The other machine's bundles are never touched.
