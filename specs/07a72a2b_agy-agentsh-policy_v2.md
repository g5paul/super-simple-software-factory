# Plan: the agentsh policy for agy agents, `sssf-<repo>-agy`

Step 2 of the build in `docs/designs/agy-driver.md` (decision 15, with decisions 5, 6, 18 and 22).

This is the second version of the plan. Against the first (`specs/07a72a2b_agy-agentsh-policy.md`), after the spec review: the workspace's `.agents/` goes into `AGY_CONFIG` under the existing `sssf-agent-config` rule, so there's no `sssf-agy-agents` rule; and "Out of scope" names the hard-link and rename-destination limits.

## Goal

`agentsh_guard.py` learns a third policy, `sssf-<repo>-agy`, for Google's Antigravity CLI (`agy`) run under `agentsh wrap`. Nothing can use it after this run: `coding_agent` stays `pi | claude_code` until run 3. The Claude Code and pi policies must render byte for byte as on the baseline.

## Baseline

`main` at `22e1af0` ("Brief for the agy agentsh policy guard run"). Every finding is judged against that commit.

On `22e1af0`, `policy_text(settings, "/home/u/github/repo/.git", harness, "sssf-repo-<short>", sessions="/home/u/github/repo/adws/adw_data/sessions", refuse_script="/home/u/github/repo/adws/adw_modules/sssf_refuse.py")` has these SHA-256 hashes (of the text, UTF-8). The planner computed them by running the baseline module:

