# Keep Claude Code agents from loading settings files an agent can write

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at a8f8fd9. It changes `agent_cc.py`, which is guard code, so it goes through the guard chain. The code is in `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`: `_command`, which builds the `claude -p` argv, and `_with_refusals`, which sets `CLAUDE_CODE_SHELL_PREFIX` and `SSSF_REFUSE_RULES`. The tests are in `.claude/skills/sssf/tests/test_agent_cc.py`.

This is `docs/open.md`'s P1 row that starts "A Claude Code settings file in an agent's tree".

## What's wrong

SSSF starts every Claude Code agent with `--safe-mode`, which turns off hooks, but Claude Code still loads its settings files, and their `env` block beats the environment SSSF sets. So an agent that writes `.claude/settings.local.json` in its tree sets the environment of every later Claude Code agent started there. With `{"env": {"CLAUDE_CODE_SHELL_PREFIX": "<its own script>"}}`, the refusal check never runs again. `SSSF_REFUSE_RULES` can be emptied the same way. `permissions.py` never sees a gitignored path, and Claude Code's docs suggest gitignoring that file. It holds in every mode: on the host, under agentsh, and in every VM.

Checked on 2026-11-29 with Claude Code 2.1.332, in a scratch git repo with `.claude/settings.local.json` gitignored. The settings file set `SSSF_PROBE_X`, `SSSF_PROBE_NEW` and `CLAUDE_CODE_SHELL_PREFIX`. The process got `SSSF_PROBE_X=original` and SSSF's prefix, and ran SSSF's flags (`-p ... --permission-mode bypassPermissions --safe-mode --disable-slash-commands --tools Bash`):

- With no `--setting-sources`, the Bash call saw `X=leaked NEW=from-settings`, and the settings file's prefix ran, not SSSF's.
- With `--setting-sources ""`, it saw `X=original NEW=`, and SSSF's prefix ran. Sign-in still worked.
- With `--setting-sources user`, the same, but that still loads `~/.claude/settings.json`. An agent can write that in a VM, where the home is the agent's own, and on the host wherever agentsh lets it.

## The change

1. **Load no settings source.** `_command` passes `--setting-sources ""` (or the form Claude Code documents for "none") to every Claude Code agent SSSF starts, on the host and in every VM. Check how the version SSSF runs parses an empty value, and say so in the spec.
2. **Check what SSSF relies on today.** Before changing it, list what a Claude Code agent under SSSF gets from a settings source now: from the hub's and a project's `.claude/settings.json`, and from the engineer's `~/.claude/settings.json` on the host (permissions, `env`, model, `apiKeyHelper`, and so on). Read Claude Code's docs for what `--setting-sources` leaves on (sign-in, `--settings`, the flags SSSF passes). For each thing a run uses, keep it by passing it in SSSF's own argv or environment, or say why it isn't needed. A Claude Code subscription sign-in has to keep working, on the host and with `CLAUDE_CODE_OAUTH_TOKEN` in a VM.
3. **Docs.** `references/config.md` says in the agent_rules section that Claude Code agents load no settings file, and why. It removes the settings-file item from "Still open". `docs/open.md`'s P1 row goes, and the commit says what closed it.

## The bar

- **Red on `main`, green after.** A test that `_command`'s argv carries the setting-sources flag with an empty value for every agent, resume included. A test through a stand-in `claude` that reads the argv, as the existing tests for `_command` build one. If a test can run the real `claude` without a network call, it shows a gitignored `.claude/settings.local.json` setting `CLAUDE_CODE_SHELL_PREFIX` doesn't change the prefix; if not, say why, and leave that to the engineer's check below.
- **A real run is unchanged.** Every flag `_command` passes today stays, in the same order around the new one. The agents' sign-in, model, tools, effort, budget, secret-file denies and refusal prefix are as on `main`.
- **Nothing an agent may do changes,** apart from the settings file this closes. The agents' prompts and rules are as on `main`.
- **Every existing test passes on the host.**

## Running the tests

The planner and the builder run under agentsh on the host. Run only the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify. Don't start a real `claude -p` agent call from a test: it signs in and bills.

## For the engineer

After the merge, repeat the scratch check above with the SSSF flags `_command` now builds: the settings file's `env` and prefix don't reach the Bash call. Then one ordinary hub or sssf-sandbox run, to confirm the agents still sign in and work.

## Out of scope

- pi's settings file in a VM (`docs/open.md`'s P2 row on `shellCommandPrefix` and `npmCommand`).
- Startup files in the agents' home beyond Claude Code's settings (`~/.bashrc`, `~/.profile`).
- `sudo` on Vercel and E2B.
- The text guard. Its patches are frozen.
