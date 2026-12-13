# agy run 3b2, fourth follow-up: a leftover nobody can cd into

## Request

Guard run 5066371a made `.claude/skills/sssf/scripts/agy_smoke.py` delete its work repo whatever modes an agent left, and hide the top-level `.git` in a leftover. The hub's bypass-reviewer then found two harms in the leftover handling. This run fixes those two and nothing else. The branch starts at 5066371a's head, `2aa7763`, plus the brief's commit `35f5035`.

1. A crash in `_unlock` never skips the rename and the message.
2. A leftover folder is locked (mode 000), so a `cd` into it or into anything under it fails.

No new mechanism: two wider `except` clauses, one `try` around a call, one `os.fchmod`, and new message words.

All paths are from the repo root.

## Files to touch

| File | Change |
|---|---|
| `.claude/skills/sssf/scripts/agy_smoke.py` | `_unlock`, `_remove_work`, three docstrings |
| `.claude/skills/sssf/tests/test_agy_smoke.py` | five new tests, two existing tests adjusted |
| `.claude/skills/sssf/references/config.md` | Antigravity step 3 (line 1215) and Known limits (line 938) |
| `docs/open.md` | row 64: new item (13), two corrections in item (12) |
| `docs/designs/agy-driver.md` | the 3b2 paragraph (line 79): one sentence changed |

Touch nothing else. Byte for byte as on `2aa7763`:

- every file under `.claude/skills/sssf/templates/adws/adw_modules/`;
- every file under `.claude/skills/sssf/scripts/` except `agy_smoke.py`;
- `.claude/skills/sssf/templates/sssf.config.yaml`.

Do not touch `app_docs/`, `specs/`, `adws/`, the root `justfile` or `.claude/skills/sssf/templates/justfile`. In `agy_smoke.py`, do not change `_hide_git`, `_left`, `main`, `Work` or anything above `_unlock`, apart from the module docstring.

## Threat model

The agent is an `agy` agent in one of the smoke test's four calls. It runs as the engineer's own user, inside agentsh, with the work folder as `${PROJECT_ROOT}`.

What it can do:

- Write anywhere under the work folder except the paths the policy denies by name, and set any mode there. It can make any number of git directories below the top: a `git init` repo in `sub/`, a bare-shaped folder (`HEAD`, `objects/`, `refs/`, `config`), a gitfile. Each can hold a `config` with `core.fsmonitor` set to a program.
- Make a folder chain deeper than `_unlock`'s recursion or `rmtree`'s limits, or lock a folder, so the delete fails and the tree stays.
- Leave a process running after its call (`config.md` concedes a double fork can outlive `stop_tree`). That process can swap a folder for a link while `_unlock` walks, between `_unlock`'s `stat` and its `chmod`.

The smoke script is not a run: it has no git-directory check like `permissions.py`'s. For it, the delete, the lock and the message are the guard.

What this change can't stop at its level, since the agent is the engineer's own user:

- A process still running after the script ends. It owns the folder as much as the script does, so it can `chmod` the locked folder back to 0700. The lock then lasts only until it does; the message is what remains.
- A process that held the folder, or a folder under it, as its working directory before the lock. Mode 000 stops new lookups through the folder, not a process already inside.
- The engineer as root, or any process with `CAP_DAC_OVERRIDE`: modes don't stop it.
- An engineer who runs `chmod` on the leftover and then runs git in it, after being told not to.
- Everything in 5066371a's threat model that it couldn't stop: a folder moved elsewhere, a process outside agentsh.

## Baseline

`899672a`. Every finding is judged against it, and the review covers 3b2 and all four follow-ups together (`899672a..HEAD`). The scripts don't exist on `899672a`, so each "red before, green after" test here is red on `2aa7763`, and every "unchanged" claim compares with `2aa7763`.

## Bar

Must do, where `2aa7763` does otherwise:

- With `os.chmod` made to raise `ValueError` in `_unlock`'s fallback, and `rmtree` failing, `_remove_work` returns True, prints the leftover message and renames the top-level `.git`. No exception escapes.
- After a failed delete of a folder holding a nested repo (`sub/.git`), the leftover folder's mode is 0. A child `git -C <leftover>/sub status`, run with `GIT_CONFIG_GLOBAL=/dev/null`, fails to enter it.
- Running the printed command deletes that leftover.