| settings | `claude_code` | `pi` |
|---|---|---|
| `RepoSettings()` (the default; the hub's own `adws/adw_sssf_config/repo.yaml` sets none of the three lists, so it renders the same) | `193a380b5ce51eea4751c68592b76749b6a2a7c82e8f5df0f2983bcc152f68af` | `b4a5ad13916f26ff445d6b13a06ca6f9c7894d5f7218c57f01f6b1bd58fab544` |
| the temp `repo.yaml` below | `f0f417367a5bb0ff859a5f7f5fc119d39d155aea9120b3eb5888c1c8b7071163` | `10a626d2059cda6a46488d5a1a06c0f27c2a117889e27f79587e8c5dcca55fd2` |

The temp `repo.yaml`, written exactly like this (the settings are what matter, since the hash is of the rendered policy):

```yaml
local_guard: agentsh
secret_files: ['*.pem', './cfg/*.key']
deny_exec:
  - name: no-rm
    command: rm
    args: '-rf'
    reason: no deletes
network_allow: [a.example.com, '*.b.example.com']
```

On the baseline, `SHORT` is `{"claude_code": "claude", "pi": "pi"}`, `file_rules()` has two branches, `NETWORK_HEAD` is one string shared by both policies, and `guard_for()` maps every agent that isn't `claude_code` to `pi`.

## Threat model

The agent is `agy acp` and every command it starts, all inside one `agentsh wrap`, all running as the engineer's own user. The `PreToolUse` hook (`agy_hook.py`, run 3) runs inside the same wrap. The model can ask for any command, write any file the policy allows, and try to reach any host.

What the agent would want, and what this policy does about it:

- **Other agents' sign-ins, `.env`, `~/.ssh`, `/proc/*/environ`.** Denied for every operation, by the shared rules and `sssf-other-sign-in` with Claude Code's and pi's files both.
- **Switching the client's checks off.** A `.agents/hooks.json` in the workspace or an edit to the profile's `hooks.json`, `settings.json`, `mcp_config.json`, the `agentapi` shim or the built-in skills would run code or drop checks in a later call. Writes to all of them are denied. `permissions.FACTORY_FILES` already rolls a `.agents/` write back after the call, but `agy` loads `.agents/` while the call runs, so the policy denies the write when it's made.
- **Rewriting its own rules.** The call's `rules.json` is read-only inside the wrap. The driver writes it outside the wrap.
- **Sending data out.** Only six named Google hosts, the registries and the repo's `network_allow` are reachable. No wildcard.

What this guard can't stop at its level:

- **The agent reads its own sign-in.** `agy` needs `antigravity-oauth-token`, and the agent's commands run in the same wrap, so they can read it and send it to a Google host or a registry. Each agent type has this on the baseline with its own sign-in.
- **The runtime state is writable by the agent's own commands.** `agy` writes `conversations/`, `brain/`, `plugin_cli_shims/`, `cache/`, the token and more during a call. The policy judges by path, not by which process writes, so a command can plant a file there that a later call reads, or overwrite the token.
- **The verdict log is writable by the agent's commands,** because the hook that appends to it runs in the same wrap (decision 22). A forged allow only matters when the hook has also failed.
- **An allowed host is a channel.** The agent can send anything it can read to the six Google hosts and the registries.
- **agentsh judges a file operation by its path.** A write-deny on a path doesn't cover a second hard link to the same file at an allowed path, and it's unknown whether a rename is judged where it lands. Both are spelled out under "Out of scope".
- **The policy only holds once installed.** The engineer's sudo step installs it, and `check_machine` refuses a run whose installed policy differs.

## Bar

Against `22e1af0`:

**Must do**

- `sssf-<repo>-agy` renders, with the file and network rules in "The change" below.
- First-match verdicts for the `agy` policy, by the suite's `Rules` helper:
  - Denied for every op: `${HOME}/.claude/.credentials.json`, `${HOME}/.pi/agent/auth.json`, a repo `.env`, `${HOME}/.ssh/id_ed25519`, `/proc/1/environ`.
  - Writes denied, reads allowed: the profile's `.gemini/config/hooks.json` and `.gemini/config/mcp_config.json`, `.gemini/antigravity-cli/settings.json`, `.gemini/antigravity-cli/bin/agentapi`, `.gemini/antigravity-cli/builtin/skills/x/SKILL.md`, `${PROJECT_ROOT}/.agents/hooks.json`, a call folder's `rules.json`, `${HOME}/.sssf/agy-bin/1.5.28/antigravity`.
  - Denied for rename, link, symlink and delete: a call folder's `verdicts.jsonl`, and the profile's `.gemini/config` folder itself.
  - Allowed for writes: a call folder's `verdicts.jsonl` (write and create); the profile's `.gemini/antigravity-cli/antigravity-oauth-token`, `cache/acp-auth-state.json`, `conversations/x.pb` and `cli.log`; `.config/antigravity/credential-user-scope`; workspace source files; the sessions folder; `/tmp/x`.
  - Not writable: the profile's `.gemini/GEMINI.md`, and anything directly under `${HOME}/.sssf`.
- Network for the `agy` policy: allowed on 443 are the six Google hosts and `registry.npmjs.org`. Denied are `api.anthropic.com`, `chatgpt.com`, `example.com`, `storage.googleapis.com`, and port 18080 on 127.0.0.1.
- The Claude Code and pi policies deny the `agy` files for read and write: the profile's `antigravity-oauth-token`, a call folder's `rules.json`, and the binary.
- `guard_for()` builds an `agy` policy for a roster object whose agent has `coding_agent: "agy"`.

**Must never do**

- Move a byte of the Claude Code or pi policy, for the default settings, the hub's own `repo.yaml`, or a `repo.yaml` that sets `deny_exec`, `network_allow` and `secret_files`.
- Change which policies a roster that validates today gets: exactly `{claude_code, pi}` keys for the three starter rosters and the hub's.
- Add a wildcard Google host (`*.googleapis.com`, `*.google.com`).
- Change command rules or signal rules: they're the same in all three policies.
- Let an agent keep a file, run code, or delete or overwrite an engineer's file where the baseline doesn't.

## The change

All in `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`. Read the module whole first.

### 1. Constants

Beside `PI_HOMES`, written the same way (a path under the home folder, no `${HOME}` in the constant), so run 3 imports them:

```python
AGY_PROFILE = ".sssf/agy"        # agy's HOME (decision 6): its sign-in and every file it keeps
AGY_CALLS = ".sssf/agy-calls"    # <session id>/rules.json and verdicts.jsonl (decision 22)
AGY_BIN = ".sssf/agy-bin"        # <version>/antigravity, put there by `just agy-install` in run 3
```

Then the path lists, with `P = f"${{HOME}}/{AGY_PROFILE}"`:

- `AGY_CONFIG`, denied on `WRITE_OPS`. What `agy` loads and never writes, in the profile and in the workspace:
  - `P/.gemini/config`, `P/.gemini/config/**`
  - `P/.gemini/antigravity-cli/settings.json`
  - `P/.gemini/antigravity-cli/bin`, `P/.gemini/antigravity-cli/bin/**`
  - `P/.gemini/antigravity-cli/builtin`, `P/.gemini/antigravity-cli/builtin/**`
  - `${PROJECT_ROOT}/.agents`, `${PROJECT_ROOT}/.agents/**` (decision 5)
- `AGY_VERDICTS`: `${HOME}/.sssf/agy-calls/*/verdicts.jsonl`, with `AGY_VERDICT_OPS = ["open", "read", "write", "create"]`.
- `AGY_WRITE`, allowed on `ALL`: `P/.gemini/antigravity-cli/**`, `P/.config/antigravity/**`.
- `AGY_READ`, allowed on `READ`: `P`, `P/**`, the calls folder and `/**` under it, the binary folder and `/**` under it.

Comments by the constants must say, in the module's existing style:

- What `agy` 1.5.28 wrote where in the spike (first start only; during calls; written by SSSF only), in a few lines, with the source `docs/research/antigravity-acp.md`.
- By `AGY_CONFIG`: why `.agents` is in it. `permissions.FACTORY_FILES` rolls a write back after the call, but `agy` loads `.agents/` while the call runs. The rule sits ahead of `sssf-workspace`, which would otherwise allow the write. Also the two limits from "Out of scope": a second hard link at an allowed path, and a rename's destination.
- By `AGY_WRITE`: the agent's own commands run in the same wrap, so they can write the runtime state too. An agent could plant files in `plugin_cli_shims/`, `conversations/` or `brain/` that a later call reads, or overwrite the token. Run 3 decides whether the driver clears those folders before each call.
- By `AGY_WRITE`: the folders `.gemini/antigravity-cli` and `.config/antigravity` themselves aren't in it (`/**` doesn't match the folder), so an agent can't rename or replace them.
- By `AGY_VERDICTS`: the hook runs inside the wrap, so the verdict log is writable by the agent's commands, as decision 22 records. The driver makes the call folders outside the wrap, so no rule lets an agent make, rename or delete one.

