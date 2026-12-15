# Move the hub between machines with git bundles: `tools/hub_bundle.py`

The engineer works on two machines: the PC (WSL2 Ubuntu, x86-64) and an Apple Silicon Mac, where the hub will live in a Lima Ubuntu VM. `docs/designs/hub-on-mac.md` is the plan, and this is its step 1. Read its "What moves, and how" section first. The engineer moves the hub's work between machines in git bundles, not through `origin`. The hub's local branches (`keep/*`, `guard/*`, unmerged work) are kept off the public remote, and the engineer makes each push by hand. The same script also moves two companion repos, the agentsh fork and a private records repo, so it takes any repo.

The engineer already moves another repo this way, with a bash script, and this follows its routine. **The daily rule:** receive and merge when you arrive at a machine, and make a bundle when you leave it. Only one machine has new work at a time.

## What to build

A stdlib-only Python script, `tools/hub_bundle.py`, run as `python3 -I tools/hub_bundle.py <command>`, with three commands: `make`, `receive` and `list`. It runs on Linux only, because the hub lives in Linux on both machines. Put its tests in `tools/tests/`. `adws/` is closed to the builder, and this script is a hub tool, not part of the skill.

**Settings.** The script reads `~/.config/sssf/bundle.json`: `{"machine": "pc", "dir": "/path/to/bundle/folder"}`. `machine` is `pc` or `mac`, and the other machine is the other one of the two. `--machine` and `--dir` override the file. If neither gives a value, the script stops and says how to write the file. `--repo` picks the repo; the default is the git top level of the current folder. `--name` picks the bundle's name. It defaults to `sssf-hub` when the repo is the hub, meaning it has `adws/adw_guard_change.py` and `.claude/skills/sssf/`, and to the repo folder's name otherwise.

**Bundle names:** `<name>-<UTC time %Y%m%dT%H%M%SZ>-<machine>-<short sha of main>.bundle`, for example `sssf-hub-20261214T200415Z-pc-d1cd6ec.bundle`.

### `make`

1. **Refuse while a run could lose work.** This applies only when the repo has `adws/`. Refuse when either holds:
   - a process is running one of this repo's `adws/adw_*.py` files (read `/proc`);
   - a worktree under `adws/adw_data/worktrees/` has uncommitted changes.

   Name each one found. A run's worktree and its `sssf/<id>` branch stay on the machine that started them.
2. **Refuse if the repo's own tree has uncommitted changes to tracked files,** and list them. Untracked files don't count.
3. **Leave out nothing else.** Bundle every local branch except `sssf/*`, and every tag. Include the full history, not an incremental bundle: the hub's history is 17 MB.
4. **Skip an unchanged bundle.** If the newest bundle this machine made in the folder under this name has the same branch tips, print `no new commits`, name that bundle, and write nothing.
5. **Write it safely.** Write to a temporary name in the folder, check it with `git bundle verify`, then rename it into place, so a sync tool never copies half a file. Print a `made <path>` line and a `commit <sha of main>` line.
6. **Warn about unmerged work.** If the newest bundle from the other machine under this name holds a `main` that local `main` doesn't contain, still make the bundle, and print a warning that says to receive and merge first.
7. **Prune old bundles.** Keep this machine's newest 10 bundles under this name. Delete an older one only if local `main` contains its `main`.

### `receive`

1. **Pick the bundle.** Take the newest bundle from the other machine under this name in the folder, or the file given with `--bundle`. Ignore temporary and partial files.
2. **Check it.** Run `git bundle verify`. If it's damaged or incomplete, say the copy may not have finished, and stop.
3. **Fetch it without merging.** Fetch every branch into `refs/remotes/<other machine>/<branch>`, such as `mac/main` and `mac/keep/x`. Change no local branch, no working tree file and no index entry. Never merge.
4. **Print what comes in:**
   - the commits in `main..<other>/main`, one line each, and `git diff --stat main...<other>/main`;
   - other branches the bundle adds or moves, each with the command that creates or updates it locally;
   - uncommitted changes in this repo, if any, with a note to commit them first;
   - the merge command: `git merge --no-ff -m 'Merge <bundle file name>' <other>/main`.
5. **Print STOP on a sandbox change.** This applies only to the hub: when `main...<other>/main` changes a line of `adws/adw_sssf_config/repo.yaml` that starts with `sandbox:` or `local_guard:`. Say the hub keeps `sandbox: none` with `local_guard: agentsh` on both machines, and to find out why before merging. Everything else still prints.

### `list`

List the bundles in the folder under this name, newest first: the machine, the UTC time, the `main` commit, and whether local `main` contains it.

### Docs

- **The how-to,** `docs/moving-machines.md`. Cover four things:
  - when you leave a machine;
  - when you arrive;
  - the first time on a machine. That's a clone from a bundle; afterwards, point `origin` back at the GitHub remote the PC's clone has. Read it with `git remote get-url origin` rather than writing it down;
  - what goes wrong, and what to do: a merge conflict, a damaged bundle, and the unmerged-work warning.

  It also says what never moves in a bundle, from `hub-on-mac.md`'s table, with `.env` going through the password manager.
- **The index.** Add a row for it to `docs/README.md` under "This hub's records".
- **The plan.** In `docs/designs/hub-on-mac.md`, step 1 and "Two rules the script enforces" name `hub-bundle.sh`. Change them to `tools/hub_bundle.py`, and mark step 1 built.

## Tests

The tests use pytest with temporary git repos: one origin repo and two clones standing in for `pc` and `mac`, plus a temporary bundle folder. They need no network and no real `~/.config`; pass `--machine` and `--dir`, or point `HOME` at a temporary folder. Give the process check a seam the tests can use without starting a real `adw_*.py` process, such as a function argument or an environment variable that names a fake `/proc` root.

## Done when

- `uv run --with pytest pytest tools/tests -q -p no:cacheprovider` passes.
- The tests cover each of these:
  - a round trip: `pc` makes, `mac` receives and merges, `mac` makes, and `pc` receives and merges, with a `keep/*` branch carried both ways and `sssf/*` branches left out;
  - `make` refusing while a fake run is going, while a worktree under `adws/adw_data/worktrees/` is dirty, and while the tree has uncommitted tracked changes;
  - `no new commits` on an unchanged repo;
  - the unmerged-work warning;
  - pruning: never deleting a bundle whose `main` local `main` doesn't contain;
  - `receive` changing no local branch, working tree file or index entry;
  - `receive` refusing a truncated bundle, and ignoring a partial file in the folder;
  - STOP when the other machine changed `sandbox:` in the hub's `repo.yaml`, and no STOP for a change to another line of it;
  - a non-hub repo, which gets its folder name and skips the run and worktree checks.
- The existing hub checks pass unchanged.
- `docs/moving-machines.md` exists, and `docs/README.md` and `docs/designs/hub-on-mac.md` point to it.

## Out of scope

- Moving the project repos, which the engineer does separately.
- Copying `CLAUDE.local.md` and `.git/sssf-private-names` into the private repo: the engineer does that by hand.
- A `just` recipe: `local.just` is closed to the builder, and the engineer can add one afterwards.
- Any change under `.claude/` or `adws/`.

## For the engineer

`tools/tests` isn't in the hub's quality checks: `adws/adw_modules/quality.py` is closed to the builder. Add it after the merge, or run it by hand.