Must never do, against the baseline: no agent file kept where the script can delete it, no agent code run, and no engineer file deleted, overwritten or given a new mode. The one new mode change is `os.fchmod(repo.fd, 0)`: through the descriptor `main` opened on the folder it made while that folder was empty, never through a path, and only when the identity check that already gates `_hide_git` passed. A folder that is not the one this run made is never locked.

Unchanged from `2aa7763`:

- Every policy and the server config render byte for byte. Nothing is reinstalled.
- `agentsh_install.py` prints the same output for the same inputs.
- `rules.breach`, `sssf_refuse.refusal()`, `agy_guard.judge` and the pi extension give the same verdicts.

Stays green: the hub suite with `-m 'not pushes and not host_only'`, and the chain's tests under `adws/tests/`.

## The two bugs

**1. `_unlock` raises.** In `_unlock`'s EACCES fallback (line 532), `os.chmod(name, mode, dir_fd=top, follow_symlinks=False)` raises `ValueError("chmod: cannot use dir_fd and follow_symlinks together")` when the entry is a link. The brief names Python 3.13. Checked while planning on this machine's Python 3.12.3: it raises the same `ValueError` there. A still-running agent process gets there by swapping a mode-000 folder for a link after `_unlock`'s `os.stat`. The `except` at line 535 names `OSError`, `NotImplementedError` and `RecursionError`, so the error leaves `_unlock`, then `_remove_work` (line 599 has no guard), then `main`'s `finally`. The engineer gets a traceback, the top-level `.git` stays, and no "Don't run git in it" line prints.

**2. A leftover holds live git directories.** `_hide_git` renames `.git` and `HEAD` at the top only. A repo in `sub/`, a bare-shaped folder below the top, or the renamed `git-left-by-agent-<hex>` given a worktree config, is still a git directory. `rmtree` stops at its first error, so everything it hadn't reached stays. A `cd` into one and `git status` runs a planted `core.fsmonitor` as the engineer. The message's "its .git was renamed so git finds no repo there" is true only at the top.

## The change

All code is in `.claude/skills/sssf/scripts/agy_smoke.py`. No new import.

### 1. `_unlock` never raises

- Line 517, `except (OSError, RecursionError):` becomes `except Exception:`.
- Line 535, `except (OSError, NotImplementedError, RecursionError):` becomes `except Exception:`.
- The `finally` that closes `fd` stays as it is.
- Docstring: "Never raises: any exception ends the walk of that folder where it is." Name the `ValueError` case in a comment beside the `os.chmod` line: that call raises `ValueError` when the entry has become a link.

`Exception`, not `BaseException`: Ctrl-C still stops the script.

### 2. `_remove_work` guards the call

Line 598 to 599 becomes:

```python
    if repo.fd is not None:
        try:
            _unlock(repo.fd)
        except Exception:       # _unlock must not keep the delete, the rename and the message from running
            pass
```

This covers what `_unlock`'s own clauses can't: an `os.close` that fails in its `finally`, or a later edit.

### 3. Lock the leftover

In `_remove_work`'s `except (OSError, RecursionError) as error:` block, inside `if same:`, after `_hide_git`:

```python
            if same:
                still = _hide_git(repo.fd)
                if still:
                    why += f"; {still}"
                try:
                    os.fchmod(repo.fd, 0)
                    why += "; it was locked (mode 000) so nothing in it can be entered"
                except OSError as failed:
                    why += f"; it could not be locked ({failed}), so it can still be entered"
```

- `same` is computed exactly as on `2aa7763` (the descriptor's `fstat` and the path's `lstat` both equal `repo.ident`). Don't change it. When it is False, nothing is renamed and nothing is locked, as today.
- The phrase "its .git was renamed so git finds no repo there" is deleted. Nothing replaces it but the lock sentence.
- The phrases `was locked (mode 000)` and `could not be locked` are fixed: tests match them.
- `_left` is unchanged, so the printed command is still `find <q> -type d -exec chmod u+rwx {} \; && rm -rf <q>`. `find` runs `chmod` on the top folder before it reads it, so the command deletes a mode-000 leftover. Checked while planning: a tree with the top at 000 and a child at 000 was deleted, exit 0.
- `_hide_git` still runs first. It needs no mode on the folder's own bits beyond what `_unlock` gave, and after the lock nothing can be renamed through a path.
- With `repo.fd is None` (a `Work` built by hand), nothing is locked, as nothing is renamed today.

`main` is unchanged: it closes the descriptor after `_remove_work`, and a mode-000 folder keeps its mode after the close. `stuck` still makes the exit code 1 and the holder folder stays.

