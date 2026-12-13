# agy run 3b2, fourth follow-up: a leftover nobody can cd into

Guard run 5066371a passed the chain. The hub's bypass-reviewer then found two harms in `agy_smoke.py`'s leftover handling that undo what that run was for. This run fixes those two and nothing else. The branch starts at 5066371a's head (2aa7763). Review against `899672a`, so the review covers 3b2 and all four follow-ups.

Read first:
- `specs/5066371a_*.md`, the last spec
- `_unlock`, `_hide_git`, `_left` and `_remove_work` in `.claude/skills/sssf/scripts/agy_smoke.py`

The engineer's goal is the Google roster running soon. The reviewer's smaller findings are filed in `docs/open.md` and are out of scope here:
- the race in the printed `find -exec chmod` with a process still running
- agent text in the leftover message
- `/tmp/.git`
- `agy_install`'s reopen by path

Keep the fix to the two items below. Don't add a new mechanism.

## The change

1. **A crash in `_unlock` never skips the rename and the message.**
   - **The bug:** in `_unlock`'s EACCES fallback, `os.chmod(name, ..., dir_fd=top, follow_symlinks=False)` raises `ValueError("chmod: cannot use dir_fd and follow_symlinks together")` on Python 3.13 when the entry has become a link. A still-running agent process can arrange that by swapping a folder for a link. `_unlock` catches only `OSError`, `NotImplementedError` and `RecursionError`, so the error escapes `_remove_work` and `main`'s `finally`. The engineer gets a traceback, the top-level `.git` stays, and no "Don't run git in it" line prints.
   - **The fix:** `_unlock` never raises. Catch `ValueError` with the others, or catch `Exception`. Also guard the `_unlock` call in `_remove_work`, so `rmtree`, the rename and the message run whatever `_unlock` does.
2. **A leftover folder is locked, so a `cd` into it or anything under it fails.**
   - **The bug:** a folder chain deeper than `_unlock`'s recursion, plus nested repos (a `git init` repo in a subfolder, a bare-shaped folder with `HEAD`, `objects/`, `refs/` and a `config`, or the renamed `git-left-by-agent-<hex>` with a worktree config) leaves live git directories below the top. `rmtree` stops at its first error. A `cd` into one and `git status` runs a planted `core.fsmonitor` as the engineer.
   - **The fix:** after a failed delete, and after `_hide_git`, run `os.fchmod(repo.fd, 0)` on the folder the script made, through the descriptor, only when its identity matched. The printed `find … -exec chmod u+rwx {} \; && rm -rf …` still deletes it, because `find` chmods the top before reading it. The bypass-reviewer checked that.
   - **The message:** drop "its .git was renamed so git finds no repo there", which is true only at the top. Say instead that the folder was locked (mode 000) so nothing in it can be entered, and keep the delete command. When the `fchmod` fails, say so in the message.

Keep every policy, the server config, every guard module, and every script but `agy_smoke.py` byte for byte as on 2aa7763.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py` or call the functions directly.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.
- **A test that leaves folders at mode 0 or 0500** restores their modes before `tmp_path` cleanup.

## The bar

**Red on 2aa7763 and green after:**
- With `os.chmod` stubbed to raise `ValueError` in `_unlock`'s fallback, and `rmtree` failing, `_remove_work` returns True, prints the leftover message, and renames the top-level `.git`. No exception escapes.
- After a failed delete of a folder holding a nested repo (`sub/.git`), the leftover folder's mode is 0. A child `git -C <leftover>/sub status` fails to enter it, run with `GIT_CONFIG_GLOBAL=/dev/null`.
- Running the printed command deletes that leftover.

**Unchanged:**
- Every policy and the server config render byte for byte as on 2aa7763.
- `agentsh_install.py` prints the same output for the same inputs.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.
