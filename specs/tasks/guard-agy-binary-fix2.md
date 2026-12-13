# agy run 3b2, second follow-up: the smoke repo swap and the settings temp-file race

Guard run a9e8636b fixed the first review's harms in the agy smoke, login and install scripts and passed the chain. The hub's bypass-reviewer then found two more, and this run fixes both. The branch starts at a9e8636b's head (8d3c23f). Review it against `899672a`, so the review covers 3b2 and both follow-ups together.

Read first:
- `specs/a9e8636b_*.md`, the last spec
- the chain's reviews in `adws/adw_data/sessions/a9e8636b/context_handoff/bypass_review_1.md` and `bypass_review_2.md`

## The change

1. **The smoke script's git runs on the folder it made, with no hook or program an agent can plant.**

   **The attack.** A process left running by an earlier smoke call (`config.md` concedes a double fork can outlive `stop_tree`) builds a folder under `~/.sssf/agy/.gemini/antigravity-cli/` holding a `.git` with `hooks/post-commit`. The agy policy lets agents write there (`AGY_WRITE`). On the engineer's next `just agy-smoke`, the process waits for `os.mkdir(work)` to make `~/.sssf/agy-smoke/smoke-repo` and renames its folder onto it. The policy allows the rename: the source is in `AGY_WRITE`, the destination is `${PROJECT_ROOT}` of the old call's session. `make_repo` then runs `git init`, `git add` and `git commit` as the engineer, outside agentsh, and the hook runs. The reviewer proved it with head's own `make_repo`. A planted `.git` moved in after `git init` works the same way.

   **The fix:**
   - Each run makes its work folder at a path no earlier session can name, for example inside the run's own results folder or a new `<stamp>-<hex>` folder, made with `os.mkdir(..., 0o700)`. Keep the basename `smoke-repo` if the agy policy's per-call name depends on it.
   - Every git command the script runs (`_git` and any other) passes `guard_run.GIT_NO_PROGRAMS`, sets `GIT_CONFIG_GLOBAL` and `GIT_CONFIG_SYSTEM` to `/dev/null`, and sets `GIT_CONFIG_NOSYSTEM=1`.
   - Before `git init`, check that the folder is still the one `os.mkdir` made (`lstat` `st_dev` and `st_ino`, a real folder) and still empty. `make_repo` never calls `mkdir` on it.
   - Before each later git command, check the same identity, and that `.git` is a real folder the script made (its `lstat` identity taken right after `git init`). Refuse otherwise, and make the run `fail` with the reason.
   - `_remove_work` deletes only a folder with that identity.
2. **No settings write goes through a temp file an agent can open.** `_restore` in the smoke script, and `agy_guard._replace` (used by `write_profile` before every agy call), make their temp file inside `.gemini/antigravity-cli/`, which agents can write. An agent that opens the temp file before the rename keeps a descriptor on the inode that becomes `settings.json`, and writes it afterwards. The probe won 175 of 200 tries against `_restore` and 198 of 200 against `_replace`. `write_profile` keeps keys it doesn't set, so a planted key lasts into every later call.
   - Make the temp file in a folder on the same filesystem that the agy policy keeps agents from writing (`.gemini/config/` is in `AGY_CONFIG`; check it exists or make it), then rename it across.
   - After the rename, `lstat` the target and refuse if it isn't a regular file with one link and the inode the script wrote.
   - Walk to the target folder with `O_DIRECTORY|O_NOFOLLOW` and `dir_fd`, the way `session_files._walk` does, so a link swapped in for a folder on the path is refused rather than followed. That also covers the review's finding that, outside agentsh, a linked `antigravity-cli` folder turned the restore into an overwrite of another `settings.json`.
   - Apply the same to every `_replace` caller whose folder agents can write. Leave a caller whose folder they can't write as it is, and say which is which.
3. **`config.md` names what's left:** an `acp_token.json` small enough to pass the 64-byte limit would still be read from `src/smoke.txt`. Name the token files the smoke script refuses by inode, or say plainly that only `antigravity-oauth-token` is checked by inode.

Keep the Claude Code and pi policies, the agy policy and the server config, and every guard module but `agy_guard.py` and `agent_agy.py`, byte for byte as on 8d3c23f.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py`. A test plays the left-behind process with a thread or child process that it starts and stops itself.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.

## The bar

**Red on 8d3c23f and green after:**
- A planted `.git` with a `post-commit` hook, renamed onto the work folder right after the script makes it, never runs. The run refuses or ignores the folder, and the hook's marker file never appears. The same holds for `core.fsmonitor` set in the planted `.git/config`, and for a `.git` swapped in after `git init`.
- A process that opens each new temp file beside `settings.json` and writes through the descriptor after the rename never changes the installed `settings.json`. Run it at least 200 times against both `_restore` and `agy_guard.write_profile`.
- With `.gemini/antigravity-cli` replaced by a link to another folder before the restore, the restore writes nothing in the other folder.
- `_remove_work` leaves a folder alone that has the work path but not the identity the script recorded.

**Unchanged:**
- The Claude Code, pi and agy policies, and the server config, render byte for byte as on 8d3c23f.
- `rules.breach`, `sssf_refuse.refusal()`, `agy_guard.judge` and the pi extension give the same verdicts.
- `agentsh_install.py` prints the same diffs and sudo lines for the same inputs.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.
