# The settings-file check: no new baseline on a relaunch, no empty `CLAUDE_CONFIG_DIR`, and the oauth global configs

Run it with `just guard-change specs/tasks/cc-settings-leftovers.md --worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The code is the settings-file check in `templates/adws/adw_modules/agent_cc.py` (`settings_sources`, `_plan`, `snapshot_settings`, `check_settings`, `child_env`). That's guard code, so it goes through the guard chain. It takes three of the gaps in the `docs/open.md` row that starts "A Claude Code settings file an agent writes", P2, High, left open by guard run 7ef4c269 and found by the `bypass-reviewer` on guard run fe7d1dba. Each one closes a gap inside the check as it is now, and none adds a mechanism.

## What's wrong

1. **A relaunch takes a new baseline for a path the stored snapshot lacks.** `snapshot_settings` ends with `{p: stored.get(p, current[p]) for p in current}`. When a stored snapshot file exists but has no entry for a watched path, the relaunch takes that path's current value as the baseline. An agent of the earlier launch can write the file, and the relaunch accepts it. A path goes missing from the stored part when the plan changes between launches: the agent's `CLAUDE_CONFIG_DIR` differs, the main checkout differs, or an SSSF update watches a new path. `check_settings` already stops on a path it can't find in the snapshot, with the message "is not in the run's settings snapshot"; `snapshot_settings` doesn't. The stop messages then say "delete and relaunch", which is more than a plain relaunch needs today.
2. **An empty `CLAUDE_CONFIG_DIR` points Claude Code at files nobody watches.** `_plan` tests `if set_dir:`, so an empty value plans `~/.claude`. Claude Code, given `CLAUDE_CONFIG_DIR=""`, reads `<cwd>/settings.json` instead, which isn't watched. This was shown on real `claude` 2.1.332 under `sandbox: none`. The value reaches an agent from the operator's environment, or from the repo's `.env` when `agent_env` in `repo.yaml` lists the key.
3. **The oauth global configs aren't watched.** Claude Code can use `.claude-custom-oauth.json`, `.claude-local-oauth.json` or `.claude-staging-oauth.json` as its global config, in place of `.claude.json` and in the same folder. Their `env` keys apply to the agent the way `.claude.json`'s do. The comment above `SNAPSHOT_HOME` lists them as open.

## The change

1. **A relaunch stops on a stored-part path the snapshot file lacks.** When `snapshot_settings` loads an existing snapshot file and a source whose part is `stored` has no entry in it, the launch stops before any agent starts. The message says what `check_settings` says for a path missing from the snapshot, including `_look_first` and the file to delete. A VM's `home` part is never stored and stays as it is: read at each launch and held in memory. The first launch, with no snapshot file, is unchanged. Change nothing else in how the file is written, read or keyed.
2. **An agent never gets an empty `CLAUDE_CONFIG_DIR`.** `child_env` drops the key when its value is empty, whether it came from the operator's environment or from `.env` through `agent_env`, so the agent's Claude Code uses `~/.claude`, which `_plan` watches. Under an agentsh guard the run's own config dir is set as now. Say in the code why an empty value is dropped rather than watched.
3. **The three oauth global configs are watched like `.claude.json`.** They're `keys` sources, `env` keys only, in the folder the plan uses for `.claude.json`: the config dir when `CLAUDE_CONFIG_DIR` is set or under agentsh, else the home folder, and `@home/` in a VM. Absent counts as `{}`, as for `.claude.json` now, so a machine without them never stops a run. Before writing the change, find out from the installed `claude` bundle whether the three names are what 2.1.332 reads. Say what you found, and watch every global config name the bundle uses.
4. **The docs.**
   - The comment block above `SNAPSHOT_HOME` lists the oauth names as watched, and says a relaunch stops on a stored path the snapshot lacks.
   - `references/config.md`: the settings-files paragraph names the oauth global configs beside `.claude.json`. Merge them into the sentence that names it; don't add a new one. The paragraph also says an empty `CLAUDE_CONFIG_DIR` never reaches an agent.
   - Leave `docs/open.md` to the engineer.

## The bar

Each test runs on the host, `sandbox: none`, in a temp repo, with a stand-in `claude` and no network, as `tests/test_agent_cc.py` does now. A VM case uses a stand-in tree, as the existing VM tests do.

- **Red on `main`, green after:** a stored snapshot file that lacks one stored-part path, for example the main checkout's `.claude/settings.local.json`. That file now holds an `env` key. The relaunch stops before the stand-in `claude` starts, and the message names the snapshot file to delete. The same holds when the missing path's file is absent now.
- **Red on `main`, green after:** with `CLAUDE_CONFIG_DIR=""` in the operator's environment, `child_env` has no `CLAUDE_CONFIG_DIR`. The same holds for an empty `.env` value that `agent_env` lists. Under an agentsh guard the key is the run's config dir.
- **Red on `main`, green after:** for each oauth global config name, an `env` key added between the snapshot and the next call stops the run. A change to any other key of that file doesn't. In a VM, the same with the stand-in tree.
- **Stays green:** a run's second Claude Code call, after the stand-in rewrites `.claude.json`'s non-`env` keys, `remote-settings.json`, and an oauth global config's non-`env` keys, doesn't stop.
- **Stays green:** a VM relaunch with an unchanged home part doesn't stop, and a home part that changed still stops it as now.
- **Stays green:** the first launch writes the snapshot file as `main` does, byte for byte for the same sources.
- **Every existing test passes.**

A relaunch of a run whose snapshot was taken before this change stops once, because its stored file lacks the new paths. Say so in the commit message.

## Running the tests

Run `tests/test_agent_cc.py` and `tests/test_trial.py`, and the tests of any file the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

The rest of the `docs/open.md` row, each for its own change:
- A write after the compare and before `claude` reads, including from a process an earlier agent left running. That's tracked by the leftover-process rows.
- A file Claude Code reloads within one call.
- The stored snapshot under `sandbox: none` without agentsh, before a relaunch.
- Managed settings, and `sudo` on Vercel and E2B.
- `policy-limits.json` and `remote-settings.json`.
- pi's settings file, shell startup files, and the shell snapshot under `~/.claude/`.
- A `.claude.json` over 8 MiB.
- A process `worktree_setup` leaves running in a resumed VM.
- A VM delete-and-relaunch taking a committed settings file as its baseline.
