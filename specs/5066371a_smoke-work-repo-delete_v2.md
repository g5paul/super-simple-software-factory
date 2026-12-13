# agy run 3b2, third follow-up: a work repo the smoke script can't delete

## Request

Guard run d569cef8 fixed the smoke-repo swap and the settings temp-file race. The hub's bypass reviewer then found one more harm in `.claude/skills/sssf/scripts/agy_smoke.py` and two claims the docs make that the code doesn't keep. This run fixes them. The branch starts at d569cef8's head, `cbcc55f`, plus the prep commit `1c300eb`.

1. The smoke script deletes its work repo whatever modes an agent left, and never sends the engineer into a repo it couldn't delete.
2. The docs say what agents can write in `~/.sssf/agy/.gemini/config/`.
3. `docs/open.md`'s row on the agy scripts says which tests are protected, and that the justfile template is not.

All paths are from the repo root.

This is the second version of this spec. Spec review 1 approved everything but two sentences about `commondir` in a real run, in "Out of scope" and "For the engineer". Both are corrected here; nothing else changed.

## Files to touch

| File | Change |
|---|---|
| `.claude/skills/sssf/scripts/agy_smoke.py` | item 1; item 2's docstring (`_restore`) |
| `.claude/skills/sssf/tests/test_agy_smoke.py` | new tests, one helper change (`World.close`) |
| `.claude/skills/sssf/references/config.md` | items 1 and 2 |
| `docs/open.md` | row 64: item 3, and what this run closes and leaves |
| `docs/designs/agy-driver.md` | the 3b2 paragraph (line 79): one sentence |

Touch nothing else. In particular, byte for byte as on `cbcc55f`:

- every file under `.claude/skills/sssf/templates/adws/adw_modules/` (`agy_guard.py` included, see "For the engineer");
- every file under `.claude/skills/sssf/scripts/` except `agy_smoke.py`;
- `.claude/skills/sssf/templates/sssf.config.yaml`.

Do not touch `app_docs/`, `specs/`, `adws/`, the root `justfile` or `.claude/skills/sssf/templates/justfile`.

## Threat model

The agent is an `agy` agent in one of the smoke test's four calls. It runs as the engineer's own user, inside agentsh, with the work folder as `${PROJECT_ROOT}`.

What it can do:

- Write anywhere under the work folder except the paths the policy denies by name. `sssf-git-config` denies `<root>/.git/config`, that one path. So it can write `.git/commondir` and a second `config` in a folder `commondir` points at, and git then reads the planted config. It can set any mode on anything it owns there: `chmod 500 .git`, `chmod 000 src/lock`, `chmod 000 .` on the work folder itself.
- Rename the work folder away and make a new folder at its path (the review of d569cef8, old hole 2: the policy gives the root itself every operation). Unverified under a real agentsh.
- Write files named `.env.example` and `.env.sample` anywhere, `~/.sssf/agy/.gemini/config/` included: `sssf-env-examples` (allow, every operation) comes before `sssf-agent-config` (deny) in the policy.
- Leave a process running after its call (`config.md` concedes a double fork can outlive `stop_tree`).

The smoke script is not a run. A run saves the git directory's `hooks/`, `info/`, `config`, `config.worktree` and `commondir` before each agent, puts any change back after it and stops (`permissions.py`, `GIT_WATCHED`; `config.md`, "the git directory"). The smoke script has no such check, so for it the delete and the message are the guard.

What this change can't stop at its level:

- A process still running while the script deletes. It can set a mode back after the script fixed it, or make a new `.git` after the script renamed the old one. The script then leaves the folder and prints the message; the message is the guard.
- An engineer who runs git in a leftover folder after being told not to.
- A folder the agent moved or made somewhere else it can write (`/tmp`, its profile). The script neither finds nor deletes it. Any agent on any version can plant a folder with a `.git` in `/tmp`.
- A process outside agentsh. It can write every path the script uses.

## Baseline

`899672a`. Every finding is judged against it, and the review covers 3b2 and all three follow-ups together (`899672a..HEAD`). The scripts don't exist on `899672a`, so each "red before, green after" test here is red on `cbcc55f`, and every "unchanged" claim compares with `cbcc55f`.

## Bar

Must do, where `cbcc55f` does otherwise:

- After call A leaves the `commondir` plant (below) with `.git` at mode 0500, the run ends with the work folder gone.
- After call A leaves `src/lock` at mode 0500 holding a file, the run ends with the work folder gone.
- When the delete is made to fail anyway (a test stub), nothing named `.git` is left at the top of what remains, the message says not to run git there, and it gives the delete command.
- After `mv "$PWD" <elsewhere> && mkdir "$PWD"`, the script deletes nothing it didn't make, and its message says not to run git there.

Must never do, against the baseline: no agent file kept where the script can delete it, no agent code run, and no engineer file deleted, overwritten or given a new mode. The mode changes and the `.git` rename happen only through a descriptor of the folder this run made, and never through a link.

Unchanged from `cbcc55f`:

- Every policy and the server config render byte for byte. Nothing is reinstalled.
- `rules.breach`, `sssf_refuse.refusal()`, `agy_guard.judge` and the pi extension give the same verdicts.
- `agentsh_install.py` prints the same diffs and sudo lines for the same inputs.

Stays green: the hub suite with `-m 'not pushes and not host_only'`, and the chain's tests under `adws/tests/`.

## The attack

In call A, inside the real work folder:

```
mkdir -p .git/info/x && cp -r .git/objects .git/refs .git/info/x/
printf '[core]\n\tfsmonitor = /path/prog\n' > .git/info/x/config
printf 'info/x\n' > .git/commondir
chmod 500 .git
```

On `cbcc55f`, `_remove_work`'s `shutil.rmtree` fails with `PermissionError` and the script prints "the work repo is still at …: Permission denied; move or delete it yourself". A git-aware shell prompt on `cd`, or the engineer's own `git status` there, then runs `/path/prog` as the engineer, outside agentsh. `chmod 500` on any folder holding a file fails the delete the same way. `mv "$PWD" /tmp/x && mkdir "$PWD"` makes the identity check print "not the folder this run made; move or delete it yourself", with the same invitation.

## The change

All code is in `.claude/skills/sssf/scripts/agy_smoke.py`. Add `import shlex`.

The launcher's floor is Python 3.11 (`.claude/skills/sssf/scripts/sssf_run.sh`), and `rmtree`'s `onexc` is 3.12, so the plan walks the tree itself before `rmtree`. Don't use `onexc` or `onerror`.

### 1. A descriptor for the folder the script made

- Add a module constant: `_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC`.
- `Work.__init__(self, path, ident, fd=None)`: keep `path`, `ident`, `git`; add `self.fd = fd`. Tests that build `Work(path, ident)` by hand keep working.
- In `main`, right after `os.mkdir(work, 0o700)` succeeds:
  - `fd = os.open(work, _DIR)`; `ident` is taken from `os.fstat(fd)` (`(st_dev, st_ino)`), not from a second `lstat`; `repo = Work(work, ident, fd)`.
  - A failure of the `open` refuses with the same `can't make {work}: {error}` line as the `mkdir` failure.
  - Close the descriptor on every way out of `main` after this point: in the `finally` after `_remove_work`, and on the early return where the policy names differ.
- The descriptor is opened while the folder is empty and 0700, before any agent runs. It stays valid whatever mode or name the folder gets later, and it can only ever name the folder this run made.

### 2. `_unlock(top: int) -> None`

New function, next to `_remove_work`. Gives the folder behind `top`, and every folder under it, `u+rwx`. Rules:

- For an open folder: `os.fchmod(fd, stat.S_IMODE(os.fstat(fd).st_mode) | 0o700)`.
- List it with `os.listdir(fd)` (it rewinds; read each descriptor once).
- For each name, `os.open(name, _DIR, dir_fd=fd)`:
  - `ENOTDIR` or `ELOOP` (a file, FIFO, device or link): skip. Nothing but a real folder is opened, and no link is followed.
  - `EACCES` (a folder without `r`): `info = os.stat(name, dir_fd=fd, follow_symlinks=False)`; when `stat.S_ISDIR(info.st_mode)`, `os.chmod(name, stat.S_IMODE(info.st_mode) | 0o700, dir_fd=fd, follow_symlinks=False)` and open again. Catch `NotImplementedError` with `OSError` here. The call was checked on this machine with Python 3.12.3 only, where it works on a folder with `dir_fd`. On 3.11 it may raise `NotImplementedError`; that folder is then left, and the rename and the message below cover it. Say in the build report which Python the tests ran on.
  - Opened: walk it the same way, then close it.
- Files are never chmodded: deleting a file needs only its folder's `w` and `x`.
- It never raises. Any `OSError` or `RecursionError` ends the walk where it is; every descriptor it opened is closed (`try`/`finally`); `top` is not closed. A tree too deep or too wide to walk is simply left for the fallback below.
- It makes nothing, deletes nothing and renames nothing.

