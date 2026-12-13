# agy policy: name the real home folder, not `${HOME}`

The first real `just agy-smoke` (2026-12-13, after run 3b2 merged at 53cb9e7) stopped at agy's first start. agentsh denied agy every file it needs in its own profile, and the driver reported it as a lapsed sign-in. This run fixes both. The branch starts at main. Review against main.

Read first:
- `docs/designs/agy-driver.md`, decisions 6 (agy's HOME is its profile) and 15 (the merged policy)
- `file_rules`, `policy_text`, `agy_hook_socket`, `check_paths` and the `AGY_*` constants in `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`
- `agent_env` and `_converse` in `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`
- `check_home` in `.claude/skills/sssf/scripts/agy_smoke.py`

The engineer's goal is the Google roster running soon. Keep the fix to the items below. Don't add a new mechanism. Any smaller harm the review finds goes to `docs/open.md`.

## What the smoke run showed

Call A's `agentsh_denials` record, every one from `sssf-default-deny`:
- `~/.sssf/agy-bin/1.5.28/antigravity`, the binary
- `~/.sssf/agy/.gemini/antigravity-cli/installation_id`, `crashes` and `settings.json`
- `~/.sssf/agy/.gemini/config/config.json` and `plugins`

agy answered `authenticate` with `{"code": -32603, "message": "Failed to start Antigravity: language server failed to start: open /home/<user>/.sssf/agy/.gemini/antigravity-cli/installation_id: permission denied"}`, and `_converse` raised `AgyNotSignedIn(... run \`just agy-login\`)`. The sign-in file was fine: the engineer had signed in a minute before.

**The cause.** The agy policy writes its profile, call and binary paths as `${HOME}/.sssf/...`. agentsh fills in `${HOME}` from the wrapped process's environment, and `agent_agy.agent_env` sets agy's `HOME` to the profile (decision 6). So agentsh reads `${HOME}/.sssf/agy/**` as `<home>/.sssf/agy/.sssf/agy/**`, which matches nothing, and the default deny takes every access. The socket rule already names the real path (`agy_hook_socket`, from `Path.home()`), which is why it alone is right. The Claude and pi policies aren't affected: their agents keep the real `HOME`.

It failed closed. The shifted deny rules (`sssf-credentials`, `sssf-other-sign-in`, `sssf-agent-config`) no longer name the real folders, but the default deny still covers them, and no shifted allow names anything outside the profile.

## The change

**1. The agy policy names the real home folder.** In the policy for harness `agy`, every rule that now says `${HOME}` names the real home folder as a literal, glob-escaped path instead. That covers the agy rules (`AGY_CONFIG`, `AGY_READ`, `AGY_WRITE`) and the shared ones the agy policy carries (`CREDENTIALS`, `CLAUDE_SIGN_IN`, `PI_SIGN_IN`, `HOME_CONFIG`, `SYSTEM_LINK`, `MKDIR_PARENTS`, `HOME_FOLDER`, `HOME_READ`, and any other). Settle the real home the way `agy_hook_socket` does: absolute, `..` refused, `.` and empty components dropped. Share one helper between them rather than two copies. The rendered agy policy holds no `${HOME}`. `${PROJECT_ROOT}` stays as it is: agy's working folder is the workspace.

**2. The Claude and pi policies render byte for byte as on main.** So does the server config.

**3. A start failure isn't reported as a lapsed sign-in.** When agy answers `authenticate` with an error, raise `AgyNotSignedIn` only when the error text matches `_AUTH_FAILED`. Any other error raises a plain error that quotes agy's message and doesn't tell the engineer to run `just agy-login`. The timeout case stays as it is.

**4. The smoke test's `${HOME}` row follows the policy.** `check_home` and the `home_lines` it quotes look for the real home folder's lines, not `${HOME}`. The row's name and its pass rule (the probe reads the real home and the settings rename is denied by a named rule, not the default) stay as they are.

**5. Docs.** The comments above `AGY_PROFILE` and `agy_hook_socket`, decision 15's line on `${HOME}` in `docs/designs/agy-driver.md` if it has one, and `references/config.md`'s agy lines say what the code now does: the agy policy names the real home, because agentsh fills `${HOME}` from agy's environment, where HOME is the profile.

Keep every other guard module and every script but `agy_smoke.py` byte for byte as on main.

## Tests

- **No test calls Google or runs the real binary.** Use `tests/fixtures/fake_agy.py` or call the functions directly.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.

## The bar

**Red on main and green after:**
- The rendered agy policy holds no `${HOME}`, and its `sssf-agent-read` rule names `<home>/.sssf/agy/**` and `<home>/.sssf/agy-bin/**` with the real home, where `<home>` is a temp folder the test sets as HOME before rendering.
- The rendered agy policy's `sssf-credentials` rule names `<home>/.ssh/**`.
- A home folder with a `..` component refuses with `AgentshRefused`, for the file rules as for the socket rule.
- With a fake agy that answers `authenticate` with the smoke run's error above, the call raises an error that isn't `AgyNotSignedIn` and whose message holds `installation_id: permission denied` and doesn't hold `agy-login`.

**Unchanged:**
- With a fake agy that answers `authenticate` with an error holding `unauthenticated`, the call still raises `AgyNotSignedIn`.
- The Claude and pi policies and the server config render byte for byte as on main, for the same inputs.
- `agentsh_install.py` prints the same output for a repo with no agy agent.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.

## For the engineer, after the merge

The smoke repo's installed policy is the old text. `just agy-smoke` prints the new policy's diff and `sudo` lines on its next run; install them, then run it again.
