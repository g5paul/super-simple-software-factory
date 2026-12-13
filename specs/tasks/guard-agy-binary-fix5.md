# agy run 3b2, fifth follow-up: a deep leftover the printed command deletes

Guard run d7b8a949 passed the chain. The hub's bypass-reviewer then found one Medium harm in `agy_smoke.py`'s leftover handling that undoes what that run was for. This run fixes that one harm and nothing else. The branch starts at d7b8a949's head (1252b25). Review against `899672a`, so the review covers 3b2 and all five follow-ups.

Read first:
- `specs/d7b8a949_*.md`, the last spec
- `_unlock`, `_left` and `_remove_work` in `.claude/skills/sssf/scripts/agy_smoke.py`

The engineer's goal is the Google roster running soon. These are filed or will be filed in `docs/open.md`, and are out of scope here:
- races with an agent process still running
- nested git directories once a process or the engineer restores the top's mode by other means
- agent text in the leftover message
- a filesystem that ignores Unix modes, where the lock does nothing
- `agy_smoke._sibling` loading sibling scripts through `scripts/__pycache__`

Keep the fix to the item below. Don't add a new mechanism.

## The change

**A deep leftover is deleted, by the script or by the command it prints.**

- **The bug:** an agent builds a chain of about 1,100 folders with a mode-000 folder at the bottom, plus nested repos at the top with a planted `core.fsmonitor`. `_unlock` recurses, so its `except Exception: continue` swallows the RecursionError about 1,000 levels down and the bottom folder keeps mode 000. `rmtree` fails, `_hide_git` runs, and `os.fchmod(fd, 0)` locks the top, as intended. The engineer then runs the printed `find <q> -type d -exec chmod u+rwx {} \; && rm -rf <q>`. `find` gives the top `u+rwx`, `chmod` fails with "File name too long" on every path over PATH_MAX (4096), `find` still exits 0, and `rm -rf` fails on the locked folder. The leftover is back at mode 700 with live nested repos, and `git status` in one runs the planted program. The bypass-reviewer reproduced this on Python 3.13.10 and 3.12.3 with GNU find 4.9.0.
- **The fix, part 1:** `_unlock` walks iteratively, with an explicit stack of descriptors and no recursion. It keeps every property it has now: descriptors only, no link followed, no file chmodded, nothing made, deleted or renamed, never raises, every descriptor it opens is closed and `top` is not. The reviewer tried this on a copy: `_remove_work` then deleted the same 1,100-deep locked tree on 3.13.10.
- **The fix, part 2:** the printed command deletes a leftover whose paths exceed PATH_MAX, including a mode-000 folder at the bottom. One form that keeps each path short is `find`'s `-execdir`. `-execdir` refuses to run when PATH holds a relative entry, so set PATH in the command if you use it. Pick a form and prove it with the bar's test. Still change only folders' modes, never a file's: a `chmod -R` would change a file an agent hard-linked in.
- **Docs:** fix the module docstring line ("the command still works on a mode-000 folder") and `references/config.md`'s Antigravity step 3 so they say what the code now does.

Keep every policy, the server config, every guard module, and every script but `agy_smoke.py` byte for byte as on 1252b25.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py` or call the functions directly.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.
- **A test that leaves folders at mode 0 or 0500** restores their modes before `tmp_path` cleanup, with a walk that works past PATH_MAX and past Python's recursion limit.
- **Keep the deep-tree tests fast:** build the chain through descriptors (`os.mkdir(name, dir_fd=...)`), not by full paths.

## The bar

**Red on 1252b25 and green after:**
- `_unlock` on a chain 1,100 folders deep with a mode-000 folder at the bottom leaves every folder in it with `u+rwx`.
- On a Python whose `shutil.rmtree` does not recurse, `_remove_work` on that tree returns False and the folder is gone.
- With `rmtree` stubbed to fail, the printed command, run with `sh -c`, deletes that tree, with a nested repo at the top. It exits 0 and the path no longer exists.

**Unchanged:**
- Every policy and the server config render byte for byte as on 1252b25.
- `agentsh_install.py` prints the same output for the same inputs.
- The d7b8a949 tests still pass: the ValueError stub, the mode-0 lock on a nested `sub/.git`, and the printed command on a shallow leftover.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.
