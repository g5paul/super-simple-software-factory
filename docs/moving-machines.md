# Moving between machines

How to carry the hub's work between the PC and the Mac in git bundles. The plan is [hub-on-mac.md](designs/hub-on-mac.md). The script is `tools/hub_bundle.py`, and it runs on Linux only: WSL2 on the PC, the Lima VM on the Mac.

## The rule

Receive and merge when you arrive at a machine, before you change anything. Make a bundle when you leave it. Only one machine has new work at a time.

## Set up once per machine

Write `~/.config/sssf/bundle.json`:

```json
{"machine": "pc", "dir": "/path/to/bundle/folder"}
```

`machine` is `pc` or `mac`. `dir` is the bundle folder and it must already exist: the script never creates it. On the Mac it's a writable Lima mount. `--machine` and `--dir` override the file. `--repo` picks the repo (the default is the one you're in) and `--name` picks the bundle name (`sssf-hub` for the hub, else the folder's name).

## When you leave a machine

```
python3 -I tools/hub_bundle.py make
```

It bundles every local branch except `sssf/*`, and every tag, with the full history. It prints `made <path>` and `commit <sha of main>`. If nothing changed since your last bundle it prints `no new commits` and names that bundle.

It refuses in two cases:

| Refusal | What to do |
|---|---|
| A run is going, or a worktree under `adws/adw_data/worktrees/` has uncommitted changes | Let the run end. A run's worktree and its `sssf/<id>` branch stay on the machine that started them |
| Tracked files have uncommitted changes | Commit or stash them. Untracked files don't count |

Do the same for the other repos with `--repo`: the agentsh fork and `sssf-private`. Then copy or sync the bundle folder to the other machine.

## When you arrive

```
python3 -I tools/hub_bundle.py receive
```

It fetches the other machine's newest bundle into `refs/remotes/<other>/*`. It prints the new commits, a diffstat, the branch commands for other branches, and the merge command. Run those yourself. It never merges, and it changes no local branch, file or index entry. Commit any uncommitted work first.

`python3 -I tools/hub_bundle.py list` shows what the folder holds.

## The first time on a machine

1. Clone from the newest bundle: `git clone <bundle file> <folder>`, then `git checkout main`.
2. Make the local branches you want from the clone's `origin/<branch>` refs: `git branch <name> origin/<name>`. Do this before the next step.
3. Point `origin` back at GitHub. On the PC run `git remote get-url origin`. On the new machine run `git remote set-url origin <that value>`.
4. Write `bundle.json`, and get `.env` from the password manager.

## What goes wrong

| Problem | What to do |
|---|---|
| A merge conflict | Resolve it and commit as for any merge, or run `git merge --abort`. The bundle and `<other>/main` stay |
| A damaged bundle (`damaged or incomplete`) | The copy didn't finish. Copy it again and receive again. Nothing local changed. `git bundle verify` alone passes a truncated bundle, so `receive` also counts a failed fetch as damage |
| The unmerged-work warning from `make` | The other machine's newest bundle holds a `main` you haven't merged. The bundle is made anyway. Receive and merge, then make again |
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

`make` keeps this machine's newest 10 bundles per name. An older one is deleted only once local `main` contains its `main`. The other machine's bundles are never touched.
