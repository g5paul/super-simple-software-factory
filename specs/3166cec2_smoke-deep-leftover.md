# agy run 3b2, fifth follow-up: a deep leftover the printed command deletes

## Request

Guard run d7b8a949 locked a leftover smoke repo at mode 000. The hub's bypass-reviewer then found one Medium harm in `.claude/skills/sssf/scripts/agy_smoke.py`: a folder chain about 1,100 deep, with a mode-000 folder at the bottom, defeats both `_unlock` and the printed delete command, and running that command unlocks the leftover again. This run fixes that one harm and nothing else. The branch starts at d7b8a949's head, `1252b25`, plus the brief's commit `64db3b7`.

Two parts:

1. `_unlock` walks with its own stack of descriptors instead of recursing.
2. The printed command uses `find`'s `-execdir`, so no path it hands to `chmod` is long.

No new mechanism and no new import.

All paths are from the repo root.

## Read this first: what the planner could and couldn't prove

The planner runs inside agentsh. agentsh refuses any path longer than PATH_MAX: `os.mkdir(name, dir_fd=fd)` failed with `EACCES` 406 folders down a chain of 9-letter names. So a tree over PATH_MAX can't be built by the planner, and can't be built by the builder either. This shapes the tests below.

Proved while planning, on Python 3.12.3 and GNU find 4.9.0, on a chain of 1,100 one-letter folders (deeper than Python's recursion limit, shorter than PATH_MAX), bottom folder at mode 000 with a file in it:

- The iterative `_unlock` under "The change" left all 1,101 folders with `u+rwx` and the same open descriptors as before. It did the same with `RLIMIT_NOFILE` lowered to 64 and two extra folders at every level.
- `shutil.rmtree` then raised `RecursionError`: 3.12's `rmtree` recurses. The hub runs 3.12.3 and has no other Python installed.
- With the top at mode 000 and a nested repo holding a planted `core.fsmonitor` at the top, `PATH=/usr/bin:/bin find <q> -type d -execdir chmod u+rwx {} \; && rm -rf <q>` exited 0, the tree was gone and the planted program never ran.
- The same command exited 0 with `bin:` put first in the caller's `PATH`.
- Without the `PATH=` prefix and with that caller `PATH`, `find` refused ("The relative path 'bin' is included in the PATH environment variable") and exited 1, touching nothing.

Not proved while planning: the `-execdir` form on paths over PATH_MAX. The tests marked `host_only` below prove it, and only outside agentsh.

Under agentsh the 1,100-deep trials were slow: about two minutes to build, unlock and delete one chain. That is why no 1,100-deep test runs under agentsh.

## Files to touch

| File | Change |
|---|---|
| `.claude/skills/sssf/scripts/agy_smoke.py` | `_unlock` rewritten, one new helper beside it, `_left`'s command, three docstrings |
| `.claude/skills/sssf/tests/test_agy_smoke.py` | `restore_modes` rewritten, `delete_command` updated, five helpers, six new tests |
| `.claude/skills/sssf/references/config.md` | Antigravity step 3 (line 1215) and Known limits (line 938) |
| `docs/open.md` | row 64: new item (14), one correction each in items (12) and (13) |

Touch nothing else. Byte for byte as on `1252b25`:

- every file under `.claude/skills/sssf/templates/adws/adw_modules/`;
- every file under `.claude/skills/sssf/scripts/` except `agy_smoke.py`;
- `.claude/skills/sssf/templates/sssf.config.yaml`.

Do not touch `app_docs/`, `specs/`, `adws/`, the root `justfile`, `.claude/skills/sssf/templates/justfile`, `.claude/skills/sssf/tests/conftest.py` or `.claude/skills/sssf/pytest.ini`. In `agy_smoke.py`, do not change `_hide_git`, `_remove_work`'s body, `main`, `Work`, `_sibling` or anything above `_unlock`, apart from the module docstring.

## Threat model

The agent is an `agy` agent in one of the smoke test's four calls. It runs as the engineer's own user, inside agentsh, with the work folder as `${PROJECT_ROOT}`.

What it can do:

- Write anywhere under the work folder except the paths the policy denies by name, and set any mode there.
- Build a chain of folders deeper than Python's recursion limit (about 1,000) and longer than PATH_MAX (4096 bytes), with a mode-000 folder at the bottom. Whether agentsh lets an agent build one is not relied on: the planner's own wrap refused paths over PATH_MAX, but a chain made by `cd` and `mkdir` one level at a time, or a policy that judges differently, may get there. The reviewer built one.
- Put git directories at the top, each with a `config` whose `core.fsmonitor` names a program.
- Make a tree that is deep and wide at once, so that a walk needs many descriptors open.

The smoke script is not a run: it has no git-directory check like `permissions.py`'s. For it, the delete, the lock and the message are the guard.

What this change can't stop at its level, since the agent is the engineer's own user:

- Everything in the threat model of `specs/d7b8a949_smoke-leftover-lock.md` that it couldn't stop: a process still running that sets the mode back, a process already inside the folder, root, an engineer who runs `chmod` by hand and then git.
- A tree that needs more descriptors than the process may open. See "Out of scope".
- An engineer whose `find`, `chmod` or `rm` behaves differently from the ones tested.

## Baseline

`899672a`. Every finding is judged against it, and the review covers 3b2 and all five follow-ups together (`899672a..HEAD`). The scripts don't exist on `899672a`, so each "red before, green after" test here is red on `1252b25`, and every "unchanged" claim compares with `1252b25`.

## Bar

Must do, where `1252b25` does otherwise:

- `_unlock` on a chain 1,100 folders deep with a mode-000 folder at the bottom leaves every folder in it with `u+rwx`.
- On a Python whose `shutil.rmtree` does not recurse (3.13 and later), `_remove_work` on that tree returns False and the folder is gone.
- With `rmtree` stubbed to fail, the printed command, run with `sh -c`, deletes that tree, with a nested repo at the top. It exits 0 and the path no longer exists.

Must never do, against the baseline: no agent file kept where the script can delete it, no agent code run, and no engineer file deleted, overwritten or given a new mode. `_unlock` keeps every property it has on `1252b25`: descriptors only, no link followed, no file chmodded, nothing made, deleted or renamed, never raises, every descriptor it opens is closed and `top` is not. The printed command still changes only folders' modes: no `chmod -R`.

Unchanged from `1252b25`:

- Every policy and the server config render byte for byte. Nothing is reinstalled.
- `agentsh_install.py` prints the same output for the same inputs.
- The d7b8a949 tests still pass: the ValueError stub, the mode-0 lock on a nested `sub/.git`, and the printed command on a shallow leftover.

Stays green: the hub suite with `-m 'not pushes and not host_only'`, and the chain's tests under `adws/tests/`.

## The bug

An agent builds a chain of about 1,100 folders with a mode-000 folder at the bottom, plus nested repos at the top with a planted `core.fsmonitor`.

1. `_unlock` (line 511) calls itself once per level. About 1,000 levels down Python raises `RecursionError`. The `except Exception: continue` at line 537 swallows it, so the bottom folder keeps mode 000.
2. `shutil.rmtree` fails on that folder. `_hide_git` runs and `os.fchmod(fd, 0)` locks the top, as intended.
3. The engineer runs the printed `find <q> -type d -exec chmod u+rwx {} \; && rm -rf <q>`. `find` gives the top `u+rwx`. `-exec` hands `chmod` the full path, so `chmod` fails with "File name too long" on every folder past PATH_MAX. `find` still exits 0. `rm -rf` fails on the locked bottom folder.
4. The leftover is back at mode 700 with live nested repos. `git status` in one runs the planted program.

## The change

All code is in `.claude/skills/sssf/scripts/agy_smoke.py`.

### 1. `_unlock` walks with a stack

Replace `_unlock` (lines 511 to 541) with the two functions below. This is the code the planner ran; keep its behaviour, adjust style freely.

```python
def _open_folder(name: str, parent: int) -> int | None:
    """A descriptor for the real folder `name` in the folder behind `parent`, giving it `u+rwx` first when it
    can't be opened as it is. None when it is a link or a file, or can't be opened. Never raises."""
    try:
        try:
            return os.open(name, _DIR, dir_fd=parent)
        except OSError as error:
            if error.errno != errno.EACCES:     # ENOTDIR and ELOOP: a file or a link
                return None
            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode):
                return None
            # raises ValueError, not OSError, when the entry has become a link
            os.chmod(name, stat.S_IMODE(info.st_mode) | 0o700, dir_fd=parent, follow_symlinks=False)
            return os.open(name, _DIR, dir_fd=parent)
    except Exception:
        return None


def _unlock(top: int) -> None:
    """Give the folder behind `top`, and every real folder under it, `u+rwx`, through descriptors: no link is
    followed, no file is chmodded, nothing is made, deleted or renamed. Walks with its own stack and never calls
    itself, so a chain deeper than Python's recursion limit is walked to the bottom. A folder is closed before
    its last subfolder is entered, so a plain chain holds two descriptors however deep it is. Never raises: an
    exception on one folder ends the walk of that folder. Every descriptor it opens is closed; `top` is not."""
    stack: list = [(top, None)]     # open folders, deepest last, each with the names not yet visited
    try:
        while stack:
            fd, names = stack[-1]
            if names is None:
                try:
                    os.fchmod(fd, stat.S_IMODE(os.fstat(fd).st_mode) | 0o700)
                    names = os.listdir(fd)
                except Exception:
                    names = []
                stack[-1] = (fd, names)
            child = None
            while names and child is None:
                child = _open_folder(names.pop(), fd)
            done = not names
            if done:
                stack.pop()
            if child is not None:
                stack.append((child, None))
            if done and fd != top:
                try:
                    os.close(fd)
                except OSError:
                    pass
    except Exception:
        pass
    finally:
        for fd, _ in stack:
            if fd != top:
                try:
                    os.close(fd)
                except OSError:
                    pass
```

Points the builder must keep:

- The child goes on the stack before its parent is closed. A descriptor is then always either on the stack or already closed, so the `finally` closes whatever an exception leaves.
- `except Exception`, not `BaseException`: Ctrl-C still stops the script, and the `finally` still closes the descriptors.
- The errno handling is the same as on `1252b25`: only `EACCES` leads to the `chmod` fallback; `ENOTDIR`, `ELOOP` and any other error skip the entry.
- `_remove_work` still wraps the call in `try`/`except Exception`. Don't remove that.
- `test_remove_work_guards_the_unlock_call` stubs `smoke._unlock`, so the name and its one-argument signature stay.

### 2. The printed command

In `_left` (line 573), the folder command becomes:

```python
    command = (f"PATH=/usr/bin:/bin find {q} -type d -execdir chmod u+rwx {{}} \\; && rm -rf {q}" if folder
               else f"rm -f {q}")
```

- `-execdir` runs `chmod` from the folder that holds each match and hands it `./<name>`, so no argument is long.
- GNU `find` refuses `-execdir` when `PATH` holds a relative or empty entry. `PATH=/usr/bin:/bin` in front of `find` sets it for `find` and the `chmod` it runs, and for nothing else: `rm` runs under the engineer's own `PATH`, as it does today.
- Still `-type d`, still no `chmod -R`: a file an agent hard-linked in keeps its mode.
- `find` gives each folder `u+rwx` before it reads it, so the mode-000 top and the mode-000 bottom are both opened.
- The `rm -f` form for a non-folder is unchanged. The quoted path still appears exactly twice.

Update `_left`'s docstring: the command changes only folders' modes (`find -type d`, no link followed); `-execdir` hands `chmod` a short name, so a tree with paths over PATH_MAX is deleted too; `PATH` is set because `find` refuses `-execdir` under a `PATH` with a relative entry.

### 3. Module docstring

- Line 25, "(the command still works on a mode-000 folder)" becomes: "(the command works on a mode-000 folder and on a tree with paths longer than PATH_MAX)".
- Lines 21 to 22, "The script first gives every folder in it `u+rwx` through a descriptor of the folder it made, following no link": add "however deep the tree is".

## Docs

`.claude/skills/sssf/references/config.md`:

- Antigravity step 3 (line 1215):
  - After "following no link", add that the walk doesn't recurse, so a chain deeper than Python's recursion limit is unlocked to the bottom.
  - Replace the command `find <path> -type d -exec chmod u+rwx {} \; && rm -rf <path>` with `PATH=/usr/bin:/bin find <path> -type d -execdir chmod u+rwx {} \; && rm -rf <path>`.
  - After "(it changes folders only, so a file an agent hard-linked in from outside keeps its mode)", add: `-execdir` runs `chmod` from each folder's parent with a short name, so a tree with paths over PATH_MAX (4096) is deleted too, and `PATH` is set in the command because `find` refuses `-execdir` when `PATH` holds a relative entry.
  - Keep "the printed command still deletes it, because `find` gives the top `u+rwx` before reading it".
- Known limits (line 938), after the sentence about the lock being a mode: add that a tree both deeper and wider than the process's open-file limit is not fully unlocked by the script (it holds one descriptor for each folder on the way down that still has entries to visit), and is left locked for the printed command; and that the printed command names `/usr/bin` and `/bin`, so on a machine with `find` or `chmod` elsewhere it fails without changing anything.
- Reinstall (line 939): none. Add nothing.

`docs/open.md`, row 64:

- Item (12), "a tree too deep or too wide for the unlock is left" (with d7b8a949's "locked"): change to say that since guard run 3166cec2 depth alone no longer stops the unlock, and what is left is a tree that needs more descriptors than the process may open.
- Item (13): if its "Open after it" list names the printed command or a deep tree, add "see (14)". Otherwise leave it.
- Add item (14), closed by guard run 3166cec2: a chain about 1,100 folders deep with a mode-000 folder at the bottom got past `_unlock`, whose recursion ended in a swallowed `RecursionError`, and past the printed `find -exec chmod`, whose paths over PATH_MAX failed with "File name too long" while `find` exited 0; the command left the locked leftover at mode 700 with its nested repos live. `_unlock` now walks with a stack of descriptors, and the printed command is `PATH=/usr/bin:/bin find <path> -type d -execdir chmod u+rwx {} \; && rm -rf <path>`. Open after it, one sentence each:
  - a tree both deep and wide enough to need more open descriptors than the process's limit is not fully unlocked by the script, and is left locked for the printed command;
  - the command names `/usr/bin:/bin`, and only GNU find 4.9.0 was tested;
  - the tests on paths over PATH_MAX are `host_only`, because agentsh refuses such paths, so a builder under agentsh never runs them;
  - the test of `_remove_work` on the deep tree needs Python 3.13 or later and is skipped on the hub's 3.12.3.
- Don't file the five items the brief lists as filed or to be filed (races with a running process, nested git directories after the mode is restored, agent text in the message, a filesystem that ignores modes, `_sibling` and `scripts/__pycache__`).
- Keep the row's date.

Not edited, for the documenter to note: any write-up under `app_docs/` that quotes `find <path> -type d -exec chmod u+rwx {} \; && rm -rf <path>`, or says `_unlock` recurses, describes old behaviour. So do `specs/d7b8a949_smoke-leftover-lock.md` ("`_left` is unchanged, so the printed command is still…") and `specs/5066371a_smoke-work-repo-delete_v2.md`; this spec records the change. `docs/designs/agy-driver.md` line 79 says only "the delete command" and stays true. `docs/sssf.md` line 96 describes `host_only` in general and stays true. The repo keeps no CHANGELOG. `.claude/skills/sssf/SKILL.md` and the recipes' help text name none of this.

## Tests

All in `.claude/skills/sssf/tests/test_agy_smoke.py`. Rules:

- No test calls Google or runs the real binary. Call `smoke._unlock` and `smoke._remove_work` directly on trees under `tmp_path`.
- Never run a program named `gh`, stand-in or not.
- If you start a background command, stop it by the pid it printed (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: your own command line holds this plan's text.
- Every stub goes inside `with monkeypatch_context() as m:` around the call under test, so the cleanup gets the real functions.
- Mark each new test `@needs_user`: root ignores modes.
- A test of a tree over PATH_MAX is marked `@pytest.mark.host_only`, with this comment: agentsh refuses a path longer than PATH_MAX (`mkdir` through a descriptor fails with EACCES about 400 folders down), and a 1,100-deep tree takes minutes under it. The marker is already registered in `.claude/skills/sssf/tests/conftest.py`; don't edit that file. Don't add a runtime `pytest.skip` for a tree that can't be built: a guard test that skips itself proves nothing.
- You run under agentsh, so you can't run the `host_only` tests. Don't try to build a tree over PATH_MAX by hand either. Write those tests carefully from the in-wrap ones, which share their helpers. SSSF's verify step runs them outside agentsh.

### Helpers

- **`restore_modes(folder)`, rewritten.** Same name and signature, used by `World.close` and every `finally`. It gives every real folder under `folder`, itself included, mode 0700, following no link. It must work past PATH_MAX and past Python's recursion limit, so it walks through descriptors with its own list of open folders and never calls itself: `lstat` the top by path, `chmod` it, open it with `O_RDONLY | O_DIRECTORY | O_NOFOLLOW`; then for each open folder, for each name: `os.stat(name, dir_fd=fd, follow_symlinks=False)`, skip a non-folder, `os.chmod(name, 0o700, dir_fd=fd, follow_symlinks=False)`, open it with `dir_fd=fd`, add it to the list; close each folder once its names are read. Every `OSError` and `ValueError` skips that entry. Write it out in the test file. It must not call `smoke._unlock`: a broken `_unlock` must not also break the cleanup.
- **`deep_chain(top_fd, depth, name)`.** Makes `depth` folders named `name`, each inside the last, with `os.mkdir(name, 0o700, dir_fd=fd)` and `os.open(name, smoke._DIR, dir_fd=fd)`, closing each parent as it goes (never `top_fd`). In the bottom folder it makes `f.txt` with mode 0600 through the descriptor, then `os.fchmod(bottom, 0)` and closes it. No full path is ever built.
- **`chain_modes(top_fd, name)`.** Returns the list of modes down the chain, top first, without recursion: `fstat` the top, then repeat `os.stat(name, dir_fd=fd, follow_symlinks=False)`, record the mode, open the child with `dir_fd=fd`, close the parent. Stops at `FileNotFoundError`, or when a child can't be opened (its mode is already recorded). Never closes `top_fd`.
- **`remove_deep(tree)`.** For `finally` blocks: `restore_modes(tree)` when it still exists, then `subprocess.run(["rm", "-rf", "--", str(tree)])`, then `assert not os.path.lexists(tree)`. pytest's own cleanup of `tmp_path` uses `shutil.rmtree`, which recurses on 3.12, so a deep tree must be gone before the test returns.
- **`printed_command(out)`.** `out.split("Delete it with: ", 1)[1].strip()`. The tests run what the script printed, not what the test file thinks it prints.
- **`delete_command(q)`, updated** to `f"PATH=/usr/bin:/bin find {q} -type d -execdir chmod u+rwx {{}} \\; && rm -rf {q}"`. The four existing tests that use it then check the new form, on shallow leftovers, under agentsh.
- Constants: `DEEP = 1100`, `LONG = "d" * 9` (1,100 ten-byte steps is 11,000 bytes, over PATH_MAX).

### New tests

1. **`_unlock` does not recurse** (runs under agentsh). `w` under `tmp_path`, opened with `smoke._DIR`; `deep_chain(fd, 150, "d")`. Lower the recursion limit around the call only: `limit = sys.getrecursionlimit()`, then in a `try`: `sys.setrecursionlimit(len(inspect.stack(0)) + 50)`, `smoke._unlock(fd)`, and in its `finally` `sys.setrecursionlimit(limit)`. Then:
   - `chain_modes(fd, "d")` has 151 entries and every one has `0o700` set;
   - the bottom `f.txt`, reached by path (it is about 300 bytes long), still has mode 0600;
   - where `/proc/self/fd` exists, the set of open descriptors is the same before and after the call, and `os.fstat(fd)` still works.
   `finally`: close `fd`, `remove_deep(w)`. Red on `1252b25`: the recursion ends about 50 levels down and the bottom stays at mode 000. Needs `import inspect`.
2. **`_unlock` keeps its descriptors on a tree that branches** (runs under agentsh). `w` holding `a`, `b`, `c`, each holding `x` and `y` with a file in each; `a` at 000, `b/x` at 000, `c` at 0500. After `smoke._unlock(fd)`: every folder has `0o700` set, every file's mode is as made, the open descriptors are the same as before (skip that assert where `/proc/self/fd` is missing), and `os.fstat(fd)` works. Green on `1252b25` too: it holds the properties the rewrite must keep.
3. **`_unlock` reaches the bottom of a chain 1,100 deep** (`host_only`). `deep_chain(fd, DEEP, LONG)`, `smoke._unlock(fd)`, `chain_modes(fd, LONG)` has 1,101 entries, all with `0o700` set. `finally`: close `fd`, `remove_deep(w)`. Red on `1252b25`.
4. **`_remove_work` deletes that tree** (`host_only`, and `@pytest.mark.skipif(sys.version_info < (3, 13), reason="shutil.rmtree recurses before Python 3.13")`). Same tree. `smoke._remove_work(smoke.Work(w, ident, fd))` is False and `not os.path.lexists(w)`. `finally`: close `fd`, `remove_deep(w)`. Red on `1252b25` under 3.13.
5. **The printed command deletes a deep leftover** (`host_only`). Same tree, plus a nested repo at the top: `plant_nested(SimpleNamespace(base=tmp_path), marker)(w)` makes `w/sub` with a planted `core.fsmonitor` (the helper reads only `.base`). Inside `monkeypatch_context()`: `smoke.shutil.rmtree` is `failing_rmtree`, and `smoke._unlock` is `lambda top: None`, so the bottom folder is still at mode 000 when the command runs. Then:
   - `smoke._remove_work(repo)` is True;
   - `command = printed_command(capsys.readouterr().out)` equals `delete_command(shlex.quote(str(w)))`;
   - `stat.S_IMODE(os.lstat(w).st_mode) == 0`;
   - `subprocess.run(["sh", "-c", command], capture_output=True).returncode == 0`;
   - `not os.path.lexists(w)`, and the marker doesn't exist.
   `finally`: close `fd`, `remove_deep(w)`. On `1252b25` the printed command exits non-zero and the path remains. To see that red, compare `command` with `delete_command` after running it, not before.
6. **The printed command works when the caller's `PATH` holds a relative entry** (runs under agentsh). `small_tree(tmp_path, locked=True)`, `rmtree` stubbed to fail, `_remove_work` is True. Run `printed_command(out)` with `sh -c` and `env={**os.environ, "PATH": "bin:" + os.environ["PATH"]}`: exit 0 and `w` is gone. `finally`: close `fd`, `restore_modes(tmp_path)`. This guards the `PATH=` prefix: without it GNU `find` exits 1. It is not red on `1252b25`, whose `-exec` form never checked `PATH`.

### Existing tests

Change none but through the two helpers above. These must pass as they are:

- `test_unlock_survives_a_chmod_that_raises_value_error`: its stub raises on any `os.chmod` with `dir_fd`, which `_open_folder` now makes and catches.
- `test_remove_work_guards_the_unlock_call`, `test_a_leftover_with_a_nested_repo_is_locked`, `test_a_failed_lock_is_said_so`.
- `test_the_printed_command_deletes_the_locked_leftover` and `test_the_printed_command_leaves_a_hard_linked_outside_file_alone`: they run the new command on a shallow mode-000 leftover.
- `test_remove_work_deletes_a_tree_whatever_its_modes`, `test_unlock_follows_no_link`, `test_the_descriptor_is_closed`, `test_the_message_quotes_the_path`.

## Verification

Run from the repo root. Judge each by its exit status.

1. The touched tests, as an agent under agentsh runs them:
   `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_smoke.py tests/test_engineer_recipes.py -q -p no:cacheprovider -m "not pushes and not host_only"`
2. The frozen files equal `1252b25`'s. This reads the commit with `git show` and compares with `cmp`. It covers every guard module, every script but `agy_smoke.py`, and the shipped config:
   `sh -c 'for f in $(git ls-tree -r --name-only 1252b25 -- .claude/skills/sssf/templates/adws/adw_modules .claude/skills/sssf/scripts .claude/skills/sssf/templates/sssf.config.yaml | grep -v -e /scripts/agy_smoke.py); do git show "1252b25:$f" | cmp -s - "$f" || { echo "changed: $f"; exit 1; }; done'`
3. The hub suite: the `uv run` line of check 1 with `pytest tests -q -p no:cacheprovider -m "not pushes and not host_only"`.
4. The chain's tests: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider`.
5. Red first. Before changing the script, write new test 1 and see it fail on the current tree. Say in the build report that you saw it fail and which Python ran it. Say also that tests 3, 4 and 5 were not run by you, and why.
6. The `host_only` tests 3, 4 and 5 run in SSSF's verify step, outside agentsh, with no `-m`. That result is the one that counts for the bar's three items. Test 4 is skipped there on Python 3.12.3.
7. Unchanged renders and `agentsh_install.py` output follow from check 2: the files that produce them are the same bytes.
8. No temp folder left: after check 1, `tmp_path` cleanup raised nothing, and no deep tree remains under pytest's temp root.

Run while planning, on `64db3b7`: check 2 exits 0, and check 1's command collects 64 tests. No new dependency. The printed command needs `find`, `chmod` and `rm` in `/usr/bin` or `/bin`, which the old command needed on `PATH`.

## Out of scope

Holes this change leaves open. A reviewer should file them as old holes.

- A tree that needs more open descriptors than the process's limit. `_unlock` holds one descriptor for each folder on the way down that still has names to visit. A chain with one folder per level holds two. A chain where every level has several folders can hold one per level, and past the limit (often 1,024) `os.open` fails with `EMFILE` and those folders are skipped. `1252b25` held one per level too, and stopped at about 1,000 levels whatever the limit. The leftover is locked and the printed command deletes it.
- On Python 3.12, `shutil.rmtree` itself recurses, so a tree over about 1,000 deep is unlocked but not deleted by the script. It is locked and left for the printed command.
- The printed command names `/usr/bin:/bin`. On a machine with `find` or `chmod` elsewhere, it fails with "not found" and changes nothing. Only GNU find 4.9.0 was tested; BSD `find` has `-execdir` but hands `chmod` the bare name.
- `find` exits 0 when a `chmod` it ran failed. `rm -rf` then fails and the command exits non-zero, with the top folder left at `u+rwx`. The message still says not to run git there.
- The five items the brief names as filed or to be filed: races with an agent process still running (it can swap a folder for a link between `find`'s test and `chmod`), nested git directories once the top's mode is restored by other means, agent text in the leftover message, a filesystem that ignores Unix modes, and `agy_smoke._sibling` loading sibling scripts through `scripts/__pycache__`.
- Everything in the Out of scope of `specs/d7b8a949_smoke-leftover-lock.md`, except its two lines this run narrows: a tree too deep for `_unlock`, and the printed command on a deep leftover.

## For the engineer

- Nothing in this plan needs a protected path outside `.claude/skills/sssf/`. `guard_builder`'s `writes` covers `agy_smoke.py` and `test_agy_smoke.py`.
- **agentsh refuses paths over PATH_MAX**, so neither the planner nor the builder can build the tree the bar describes. The three tests that do are `host_only`. They are written blind by the builder and first run in verify. If verify runs under agentsh on your setup, they will fail there with `PermissionError` from `mkdir`; run them on the host: `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_smoke.py -q -p no:cacheprovider -k "deep"`.
- **The `-execdir` form was not run on paths over PATH_MAX while planning.** It was run on a 1,100-deep tree under PATH_MAX, with the top and the bottom at mode 000 and a planted nested repo, and it deleted it. Test 5 is the proof over PATH_MAX.
- **Bar item 2 can't run on the hub.** The hub's only Python is 3.12.3, whose `rmtree` recurses, so test 4 is skipped. To see it run: `uv run --python 3.13 …` with the same arguments, which makes uv download 3.13. The reviewer saw the same result by hand on 3.13.10.
- That agentsh blocks paths over PATH_MAX also means an agent may not be able to build this tree through agentsh at all. The planner did not rely on that, and did not test what an `agy` agent's own policy allows.
- If `just agy-smoke` prints "the work repo is still at …", run the command it prints, as before. It now starts with `PATH=/usr/bin:/bin`.
- No reinstall and no restamp: no policy, config or template module changes.
