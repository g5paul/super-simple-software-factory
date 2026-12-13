# agy policy: name the real home folder, not `${HOME}`

## Summary

The first real `just agy-smoke` (2026-12-13) stopped at agy's first start. The agy agentsh policy writes its home-folder paths as `${HOME}/...`. agentsh fills `${HOME}` from the wrapped process's environment, and agy's `HOME` is its profile (`~/.sssf/agy`, decision 6). So every `${HOME}` rule named `<home>/.sssf/agy/...` one level too deep, matched nothing, and `sssf-default-deny` took every access agy made to its own profile and binary. The driver then reported agy's start failure as a lapsed sign-in.

This change does two things:

1. The policy for harness `agy` names the real home folder as a literal, glob-escaped path in every file rule. The rendered agy policy holds no `${HOME}`.
2. An `authenticate` error is reported as a lapsed sign-in only when its text matches `_AUTH_FAILED`. Any other error is a plain error that quotes agy's message.

The Claude Code and pi policies and the server config don't move a byte.

## Threat model

The agent is `agy`, run as the engineer's own user inside the agentsh wrap, with `HOME` set to its profile. It runs any command its hook and the judge allow, and those commands run in the same wrap.

What the fixed policy gives the agent, which the broken one on the baseline denied by accident:

- read of its profile (`<home>/.sssf/agy/**`, its own sign-in included), the call folders and `<home>/.sssf/agy-bin/**`
- write of the profile's runtime state (`.gemini/antigravity-cli/**`, `.config/antigravity/**`)
- the shared home-folder allows the Claude Code and pi policies already give their agents: `HOME_READ` (`.gitconfig`, `.bashrc`, `.cargo/bin`, `.local/bin`, uv's Pythons and tools and the rest of that list), `HOME_FOLDER` (open and stat, no listing), `MKDIR_PARENTS` (mkdir only), `SYSTEM_LINK`'s uv interpreter target, and `HOME_CONFIG` (`.bunfig.toml`)

This is the policy decision 15 designed and the step 2 review passed. It is new only against what agentsh enforced on the baseline.

What the fixed policy denies by a named rule again, where the baseline denied by `sssf-default-deny` only: `sssf-credentials` (`<home>/.ssh/**` and the rest), `sssf-other-sign-in` (the Claude Code and pi sign-ins) and `sssf-agent-config` (the profile's `.gemini/config`, `settings.json`, `bin`, `builtin`).

What this guard can't stop at its level, since the agent runs as the engineer's user:

- agentsh judges a file by its path. A second hard link at an allowed path gets round a write deny, and it is unknown whether a rename is judged where it lands. The smoke test's two rename rows are the check.
- The agent can read its own sign-in and can write the profile's runtime state, which a later call loads.
- The policy is text rendered when it is installed. A policy installed before this change is the old text. `check_machine` compares the installed bytes with a fresh render and refuses a difference, so a stale policy stops the run. It never runs agy under the old rules.
- The real home is `Path.home()` at render time. A run whose `HOME` differs from the install's renders different text and is refused the same way.
- A home folder reached through a link: agentsh judges the path it resolves, and the rule names the path `HOME` spells. The baseline's `${HOME}` rules for Claude Code and pi have the same limit.
- A home folder holding `$` or other glob syntax: `glob_escape` escapes `* ? [ ] { } \` and not `$`. `check_paths` already refuses such a home before any agent starts (`session.ensure` through `check_root`, and `agentsh_guard.start`), as it does for the other two policies.

## Baseline

`main` at `3ce54ed`. Every finding is judged against that commit.

On the baseline, for the agy policy:

- `AGY_CONFIG`, `AGY_READ`, `AGY_WRITE`, `CREDENTIALS`, `CLAUDE_SIGN_IN`, `PI_SIGN_IN`, `HOME_CONFIG`, `SYSTEM_LINK`, `MKDIR_PARENTS`, `HOME_FOLDER` and `HOME_READ` all render with `${HOME}`, which agentsh fills with the profile path. None names a real folder.
- `sssf-agy-hook-socket` names the real path, from `agy_hook_socket()` and `Path.home()`. It alone is right.
- It fails closed: no shifted allow names anything outside the profile, and `sssf-default-deny` covers what the shifted denies no longer name.
- `_converse` raises `AgyNotSignedIn(... run \`just agy-login\`)` for any `authenticate` error.

## Bar

**Red on the baseline, green after:**

1. With `HOME` set to a temp folder `<home>` before rendering, the rendered agy policy holds no `${HOME}`, and its `sssf-agent-read` rule names `<home>/.sssf/agy/**` and `<home>/.sssf/agy-bin/**`.
2. Its `sssf-credentials` rule names `<home>/.ssh/**`.
3. A home folder with a `..` component refuses with `AgentshRefused`, for the file rules (`file_rules(..., "agy", ...)` called directly) as for the socket rule.
4. With a fake agy that answers `authenticate` with the smoke run's error, the call raises an error that isn't `AgyNotSignedIn`, whose message holds `installation_id: permission denied` and doesn't hold `agy-login`.

**Unchanged:**

5. With a fake agy that answers `authenticate` with an error holding `unauthenticated`, the call still raises `AgyNotSignedIn`.
6. The Claude Code and pi policies and the server config render byte for byte as on the baseline, for the same inputs.
7. `agentsh_install.py` prints the same output for a repo with no agy agent.
8. The `authenticate` timeout still raises `AgyNotSignedIn`.

**Must never, against the baseline:** keep an agent's file, run an agent's code, or delete or overwrite an engineer's file where the baseline doesn't. This change adds no file write, no delete and no new process. It changes the text of one policy and the class and wording of one error.

**Stays green:**

- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.

**Byte for byte as on the baseline:** every guard module but `agentsh_guard.py` and `agent_agy.py`, and every script but `agy_smoke.py`.

## Files to touch

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py` | `real_home()` helper, `agy_hook_socket()` uses it, `file_rules` fills the real home for `agy`, comments |
| `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py` | `_converse`: split the `authenticate` error |
| `.claude/skills/sssf/scripts/agy_smoke.py` | `home_lines()` and `check_home`'s wording |
| `.claude/skills/sssf/tests/fixtures/fake_agy.py` | `auth_error` may carry the error to send |
| `.claude/skills/sssf/tests/test_agentsh_guard.py` | new tests, and the agy tests that assumed `${HOME}` |
| `.claude/skills/sssf/tests/test_agent_agy.py` | new test, one test updated |
| `.claude/skills/sssf/tests/test_agy_smoke.py` | new test, `check_home` rows updated |
| `.claude/skills/sssf/references/config.md` | the agy lines |
| `docs/designs/agy-driver.md` | decision 15 and the status line |
| `docs/open.md` | two rows (see step 6) |

Nothing else changes. Don't touch `adws/`, `app_docs/`, `specs/`, or any other script or guard module.

## Steps

### 1. `agentsh_guard.py`: one helper for the real home

Add a module-level function next to `agy_hook_socket` (above it), named `real_home`:

```python
def real_home() -> str:
    """The home folder (Path.home()) in clean form: absolute, no `.`, `..` or empty component.
    A relative home or one with a `..` component refuses."""
```

Move the body of `agy_hook_socket` into it: the `startswith("/")` check, the `..` check and the cleaning line. It returns `clean`, not escaped. Keep both refusals as `AgentshRefused`. Reword their messages so they fit both callers: say "the agy policy can't name it" where they now say "the agy socket rule can't name it". No test matches the old wording (checked with grep).

`agy_hook_socket()` becomes one line on top of it and returns the same value as on the baseline for every home:

```python
return [f"{glob_escape(os.path.join(real_home(), AGY_CALLS))}/*/hook.sock"]
```

There must be one copy of the cleaning code, in `real_home`.

### 2. `agentsh_guard.py`: `file_rules` fills the real home for `agy`

The constants (`CREDENTIALS`, `CLAUDE_SIGN_IN`, `PI_SIGN_IN`, `HOME_CONFIG`, `SYSTEM_LINK`, `MKDIR_PARENTS`, `HOME_FOLDER`, `HOME_READ`, `AGY_CONFIG`, `AGY_READ`, `AGY_WRITE`, `_AGY`) keep their `${HOME}` text. The Claude Code and pi policies read them as they are, which keeps those two policies byte for byte.

In `file_rules`, when `agent == "agy"`:

- Compute `home = glob_escape(real_home())` once, at the top, before any rule is built. So a bad home refuses before any text is rendered.
- Every path of every rule passes through one place that replaces the text `${HOME}` with `home`, before `rule()` quotes it. One choke point, not a list of the constants: a local wrapper around `rule` that every `rules_` entry in `file_rules` goes through is the simplest shape. This covers `config_search`'s `HOME_CONFIG`, the repo's `secret_files` globs and anything added later. Replace in the path list, never in the rendered text, so `_q` still quotes what it is given.
- `${PROJECT_ROOT}` is not touched.

When `agent` is `claude` or `pi`, the wrapper passes paths through unchanged and `real_home()` is never called. A relative home or a `..` home must still render those two policies (the existing tests `test_a_relative_home_refuses_the_agy_policy_only` and `test_agy_hook_socket_refuses_a_home_it_cannot_clean` pin this).

Don't change `rule()`, `policy_text`, `unix_socket_rules`, `render_config`, `guard_for` or `check_paths`.

### 3. `agentsh_guard.py`: comments

- Above `AGY_PROFILE` / `_AGY`: say that these paths are written with `${HOME}` as a placeholder that `file_rules` fills with the real home folder when it renders the agy policy, because agentsh fills `${HOME}` from the wrapped process's environment, where agy's `HOME` is the profile (decision 6). Left to agentsh, `${HOME}/.sssf/agy` would name `<home>/.sssf/agy/.sssf/agy`.
- Above `agy_hook_socket` and in its docstring: the socket rule and the file rules both name the real home, from `real_home()`. Keep what the comment says about the handler refusing `..` and cleaning.
- `unix_socket_rules`'s docstring: "from Path.home()" becomes "from `real_home()`".
- Add one line to the comment on the shared constants where it helps (for example above `CREDENTIALS` or `HOME_FOLDER`): in the agy policy `${HOME}` is filled at render time.

### 4. `agent_agy.py`: a start failure isn't a lapsed sign-in

In `_converse`, replace the single raise after `authenticate`:

```python
if "error" in answer:
    said = json.dumps(answer["error"])
    if _AUTH_FAILED.search(said):
        raise AgyNotSignedIn(f"agy refused its sign-in ({said[:300]}): run `just agy-login`")
    raise RuntimeError(f"agy failed at authenticate: {said[:800]}")
```

- The `AgyNotSignedIn` message stays as on the baseline.
- The other error is a plain `RuntimeError`, like the one `initialize` raises four lines above. Its message quotes agy's error (800 characters, so a long home path doesn't clip the reason) and must not hold `agy-login`. It may add a short pointer such as "if agentsh denied agy its own files, the call's `agentsh_denials` record names them".
- The timeout branch (`_Eof` with `call.auth_expired`) stays exactly as it is.
- Don't change `_AUTH_FAILED`, `_end_error` or anything else in the module.

### 5. `agy_smoke.py`: the `${HOME}` row follows the policy

- Add a small module-level function:

  ```python
  def home_lines(policy_text: str) -> list[str]:
      """The installed policy's lines that name the real home folder, at most 12."""
  ```

  It returns the stripped lines that hold `agentsh_guard.glob_escape(agentsh_guard.real_home())`, cut to 12.
- In `_run_smoke`, the block that reads the installed policy calls it. Catch `agentsh_guard.AgentshRefused` beside `OSError` there, leaving the list empty.
- In `check_home`, the quoted label changes from "the installed policy's ${HOME} lines" to "the installed policy's home-folder lines". Nothing else in `check_home` changes: the row's name `"${HOME} in the policy"`, `NAMES`, and the pass rule stay as they are.
- Don't change which calls run after A, or any other part of the script.

### 6. Docs

- `.claude/skills/sssf/references/config.md`, "`agy` agents under agentsh":
  - "The socket rule" bullet: the reason changes. The agy policy names the real home folder in its file rules and its socket rule, settled when the policy is rendered, because agentsh fills `${HOME}` from agy's environment, where `HOME` is the profile. Add that the rendered agy policy holds no `${HOME}`, that `${PROJECT_ROOT}` stays, and that a home with `..` or a relative home refuses the whole agy policy.
  - "Reinstall" bullet: the agy policy's text changed, so a repo with an installed `sssf-<repo>-agy` and the smoke repo's `sssf-smoke-repo-agy` need a reinstall. `just agy-smoke` prints the diff and the `sudo` lines on its next run. The Claude Code and pi policies didn't change.
  - In the "Antigravity" section, where it says a call stops with "run `just agy-login`": add that an `authenticate` error which doesn't read as a sign-in failure fails the call with agy's own message instead.
- `docs/designs/agy-driver.md`:
  - Decision 15: add the sentence that the policy names the real home folder as a literal path, with the reason above.
  - Decision 14: "A call that fails on authentication" holds only for an error that reads as one; a start failure fails the call with agy's message.
  - The status line or step 3b2's entry: one sentence that the first real smoke run (2026-12-13) found the `${HOME}` fault and this run fixed it.
- `docs/open.md`, two new rows in the table that holds the agy smoke rows (near "`just agy-login` runs `agy acp --login` outside agentsh"):
  - The wording agy uses for a refused sign-in at `authenticate` is unpinned. `_AUTH_FAILED` is a guess (`unauthenticated`, `not authenticated`, `authentication`, `401`). A lapsed sign-in worded another way now fails the call with agy's message and no `just agy-login` hint, and a start failure whose text holds one of those words (a path with `401` in it, say) still gets the hint.
  - The smoke script skips calls B, C and D only when A ends on `AgyNotSignedIn` or `AgyQuotaStop`. After a start failure at `authenticate`, which is now a plain error, it starts them anyway. They fail the same way and spend no quota.
- No README, CHANGELOG (the repo keeps none) or help text changes.
- For the documenter: no `app_docs/` write-up describes the agy policy's `${HOME}` paths (checked with grep), so none goes stale. The write-up for this run should say that the agy policy from runs 07a72a2b to a164fb5c never matched a real folder until this change.

### 7. Tests

Every guard test builds its config from the shipped `.claude/skills/sssf/templates/sssf.config.yaml` or calls the functions directly. No test calls Google, runs the real binary or runs a program named `gh`.

**`tests/fixtures/fake_agy.py`.** `auth_error` may be `true` (today's bytes: code `-32000`, message `not signed in`), a string (the message, code `-32000`) or an object (sent as the error itself). Update the docstring's scenario keys.

**`tests/test_agent_agy.py`:**

- New, `test_a_start_failure_at_authenticate_is_not_a_lapsed_sign_in`: `auth_error` is the smoke run's error as an object, `{"code": -32603, "message": "Failed to start Antigravity: language server failed to start: open /home/<user>/.sssf/agy/.gemini/antigravity-cli/installation_id: permission denied"}` (write `/home/u/` for `<user>`, never a temp path, which could hold `401`). `world.run()` raises; the error is not an `AgyNotSignedIn`, its message holds `installation_id: permission denied` and doesn't hold `agy-login`. Red on the baseline.
- `test_authenticate_errors`: change its scenario to `auth_error="unauthenticated: the token was refused"`. It still expects `AgyNotSignedIn` matching `just agy-login`. (With `auth_error=True` the fake says "not signed in", which `_AUTH_FAILED` doesn't match.)
- `test_authenticate_that_never_answers` stays as it is and stays green.

**`tests/test_agentsh_guard.py`**, in the "the agy policy" section:

- New, `test_the_agy_policy_names_the_real_home_and_holds_no_variable`: `monkeypatch.setenv("HOME", str(tmp_path))`, render with `agy_text()`. Assert `"${HOME}" not in text`; `rule_of(text, "sssf-agent-read")["paths"]` holds `f"{tmp_path}/.sssf/agy/**"` and `f"{tmp_path}/.sssf/agy-bin/**"`; `rule_of(text, "sssf-credentials")["paths"]` holds `f"{tmp_path}/.ssh/**"`. Assert `${PROJECT_ROOT}` is still in the text. Red on the baseline.
- New, `test_the_real_home_fills_every_shared_rule`: with `HOME=/home/u`, for each file rule name the agy and pi policies share whose pi paths hold `${HOME}` (`sssf-credentials`, `sssf-config-search`, `sssf-system-link`, `sssf-mkdir-parents`, `sssf-home-folder`, `sssf-home-read`), the agy rule's paths equal the pi rule's with `${HOME}` replaced by `/home/u`. And `sssf-other-sign-in` names `/home/u/.claude/.credentials.json` and `/home/u/.pi/agent/auth.json`. Red on the baseline.
- New, `test_a_real_home_with_dotdot_refuses_the_agy_file_rules`: `HOME=/home/x/../u`; `agentsh_guard.file_rules(FIXED["git_dir"], "agy", sessions=..., refuse_script=...)` raises `AgentshRefused`; so does `HOME=home/u`; the same calls with `"claude"` and `"pi"` return text. Red on the baseline, where `file_rules` raises nothing.
- New, `test_real_home_is_clean_for_every_spelling`: parametrised like `test_agy_hook_socket_is_the_same_for_every_spelling_of_home`; `real_home()` returns `/home/u`, and the rendered `sssf-agent-read` paths start with `/home/u/.sssf/agy`.
- New, `test_a_real_home_with_glob_characters_is_escaped`: `HOME=/home/u[1]`; `sssf-credentials` names `/home/u\[1\]/.ssh/**`, and no agy file-rule path holds an unescaped `[1]`.
- New, `test_the_server_config_does_not_move_from_3ce54ed`: with `PINNED_SHA256` monkeypatched to `"ab" * 32`, the sha256 of `render_config(TEMPLATE.read_text(), allowed)` is, as rendered on `3ce54ed`:
  - `["sssf-repo-claude", "sssf-repo-pi"]`: `84ac25d01ef121d646839f7a7852860cf1fe38042115080d527f144a6b99f724`
  - `[]`: `1e152bca607da7b46dc43b701214500823193b5d61816400430533700095c8ab`
- Existing tests to update, because they judged the agy policy's `${HOME}` text:
  - The `agy` fixture: take `monkeypatch` and set `HOME` to `HOME` (`/home/u`) before `shipped_text(main, "agy")`. Its `Rules(...)` then finds no `${HOME}` to fill, and every `AGY_P`, `AGY_CALL` and `AGY_BINARY` assertion judges the literal paths. These tests are the real proof that the allows and denies land on the real folders.
  - `test_the_agy_policy_renders`: set `HOME` and compare `config["paths"]` with `[p.replace("${HOME}", HOME) for p in agentsh_guard.AGY_CONFIG]`.
  - Any other agy test in that section that fails for the same reason gets `monkeypatch.setenv("HOME", HOME)`. Don't weaken an assertion.
- Tests that must stay as they are and stay green: `test_the_other_two_policies_do_not_move_from_22e1af0` (the baseline renders these hashes too; checked on `3ce54ed`), `test_a_relative_home_refuses_the_agy_policy_only`, `test_agy_hook_socket_refuses_a_home_it_cannot_clean`, `test_agy_hook_socket_is_the_same_for_every_spelling_of_home`, `test_the_agy_unix_rules_are_three_in_order`, `test_the_other_two_policies_deny_the_agy_files`, `test_guard_for_keeps_the_policies_of_a_validating_roster` and the `hub` fixture's `agentsh_install` tests.

**`tests/test_agy_smoke.py`:**

- New, `test_home_lines_quote_the_real_home_not_the_variable`: with `HOME` set to a temp folder, `smoke.home_lines(text)` for a text holding one line with that folder, one line with `${HOME}` and one with neither returns the first only; a text with 20 such lines returns 12. Red on the baseline, where the function doesn't exist.
- `ctx_with` and `test_home_check`: the sample line becomes a literal one (`"- /h/.ssh/**"`), and the last assertion looks for it and for "home-folder lines". The three status assertions don't change.
- The `world` tests that render the smoke policy already set `HOME` to a temp folder and compare whole texts, so they follow.

## Verification

Run from the repo root. The builder runs under agentsh, so it uses the fast marks; verify runs the whole suite outside it.

1. The files the change touches:

   ```
   uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agentsh_guard.py tests/test_agent_agy.py tests/test_agy_smoke.py -q -p no:cacheprovider -m 'not pushes and not host_only'
   ```

2. The new tests by name (exits 5 on the baseline, where none exists):

   ```
   uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agentsh_guard.py tests/test_agent_agy.py tests/test_agy_smoke.py -q -p no:cacheprovider -m 'not pushes and not host_only' -k "real_home or start_failure or home_lines or 3ce54ed"
   ```

3. Red on the baseline: copy the four new red tests into a checkout of `3ce54ed` outside the repo (the brief's copy command, then `git -C "$D" checkout 3ce54ed -- .claude/skills/sssf/templates .claude/skills/sssf/scripts`), run them and see each fail. Report the result.

4. The hub suite: `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests -q -p no:cacheprovider -m 'not pushes and not host_only'`.

5. The chain's tests: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider`.

6. Byte for byte: `git diff --stat 3ce54ed -- .claude/skills/sssf/templates/adws/adw_modules .claude/skills/sssf/scripts` lists only `agentsh_guard.py`, `agent_agy.py` and `agy_smoke.py`. `agentsh_install.py` is untouched and the Claude Code and pi policies and the server config are hash-pinned, which is the proof for bar item 7.

7. Read the rendered policy once: render the agy policy with `HOME=/home/u` and check by eye that no `${HOME}` is left, that `${PROJECT_ROOT}` is, and that `sssf-agy-hook-socket` is the same line as on the baseline.

## Out of scope

Old holes this change leaves open. A reviewer files them as old, in `docs/open.md`, not as findings against this run.

- The agent reads its own sign-in in the profile, and a globbed read gets past the secret rule (`config.md`, "The smoke test's secret rule").
- The agent's commands can write the profile's runtime state (`conversations/`, `brain/`, `plugin_cli_shims/`, the token), which a later call or `just agy-login` loads.
- A hard link at an allowed path gets round a write deny, and whether agentsh judges a rename's destination is unknown until the smoke run's rename rows report.
- The shared home-folder allows (`HOME_READ` and the rest) are the ones the Claude Code and pi agents have. Whether agy needs each one isn't reviewed here.
- A home folder reached through a link, and a home whose spelling differs between the install and the run.
- `glob_escape` doesn't escape `$`; `check_paths` refuses such a home at run start.
- `_AUTH_FAILED`'s wording is a guess (step 6's first `docs/open.md` row).
- The smoke script starts B, C and D after a start failure (step 6's second row).
- `www.googleapis.com`, the Unix socket rule's matching and every other item `docs/open.md` rows 62 to 65 list.
- No new mechanism: no check that agentsh's `${HOME}` matches the real home, and no probe of the installed policy beyond the smoke row.

## For the engineer

After the merge:

1. **Restamp the hub.** `adws/adw_modules/agentsh_guard.py` and `adws/adw_modules/agent_agy.py` are the hub's copies of the two changed modules, and `adws/` is protected, so the builder leaves them. Until they are updated, the hub's own runs render the old agy policy.
2. **Reinstall the smoke policy.** The smoke repo's installed `sssf-smoke-repo-agy` is the old text. `just agy-smoke` prints the new policy's diff and `sudo` lines on its next run. Install them, then run it again.
3. **Read the smoke report's `${HOME}` row and the two rename rows.** They are the first proof under the real binary that the named denies (`sssf-agent-config`) now fire in place of the default deny.