### 4. Docstrings in `agy_smoke.py`

- Module docstring, the sentence "when something is still left it renames a top-level `.git` and `HEAD` there and prints a line…": add that it then sets the folder to mode 000 through the same descriptor, so nothing in it can be entered, and that the printed command still deletes it.
- `_remove_work`: step (2) says a failure of `_unlock` is ignored; step (4) says `_hide_git`, then `os.fchmod(fd, 0)`, then `_left`, which says whether the lock held.
- `_unlock`: as in step 1 above.

## Docs

`.claude/skills/sssf/references/config.md`:

- Antigravity step 3 (line 1215). After "in a leftover of its own folder it first renames a top-level `.git` and `HEAD` to `git-left-by-agent-<hex>` and `HEAD-left-by-agent-<hex>`", add: it then sets that folder to mode 000 through the descriptor, so a `cd` into it or into anything under it fails, and a git directory below the top (a repo in a subfolder, a bare-shaped folder) can't be entered; the printed command still deletes it, because `find` gives the top `u+rwx` before reading it; when the lock fails the line says so.
- Known limits (line 938), the smoke-test sentences 5066371a added: add that the lock is a mode on a folder the agent's user owns, so a process still running can set it back, and root isn't stopped by it.
- Reinstall (line 939): none for this change. Add nothing unless the sentence there lists runs by id.

`docs/open.md`, row 64:

- Item (12), two corrections to its "Open" list, since this run closes them for the leftover the script made:
  - "a `.git` below the top of a leftover (`src/.git`) is not renamed" becomes: it is not renamed, and since this run the leftover is locked (mode 000) so it can't be entered.
  - "a tree too deep or too wide for the unlock is left": add that it is left locked.
