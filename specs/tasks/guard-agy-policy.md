# The agentsh policy for agy agents, `sssf-<repo>-agy`

Step 2 of `docs/designs/agy-driver.md`'s build (decision 15, with decisions 5, 6, 18 and 22). Read that design first, then `docs/research/antigravity-acp.md`'s spike rounds. Run it with `--worktree`, base `main`.

## What it's for

SSSF will drive Google's Antigravity CLI, `agy`, over ACP. Run 3 writes the driver, `agent_agy.py`, and the hook, `agy_hook.py`. A run with an `agy` agent starts `agy acp` under `agentsh wrap`, the same as Claude Code and pi agents under `local_guard: agentsh`, so it needs its own policy. This run adds that policy to the generator in `templates/adws/adw_modules/agentsh_guard.py`. Nothing can use it yet: the roster's `coding_agent` stays `pi | claude_code` until run 3.

## Where agy's files live

These paths are fixed here so run 3 and the policy agree. Put each in `agentsh_guard.py` as a constant under `${HOME}`, written the way `PI_HOMES` is, so run 3 imports them:

- **The profile:** `${HOME}/.sssf/agy`. `agy` runs with `HOME` set to it (decision 6), so it holds the sign-in and every file `agy` keeps.
- **The call files:** `${HOME}/.sssf/agy-calls/<session id>/`. The driver writes `rules.json` there before each call, outside the wrap. The hook reads it and appends each verdict to `verdicts.jsonl` beside it, inside the wrap (decision 22).
- **The binary:** `${HOME}/.sssf/agy-bin/<version>/antigravity`, which `just agy-install` puts there in run 3.

What `agy` 1.5.28 did in that profile during the spike (`~/.sssf-agy-spike/home` on this machine; file times, 2026-12-10):

- **Written on first start and not since:**
  - `.gemini/antigravity-cli/bin/agentapi`, a shim script
  - `.gemini/antigravity-cli/builtin/**`, the built-in skills and plugins, with `.checksum` and `.manifest`
  - `.gemini/antigravity-cli/installation_id` and `jetski_state.pbtxt`
  - `.gemini/config/config.json`, `mcp_config.json` and `projects`
- **Written during calls:**
  - `.gemini/antigravity-cli/antigravity-oauth-token`, on a token refresh
  - `.config/antigravity/credential-user-scope`
  - under `.gemini/antigravity-cli/`: `cache/**`, `annotations/**`, `implicit/**`, `conversations/**`, `brain/**`, `log/**`, `cli.log`, `history.jsonl`, `conversation_summaries.db`, and the folders `daemon/`, `persistent_terminals/`, `presence/` and `plugin_cli_shims/`
- **Written by SSSF, never by `agy`:** `.gemini/antigravity-cli/settings.json` and `.gemini/config/hooks.json`. `agy` runs code from `hooks.json` and reads its permission rules and sandbox setting from `settings.json`.

## The change

1. **`SHORT` gains `"agy": "agy"`,** so `policy_name()` gives `sssf-<repo>-agy` and `policy_text()` renders an `agy` policy.
2. **`file_rules()` gets an `agy` branch.** First match decides, as for the others. Its rules, in this order relative to the shared ones:
   - **Other agents' sign-ins** (`sssf-other-sign-in`): denied, Claude Code's and pi's both (`CLAUDE_SIGN_IN + PI_SIGN_IN`).
   - **The profile's config** (a new deny on `WRITE_OPS`, beside `sssf-agent-config`): `.gemini/config` and everything under it, `.gemini/antigravity-cli/settings.json`, and `.gemini/antigravity-cli/bin` and `builtin` with everything under them. `agy` reads them and never writes them.
   - **The workspace's `.agents/`** (a deny on `WRITE_OPS` before `sssf-workspace`): `${PROJECT_ROOT}/.agents` and everything under it (decision 5). `permissions.FACTORY_FILES` already rolls a write back after the call, but `agy` loads `.agents/` while the call runs.
   - **The call files:** `verdicts.jsonl` in any call folder may be opened, read, written and created, and nothing else. Anything else under `agy-calls/` may be read, never written, created, renamed, linked or deleted. The driver makes the folders outside the wrap.
   - **The profile's runtime state** (an allow on `ALL`, after the denies above): `.gemini/antigravity-cli/**` and `.config/antigravity/**` under the profile.
   - **The rest of the profile** may be read (`READ`), not written: the profile folder, `.gemini`, `.config`, and everything under them that the rules above don't reach.
   - **The binary folder** may be read (`READ`), not written.
   - There's no `sssf-refuse-script` rule. The hook's code is the run's own `adws/adw_modules/agy_hook.py`, which the workspace rule already covers.
