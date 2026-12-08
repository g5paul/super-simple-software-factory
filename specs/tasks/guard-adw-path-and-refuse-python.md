# Keep each ADW script's folder off the front of the path, and start the refuse shell on a root-owned Python

Run it with `--worktree` and `--base main`, on the hub's own config. `sssf_refuse.py`, `agent_cc.py`, `scripts/install.py` and the ADW launcher decide what code the guard runs, so this goes through the chain. It is the first two of the three parts left in the `docs/open.md` P1 row that starts "A new file can still stand in for a guard module". The engineer decided both designs on 2026-12-08; the planner settles the details below and says why, and doesn't reopen the choice.

## What's wrong

**1. An ADW script imports what sits beside it.** Every shipped `adws/adw_*.py` starts through `adws/sssf_run.sh`, which ends in `uv run --no-config --no-project --python "$py" "$@"`. Python puts the script's own folder, `adws/`, first on `sys.path`. A new `adws/shlex.py` is imported in place of the real `shlex` by `permissions.py`, in the ADW process itself, and so is a `json.py`, `re.py` or any other module the guard imports, from the standard library or from the script's dependencies. In a project `adws/` is a factory folder no agent may write, but in the hub a builder may add `templates/adws/shlex.py`, and `sssf-update` ships it to every project's `adws/`. The hub-only scripts in the hub's own `adws/` (`adw_guard_change.py` and the others that start with `#!/usr/bin/env -S uv run`) have the same path.

**2. The refuse shell runs on whichever `python3` PATH finds.** Since run 1120fc6e, `sssf_refuse.py` starts with `#!/usr/bin/env -S python3 -I`. `-I` keeps the script's folder, the working folder, `PYTHON*` variables and the user's site-packages off the path, but it still runs the site-packages of the interpreter itself, `.pth` files included. Under `uv run` the `python3` on PATH is uv's cached environment (`~/.cache/uv/environments-v2/...`), outside the repo, so `permissions.enforce` never rolls a write there back. A `.pth` there that sets `json.loads` to return `[]` turns the refuse shell off, under `sandbox: none` without agentsh, on `main` and on the 1120fc6e head alike. The `bypass-reviewer` subagent found it on run 1120fc6e. A user-owned interpreter has a wider form of the same hole: an agent can edit the standard library of a uv-managed Python under `~/.local/share/uv/python/`, since the user owns it.

The hub checked on 2026-12-08: `python3 -I -S` skips a venv's `.pth` files and plain `-I` runs them. `sssf_refuse.py` imports only the standard library (`json`, `os`, `re`, `shlex`, `sys`), so it needs nothing from `site`. The VM launcher in `sandbox_remote.py` already runs the script on a fixed system `python3` (`GUARD_PYTHONS`: `/usr/bin/python3`, then `/usr/local/bin/python3`) with `-I`.

## The change

1. **No ADW script finds a module in its own folder before the standard library and its dependencies.** The engineer chose Python's safe-path behavior (`-P` / `PYTHONSAFEPATH`, which the launcher's 3.11 floor guarantees) plus a short header in each script that adds the script's folder at the end of `sys.path`, so `adw_modules` and sibling scripts still import. Two rules for the planner:
   - Nothing the ADW starts inherits the safe-path setting: not the agents, the refuse shell, verify, quality checks or the repo's own test commands. A project's `python -m pytest` must keep the working folder on its path. If the launcher sets `PYTHONSAFEPATH`, the ADW removes it before it starts anything; if `uv run` can pass `-P` to the interpreter for a PEP 723 script, the planner may use that instead. Say which and why.
   - The header runs before any import that could be shadowed. Check `from __future__ import annotations`, which imports `__future__` at run time, and anything else a script imports above the header.
   Cover every shipped `templates/adws/adw_*.py` and the hub-only scripts in `adws/` that import `adw_modules`. A new script without the header must fail a test.
2. **The refuse shell starts on a root-owned Python, with `-I` and `-S`.** Under `sandbox: none`, the interpreter that runs `sssf_refuse.py` is a system `python3` that the user running the agents can't write: the file it resolves to and the folders above it. It runs with `-I -S` (as `-IS`, one shebang argument, or however the planner starts it). Where there's no such Python, SSSF refuses to start agents with refuse rules under `sandbox: none` and says why, rather than fall back to PATH. The planner decides where the choice is made: `install.py` writing the shebang at install, or `agent_cc` choosing at run time, and says how it squares with `stamp.json`'s `+dirty` check (`differs_from_commit`) and the OpenShell image tag, which hashes `sssf_refuse.py`. `SSSF_NEXT_SHELL_PREFIX` chaining, `local_guard: agentsh` (`agentsh_guard.py` passes the script's path) and every refusal keep working.
3. **The VM launcher doesn't change.** Reuse its list of system Pythons if it fits.
4. **Reword the `sssf_refuse.py` docstring** that says the user's site-packages are never on the path: say what the interpreter choice and `-S` keep out, and what they don't.
5. **Docs:** `cookbooks/install.md` and `references/config.md` say which Python the refuse shell needs and what happens when there's none.

## The bar

- **Red on `main`, green after:** with `adws/shlex.py` (and, separately, `adws/json.py`) beside an ADW script, the script imports the real module, and `permissions` still rolls back a refused write. Show it by starting a script the way the shebang does.
- **Red on `main`, green after:** a test the ADW starts (a stand-in quality or test command) sees no `PYTHONSAFEPATH` and finds modules in its working folder.
- **Red on `main`, green after:** with a `.pth` in the site-packages of the `python3` first on `PATH` that breaks `json.loads`, a command that matches a refuse rule is still refused when the shell is run the way Claude Code runs it (the prefix path, executed directly).
- **Red on `main`, green after:** when the only `python3` is user-owned, agents with refuse rules don't start under `sandbox: none`, with a message that names the fix.
- **Stays green:** every refuse-rule and secret-file test, `SSSF_NEXT_SHELL_PREFIX`, the agentsh guard's tests, the VM launcher's tests, every install and update test, and the launcher's floor and PATH tests.

## Running the tests

From `.claude/skills/sssf`, run `tests/test_rules.py`, the `sssf_refuse`, `agent_cc` and launcher tests, `tests/test_agentsh_guard.py`, `tests/test_sssf_update.py` and the install tests, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify. `tests/test_sssf_update.py` needs `just` and skips in a VM; the hub runs it on the host before the merge.

## Out of scope

- Edits to the unlisted modules the guard imports (`utils`, `sandbox`, `data_types`, `agents.py`). The engineer chose to cut the guard modules' imports down to guard modules in a later run.
- `sssf_rules.ts`, which pi loads by its full path.
- The VM launcher.
