# The settings-file check, part 2: a relative `CLAUDE_CONFIG_DIR`, the relaunch stop message, and the missing tests

Run it with `just guard-change specs/tasks/cc-settings-leftovers-2.md --worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The code is the settings-file check in `templates/adws/adw_modules/agent_cc.py`, which is guard code. This brief follows guard run 4d1ba475 (merged at 1df7de9). That run closed three gaps: an empty `CLAUDE_CONFIG_DIR`, the oauth global configs, and a relaunch taking a new baseline. The chain's report found five broken promises, and the `bypass-reviewer` found no bypass, one old hole and two low findings. This brief takes all of them.

## What's wrong

1. **A relative `CLAUDE_CONFIG_DIR` points the check and Claude Code at different folders.** This is an old hole, on both 91d99ca and 1df7de9. `_plan` uses the value as given, and `_read_local` opens it relative to the ADW process's working folder, the main checkout. Claude Code opens it relative to the agent's working folder, the worktree.
   - On a worktree run, an agent writes `<worktree>/<value>/settings.json` or `<worktree>/<value>/.claude.json` with an `env` key, and the next agent gets it.
   - The reviewer showed this with `cfg`, `./cfg`, `" "`, `.` and a literal `~/.claude`.
   - It needs the operator, or `.env` with `agent_env`, to set such a value. `CLAUDE_CONFIG_DIR=~/.claude-x` in `.env` is a realistic slip, because python-dotenv doesn't expand `~`.
   - The reviewer's stand-in modelled Claude Code as not resolving the path itself. It didn't confirm that from the bundle.
2. **The relaunch stop after an update names the wrong file and the wrong cause.**
   - `snapshot_settings` raises on the first stored path its snapshot lacks. For a run from before 1df7de9, that's always `~/.claude-staging-oauth.json`, a file production Claude Code never reads.
   - The message, from `_not_in_snapshot`, gives one cause: "the environment the agent gets differs". For this stop, the cause is that a newer SSSF watches more files.
   - `_look_first`'s host checklist leaves out the global configs. An engineer who follows it can take as the new baseline a `~/.claude-custom-oauth.json` that an agent wrote before the update, while it wasn't watched. That matters only with `CLAUDE_CODE_CUSTOM_OAUTH_URL` set.
3. **The tests fall short of 4d1ba475's spec.** It added five cases. The behaviours below have none, though the reviewer's probes showed head handles each one:
   - the oauth configs in a VM, both after the snapshot and during `worktree_setup`
   - the oauth configs under agentsh and under a set `CLAUDE_CONFIG_DIR`
   - non-`env` keys of an oauth config not stopping a run
   - the first launch's snapshot file, byte for byte
   - the empty config dir end to end through `agent_cc.run`, from `.env` with `agent_env` and under agentsh
   - a VM relaunch with an unchanged home part
4. **The docs drift.**
   - The comment in `child_env` says "Claude Code reads an empty one as the home"; it reads `<cwd>/settings.json`.
   - The `child_env` and `snapshot_settings` docstrings don't mention the empty-value drop or the relaunch stop.
   - In `references/config.md`, the "To accept a change" sentence names only `.claude.json` and `.config.json`.
   - The `SNAPSHOT_HOME` comment still says "as of claude 2.1.332". The reviewer read 2.1.335.

## The change

1. **A `CLAUDE_CONFIG_DIR` that isn't an absolute path stops the run before the first agent.** That's a non-empty value that doesn't start with `/` after nothing is stripped, so `" "`, `cfg`, `./cfg`, `.` and `~/x` all count. The stop comes at the settings snapshot, `snapshot_settings` on the host. The message names the value and where it came from, the operator's environment or `.env` through `agent_env`, and says to make it absolute. An empty value is still dropped, as 1df7de9 does. Under an agentsh guard, the run's own config dir is absolute and unchanged. First check the bundle for how Claude Code resolves a relative value, and say what you found. If it resolves against something other than the agent's working folder, say so, and stop on it all the same.
2. **The relaunch stop names every missing path and all its causes.** When the stored snapshot lacks stored paths, the message lists each one, not just the first. The cause it gives covers all three: the agent's environment, the main checkout, or the SSSF version differs from the launch that took the snapshot, and a newer SSSF watches more files. On the host, `_look_first` adds the global configs it watches by name: `.claude.json`, the three oauth names and `.config.json`, in the folder the plan uses. A VM's checklist doesn't change. `check_settings`'s own "not in the run's settings snapshot" stop keeps its text, apart from the cause.
3. **The tests in item 3 above,** one per behaviour, in `tests/test_agent_cc.py`, plus the tests for items 1 and 2 here.
4. **The docs in item 4 above.** Correct the `child_env` comment, update the two docstrings, put the oauth names in config.md's "To accept a change" sentence, and change the `SNAPSHOT_HOME` comment to the version you read. Merge into the existing sentences; don't add new ones. config.md's settings-files paragraph also says a relative `CLAUDE_CONFIG_DIR` stops a run.

## The bar

Each test runs on the host, `sandbox: none`, in a temp repo, with a stand-in `claude` and no network, as `tests/test_agent_cc.py` does now. A VM case uses `StandInVm`.

- **Red on `main`, green after:** on a worktree run, with `CLAUDE_CONFIG_DIR` set to each of `cfg`, `./cfg`, `" "`, `.` and `~/.claude-x`, first from the operator's environment and then from `.env` through `agent_env`, the run stops before the stand-in `claude` starts. The message names the value.
- **Stays green:** an absolute `CLAUDE_CONFIG_DIR`, an empty one, and none at all each run as on `main`.
- **Red on `main`, green after:** a host run's stored snapshot from before 1df7de9, without the oauth paths, stops on relaunch. The message names all three oauth paths, gives the SSSF-version cause, and its checklist names the global configs.
- **Green on `main` and after, red on 91d99ca:** each behaviour in item 3 of "What's wrong" has a test. They pin what 1df7de9 added, so the oauth and empty-dir tests fail against 91d99ca's `agent_cc.py`. Show that once.
- **Stays green:** a clean relaunch, and an oauth config holding only non-`env` keys, don't stop.
- **Every existing test passes.**

## Running the tests

Run `tests/test_agent_cc.py` and `tests/test_trial.py`, and the tests of any file the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- The rest of the `docs/open.md` row that starts "A Claude Code settings file an agent writes". That covers a write after the compare, leftover processes, managed settings, `policy-limits.json`, `remote-settings.json`, pi's settings, shell startup files, a `.claude.json` over 8 MiB, the stored snapshot under `sandbox: none` without agentsh, and a snapshot file keyed by another main checkout.
- The `keys`-only watch of the global config, which leaves `mcpServers` and other keys unwatched.
- `docs/open.md`, which the engineer changes.