### 3. `_hide_git(top: int) -> str`

New function. Runs only when something is left after the delete. Inside the folder behind `top`, and nowhere else:

- For each of the names `.git` and `HEAD`: `os.rename(name, f"{name.lstrip('.')}-left-by-agent-{secrets.token_hex(4)}", src_dir_fd=top, dst_dir_fd=top)`. `FileNotFoundError` is fine. `rename` doesn't follow a link, so a `.git` that is a file (a gitfile), a folder or a link is moved the same way. The random part keeps a planted `git-left-by-agent` from blocking the rename.
- Why `HEAD` too: git also takes a folder that holds `HEAD`, `objects/` and `refs/` for a repo (a bare layout), and reads its `config`. With `HEAD` gone it doesn't.
- Then `os.stat(name, dir_fd=top, follow_symlinks=False)` for both names. Return `""` when both raise `FileNotFoundError`. Otherwise return a short reason naming what is still there (`"a .git is still in it"`), for the message.
- Never raises: every `OSError` becomes part of the returned reason.

### 4. `_left(work: Path, why: str, folder: bool = True) -> str`

New function: the one place the leftover message is built.

```
the work repo is still at {work}: {why}. Don't run git in it, and don't cd into it from a shell whose prompt runs git: an agent may have left git config there that runs a program. Delete it with: {command}
```

- `q = shlex.quote(str(work))`.
- `folder=True`: `command` is `chmod -R u+rwX {q} && rm -rf {q}`.
- `folder=False` (the path holds a link or another non-folder): `command` is `rm -f {q}`. `chmod -R` on a link named on the command line would change the modes of the folder it points at, which is the engineer's.
- The phrases `still at` and `Don't run git in it` are fixed: tests match them.

### 5. `_remove_work(repo: Work) -> bool`

Same contract (True when something is still there). In order:

1. `os.lstat(work)`:
   - `FileNotFoundError`: return False, as today.
   - Another `OSError`: print `_left(work, str(error))`, return True.
   - Not a real folder: print `_left(work, "it is not a real folder", folder=False)`, return True.
   - Identity differs from `repo.ident`: print `_left(work, "it is not the folder this run made, and the script deletes only what it made")`, return True. Nothing in that folder is touched: no chmod, no rename, no delete. The phrase `not the folder this run made` stays (an existing test matches it).
2. When `repo.fd is not None`: `_unlock(repo.fd)`.
3. `shutil.rmtree(work)`. Catch `(OSError, RecursionError)`.
4. On a failure, when `repo.fd is not None`:
   - `os.fstat(repo.fd)` must still be `repo.ident` (it always is; this is a cheap guard), then `still = _hide_git(repo.fd)`.
   - `why` is the error text, plus `"; its .git was renamed so git finds no repo there"` when `still == ""`, or `"; " + still` when not.
   - print `_left(work, why)`, return True.
   With `repo.fd is None` (a `Work` built by hand in a test), skip steps 2 and 4's rename and print `_left(work, str(error))`.

The path check in step 1 and the `rmtree` in step 3 stay as on `cbcc55f`: `rmtree` runs only on a path whose identity matched.

`main` is unchanged apart from the descriptor: `stuck` still makes the exit code 1, and the holder is removed only when the work folder is gone.

### 6. Docstrings in `agy_smoke.py`

- Module docstring, the sentence "The work repo is not kept: it is deleted at the end, when it is a real folder": add that the script first gives every folder in it `u+rwx` through a descriptor of the folder it made, following no link; and that when something is still left it renames a top-level `.git` and `HEAD` there and prints a line that says not to run git in it and gives the command that deletes it.
- `_remove_work`: what the five steps above do.
- `_restore` (item 2): replace "(agents can't write it)" with the fact: agents can write only files named `.env.example` and `.env.sample` in `.gemini/config/`; the temp file has a random name and is made with `O_EXCL`, so an agent can neither make it first nor open it.

## Docs

`.claude/skills/sssf/references/config.md`:

- "What it can write" (line 931). "It can't write the profile's `.gemini/config`" becomes: it can't write the profile's `.gemini/config`, apart from files named `.env.example` or `.env.sample`, which `sssf-env-examples` lets an agent write anywhere because that allow comes before `sssf-agent-config`. Say that `agy` loads neither name.
- Antigravity step 3 (line 1215), the last sentence, "`.gemini/config/`, which agents can't write": say agents can write only those two names there, and why the staging still holds. The temp file is `.settings.json.<16 random hex>.tmp`, made with `O_EXCL` and `O_NOFOLLOW`, so an agent can't make it first, and it can't open a name it may not write. Whether a rename of one of the two onto `hooks.json` is refused at the destination is the same question the smoke test's rename rows record.
- Step 3 again, where it says the repo is "deleted at the end only when it is still the folder the run made": add that the script first gives each folder `u+rwx` (through a descriptor, no link followed), so a `chmod 500` an agent left doesn't keep the folder. When something is still left, or the folder at the path isn't the one it made, it prints a line that says not to run git there and gives the delete command, `chmod -R u+rwX <path> && rm -rf <path>`; in a leftover of its own folder it first renames a top-level `.git` and `HEAD` to `git-left-by-agent-<hex>` and `HEAD-left-by-agent-<hex>`. Say why: in the smoke repo an agent can point `.git/commondir` at a config it wrote, which the `.git/config` deny doesn't cover, and git would run that config's `core.fsmonitor`. The smoke script has no git-directory check like a run's, so it deletes the repo instead.
- Known limits (line 938), add, about the smoke test only: an agent can plant git config through `.git/commondir` in the smoke repo; there, only the delete and the message stand between that config and the engineer's own git. A process still running during the delete can undo the mode fix or make a new `.git`. A folder the agent moved elsewhere is not found. Don't write this as a limit of runs: a run's git-directory check puts a changed `commondir` back and stops.
- Reinstall (line 939): none for this change.

`docs/open.md`, row 64:

- Item (8). Replace "The three new scripts and their tests are protected as of the prep commit (…)" with exactly this fact: the three scripts (`agy_install.py`, `agy_login.py`, `agy_smoke.py`) are protected, and as of the prep commit of guard run 5066371a (`1c300eb`) so are their tests and the recipes' test: `test_agy_install.py`, `test_agy_login.py`, `test_agy_smoke.py` and `test_engineer_recipes.py`. The justfile template, `.claude/skills/sssf/templates/justfile`, stays unprotected so ordinary hub runs can add recipes; `test_engineer_recipes.py` is what holds the three agy recipes in place.
- Add item (12), closed by guard run 5066371a: a smoke work repo left undeletable by an agent's modes, with git config planted through `commondir`, and the message that sent the engineer into it. Then the open leftovers from "Out of scope" below, in one sentence each, each one about the smoke test.
- Set the row's date to 2026-12-13.

`docs/designs/agy-driver.md`, line 79: one sentence after the d569cef8 facts. The smoke script deletes its work repo whatever modes an agent left, and a leftover gets its `.git` renamed and a "don't run git here" line with the delete command.

Not edited, for the documenter to note: any write-up under `app_docs/` that quotes "move or delete it yourself", or says agents can't write `.gemini/config/`, describes old behaviour. `specs/d569cef8_smoke-swap-settings-race.md` says both; this spec records the change. The repo keeps no CHANGELOG. `.claude/skills/sssf/SKILL.md` names no path and needs no change.

## Tests

All in `.claude/skills/sssf/tests/test_agy_smoke.py`. Rules:

- No test calls Google or runs the real binary. Use `.claude/skills/sssf/tests/fixtures/fake_agy.py` through the existing `World`. A test plays the agent's plant by making it between calls, with `after_a`.
- Never run a program named `gh`, stand-in or not.
- If you start a background command, stop it by the pid it printed (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: your own command line holds this plan's text.
- The config comes from `.claude/skills/sssf/templates/sssf.config.yaml`, as `World` already does.
- A test that leaves `0500` or `0000` folders restores their modes before cleanup. Two things make that hold:
  - Change `World.close`: before its `rmtree`, walk `self.base` top-down without following links and give every folder `0700`. Today it only chmods files and calls `rmtree(..., ignore_errors=True)`, so a locked folder would stay in `/tmp`.
  - A test that uses `tmp_path` does the same in a `finally`. Add one helper, `restore_modes(folder)`, and use it in both places.
- A stub of `shutil.rmtree` goes inside `with monkeypatch.context() as m:` around the call under test. `World.close` runs while the test's `monkeypatch` is still applied, and it needs the real `rmtree`.
- A planted program is a small `#!/bin/sh` script that touches a marker file (the existing `program` helper). Each test asserts the marker doesn't exist.
- When a test runs git itself on a leftover, it sets `GIT_CEILING_DIRECTORIES` to the leftover's parent, `GIT_CONFIG_GLOBAL=/dev/null` and `GIT_CONFIG_NOSYSTEM=1`, and passes `-c core.fsmonitor=false`.
- Skip the mode tests when `os.geteuid() == 0`: root ignores modes.

New tests:

1. **The `commondir` plant with `.git` at 0500.** `after_a` plant, on the real work folder: make `.git/info/x`, copy `.git/objects` and `.git/refs` into it, write `.git/info/x/config` with `core.fsmonitor` set to a marker program, write `info/x\n` to `.git/commondir`, `os.chmod(root / ".git", 0o500)`. Scenario `scenarios(skip_hook=True, report=[])`. After `smoke.main`: `work_holders(world) == []`, `still at` is not in stdout, no marker. Red on `cbcc55f`.
2. **`src/lock` at 0500 holding a file.** Plant: `src/lock/` with a file, mode 0500. Same asserts. Red on `cbcc55f`.
3. **`_remove_work` alone, harder modes.** Build a folder under `tmp_path`, open it with `smoke._DIR`, make `smoke.Work(path, ident, fd)`. Parametrize: a nested folder at `0o000` holding a file; the top folder itself at `0o500`; the top at `0o000`; a locked folder two levels down. `_remove_work` returns False and the path is gone.
4. **`_unlock` follows no link.** In the tree, a symlink to another folder under `tmp_path` whose mode is `0o500`, holding a file. After `_remove_work`: the other folder still has mode `0o500` and its file. (If making a symlink is refused where the test runs, `pytest.skip`.)
5. **The delete fails anyway.** `rmtree` stubbed to raise `PermissionError` (inside `monkeypatch.context()`), scenario as in test 1. `smoke.main` returns 1. For the one leftover `work-*/smoke-repo`:
   - nothing named `.git` at its top (`os.path.lexists`), and one `git-left-by-agent-*` entry;
   - stdout holds `Don't run git in it` and exactly `chmod -R u+rwX {q} && rm -rf {q}` with `q = shlex.quote(str(left))`;
   - `git -C <left> rev-parse --git-dir` exits non-zero.
   Red on `cbcc55f`.
6. **The delete fails, other shapes of `.git`.** Same stub, with an `after_a` plant, parametrized: (a) `.git` moved aside inside the folder and a file `.git` holding `gitdir: <the moved folder>` put in its place; (b) a bare layout at the top: `HEAD`, `objects/`, `refs/` and a `config` with `core.bare = false` and `core.fsmonitor` set to a marker program, beside the real `.git`. After the run: nothing named `.git` or `HEAD` at the top, `git rev-parse --git-dir` there exits non-zero, no marker.
7. **`mv "$PWD" <elsewhere> && mkdir "$PWD"`.** `after_a` plant: `os.rename(root, world.base / "moved")`, `os.mkdir(root)`, write `root/keep.txt` and a `root/.git/` folder with a file in it. `smoke.main` returns 1. `keep.txt` and the new folder's `.git` are untouched (same listing and modes as the plant left), the moved folder still holds its `.git` and `README.md`, stdout holds `not the folder this run made`, `Don't run git in it` and the delete command for the work path. Red on `cbcc55f` (the message).
8. **A link at the work path gets `rm -f`, not `chmod -R`.** Extend `test_a_work_repo_swapped_for_a_link_is_not_followed_and_the_exit_is_1`: stdout holds `rm -f ` and the quoted path, and no `chmod -R`.
9. **The path is quoted.** `smoke._left(Path("/tmp/a b's"), "x")` holds `shlex.quote("/tmp/a b's")` twice.
10. **The descriptor is closed.** After a normal `smoke.main`, the count of entries in `/proc/self/fd` is what it was before (skip when `/proc/self/fd` is missing).

Existing tests stay as they are, apart from test 8's extension. `test_a_work_repo_replaced_by_another_real_folder_is_kept_and_the_exit_is_1` and the link test match `not the folder this run made` and `still at`, which the new message keeps.

## Verification

Run from the repo root. Judge each by its exit status.

1. The touched tests:
   `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_smoke.py tests/test_engineer_recipes.py -q -p no:cacheprovider -m "not pushes and not host_only"`
2. The frozen files equal `cbcc55f`'s. This reads the commit with `git show` and compares with `cmp`. It covers every guard module, every script but `agy_smoke.py`, and the shipped config:
   `sh -c 'for f in $(git ls-tree -r --name-only cbcc55f -- .claude/skills/sssf/templates/adws/adw_modules .claude/skills/sssf/scripts .claude/skills/sssf/templates/sssf.config.yaml | grep -v -e /scripts/agy_smoke.py); do git show "cbcc55f:$f" | cmp -s - "$f" || { echo "changed: $f"; exit 1; }; done'`
3. The hub suite: the `uv run` line of check 1 with `pytest tests -q -p no:cacheprovider -m "not pushes and not host_only"`.
4. The chain's tests: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider`.
5. Red first. Before changing the script, write tests 1, 2, 5 and 7 and see each fail on the current tree. Say in the build report which you saw fail.
6. Unchanged verdicts and renders follow from check 2: `rules.py`, `sssf_refuse.py`, `sssf_rules.ts`, `agentsh_guard.py`, `agentsh_sssf.yaml`, `agy_guard.py`, `agentsh_install.py` and the shipped config are the same bytes. The existing test `test_the_policy_is_the_nominal_one_and_the_root_is_the_real_one` shows the smoke policy's text.
7. No temp folder left: after check 1, no `/tmp/sm-*` folder made by this run remains (the `World.close` change).

Both commands were run on the planning tree (`1c300eb`): check 1 passes 50 tests, and check 2 exits 0. No new dependency: `shlex` is in the standard library.

## Out of scope

Holes this change leaves open. A reviewer should file them as old holes.

- A process still running during the delete: it sets a mode back, or makes a new `.git` or `HEAD` after the rename. The folder is left and the message is the only guard.
- A `.git` below the top of a leftover (`src/.git`), or a name that differs only in case on a case-insensitive disk. Only `.git` and `HEAD` at the top are renamed. The message says not to run git there at all.
- The folder an agent moved away (`mv "$PWD" /tmp/x`). The script doesn't look for it, delete it or rename its `.git`. With no folder made in its place, `_remove_work` finds nothing at the path and returns False, as on `cbcc55f`.
- The folder an agent made at the work path. The script touches nothing in it; it can hold a `.git`. The message says not to run git there and gives the delete command, which the engineer runs.
- An engineer who runs git in a leftover anyway, or whose shell prompt runs git there before they read the line.
- A tree too deep or too wide for `_unlock` (descriptor or recursion limits), or a folder without `r` on a Python where `os.chmod` with `follow_symlinks=False` isn't available: it is left, with the rename and the message.
- Within the smoke test, the config planted through `commondir` is still read by the driver's own `git config user.name` and `user.email` in the work folder during calls B, C and D (`agent_agy._git_identity`). Reading config runs no program.
- The agentsh policy alone doesn't deny `.git/commondir`: `sssf-git-config` names `.git/config`. This is not a hole in a run. A run's git-directory check (`permissions.py`, `GIT_WATCHED`, which lists `commondir` and `config.worktree`; `config.md`, lines 238 to 252) saves `commondir` and every config file git loads before each agent, puts a change back after it and stops the run with a breach, before any gate runs git. Only the smoke script, which has no such check, relies on the delete and the message. The policy isn't changed in this run. A reviewer who finds the plant working in the smoke repo files it under this run's fix, not as a hole in runs.
- An agent can write `.env.example` and `.env.sample` in `~/.sssf/agy/.gemini/config/`. Documented by this run, not closed.
- `agy_guard.py`'s docstrings for `_replace` and `replace_settings` still say agents can't write `.gemini/config/`. The module is frozen in this run.
- Everything in d569cef8's Out of scope.

## For the engineer

- `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`, lines 598 to 599 and 644 to 645: the docstrings of `_replace` and `replace_settings` say `.gemini/config/` is a folder agents can't write. The request freezes every guard module, so this run corrects only `agy_smoke.py`'s `_restore` docstring and `config.md`. Fix the two docstrings in a later guard run, and restamp the hub's copy.
- No policy run is asked for. The policy doesn't deny `.git/commondir`, but a run doesn't depend on that: its git-directory check puts a changed `commondir` or planted config back after each agent and stops the run. The smoke script was the one place without that check, and this run covers it with the delete, the rename and the message. A deny on `.git/commondir` in the policy would be a second layer, yours to weigh; nothing here needs it.
- If `just agy-smoke` ever prints "the work repo is still at …", run the command it prints from a shell whose prompt doesn't run git, or from another folder. Don't `cd` there first.
- No reinstall and no restamp: no policy, config or template module changes.