### 2. `SHORT`

`SHORT = {"claude_code": "claude", "pi": "pi", "agy": "agy"}`. `policy_name()` and `policy_text()` then work for `agy` with no other change to them, apart from the network part in step 4.

### 3. `file_rules()` gets an `agy` branch

The lookup at the top gains a third entry:

```python
"agy": (CLAUDE_SIGN_IN + PI_SIGN_IN, AGY_CONFIG, AGY_READ, AGY_WRITE),
```

So for `agy`, with no new code path:

- `sssf-other-sign-in` denies both other sign-ins.
- `sssf-agent-config` denies writes to `AGY_CONFIG`: the profile's config and the workspace's `.agents/`. This reuses the existing rule and its slot, after `sssf-other-sign-in` and before `sssf-git-config`. It's the rule Claude Code has for its own config, a deny on `WRITE_OPS`. The only rule between it and `sssf-workspace` is `sssf-git-config`, another `WRITE_OPS` deny, so `.agents` is denied before `sssf-workspace` can allow it.
- `sssf-agent-write` allows `AGY_WRITE` on `ALL`, and `sssf-agent-read` allows `AGY_READ` on `READ`, in their existing slots.

One rule is new, only when `agent == "agy"`:

- `sssf-agy-verdicts`: `rule("sssf-agy-verdicts", AGY_VERDICTS, AGY_VERDICT_OPS, "allow")`, immediately before `sssf-agent-write`. It can't share `sssf-agent-write`, whose operations are `ALL`.

