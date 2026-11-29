# Stop a run when an agent changes a Claude Code settings file another agent will load

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. It changes `agent_cc.py` and likely `session.py`, which are guard code, so it goes through the guard chain. The code is in `.claude/skills/sssf/templates/adws/adw_modules/`: `agent_cc.run` and `_command` (each Claude Code agent call), `child_env` and `_with_refusals` (the env SSSF sets, `CLAUDE_CODE_SHELL_PREFIX` and `SSSF_REFUSE_RULES` among it), `session.ensure` (run start), and `sandbox_remote.py` for reading a file inside a VM. The tests are in `.claude/skills/sssf/tests/test_agent_cc.py` and beside it.

This is `docs/open.md`'s P1 row that starts "A Claude Code settings file in an agent's tree".

## Why this approach

Two guard runs tried to close that row with flags, and neither merges. Their branches stay for the record:
- Run 602a0449 (`sssf/602a0449`) passed `--setting-sources=`, so agents loaded no settings file. That dropped the engineer's `permissions.deny` list from `~/.claude/settings.json`. Base refused `git push`, head ran it.
- Run d13ff1b2 (`sssf/d13ff1b2`) carried `permissions.deny` back through `--settings`. The bypass-reviewer then found three more protections lost. The main checkout's `.claude/settings.local.json` is read by worktree agents too: Claude Code resolves the local file at the canonical git root, and agentsh's `sssf-main-config` rule relies on it. `permissions.ask` rules act as denials under `-p` with `bypassPermissions`. Anchored rules such as `Read(/b.txt)` lose their anchor when moved into `--settings`. Claude Code's `sandbox` key went too.
- Neither closes the `.claude.json` route. Claude Code 2.1.332 applies the `env` key of its global config (`$CLAUDE_CONFIG_DIR/.claude.json`, or `~/.claude.json`) before it reads any setting source, so no flag turns it off. An agent that writes `{"env": {"CLAUDE_CODE_SHELL_PREFIX": "<its script>", "SSSF_REFUSE_RULES": "[]"}}` there unguards every later agent. The reviewer showed it on base and head with real calls.

So this run keeps every source Claude Code loads on `main`, with all its deny, ask, anchor and sandbox meaning, and stops the run when an agent has changed one of them before the next agent loads it.

## The change

1. **Find every file Claude Code reads its settings or env from,** for an agent SSSF starts, in each mode: host with agentsh, `sandbox: none` with `local_guard: none` and `text`, OpenShell, Vercel, E2B. Read Claude Code's loader in the installed version (the reviewers found it in the bundle as `localSettings` resolving through the canonical git root, and `getLegacyEnvMap` for the global config), and list each path with its source: user, project and local at cwd, project and local at the canonical git root, `--settings`, the global config's `env`, and any per-project env in `.claude.json`. Managed settings under `/etc/claude-code` need root, so they stay with the `sudo` limit; say so.
2. **Take a snapshot at run start, before the first agent.** For each settings file, its bytes or a hash, and whether it exists. For `.claude.json`, only the keys that set env or settings, since Claude Code rewrites the rest itself. Keep the snapshot where no agent of the run can write it, in each mode, and say where. A relaunch or resume of the run compares against the first launch's snapshot, not a fresh one, or the spec says why it can't.
3. **Compare before each Claude Code agent call,** resume included, and in every mode. A file that changed, appeared or went away stops the run before that agent starts, with a message naming the file and saying the engineer should look at what wrote it. In a VM, read the files inside the VM, as `sandbox_remote` reads other files there. A file the engineer changes mid-run stops it the same way, and the message says so.
4. **Say what's left between the check and Claude Code's start.** A process an earlier agent left running could write the file after the check. Say whether SSSF stops an agent's leftover processes before the next agent, in each mode, and whether that closes the window. Don't add a second mechanism for it; record what's open.
5. **Docs.** `references/config.md` says which files are checked and when, in the agent_rules section, and moves the settings-file and `.claude.json` items out of "Still open", or says which part stays open. `docs/open.md`'s P1 row goes, or is narrowed to what stays open, and the commit says what closed it.

## The bar

- **Red on `main`, green after,** through a stand-in `claude` and stand-in trees as the existing `agent_cc` tests build them:
  - An agent call that writes `.claude/settings.local.json` in the tree, or in the main checkout of a worktree run, stops the run before the next Claude Code agent call starts.
  - The same for `.claude/settings.json`, the user settings file in the mode's config dir, and an `env` key added to that dir's `.claude.json`.
  - A change to `.claude.json` that touches no env or settings key doesn't stop the run.
  - A resume of the same session is checked too.
  - A relaunch of the run compares against the first launch's snapshot.
  - In a VM stand-in, a changed file inside the VM stops the run.
- **Nothing `main` loads is lost.** No `--setting-sources` or `--settings` is added. A deny rule, an ask rule and an anchored rule in each file `main` loads still refuse the matching call. The engineer's `~/.claude/settings.json` deny list still reaches agents in `sandbox: none` without agentsh.
- **A real run is unchanged** when no agent touches those files. Every flag `_command` passes stays. Sign-in, model, tools, effort, budget, the secret-file denies and the refusal prefix are as on `main`.
- **Nothing an agent may do changes,** apart from what this closes. The agents' prompts and rules are as on `main`.
- **Every existing test passes on the host.**

## Running the tests

The planner and the builder run under agentsh on the host, so they can't start a VM. Use stand-ins. Run only the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify. Don't start a real `claude -p` agent call from a test: it signs in and bills. Don't read or print the engineer's real `~/.claude/settings.json` or `~/.claude.json`; use a stand-in home.

## For the engineer

After the merge, in a scratch run: an agent that writes a gitignored `.claude/settings.local.json` with an `env` block stops the run before the next agent, and the same with an `env` key in the run's `claude-config/.claude.json` under agentsh. Then one ordinary hub or sssf-sandbox run, to confirm nothing stops it.

## Out of scope

- Managed settings under `/etc/claude-code`, and `sudo` on Vercel and E2B.
- pi's settings file in a VM.
- Shell startup files in the agents' home (`~/.bashrc`, `~/.profile`).
- The text guard. Its patches are frozen.
