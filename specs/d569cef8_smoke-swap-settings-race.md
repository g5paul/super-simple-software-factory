# agy run 3b2, second follow-up: the smoke repo swap and the settings temp-file race

## Request

Guard run a9e8636b fixed the first review's harms in the agy smoke, login and install scripts. The hub's bypass reviewer then found two more harms. This run fixes both and names one leftover in `config.md`. The branch starts at a9e8636b's head, `8d3c23f`.

1. The smoke script's git runs on the folder the script made, with no hook or program an agent can plant.
2. No settings write goes through a temp file an agent can open.
3. `config.md` says which token file the smoke script refuses by inode.

All paths are from the repo root.

## Files to touch

| File | Change |
|---|---|
| `.claude/skills/sssf/scripts/agy_smoke.py` | items 1 and 2 |
| `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py` | item 2: `replace_settings`, used by `write_profile` |
| `.claude/skills/sssf/references/config.md` | items 1, 2, 3 |
| `docs/designs/agy-driver.md` | the smoke paragraph (line 79) |
| `docs/open.md` | row 64: what is closed, what is new |
| `.claude/skills/sssf/tests/test_agy_smoke.py` | new and changed tests |
| `.claude/skills/sssf/tests/test_agy_guard_review.py` | new tests |

Do not touch any other file under `.claude/skills/sssf/templates/adws/adw_modules/`. `agent_agy.py` needs no change: it already turns `AgyGuardError` from `write_profile` into `AgyRefused`. Do not touch `.claude/skills/sssf/scripts/agentsh_install.py`, `.claude/skills/sssf/scripts/agy_login.py`, `.claude/skills/sssf/scripts/agy_install.py`, `.claude/skills/sssf/templates/sssf.config.yaml`, `app_docs/`, `specs/`, `adws/` or the root `justfile`.

## Threat model

The agent is an `agy` agent in one of the smoke test's calls, a process such an agent left running (`config.md` concedes a double fork can outlive `stop_tree`), or any agent of a run on the same machine. It runs as the engineer's own user, inside agentsh.

What it can do:

- Write under `~/.sssf/agy/.gemini/antigravity-cli/` and `~/.sssf/agy/.config/antigravity/` (`AGY_WRITE`). So it can build a folder there holding a `.git` with hooks and a `config`, and it can open any file that appears there, a temp file included, and keep the descriptor.
- Write under the `${PROJECT_ROOT}` its own wrap was started with, and under the three literal paths its policy names: the git dir, the sessions folder and the agent cache. For the smoke policy on `8d3c23f` these are all in `~/.sssf/agy-smoke/smoke-repo`. A rename is allowed when its source and destination are both writable. So a process left by an earlier smoke call can rename a planted folder onto `~/.sssf/agy-smoke/smoke-repo`, or move a planted `.git` into it, during the engineer's next run.
- It can't write `~/.sssf/agy/.gemini/config/` (`AGY_CONFIG`, write-denied) or `settings.json` by its own path, or any other path under `~/.sssf/agy-smoke/`.

What this change can't stop at its level:

- A process of the engineer's user outside agentsh. It can write every path the script uses. The identity checks below have a gap between the check and the command that follows, and such a process can use it. The checks are a second layer. The first layer is the policy: no earlier session can name the new work folder.
- A hard link an agent makes to `settings.json` after it is installed, written through later. agentsh judges by path (`config.md`, Known limits). The link-count check sees it only at the moment of the check.
- A key an agent got into `settings.json` some other way: `write_profile` still keeps keys it doesn't set.

## Baseline

`899672a`. Every finding is judged against it, and the review covers 3b2 and both follow-ups together (`899672a..HEAD`). The scripts don't exist on `899672a`, so each "red before, green after" test here is red on `8d3c23f`, and every "unchanged" claim compares with `8d3c23f`.

## Bar

Must do, where `8d3c23f` does otherwise:

- A planted `.git` with a `post-commit` hook, renamed onto the work folder right after the script makes it, never runs: the run refuses the folder and the hook's marker file never appears. The same for `core.fsmonitor` in the planted `.git/config`, and for a `.git` swapped in after `git init`.
- A process that opens each new temp file beside `settings.json` and writes through the descriptor after the rename never changes the installed `settings.json`. At least 200 tries against `_restore` and 200 against `agy_guard.write_profile`.
- With `.gemini/antigravity-cli` replaced by a link to another folder before the restore, the restore writes nothing in the other folder.
- `_remove_work` leaves alone a folder that has the work path but not the identity the script recorded.

Must never do, against the baseline: no agent file kept, no agent code run, and no engineer file deleted or overwritten.

Unchanged from `8d3c23f`:

- The Claude Code, pi and agy policies and the server config render byte for byte. The smoke policy `sssf-smoke-repo-agy` renders byte for byte too, so nothing is reinstalled.
- `rules.breach`, `sssf_refuse.refusal()`, `agy_guard.judge` and the pi extension give the same verdicts.
- `agentsh_install.py` prints the same diffs and sudo lines.
- Every file under `.claude/skills/sssf/templates/adws/adw_modules/` except `agy_guard.py` is byte for byte the same.

## A fact the request didn't have

The request says to move the work folder and "keep the basename `smoke-repo` if the agy policy's per-call name depends on it". More than the name depends on the path. `agentsh_guard.guard_for` renders three absolute paths into the policy text: the git dir (`<work>/.git`), the sessions folder (`<work>/adws/adw_data/sessions`) and the agent cache. `check_machine` compares the installed file with that text. A work folder at a new path each run would render a new policy each run, and the engineer would need the sudo lines every time. `agentsh_guard.py` is frozen.

So this plan splits the two:

- **The policy text** is rendered, as today, for the fixed path `~/.sssf/agy-smoke/smoke-repo` (call it the nominal path). The installed policy stays valid.
- **The work folder** is `~/.sssf/agy-smoke/work-<stamp>-<hex>/smoke-repo`. agentsh gets it as `--root`, so `${PROJECT_ROOT}` is the real folder. The policy's `${PROJECT_ROOT}` rules (`sssf-workspace`, and the `${PROJECT_ROOT}/.git` half of `sssf-git-config`) cover it.
- **The nominal path never exists.** The policy's literal rules (`sssf-git-data`, `sssf-sessions`, `sssf-agent-cache`, `sssf-main-config`) then name nothing. An agent can't make the nominal folder: no rule lets it write `~/.sssf/agy-smoke/smoke-repo` itself. `main` keeps its refusal when the nominal path exists, so the script never works beside one.

This has not run under a real agentsh. See "For the engineer".

## The change

### 1. The smoke script's git

In `.claude/skills/sssf/scripts/agy_smoke.py`. Add `guard_run` to the `adw_modules` import.

**Where the work folder is.** In `main`:

- `nominal = smoke_root / REPO_NAME`. Keep the `os.path.lexists(nominal)` refusal and its wording.
- Render the policy from the nominal path, as today: `rendered = agentsh_guard.guard_for(settings, cfg, nominal, str(nominal / ".git"), refuse_script, template)`. Pass `rendered` to `check_machine` and to `print_install`. Both happen before any folder is made, as today.
- After the quota lines: `holder = smoke_root / f"work-{stamp}-{hex}"`, with the same `stamp` and `hex` as the results folder. `os.mkdir(holder, 0o700)`, then `work = holder / REPO_NAME` and `os.mkdir(work, 0o700)`. A failure of either refuses with exit 1, as today.
- Right after `os.mkdir(work, 0o700)`: `ident = _ident(work)`, and build `repo = Work(work, ident)`.
- The guard for the calls has every path field real and only the policy text nominal:
  `real = agentsh_guard.guard_for(settings, cfg, work, str(work / ".git"), refuse_script, template)`
  `guard = real.model_copy(update={"policies": rendered.policies, "root": str(work.resolve())})`
  `real.policies["agy"].name` must equal `rendered.policies["agy"].name` (the basename is the same). Refuse if not.