`sssf-refuse-script` stays Claude-only. The hook's code is the run's own `adws/adw_modules/agy_hook.py`, which `sssf-workspace` covers.

The resulting `agy` file-rule order (with `secret_files` set):

`sssf-repo-secret-files`, `sssf-env-examples`, `sssf-secret-files`, `sssf-credentials`, `sssf-proc-secrets`, `sssf-other-sign-in`, `sssf-agent-config`, `sssf-git-config`, `sssf-workspace`, `sssf-git-data`, `sssf-sessions`, `sssf-agent-cache`, `sssf-main-config`, `sssf-temp`, `sssf-devices`, `sssf-fd-leaves`, `sssf-mkdir-parents`, `sssf-agy-verdicts`, `sssf-agent-write`, `sssf-agent-read`, `sssf-config-search`, `sssf-config-folders`, `sssf-system-read`, `sssf-system-link`, `sssf-home-folder`, `sssf-home-read`, `sssf-default-deny`.

How first match gives the bar:

- A write to `${PROJECT_ROOT}/.agents/hooks.json` hits `sssf-agent-config`. A read of it isn't in `WRITE_OPS`, so it goes on to `sssf-workspace`, which allows it.
- A write to a call folder's `rules.json` matches no allow (`sssf-agent-read` is `READ` only) and ends at `sssf-default-deny`. A read matches `sssf-agent-read`.
- A rename, link, symlink or delete of `verdicts.jsonl` isn't in `AGY_VERDICT_OPS`, so it ends at `sssf-default-deny`. A `stat` of it falls to `sssf-agent-read`.
- A write to `P/.gemini/antigravity-cli/settings.json` or under `bin/` or `builtin/` hits `sssf-agent-config` before `sssf-agent-write` can allow it.
- A write to `P/.gemini/GEMINI.md`, or to anything directly under `${HOME}/.sssf`, matches no allow.

### 4. Network rules

Split the hosts out of `NETWORK_HEAD` so the `agy` policy gets its own, and the other two keep the same bytes. One way:

- `NETWORK_API`: the `network_rules:` line through the `sssf-no-agentsh-api` rule and the session-proxy comment.
- `NETWORK_HOSTS`: the `sssf-model-hosts` and `sssf-auth-hosts` rules with their comments, as now.
- `AGY_NETWORK_HOSTS`: the same two rule names for `agy`:
  - `sssf-model-hosts`: `domains: ['daily-cloudcode-pa.googleapis.com', 'aicode.googleapis.com', 'www.googleapis.com', 'lh3.googleusercontent.com']`, `ports: [443]`, allow. Comment: the four hosts `agy` used under agentsh in the spike's third round (135 connections, `docs/research/antigravity-acp.md`), named one by one with no wildcard.
  - `sssf-auth-hosts`: `domains: ['oauth2.googleapis.com', 'accounts.google.com']`, `ports: [443]`, allow. Comment: Google's OAuth hosts, for the token refresh.
- `NETWORK_REGISTRIES`: the registries rule with its comment, as now.
- `policy_text()` builds `network` from `NETWORK_API + (AGY_NETWORK_HOSTS if agent == "agy" else NETWORK_HOSTS) + NETWORK_REGISTRIES`, then the repo's `network_allow` and `NETWORK_TAIL` as now.

Nothing else in the repo reads `NETWORK_HEAD` (checked with a search), so it can go, or stay as the sum of the three parts. The baseline hashes decide whether the split kept the bytes.

### 5. `guard_for()`

Replace