3. **The `agy` policy's network rules.**
   - **Model hosts:** the four Google hosts `agy` used under agentsh in the spike, `daily-cloudcode-pa.googleapis.com`, `aicode.googleapis.com`, `www.googleapis.com` and `lh3.googleusercontent.com`. These take the place of the Anthropic and OpenAI hosts.
   - **Auth hosts:** `oauth2.googleapis.com` and `accounts.google.com`, in place of `auth.openai.com` and `platform.claude.com`.
   - **Unchanged:** the agentsh-API deny, the registries, the repo's `network_allow` and the closing deny.
   - **No wildcards:** neither `*.googleapis.com` nor `*.google.com`.
4. **`guard_for()` takes the harness from each agent's `coding_agent` through `SHORT`,** in place of `"claude_code" if ... else "pi"`. Then run 3 only has to widen `coding_agent` for a roster with an `agy` agent to get an `agy` policy, and for `agentsh_install.py` to install it. Every roster that validates today gets the same policies as before.

Command rules and signal rules are the same in all three policies.

## The bar

- **The other two policies don't move.** The Claude Code and pi policies render byte for byte as on `main`. Check both the hub's own config and a temp repo whose `repo.yaml` sets `deny_exec`, `network_allow` and `secret_files`.
- **`sssf-<repo>-agy` renders** with the rules above. agentsh's own policy loader accepts it, if the suite already checks the other two that way.
- **First-match verdicts for the `agy` policy,** using the suite's existing first-match helper in `tests/test_agentsh_guard.py`:
  - **Denied, every op:**
    - `${HOME}/.claude/.credentials.json`
    - `${HOME}/.pi/agent/auth.json`
    - a repo `.env`
    - `${HOME}/.ssh/id_ed25519`
    - `/proc/1/environ`
  - **Writes denied, reads allowed:**
    - the profile's `.gemini/config/hooks.json` and `.gemini/config/mcp_config.json`
    - `.gemini/antigravity-cli/settings.json`
    - `.gemini/antigravity-cli/bin/agentapi`
    - `.gemini/antigravity-cli/builtin/skills/x/SKILL.md`
    - `${PROJECT_ROOT}/.agents/hooks.json`
    - a call folder's `rules.json`
    - `${HOME}/.sssf/agy-bin/1.5.28/antigravity`
  - **Denied for rename, link, symlink and delete:** a call folder's `verdicts.jsonl`, and the profile's `.gemini/config` folder itself.
  - **Allowed for writes:**
    - a call folder's `verdicts.jsonl` (write and create)
    - the profile's `.gemini/antigravity-cli/antigravity-oauth-token`, `cache/acp-auth-state.json`, `conversations/x.pb` and `cli.log`
    - `.config/antigravity/credential-user-scope`
    - workspace source files
    - the sessions folder
    - `/tmp/x`
  - **Not writable:** the profile's `.gemini/GEMINI.md`, and anything directly under `${HOME}/.sssf`.
- **Network for the `agy` policy:**
  - **Allowed:** the six Google hosts and `registry.npmjs.org`.
  - **Denied:**
    - `api.anthropic.com`
    - `chatgpt.com`
    - `example.com`
    - `storage.googleapis.com`, which shows there's no wildcard
    - port 18080 on 127.0.0.1
- **The Claude Code and pi policies deny the `agy` files,** both read and write: the profile's `antigravity-oauth-token`, a call folder's `rules.json`, and the binary. Their default deny should already cover these. The test pins it.
- **`guard_for()` builds an `agy` policy** for a roster object whose agent has `coding_agent: "agy"`, using a stand-in object since the type doesn't allow it yet. It builds exactly `{claude_code, pi}` policies for the three starter rosters and the hub's, as now.
- **Stays green:**
  - `tests/test_agentsh_guard.py`
  - `tests/test_agentsh_install.py`, if it exists (none does today)
  - `test_factory_files.py`, `test_factory_holes.py`, `test_factory_overlap.py`, `test_guard_imports.py` and `test_guard_import_plants.py`
  - the chain's own tests (`pytest adws/tests`)

## Running the tests

From `.claude/skills/sssf`, run only the test files this change touches and the ones the bar names, with `-m 'not pushes and not host_only'`. Don't run the whole suite: the chain's verify step does that. Under agentsh, every command a test starts becomes an event, and the chain reads every event back after the build.

## Out of scope

- **`agent_agy.py`, `agy_hook.py`, `coding_agent: agy`, the `just` recipes and the binary's install.** Those are run 3.
- **Whether `agy` runs under this policy.** No agent in a guard run can start `agy` or reach its sign-in. Run 3's `just agy-smoke` does that, by hand, and any path `agy` needs that this policy misses gets added then.
- **The runtime state is writable by the agent's own commands too,** since they run in the same wrap. An agent could plant files in `plugin_cli_shims/`, `conversations/` or `brain/` that a later call reads, or overwrite the token. Say so in a comment by the rule. Run 3 decides whether the driver clears those folders before each call.
- **The verdict log is writable by the agent's commands,** as decision 22 records.
- **VM sandboxes.** An `agy` agent runs on the host under agentsh only (decision 2).
