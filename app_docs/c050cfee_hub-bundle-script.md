# Moving the hub between machines with git bundles (`tools/hub_bundle.py`)

Step 1 of [hub-on-mac.md](../docs/designs/hub-on-mac.md) (the plan for running the hub on the Apple Silicon Mac, in a Lima VM). The engineer works on the PC (WSL2 Ubuntu) and the Mac. Until now the hub's local branches (`keep/*`, `guard/*`, unmerged work) could only move through `origin`, which is public. This change adds a stdlib-only Python script that moves them between the two machines in git bundles instead, and a how-to.

## What changed and why

- **`tools/hub_bundle.py`** is the script, run as `python3 -I tools/hub_bundle.py <command>`. It has three commands:
  - `make` (leaving a machine) writes one full bundle of every local branch except `sssf/*`, plus every tag.
  - `receive` (arriving) fetches the other machine's newest bundle into `refs/remotes/<other>/*`. It prints what came in and the merge command. It never merges and changes no local branch, working-tree file or index entry.
  - `list` shows the bundles in the folder, newest first, and whether local `main` contains each one's `main`.
- **Two rules are enforced by `make`:** it refuses while an `adw_*.py` process from this repo runs, or while a worktree under `adws/adw_data/worktrees/` has uncommitted changes. It also refuses when tracked files have uncommitted changes. Untracked files do not count.
- **Two safety rules are enforced by `receive`:**
  - A bundle that `git bundle verify` passes can still be truncated, because verify doesn't read the pack. So a failed `git fetch` also counts as a damaged copy. Nothing local changes in that case.
  - In the hub only, `receive` prints `STOP` and exits 3 if the bundle changes a `sandbox:` or `local_guard:` line in `adws/adw_sssf_config/repo.yaml`. The commit list and merge command still print.
- **Unmerged-work warning:** `make` still writes the bundle, but warns if the other machine's newest bundle holds a `main` that local `main` doesn't contain. The warning says to receive and merge first.
- **Pruning:** `make` keeps this machine's newest 10 bundles under a name. It deletes an older one only when local `main` contains that bundle's `main`. The other machine's bundles are never touched.
- **Bundle names:** `<name>-<UTC time>-<machine>-<short sha of main>.bundle`. The name is `sssf-hub` for the hub (a repo with `adws/adw_guard_change.py` and `.claude/skills/sssf/`), and the repo folder's name otherwise. `--name` overrides it.
- **Writes are safe:** `make` writes a temporary file in the folder, runs `git bundle verify`, fsyncs it, and renames it into place.
- **Settings:** `~/.config/sssf/bundle.json` holds `{"machine": "pc" | "mac", "dir": "..."}`. `--machine` and `--dir` override it. The bundle folder must already exist; the script never creates it.

`docs/moving-machines.md` is the how-to. It covers leaving, arriving, the first time on a machine, and what goes wrong. It also lists what never moves in a bundle.

## Files that carry it

| File | Role |
|---|---|
| `tools/hub_bundle.py` | The script. Two test seams, both environment variables: `HUB_BUNDLE_PROC` (folder read instead of `/proc`) and `HUB_BUNDLE_NOW` (bundle time instead of the clock) |
| `tools/tests/test_hub_bundle.py` | 20 pytest tests, using temporary git repos for an origin and two clones (`pc`, `mac`). No network, no real `~/.config` |
| `docs/moving-machines.md` | The how-to (new) |
| `docs/README.md` | One index row under "This hub's records" |
| `docs/designs/hub-on-mac.md` | Status line, the two rules now name `tools/hub_bundle.py`, step 1 marked **Built** |
| `docs/open.md` | The "Hub on the Mac" row now says step 1 is built as `tools/hub_bundle.py`. The row stays open for steps 2 to 5 |
| `specs/c050cfee_hub-bundle-script.md` | The plan this change follows |

Nothing under `adws/` or `.claude/` changed.

## How to use it

```
python3 -I tools/hub_bundle.py make      # when you leave a machine
python3 -I tools/hub_bundle.py receive   # when you arrive, then run the merge command it prints
python3 -I tools/hub_bundle.py list
```

Add `--repo <path>` for another repo, such as the agentsh fork or `sssf-private`. Read `git remote get-url origin` on the PC when setting up a new machine; the how-to says what to do with it.

## How to verify

- Run `uv run --with pytest pytest tools/tests -q -p no:cacheprovider` from the repo root. **Result when documented: 20 passed.**
- The tests cover: a round trip (`pc` makes, `mac` receives and merges, `mac` makes, `pc` receives and merges, with `keep/*` carried both ways and `sssf/*` left out); `make` refusing during a fake run, a dirty run worktree, and uncommitted tracked changes; `no new commits`; the unmerged-work warning; pruning, which keeps a bundle whose `main` local `main` lacks; `receive` changing no local ref, file or index; a truncated bundle and a partial file; `--bundle`; STOP for `sandbox:` and `local_guard:` but not for another line; a non-hub repo; `list`; and settings errors.
- `python3 -I tools/hub_bundle.py --help` lists the three commands.

## Not verified here

- The hub's own quality checks were not run. `tools/tests` is not in them, because `adws/adw_modules/quality.py` is closed to the builder. Add it after the merge, or run the pytest command above by hand.
- Nothing was run on the Mac or in a Lima VM. The script is tested on Linux only, as the brief requires.
- Python 3.10 compatibility is stated in the spec but not tested. The suite ran on the local Python only.

## Notes for the next change

- `specs/tasks/hub-bundle.md` says to check a bundle with `git bundle verify`. That check alone does not catch a truncated bundle, so the plan also counts a failed fetch as damage.
- The script needs `main` in every repo it moves. The spec's open question is the agentsh fork's branch name, which should be checked before its first bundle. A `--main` option is the planned follow-up if it differs.
- A `just` recipe for the three commands would go in `local.just`, which is closed to the builder.