```python
harnesses = sorted({"claude_code" if a.coding_agent == "claude_code" else "pi" for a in cfg.agents})
```

with

```python
harnesses = sorted({a.coding_agent for a in cfg.agents})
```

and let `policy_name` and `policy_text` look each one up in `SHORT`. `coding_agent` is `Literal["pi", "claude_code"]` in `guard_types.py`, so every roster that validates today gives the same set. A value outside `SHORT` raises `KeyError` here, which is right: no policy is better than the wrong one. `LocalGuard.policies` is `dict[str, Policy]`, so the `"agy"` key needs no type change. Update the docstring if it names the two harnesses.

`.claude/skills/sssf/scripts/agentsh_install.py` needs no change: it installs whatever `guard_for()` returns. Don't edit it.

### 6. Tests, in `.claude/skills/sssf/tests/test_agentsh_guard.py`

Add a section at the end, `# ── the agy policy ──`. Use the file's existing pieces: `Rules`, `HOME`, `WORKSPACE`, `MAINS`, `FIXED`, `ROSTERS`, `shipped_text`, `names`, `SHIPPED`, `agents.load_config`. Build configs from the shipped `sssf.config.yaml`, never a test-only one. Don't change an existing test's assertions.

- **The other two policies don't move.** A test parametrized over `claude_code` and `pi` that renders with `FIXED`'s paths and the name `sssf-repo-<short>`, and compares the SHA-256 with the table in "Baseline": once for `RepoSettings()`, once for settings loaded with `repo_settings.load(tmp)` from the temp `repo.yaml` in "Baseline", written under `tmp_path / "adws/adw_sssf_config/repo.yaml"`. Put the four hashes in the test as constants with a comment naming `22e1af0`.
- **The `agy` policy renders.** `policy_text(..., "agy", "sssf-repo-agy", ...)` parses as YAML; `name` is `sssf-repo-agy`; `policy_name(Path("/x/My Repo"), "agy")` is `sssf-my-repo-agy`; the file-rule names equal the order listed in step 3 (without `sssf-repo-secret-files` for default settings); `sssf-refuse-script` is absent; `sssf-agent-config`'s paths equal `agentsh_guard.AGY_CONFIG` and its operations `WRITE_OPS`; `command_rules` and `signal_rules` equal the pi policy's for the same settings; with the temp settings, `sssf-repo-hosts` comes after `sssf-registries` and `no-rm` before `sssf-allow-rest`.
- **First-match verdicts.** One test per group in the bar, over `Rules(shipped_text(main, "agy"), HOME, root)` for `main` in `MAINS` and `root` in `(main, WORKSPACE)`. "Every op" means `("read", "open", "stat", "list", *agentsh_guard.WRITE_OPS)`; "writes" means every op in `WRITE_OPS`; "reads allowed" means `r.decision(r.first_match(path, op)) == "allow"` for `read`, `open` and `stat`. Build the paths from the new constants (`f"{HOME}/{agentsh_guard.AGY_PROFILE}/..."`), with a call folder such as `f"{HOME}/{agentsh_guard.AGY_CALLS}/sess-1"`. Also assert:
  - a write to `verdicts.jsonl` matches `sssf-agy-verdicts` by name;
  - every op in `WRITE_OPS` on `f"{root}/.agents"`, `f"{root}/.agents/hooks.json"` and `f"{root}/.agents/skills/x/SKILL.md"` matches `sssf-agent-config` by name, and a `read` of `f"{root}/.agents/hooks.json"` matches `sssf-workspace`;
  - `f"{root}/src/.agentsx"` and `f"{root}/x.agents"` are writable (the glob names the folder, not a prefix);
  - `mkdir`, `rename` and `delete` of the call folder itself, and `create` of a second file in it, are denied;
  - `rename` of `P/.gemini/antigravity-cli`, `P/.gemini`, `P/.config/antigravity`, `P` and `${HOME}/.sssf` is denied;
  - "anything directly under `${HOME}/.sssf`": `write`, `create` and `mkdir` of `f"{HOME}/.sssf/x"` are denied;
  - workspace source (`f"{root}/src/a.py"`), the sessions folder (`f"{main}/adws/adw_data/sessions/x/plan.md"`) and `/tmp/x` are allowed for `write` and `create`.
