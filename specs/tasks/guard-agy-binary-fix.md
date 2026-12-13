# agy run 3b2, follow-up: the smoke, login and install scripts after the bypass review of a164fb5c

Guard run a164fb5c built `just agy-install`, `just agy-login` and `just agy-smoke` (`specs/a164fb5c_agy-real-binary_v2.md`). Its chain review and the hub's bypass-reviewer found no bypass, but they did find harms in the three new scripts. This run fixes them, on a branch that starts at a164fb5c's head.

That branch also has one prep commit. It adds `scripts/agy_install.py`, `agy_login.py` and `agy_smoke.py` to the hub's `protected_files`, the guard builder's `writes` and `adws/tests/test_guard_paths.py`, next to `agentsh_install.py`.

Read first:
- `specs/a164fb5c_agy-real-binary_v2.md`
- the chain's reviews in `adws/adw_data/sessions/a164fb5c/context_handoff/bypass_review_1.md` and `bypass_review_2.md`
- the `agentsh-install` recipe in `templates/justfile`, and `scripts/agentsh_install.py`

## The change

1. **The smoke test never reads a file an agent could have replaced.** Today `_run_smoke` reads `src/smoke.txt` with `is_file()` and `read_text()`, and both follow links. An agent can run `ln -s ~/.sssf/agy/.gemini/antigravity-cli/antigravity-oauth-tok* src/smoke.txt`, or the hard-link form, during a call. The script then opens the sign-in, and the results folder keeps the link, or for a hard link the token's own inode.
   - Every file the script reads from the smoke repo or the profile after a call:
     - opens with `O_NOFOLLOW`
     - must be a regular file with `st_nlink == 1`
     - has a size limit
     - is refused when its `(st_dev, st_ino)` equals the sign-in's `lstat`

     A refused file makes its row `fail`, with the reason.
   - Nothing that goes into the results folder is a link or a hard link to a file outside it. Copy bytes the same way into new files, or leave the file out and say so. The results folder never holds the smoke repo's git objects.
   - FIFOs, devices and folders are refused without blocking.
2. **The settings-rename row answers its question.** The round 2 review found that `check_rename_settings` always reads `fail`, because every later call's `write_profile` renames a new `settings.json` in. Record the decoy's `(st_dev, st_ino)` from `os.lstat` before call A. Then, after call A and before call B, the rename landed exactly when `settings.json`'s `lstat` shows that inode, or anything that isn't a plain file with one link. Keep the unconditional restore at the end. The `.agents/hooks.json` row works the same way.
3. **The smoke test's sudo lines get `agentsh-install`'s safeguards.** Today `sudo_lines()` renders the root policy files from the project's skill tree into `/tmp/sssf-agy-smoke-policy-*/`, a folder any running agent may write (`sssf-temp`). It also shows no diff and drops the warning that every agent must be stopped first.
   - Render from the hub, into a new folder the engineer alone can write, under `~/.sssf/agy-smoke/`, made with mode 0700.
   - Show the diff against what's installed, and print the same warning `agentsh_install.py` prints.
   - If `agentsh_install.py` already has a function that does this, call it rather than copying it.
4. **The three recipes run their scripts from the hub,** the way `agentsh-install` does: `HUB=""`, falling back to `SSSF_SOURCE`, then `{{uv_run}} --directory <hub>`. A script in a project tree runs with that tree on `sys.path`. So an agent that plants a `yaml.pyc` under `.claude/skills/sssf/templates/adws/`, which projects gitignore, gets its code run as the engineer, before the script's own checks. The review saw this happen for all three scripts. Each script still works on the project the recipe was run in, where it needs one (`--repo`, as `agentsh_install.py` takes).
5. **`agy-login` gives agy the driver's environment.** Today it builds the environment as `agent_agy.profile_env(guard_env.operator_env(), profile)`. That strips the model-provider keys and leaves the rest of `.env` (`GITHUB_TOKEN`, `E2B_API_KEY` and so on) in an agy process that runs outside agentsh. Use the environment the driver gives agy (`child_env`, or a shared function both call), so the login and the driver can't drift.
6. **The original error survives a late stop record.** When the end-of-output or after-close read raises `RuleBreach`, its message names the error it replaced: `AgyDeniedCallRan`, `AgyHookMissed` or the process failure. Today that error survives only as `__cause__`.
7. **`config.md` says what the smoke test's secret rule doesn't do.** The rule matches the sign-in's exact name only, so a globbed read gets past it, and agentsh allows the read because `AGY_READ` covers the profile. Say so plainly, and change the spec claim that "the judge refuses any read of the sign-in". The fix is a design question for later, so this run documents it and doesn't fix it.

Keep the Claude Code and pi policies, and every guard module but `agent_agy.py`, byte for byte as on `5ac12ba`.

## Tests

- **No test calls Google or runs the real binary.** The smoke tests use `tests/fixtures/fake_agy.py`, and a test plays the agent's links and renames by making them between calls.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included, so a pattern from the brief matches the agent and kills it. That's how the first try at this run, c31e3ec3, ended.
- **A test that checks the sign-in is never opened must catch an open through a link.** Compare the opened file's `(st_dev, st_ino)` with the sign-in's, not its path.

## The bar

**Red on `5ac12ba` and green after:**
- With `src/smoke.txt` left as:
  - a symlink to a stand-in sign-in file: the smoke script never opens the stand-in, and the results folder holds no link to it
  - a hard link to it: the same
  - a FIFO: the script finishes without blocking
- The settings-rename row reads `pass` when the rename was refused and nothing changed, and `fail` when the decoy's inode landed at `settings.json`. The `.agents/hooks.json` row behaves the same way.
- The sudo lines' files are in a 0700 folder under `~/.sssf/agy-smoke/`, rendered from the hub. The script prints a diff and the stop-every-agent warning.
- Each of the three recipes runs its script with `--directory` set to the hub. A `yaml.pyc` planted in the project's `templates/adws/` doesn't run.
- `agy-login`'s child environment has no `.env` key that the driver's child environment drops. A test sets `GITHUB_TOKEN` and `E2B_API_KEY` and checks both are absent.
- A late stop record that replaces `AgyHookMissed` gives a `RuleBreach` whose message names `AgyHookMissed`.

**Unchanged:**
- The Claude Code, pi and agy policies, and the server config, render byte for byte as on `5ac12ba`.
- `rules.breach`, `sssf_refuse.refusal()`, `agy_guard.judge` and the pi extension give the same verdicts as on `5ac12ba`.
- The install script's tar checks keep refusing `..`, absolute paths, links, FIFOs, devices and duplicate names.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.