- Add item (13), closed by guard run d7b8a949: (a) a `ValueError` from `os.chmod` with `dir_fd` and `follow_symlinks=False` on an entry swapped for a link left `_unlock`, `_remove_work` and `main`, so no rename happened and no message printed; `_unlock` now catches every `Exception` and `_remove_work` guards the call. (b) Git directories below the top of a leftover stayed live; the script now sets a leftover of its own folder to mode 000 through its descriptor, and the message says so. Open after it, one sentence each: a process still running can set the mode back; a process already inside the folder isn't stopped; root isn't stopped; a folder that isn't the one the run made is not locked.
- Don't re-file the reviewer's four smaller findings (the race in the printed `find -exec chmod`, agent text in the leftover message, `/tmp/.git`, `agy_install`'s reopen by path). The brief says they are filed. See "For the engineer".
- Keep the row's date, 2026-12-13.

`docs/designs/agy-driver.md`, line 79. "a leftover gets its `.git` renamed and a "don't run git here" line with the delete command" becomes: a leftover gets its top-level `.git` renamed, is set to mode 000 so nothing in it can be entered, and gets a "don't run git here" line with the delete command.

Not edited, for the documenter to note: any write-up under `app_docs/` that quotes "its .git was renamed so git finds no repo there" describes old behaviour, as does `specs/5066371a_smoke-work-repo-delete_v2.md`, section 5 step 4; this spec records the change. The repo keeps no CHANGELOG. `.claude/skills/sssf/SKILL.md` and the recipes' help text name none of this and need no change.

## Tests

All in `.claude/skills/sssf/tests/test_agy_smoke.py`. Rules:

- No test calls Google or runs the real binary. Use `.claude/skills/sssf/tests/fixtures/fake_agy.py` through the existing `World`, or call `smoke._remove_work` directly.
- Never run a program named `gh`, stand-in or not.
- If you start a background command, stop it by the pid it printed (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: your own command line holds this plan's text.
- The config comes from `.claude/skills/sssf/templates/sssf.config.yaml`, as `World` already does.
- A test that leaves a folder at mode 0 or 0500 restores the modes before cleanup. `World.close` already calls `restore_modes`. A `tmp_path` test calls `restore_modes(tmp_path)` in a `finally`.
- Every stub (`shutil.rmtree`, `os.chmod`, `os.fchmod`, `_unlock`) goes inside `with monkeypatch.context() as m:` around the call under test, so `restore_modes` and `World.close` get the real functions. `smoke.os` is the `os` module itself, so a stub of `smoke.os.chmod` is global while it is applied.
- Mark each new test `@needs_user`: root ignores modes.
- A planted program is the existing `program` helper (a `#!/bin/sh` script that touches a marker). Each test that plants one asserts the marker doesn't exist.

### New helper

`plant_nested(world, marker)`, returning an `after_a` plant that, in the work folder `root`:

- makes `root / "sub"` and runs `git init -q` there with `env={**os.environ, **GIT_ENV}` (the file's existing constant);
- appends `[core]\n\tfsmonitor = <program(world.base / "fsm.sh", marker)>\n` to `sub/.git/config`.

`status_in(folder)`: `subprocess.run(["git", "-C", str(folder), "status"], env={**os.environ, **GIT_ENV, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": str(folder.parent.parent)}, capture_output=True)`. It passes no `-c core.fsmonitor=false`: the marker program only touches a file, and its absence is the proof.

### New tests

1. **`_unlock`'s `chmod` raises `ValueError`.** Under `tmp_path`: folder `w`, opened with `smoke._DIR`; `w/.git/` holding a file; `w/a/` holding a file, `os.chmod(w/"a", 0o000)`. Inside `monkeypatch.context()`: `shutil.rmtree` is `failing_rmtree`; `os.chmod` is a stub that raises `ValueError("chmod: cannot use dir_fd and follow_symlinks together")` when called with a `dir_fd` keyword and calls the real one otherwise. `smoke._remove_work(smoke.Work(w, ident, fd))` returns True and raises nothing. `capsys` output holds `still at` and `Don't run git in it`. Then `os.chmod(w, 0o700)`; nothing named `.git` at the top (`os.path.lexists`), and exactly one `git-left-by-agent-*`. `finally`: close `fd`, `restore_modes(tmp_path)`. Red on `2aa7763` (the `ValueError` escapes).
2. **`_remove_work` guards `_unlock`.** Same tree without the locked `a`. `smoke._unlock` stubbed to raise `RuntimeError`, `rmtree` stubbed to fail. Same asserts. Red on `2aa7763`.
3. **A leftover with a nested repo is locked.** `after_a(monkeypatch, plant_nested(world, marker))`, `world.scenario(scenarios(skip_hook=True, report=[]))`, `rmtree` stubbed to fail, `smoke.main(repo_args(world)) == 1`. For `left = leftover(world)`:
   - `stat.S_IMODE(os.lstat(left).st_mode) == 0`;
   - `status_in(left / "sub").returncode != 0`;
   - the marker doesn't exist;
   - stdout holds `was locked (mode 000)` and `Don't run git in it`, and does not hold `finds no repo`.
   Red on `2aa7763` (mode 0700, and `git status` exits 0).
4. **The printed command deletes that leftover.** Same setup as test 3. `command = delete_command(shlex.quote(str(left)))` is in stdout; `subprocess.run(["sh", "-c", command], capture_output=True).returncode == 0`; `not os.path.lexists(left)`; the marker doesn't exist. Assert the mode is 0 before running the command, so the test is red on `2aa7763`.
5. **The lock fails and the message says so.** `tmp_path` tree as in test 2 (no `_unlock` stub). Inside the context: `rmtree` stubbed to fail; `os.fchmod` stubbed to raise `PermissionError(1, "Operation not permitted")` when its mode argument is 0 and to call the real one otherwise (`_unlock`'s own `fchmod` passes a mode with 0o700 set). `_remove_work` returns True; output holds `could not be locked` and `Don't run git in it`, and not `was locked`; nothing named `.git` at the top.

### Existing tests to adjust

The lock makes a leftover's top unreadable, so two tests that look inside it would pass or fail for the wrong reason:

- `test_when_the_delete_fails_anyway_nothing_named_dot_git_is_left`: after `left = leftover(world)`, assert `stat.S_IMODE(os.lstat(left).st_mode) == 0` and `git_dir_there(left).returncode != 0`, then `os.chmod(left, 0o700)` and keep every existing assert as it is (`.git` gone, one `git-left-by-agent-*`, the message, `git_dir_there` non-zero again, no marker).
- `test_when_the_delete_fails_other_shapes_of_dot_git_are_hidden_too`: `os.chmod(left, 0o700)` after `left = leftover(world)`, then the existing asserts unchanged.

Change no other existing test. `test_the_printed_command_leaves_a_hard_linked_outside_file_alone` must pass as it is: it runs the printed command on a leftover that is now mode 000. `test_a_folder_moved_away_and_remade_is_not_touched_and_the_message_says_not_to_run_git` must pass as it is: it asserts the modes of a folder the run didn't make are unchanged, which shows that folder is not locked.

## Verification

Run from the repo root. Judge each by its exit status.

1. The touched tests:
   `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_smoke.py tests/test_engineer_recipes.py -q -p no:cacheprovider -m "not pushes and not host_only"`
2. The frozen files equal `2aa7763`'s. This reads the commit with `git show` and compares with `cmp`. It covers every guard module, every script but `agy_smoke.py`, and the shipped config:
   `sh -c 'for f in $(git ls-tree -r --name-only 2aa7763 -- .claude/skills/sssf/templates/adws/adw_modules .claude/skills/sssf/scripts .claude/skills/sssf/templates/sssf.config.yaml | grep -v -e /scripts/agy_smoke.py); do git show "2aa7763:$f" | cmp -s - "$f" || { echo "changed: $f"; exit 1; }; done'`
3. The hub suite: the `uv run` line of check 1 with `pytest tests -q -p no:cacheprovider -m "not pushes and not host_only"`.
4. The chain's tests: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider`.
5. Red first. Before changing the script, write new tests 1 to 4 and see each fail on the current tree. Say in the build report which you saw fail, and which Python ran them.
6. Unchanged renders and `agentsh_install.py` output follow from check 2: `agentsh_guard.py`, `agentsh_sssf.yaml`, `agy_guard.py`, `rules.py`, `sssf_refuse.py`, `sssf_rules.ts`, `agentsh_install.py` and the shipped config are the same bytes. `test_the_policy_is_the_nominal_one_and_the_root_is_the_real_one` shows the smoke policy's text.
7. No temp folder left: after check 1, no `/tmp/sm-*` folder made by this run remains, and `tmp_path` cleanup raised nothing (a mode-000 folder left behind would show as a cleanup warning).

Both commands were run on the planning tree (`35f5035`): check 1 passes 64 tests, and check 2 exits 0. No new dependency.

## Out of scope

Holes this change leaves open. A reviewer should file them as old holes.

- A process still running after the script ends sets the leftover's mode back to 0700. It runs as the folder's owner, and no mode stops the owner's `chmod`. The message is then the only guard.
- A process that already had the leftover, or a folder under it, as its working directory keeps working there.
- Root, or a process with `CAP_DAC_OVERRIDE`, enters a mode-000 folder.
- The lock is on the top folder only. Once the engineer, or a process, gives it `u+x` back, every git directory below is live again. The message says not to run git there and gives the one command that deletes it.
- A folder at the work path that is not the one this run made is neither renamed into nor locked: the script changes nothing it didn't make. It gets the message only.
- When the path no longer names the folder the run made at the moment the delete fails (`same` is False), the folder the descriptor names is not locked either. Unchanged from `2aa7763`.
- `rmtree` raising something other than `OSError` or `RecursionError`, or `_hide_git` raising something other than `OSError`, still escapes `_remove_work`. No way to make either do so is known; the request limits this run to `_unlock`.
- The four findings the brief names as filed: the race in the printed `find -exec chmod` with a process still running, agent text in the leftover message (the `rmtree` error text holds a path an agent named), `/tmp/.git`, and `agy_install`'s reopen by path.
- Everything in the Out of scope of `specs/5066371a_smoke-work-repo-delete_v2.md`, except the two lines this run narrows: a `.git` below the top of a leftover, and a tree too deep or too wide for `_unlock`. Both are still left on disk, and are now behind the lock.

## For the engineer

- Nothing in this plan needs a protected path outside `.claude/skills/sssf/`. `guard_builder`'s `writes` covers `agy_smoke.py` and `test_agy_smoke.py`.
- The brief says the reviewer's four smaller findings are filed in `docs/open.md`. On this branch a search of that file for `exec chmod`, `/tmp/.git` and `agy_install` with "path" found none of them. If they were filed on another branch, nothing is lost. If not, they are listed under "Out of scope" above; the builder is told not to add them, so file them yourself.
- The brief names Python 3.13 for the `ValueError`. It also happens on this machine's 3.12.3 (`os.chmod("lnk", 0o700, dir_fd=fd, follow_symlinks=False)` on a symlink), so the bug is live on the Python the hub runs today.
- If `just agy-smoke` prints "the work repo is still at …", run the command it prints. A `cd` there now fails with "Permission denied" until that command runs, which is the point. Don't `chmod` it by hand and look around.
- No reinstall and no restamp: no policy, config or template module changes.