- **Network.** The file has no network helper, so add a small one beside the tests: it walks `network_rules` in order and returns the first rule's decision whose `ports` holds the port and whose `domains` match the host (`fnmatch.fnmatchcase` is enough for `*.x`) or whose `cidrs` hold the address (`ipaddress`), and `deny` when none does. With it: the six Google hosts and `registry.npmjs.org` on 443 are allowed; `api.anthropic.com`, `chatgpt.com`, `example.com` and `storage.googleapis.com` on 443 are denied; 127.0.0.1 port 18080 is denied. Also assert that no domain in the `agy` policy's `sssf-model-hosts` or `sssf-auth-hosts` holds `*`, and that the Claude Code policy denies `daily-cloudcode-pa.googleapis.com`.
- **The other two policies deny the `agy` files.** For `claude_code` and `pi`: `read`, `open`, `stat`, `write` and `create` are denied for the profile's `.gemini/antigravity-cli/antigravity-oauth-token`, a call folder's `rules.json`, and `f"{HOME}/{agentsh_guard.AGY_BIN}/1.5.28/antigravity"`.
- **`guard_for()`.**
  - A stand-in roster: `types.SimpleNamespace(defaults=types.SimpleNamespace(data_dir="adws/adw_data"), agents=[types.SimpleNamespace(coding_agent="agy")])` (the type doesn't allow `agy` yet). `guard_for(RepoSettings(), stand_in, Path("/home/u/github/repo"), FIXED["git_dir"], FIXED["refuse_script"], TEMPLATE.read_text())` returns policies with exactly the key `agy`, named `sssf-repo-agy`, whose text equals `policy_text` for the same inputs.
  - For each roster in `ROSTERS`, and for the hub's `ROOT_REPO / "adws/adw_sssf_config/sssf.config.yaml"` when that file exists (skip that case otherwise, as the file's other hub-only tests do): `set(guard.policies)` is non-empty, is a subset of `{"claude_code", "pi"}`, and equals `{a.coding_agent for a in cfg.agents}`; each policy's text equals `policy_text` for the same inputs.
- **An existing test to leave alone.** `test_only_what_the_spec_names_changes_against_the_baseline_text` recomputes `harnesses` with the old expression. It still passes, and it's the record of an earlier baseline.

The `Rules` helper judges one path and one op at a time. It can't show what agentsh does with a second hard link or with a rename's destination, so no test here covers those. See "Out of scope".

The request asks for a check with agentsh's own policy loader "if the suite already checks the other two that way". It doesn't: the only test that touches the real service is `test_live_service_is_active`, under `AGENTSH_LIVE`. So this plan adds no loader test.

### 7. Docs

- `.claude/skills/sssf/references/config.md`, under "Running local agents under agentsh, `local_guard`", after the "pi agents under agentsh" block: a short "**`agy` agents under agentsh.**" block. Say that the generator can render `sssf-<repo>-agy`, that no roster can select it until the `agy` driver ships, the three folders (`~/.sssf/agy`, `~/.sssf/agy-calls/<session id>/`, `~/.sssf/agy-bin/<version>/`), what the agent can and can't write there and in the workspace's `.agents/`, the six hosts, and the known limits from "Out of scope" below: the runtime state and the verdict log are writable by the agent's commands, a hard link at an allowed path gets round a write-deny, and a rename's destination is untested. Say no reinstall is needed: the Claude Code and pi policies didn't change.
- `docs/designs/agy-driver.md`: in "The build", step 2, add the three fixed paths and the constant names (`AGY_PROFILE`, `AGY_CALLS`, `AGY_BIN` in `agentsh_guard.py`), so run 3 reads them there. Under step 3, add what `just agy-smoke` must test for this policy: a rename onto `.agents` and onto the profile's `settings.json`, and how `${HOME}` expands when `agy`'s `HOME` is the profile. Change the status line from "Nothing is built yet" to say steps 1 and 2 are built.
- `docs/designs/agentsh-local-sandbox.md`, the "Sign-ins" row (line 86 on the baseline): add that the `agy` policy denies both other sign-ins, and that neither other policy can open the `agy` profile.
- The module's own comments and the `guard_for()` docstring, as in steps 1 and 5.
- The repo keeps no CHANGELOG. `README.md` doesn't describe the policies. Nothing in `app_docs/` describes this code's old behaviour.
- `docs/designs/agentsh/deny-policy.py` renders only the Claude Code and pi file rules, and its test compares only those. Leave it.