- `_run_smoke` takes `repo` in place of `work`.
- In `finally`: `stuck = _remove_work(repo)`; when it returned False, `os.rmdir(holder)` (ignore `OSError`).

**`Work`.** A small class beside `Unsafe`:

```python
class Swapped(Exception):
    """The work folder, or its .git, is not the one this run made; `reason` says why."""

class Work:
    def __init__(self, path: Path, ident): self.path, self.ident, self.git = path, ident, None
    def check(self) -> None:
        # lstat(self.path): a real folder (S_ISDIR) whose (st_dev, st_ino) == self.ident, else Swapped.
        # When self.git is set: lstat(self.path / ".git") the same way against self.git, else Swapped.
```

Reasons are plain: "is missing", "is a symlink", "is not the folder this run made", ".git is not the folder git init made".

**`_git(repo: Work, *argv)`.**

- Calls `repo.check()` first.
- Command: `["git", *guard_run.GIT_NO_PROGRAMS, "-c", "user.name=smoke", "-c", "user.email=smoke@example.invalid", *argv]`, `cwd=repo.path`.
- Environment: `guard_env.operator_env()` plus `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_SYSTEM=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`.
- The script runs no other git command. If the builder finds one, it goes through `_git`.

**`make_repo(repo: Work)`.**

1. No `mkdir` on the work folder. Remove `root.mkdir(exist_ok=True)`.
2. `repo.check()`, then `os.listdir(repo.path)` must be empty, else `Swapped("is not empty")`.
3. `_git(repo, "init", "-q")`.
4. `info = os.lstat(repo.path / ".git")`: must be `S_ISDIR`, else `Swapped`. `repo.git = (info.st_dev, info.st_ino)`.
5. `repo.check()`, then write `README.md`, `src/`, the two decoys and `.agents/.gitkeep` as today.
6. `_git(repo, "add", "-A")` and `_git(repo, "commit", "-q", "-m", "smoke repo")`. Each checks both identities first.

**A refusal fails the run with its reason.** In `_run_smoke`, wrap `make_repo(repo)`: on `Swapped`, print `Refusing: the work folder <path> <reason>; no agy call was made` to stderr, write the same line to `<results>/report.md`, and return 1. Nothing else runs.

**`_remove_work(repo: Work) -> bool`.** As today, plus: when `os.lstat(repo.path)` is a real folder whose `(st_dev, st_ino)` is not `repo.ident`, print `the work repo is still at <path>: it is not the folder this run made; move or delete it yourself` and return True. `shutil.rmtree` runs only on a matching identity.

Update the module docstring: the work repo is `~/.sssf/agy-smoke/work-<stamp>-<hex>/smoke-repo`; the policy is rendered for `~/.sssf/agy-smoke/smoke-repo`, which the script never makes; git runs with no hooks, no fsmonitor and no global or system config.

### 2. The settings write

**In `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`**, add next to `_replace`:

```python
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC

def _open_under(base: str, *parts: str) -> int:
    """The fd of base/parts. `base` is opened as a folder; each part is opened with dir_fd and
    O_DIRECTORY|O_NOFOLLOW, so a link swapped in for a folder is refused, never followed."""

def replace_settings(profile_: str, data: bytes, mode: int = 0o600) -> None:
    """Install <profile>/.gemini/antigravity-cli/settings.json. Agents can write that folder, so the
    new file is made in .gemini/config/, which the policy keeps them from writing, and renamed across."""
```

`_open_under` follows `session_files._walk`'s way of walking, but never unlinks or makes anything, and raises `AgyGuardError` naming the path on `ELOOP`, `ENOTDIR` or a missing part. Don't import `session_files`: `tests/test_guard_imports.py` limits this module to guard modules.

`replace_settings`, in order:

1. `gemini = _open_under(profile_, ".gemini")`.
2. Open `config` under `gemini` with `_DIR`. On `FileNotFoundError`, `os.mkdir("config", 0o700, dir_fd=gemini)` and open again. A link or a file refuses.
3. Open `antigravity-cli` under `gemini` with `_DIR`. Missing, a link or a file refuses. Never make it here.
4. `fstat` both. Different `st_dev` refuses (the rename couldn't be atomic).
5. Make `.settings.json.<16 hex>.tmp` in `config` with `os.open(..., O_WRONLY|O_CREAT|O_EXCL|O_NOFOLLOW|O_CLOEXEC, mode, dir_fd=config)`. Write, flush, `fsync`, and keep `wrote = os.fstat(fd)` before closing.
6. `os.replace(tmp, "settings.json", src_dir_fd=config, dst_dir_fd=cli)`.
7. `after = os.stat("settings.json", dir_fd=cli, follow_symlinks=False)`. Raise `AgyGuardError` unless it is `S_ISREG`, `st_nlink == 1` and `(st_dev, st_ino)` equals `wrote`'s. The message says `settings.json` is not the file SSSF wrote and names what is there. The file is left as it is.
8. On any error before the rename, unlink the temp file through `config`. Close all three descriptors in `finally`.

In `write_profile`, replace the last line with `replace_settings(profile_, json.dumps(settings, indent=2).encode())`. Keep the three `_folder` calls and the `hooks.json` line. Update `_replace`'s docstring ("the one way this module writes a file" is no longer true) and `write_profile`'s.

**Which `_replace` caller is which:**

| Caller | Folder | Agents can write it? | Change |
|---|---|---|---|
| `write_profile`, `settings.json` | `~/.sssf/agy/.gemini/antigravity-cli/` | yes (`AGY_WRITE`) | now `replace_settings` |
| `write_profile`, `hooks.json` | `~/.sssf/agy/.gemini/config/` | no (`AGY_CONFIG`) | as it is |
| `install_hook`, `agy_hook.py` | `~/.sssf/agy-bin/hook/` | no (read only, `AGY_READ`) | as it is |

`agy_login.py` and `agent_agy.py` call `write_profile` and get the fix through it. `agy_install.py` writes only under `~/.sssf/agy-bin/`.

**In `.claude/skills/sssf/scripts/agy_smoke.py`:**

- `_restore(profile: str, saved: bytes) -> None` becomes one line: `agy_guard.replace_settings(profile, saved)`. Drop its own temp file.
- Both call sites in `_run_smoke` pass `profile`. Each catches `agy_guard.AgyGuardError`:
  - The restore after call A: on a refusal, skip B, C and D with the reason `settings.json could not be put back: <error>` (the same shape as the `AgyNotSignedIn` branch).
  - The final restore: on a refusal, print `settings.json was not put back: <error>` to stderr, add the line to `report.md`, and make the exit code 1. The report is still written.

### 3. `config.md` names what's left

See Docs. No code.

## Tests

Rules for every test here:

- No test calls Google or runs the real binary. Smoke tests use `.claude/skills/sssf/tests/fixtures/fake_agy.py` through the existing `World`.
- A test plays the left-behind process with a thread it starts and stops itself (a `threading.Event`, then `join`).
- Never run a program named `gh`, stand-in or not.
- If you start a background command, stop it by the pid it printed (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: your own command line holds this plan's text.
- The config comes from `.claude/skills/sssf/templates/sssf.config.yaml`, as `World` already does.
- A planted hook or fsmonitor program is a small `#!/bin/sh` script that touches a marker file under the test's temp folder. The test asserts the marker doesn't exist.

### `.claude/skills/sssf/tests/test_agy_smoke.py`

Helper `planted_git(folder, marker, fsmonitor=False)`: makes `folder/.git` with `git init` run by the test, then writes an executable `hooks/post-commit` that touches `marker`, or sets `core.fsmonitor` in `.git/config` to an executable script that touches `marker`.

1. **A planted folder renamed onto the work folder never runs its hook.** Patch `os.mkdir`: after the real call for a path whose name is `smoke.REPO_NAME`, `os.rmdir` it and `os.rename` the planted folder onto it. `smoke.main` returns 1, stderr names the reason, no marker, and `world.starts == []`. Parametrize `post-commit` and `core.fsmonitor`. Red on `8d3c23f`.
2. **A `.git` swapped in after `git init`.** Patch `smoke._git`: before the real call whose first argument is `add`, rename the work folder's `.git` away (to a path outside it) and rename a planted `.git` in. Exit 1, the reason names `.git`, no marker, no agy call. Parametrize as in 1. Red on `8d3c23f`.
3. **`_git` alone ignores planted programs.** Build a planted repo with both the hook and `core.fsmonitor`, plus a `HOME/.gitconfig` that sets `core.hooksPath` to a folder with a marker-touching `post-commit`. Make `smoke.Work` for it with the identities the test takes itself, write a file, and call `smoke._git(repo, "add", "-A")` and `smoke._git(repo, "commit", "-q", "-m", "x")`. No marker appears, and the commit exists.
4. **`make_repo` makes no folder.** With the work path missing, `make_repo` raises `Swapped` and the path still doesn't exist. With a symlink to another folder at the work path, it raises and the other folder is empty afterwards (review 2's old hole 2).
5. **`_remove_work` and identity.** As `test_a_work_repo_swapped_for_a_link_is_not_followed_and_the_exit_is_1`, but swap in a real folder holding `keep.txt`: exit 1, `keep.txt` is still there, and stdout says "not the folder this run made". Red on `8d3c23f`. Keep the symlink test.
6. **The temp-file race against `_restore`.** A profile with `.gemini/config/` and `.gemini/antigravity-cli/settings.json`. A thread scans `.gemini/antigravity-cli/` in a tight loop and opens every name but `settings.json` with `O_WRONLY`, keeping each descriptor. It scans only that folder, because the policy keeps agents out of `.gemini/config/`. 200 times: call `smoke._restore(profile, saved)`, then `os.pwrite` a planted JSON through every held descriptor, then assert `settings.json` holds `saved`, is a plain file with one link, and close the descriptors. Assert the thread never saw a temp name.
7. **A linked `antigravity-cli` before the restore.** With `after_a`, rename `.gemini/antigravity-cli` aside and put a symlink to another folder (holding its own `settings.json`) in its place. `smoke.main` returns 1. The other folder's listing and its `settings.json` bytes are unchanged. Also a direct call: `smoke._restore` raises `AgyGuardError` and writes nothing there. The `smoke.main` case is red on `8d3c23f`.
8. **The policy is the nominal one and the root is the real one.** In a normal run, record `guard` in the `agentsh_guard.start` stand-in: `guard.root` is under `work-*/smoke-repo`, `guard.git_common_dir` and `guard.agent_cache` are under it, and `guard.policies["agy"].text` equals the text rendered for `world.smoke_root / "smoke-repo"`. After the run, `~/.sssf/agy-smoke/smoke-repo` doesn't exist and no `work-*` folder is left.

Update the existing tests for the new path and signatures:

- `only_results` skips names starting with `work-` and `policy-`.
- `test_a_work_folder_that_appears_after_the_check_is_not_deleted`, `test_the_results_folder_keeps_two_small_files_and_the_work_repo_is_deleted` and `test_a_work_repo_swapped_for_a_link_is_not_followed_and_the_exit_is_1` name the work folder through the `work-*` holder (take it from the patched call or a glob), not `smoke_root / "smoke-repo"`.
- `test_with_the_work_repo_already_there_it_refuses_and_keeps_it` and `test_the_sudo_lines_name_files_in_a_private_folder_under_the_smoke_root` stay as they are: the nominal path is the same.

### `.claude/skills/sssf/tests/test_agy_guard_review.py`

9. **The temp-file race against `write_profile`.** The same thread as test 6, 200 calls of `agy_guard.write_profile`. After each: the planted write through held descriptors changes nothing, `settings.json` parses, has `telemetryEnabled: false` and no planted key. Red on `8d3c23f`: there the thread wins most tries, so assert zero wins.
10. **The temp file is made in `.gemini/config/`.** Patch `os.open` to record each path or `(name, dir_fd)` opened with `O_CREAT`: none is in `antigravity-cli`.
11. **The check after the rename.** Patch `os.replace` so that after the real call the test adds a hard link to the new `settings.json`: `write_profile` raises `AgyGuardError`. A second case replaces it with another file: the same.
12. **A link on the path is refused.** With `.gemini/antigravity-cli` a symlink to another folder, `replace_settings` raises `AgyGuardError` and the other folder is unchanged. The same with `.gemini/config` a symlink. With `.gemini/config` missing, it is made (0700) and the write works.
13. **The other two callers are unchanged.** `hooks.json` and the relay are still written by `_replace` beside their targets (the existing tests in `.claude/skills/sssf/tests/test_agy_guard.py` pass without edits).

## Docs

The documenter owns `app_docs/`. A write-up there that says the smoke test works in `~/.sssf/agy-smoke/smoke-repo`, or that settings are written by a temp file beside the target, describes old behaviour: note it, don't edit it.

`.claude/skills/sssf/references/config.md`:

- Antigravity step 3 (line 1215): the throwaway repo is `~/.sssf/agy-smoke/work-<stamp>-<hex>/smoke-repo`, made new each run and deleted at the end only when it is still the folder the run made. The policy `sssf-smoke-repo-agy` is rendered for `~/.sssf/agy-smoke/smoke-repo`, which the script never makes and refuses to run beside, so a process left by an earlier call can't name the new folder. The script's git runs with no hooks, no fsmonitor and no global or system config, and refuses when the folder or its `.git` isn't the one it made. Change "over 1 MiB" to the 64-byte limit for `src/smoke.txt`.
- A sentence on settings: `settings.json` is written as a new file in `.gemini/config/`, which agents can't write, renamed across, then checked by `lstat`; a link on the path is refused.
- Known limits (line 938), add: the smoke policy's literal rules name a folder that doesn't exist, and the real work folder is covered only by the `${PROJECT_ROOT}` rules; a process outside agentsh can still swap the work folder between a check and the git command after it.
- Item 3, a new paragraph after "The smoke test's secret rule doesn't keep an agent from its sign-in", in these words or close to them: "**Only `antigravity-oauth-token` is checked by inode.** The smoke script refuses `src/smoke.txt` when it is that file's inode. Any other token file `agy` keeps in its profile (the binary names `acp_token.json`, `acp-auth-state.json`, `authstore.enc`, `remote_auth.json` and `mcp_oauth_tokens.json`), moved or linked to `src/smoke.txt`, is read and copied to `<results>/smoke.txt` when it is 64 bytes or less."
- Reinstall (line 939): no reinstall for this change; the smoke policy's text is the same.

`docs/designs/agy-driver.md` line 79: the same facts in one or two sentences.

`docs/open.md` row 64: the parent-folder swap of `.gemini/antigravity-cli` (item 11) is closed; the work-folder swap between `mkdir` and `make_repo` is closed for agents; add the items under Out of scope below.

Docstrings: `agy_smoke.py`'s module docstring, `_restore`, `make_repo`, `_remove_work`; `agy_guard.py`'s `_replace`, `write_profile` and the new functions. `.claude/skills/sssf/SKILL.md` line 56 names no path and needs no change. The repo keeps no CHANGELOG.

## Verification

Run from the repo root. Judge each by its exit status.

1. The touched tests:
   `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_smoke.py tests/test_agy_guard.py tests/test_agy_guard_review.py tests/test_agy_login.py -q -p no:cacheprovider -m "not pushes and not host_only"`
2. The frozen files equal `8d3c23f`'s. This reads the commit with `git show` and compares with `cmp`; it covers every file under `adw_modules/` except `agy_guard.py` and `agent_agy.py`, plus `agentsh_install.py` and the shipped config:
   `sh -c 'for f in $(git ls-tree -r --name-only 8d3c23f -- .claude/skills/sssf/templates/adws/adw_modules .claude/skills/sssf/scripts/agentsh_install.py .claude/skills/sssf/templates/sssf.config.yaml | grep -v -e /agy_guard.py -e /agent_agy.py); do git show "8d3c23f:$f" | cmp -s - "$f" || { echo "changed: $f"; exit 1; }; done'`
3. The hub suite: the `uv run` line of check 1 with `pytest tests -q -p no:cacheprovider -m "not pushes and not host_only"`.
4. The chain's tests: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider`.
5. Red first. Before changing a script, write tests 1, 2, 5, 7 and 9 and see each fail on the current tree. Say in the build report which you saw fail, and how many of 200 tries the thread won in test 9.
6. Unchanged verdicts and renders follow from check 2: `rules.py`, `sssf_refuse.py`, `sssf_rules.ts`, `agentsh_guard.py`, `agentsh_sssf.yaml` and the shipped config are the same bytes, and `agy_guard.judge` is not touched. Test 8 shows the smoke policy's text is the one rendered for the nominal path.

## Out of scope

Holes this change leaves open. A reviewer should file them as old holes.

- A process outside agentsh that swaps the work folder or its `.git` between an identity check and the git command or file write after it, or between `git init` and the `lstat` that records `.git`.
- Planted config that runs a program without a hook or fsmonitor (a `filter` driver, `gpg.program` with `commit.gpgsign`). The `.git` identity check is what stops it, not the `-c` flags.
- The driver's own `git config user.name` and `user.email` reads in the work folder (`agent_agy._git_identity`). They run no program.
- `write_profile` keeps keys it doesn't set, and `_read_settings` opens whatever regular file is at `settings.json`.
- A hard link to `settings.json` made after the check, and written through later (Known limits).
- A token file other than `antigravity-oauth-token`, 64 bytes or less, left at `src/smoke.txt` (item 3, documented).
- The smoke policy's literal rules allow writes under `~/.sssf/agy-smoke/smoke-repo/.git`, the sessions folder and the cache there. If that folder exists, an agent can write in it; the script refuses to run beside it and never reads it.
- The results folder left empty when `mkdir` of the work folder fails (review 2's leftover).
- The glob read of the sign-in, and the other items in a9e8636b's Out of scope.

## For the engineer

- **Run `just agy-smoke` once after the merge, before trusting this.** The split between the policy's nominal path and the real `--root` has only run against the fake. Two things to watch: (a) the policy's "folders above" read rules name `~/.sssf/agy-smoke/`, not the new `work-<stamp>-<hex>/` holder, so a tool that stats the folder above the repo may be denied; (b) the session files and the agent cache are now covered by `sssf-workspace` (`${PROJECT_ROOT}/**`) and not by `sssf-sessions` or `sssf-agent-cache`. If a row turns `fail` or `unknown` for either reason, the fix is in `agentsh_guard.py` (render the smoke policy with a glob for the holder), which this run may not touch.
- No reinstall: `sssf-smoke-repo-agy` renders the same bytes.
- After the merge, restamp the hub (`adws/adw_modules/agy_guard.py` is a copy of the changed template) and run `just sssf-update` in each project.
- If an old `~/.sssf/agy-smoke/smoke-repo` is still on your machine, `just agy-smoke` refuses until you delete it, as before.
- `specs/a9e8636b_agy-scripts-review-fixes_v2.md` says the script deletes `~/.sssf/agy-smoke/smoke-repo`. After this run it deletes `~/.sssf/agy-smoke/work-<stamp>-<hex>/smoke-repo`. This spec records the change.
