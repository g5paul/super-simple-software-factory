# Start the refuse shell isolated on this machine, and stamp the commit an update shipped

Run it with `--worktree` and `--base main`, on the hub's own config. `sssf_refuse.py` and `scripts/install.py` are guard code, so this goes through the chain. It's the open route in the `docs/open.md` row that starts "A new file can still stand in for a guard module", for the refuse shell only, plus a stale label the last run left in `install.py`.

## What's wrong

**1. The refuse shell imports what sits beside it.** Under `sandbox: none`, `agent_cc._with_refusals` sets `CLAUDE_CODE_SHELL_PREFIX` to the path of `adw_modules/sssf_refuse.py`, and Claude Code runs it through its shebang, `#!/usr/bin/env python3`. Python then puts the script's own folder first on `sys.path` and reads `PYTHONPATH` and the user's site-packages. A new `adw_modules/json.py` whose `loads` returns `[]` is imported in place of the real `json`, so `main()` reads `SSSF_REFUSE_RULES` as no rules and the shell refuses nothing. `shlex.py` and `re.py` work the same way. A feature builder may add such a file in the hub's `templates/adws/adw_modules/`, and an update ships it to every project, where it sits beside the project's own `sssf_refuse.py`. The `bypass-reviewer` subagent showed the import on 2026-12-04 by importing `sssf_refuse` from such a folder, without running it. In a VM the launcher already runs `python3 -I` on the script (`sandbox_remote.py`, the `# SSSF: run sssf_refuse.py on a fixed python3 with -I` launcher), so VMs aren't exposed.

`sssf_refuse.py` imports only the standard library (`json`, `os`, `re`, `shlex`, `sys`), so it needs nothing from its folder.

**2. `install.py` stamps `+dirty` for changes the update left out.** Since 7cbdb7f, `just sssf-update` ships the source's last commit and says it left the source's uncommitted changes out. `skill_version` in `scripts/install.py` still reads `git status` in `SSSF_SOURCE` and stamps `<sha>+dirty` in `stamp.json` when the source has changes, so the stamp claims changes the project never got. `cookbooks/install.md` (about line 111) describes the old label.

## The change

1. **The refuse shell runs isolated on this machine.** However Claude Code starts it under `sandbox: none`, Python runs it as `-I` would: no script folder or working folder on the path, no `PYTHON*` variables, no user site-packages. Two ways the planner may weigh: a `#!/usr/bin/env -S python3 -I` shebang, or a first step in the script that re-runs itself under `-I` before it imports anything that could be shadowed. Pick one that works with the `env` on Linux and macOS and with `local_guard: agentsh`, and say why. `SSSF_NEXT_SHELL_PREFIX` chaining and every refusal keep working.
2. **The VM launcher doesn't change.**
3. **The stamp names what shipped.** When the skill install.py runs from came from a commit (as every update and the documented first install now do), `stamp.json`'s `skill` is that commit's short hash with no `+dirty`, whatever state `SSSF_SOURCE`'s working tree is in. The planner decides whether `+dirty` still has a case (for example `hub-update`, which installs from the hub's working tree) and, if so, bases it on the files install.py actually copied. `cookbooks/install.md` says what the stamp means.

## The bar

- **Red on `main`, green after:** with `adw_modules/json.py` beside `sssf_refuse.py` defining `loads = lambda *a, **k: []`, a command that matches a refuse rule is still refused when the shell is run the way Claude Code runs it (the prefix path, executed directly).
- **Red on `main`, green after:** the same with `shlex.py` beside it, and with `PYTHONPATH` pointing at a folder holding such a `json.py`.
- **Red on `main`, green after:** an update from a source with an uncommitted change stamps the commit without `+dirty`.
- **Stays green:** every refuse-rule and secret-file test, `SSSF_NEXT_SHELL_PREFIX`, the agentsh guard's tests, the VM launcher's tests, and every existing install and update test.

## Running the tests

From `.claude/skills/sssf`, run `tests/test_rules.py`, the `sssf_refuse` and `agent_cc` tests, `tests/test_agentsh_guard.py`, `tests/test_sssf_update.py` and the install tests, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify. `tests/test_sssf_update.py` needs `just` and skips in a VM; the hub runs it on the host before the merge.

## Out of scope

- The same shadowing for the ADW processes themselves: `uv run adws/adw_*.py` puts `adws/` first on the path, so `adws/shlex.py` would replace `shlex` for `permissions.py` in-process. That's a larger change to how every script starts, and it stays in the open.md row.
- Which `python3` `env` finds on `PATH` under `sandbox: none`.
- `sssf_rules.ts`, which pi loads by its full path.
- Edits to the unlisted modules the guard imports.