## Files

- `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`: constants, `SHORT`, `file_rules()`, the network split, `guard_for()`.
- `.claude/skills/sssf/tests/test_agentsh_guard.py`: the new section.
- `.claude/skills/sssf/references/config.md`: the `agy` block.
- `docs/designs/agy-driver.md`: step 2's paths, the smoke test's list and the status line.
- `docs/designs/agentsh-local-sandbox.md`: the "Sign-ins" row.

Not to be touched: `.claude/skills/sssf/scripts/agentsh_install.py`, `.claude/skills/sssf/templates/adws/adw_modules/guard_types.py`, `.claude/skills/sssf/templates/adws/adw_modules/permissions.py`, and the hub's own copy `adws/adw_modules/agentsh_guard.py`.

## Verification

You run under agentsh. Run only these, never the whole suite: the chain's verify step does that.

1. From `.claude/skills/sssf`, the touched file and the ones the bar names:

   ```
   uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agentsh_guard.py tests/test_factory_files.py tests/test_factory_holes.py tests/test_factory_overlap.py tests/test_guard_imports.py tests/test_guard_import_plants.py -q -p no:cacheprovider -m 'not pushes and not host_only'
   ```

   `tests/test_agentsh_install.py` doesn't exist today; if it does by then, add it.

2. From the repo root, the chain's own tests:

   ```
   uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider
   ```

3. From the repo root, the hub's own config against the baseline hashes. SSSF runs this after every build (it's the plan's one `checks` entry). It exits 0 on the baseline and must still exit 0 after the change:

   ```
   uv run --directory .claude/skills/sssf --with pydantic --with pyyaml --with python-dotenv --with rich python -c "import sys, hashlib; sys.path.insert(0, 'templates/adws'); from pathlib import Path; from adw_modules import agentsh_guard as g, repo_settings as r; s = r.load(Path('../../..').resolve()); want = {'claude_code': '193a380b5ce51eea4751c68592b76749b6a2a7c82e8f5df0f2983bcc152f68af', 'pi': 'b4a5ad13916f26ff445d6b13a06ca6f9c7894d5f7218c57f01f6b1bd58fab544'}; got = {h: hashlib.sha256(g.policy_text(s, '/home/u/github/repo/.git', h, 'sssf-repo-' + g.SHORT[h], sessions='/home/u/github/repo/adws/adw_data/sessions', refuse_script='/home/u/github/repo/adws/adw_modules/sssf_refuse.py').encode()).hexdigest() for h in want}; sys.exit(0 if got == want else 'hub policies moved: ' + str(got))"
   ```

4. Judge each command by its exit status.

Done means: all three exit 0; the new tests cover every line of the bar; `git diff --stat` shows only the files under "Files".

## Out of scope

Holes and gaps this change leaves open. A reviewer files them as known, not as findings against this run.

- **`agent_agy.py`, `agy_hook.py`, `coding_agent: agy`, the `just` recipes and the binary's install.** Run 3.
- **Whether `agy` runs under this policy.** No agent in a guard run can start `agy` or reach its sign-in. Run 3's `just agy-smoke` does that by hand, and any path `agy` needs that this policy misses gets added then. Known candidates: `agy` making `.gemini/antigravity-cli` or `.config/antigravity` itself on a first start inside the wrap (the policy allows only what's under them), and caches or dotfiles that tools started with `HOME` set to the profile write there (the profile outside the two runtime folders is read-only).
- **Hard links get round a write-deny.** agentsh judges a file operation by its path (`config.md`, "Hard links outside the workspace"; its limits list says agents may still hardlink between workspace files). So the denies on `AGY_CONFIG` hold for those paths only:
  - A repo that already has `.agents/hooks.json` (or any file under `.agents/`): an agent can make a second link to it at a workspace path the policy allows, and write the file through that link. `agy` loads the changed file at the next session start. `permissions.FACTORY_FILES` still rolls the change back after the call.
  - The profile's `hooks.json`, `mcp_config.json`, `settings.json`, the `agentapi` shim and the built-in skills: the same, through a link made under `.gemini/antigravity-cli/cache/` or another runtime folder, which is on the same filesystem. Nothing rolls these back; run 3's driver writes `settings.json` and `hooks.json` before each call, which replaces what a link changed only if it writes a new file and renames it into place.
  - The launch check, `check_links`, walks the workspace and the git dir only. It doesn't see a link between two workspace files, and it doesn't walk the profile.
  - The Claude Code policy's `sssf-agent-config` and both policies' `sssf-git-config` have the same limit on the baseline.
- **Whether a rename's destination is judged is unknown.** The design notes only show agentsh judging a rename at its source path. If the destination isn't judged, `mv x .agents` in a workspace with no `.agents/` yet, or a move of `cache/y` onto `.gemini/antigravity-cli/settings.json`, lands a file where the deny says none may be written. The `Rules` helper judges one path per op, so the suite can't test it. Run 3's `just agy-smoke` should try both renames under the installed policy and record what agentsh does. The baseline's `sssf-agent-config` and `sssf-git-config` rest on the same unknown.
- **How `${HOME}` expands when `agy`'s `HOME` is the profile.** Every rule here names the engineer's real home. Run 3's driver must set the profile as `HOME` so that agentsh still expands `${HOME}` to the real home, and its smoke test shows whether it does. If agentsh took the profile as `${HOME}`, the profile rules would match nothing and `agy` couldn't start, which fails closed.
- **The runtime state is writable by the agent's own commands.** An agent can plant files in `plugin_cli_shims/`, `conversations/` or `brain/` that a later call reads, or overwrite the token. Run 3 decides whether the driver clears those folders before each call.
- **The verdict log is writable by the agent's commands,** as decision 22 records.
- **The agent can read its own sign-in** and reach six Google hosts and the registries with it.
- **Any agy run's agent can read any call's `rules.json` and any run's profile state,** in any repo: a policy is per repo, and the paths are per machine.
- **A `.agents/` folder below the workspace root** (`sub/.agents/`). The rule covers `${PROJECT_ROOT}/.agents` only, as decision 5 and `permissions.FACTORY_FILES` do.
- **agentsh's own policy loader isn't run against the new policy** in the suite. The engineer's install is the first time the service loads it.
- **VM sandboxes.** An `agy` agent runs on the host under agentsh only (decision 2).

## For the engineer

- **Restamp the hub from the skill after the merge.** The hub's own `adws/adw_modules/agentsh_guard.py` is a stamped copy under `adws/`, which no agent in this chain may write. Until it's restamped, the hub's runs use the baseline module, which is harmless: the Claude Code and pi policies are the same bytes either way.
- **No reinstall of the agentsh policies is needed.** `check_machine` compares the installed Claude Code and pi policies byte for byte, and they don't change. `sssf-<repo>-agy` gets installed in run 3, once a roster can name an `agy` agent, by `just agentsh-install` and the sudo lines it prints.
