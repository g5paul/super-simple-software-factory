# The settings-file check: no new baseline on a relaunch, no empty `CLAUDE_CONFIG_DIR`, and the oauth global configs

Request: `specs/tasks/cc-settings-leftovers.md`. This is a guard change, built by `guard_builder`.

## Summary

Three gaps inside the Claude Code settings-file check in `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py` are closed. None adds a mechanism.

1. `snapshot_settings` stops a relaunch when the stored snapshot file lacks a stored-part path, where it now takes the path's current value as the baseline.
2. `child_env` never hands an agent an empty `CLAUDE_CONFIG_DIR`.
3. The three oauth global config names are watched like `.claude.json`, `env` keys only.

Files the builder touches, and no others:

- `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`
- `.claude/skills/sssf/tests/test_agent_cc.py`
- `.claude/skills/sssf/references/config.md`

## What the installed `claude` bundle shows

Checked before planning, on this machine's `~/.local/share/claude/versions/2.1.332` and `2.1.335` (`claude --version` answers 2.1.335; 2.1.333 is also on disk and was not read). Both bundles hold the same code, with different minified names:

- The suffix list is `["", "-staging-oauth", "-local-oauth", "-custom-oauth"]`, and the global config names are built from it as `` `.claude${suffix}.json` ``. So the names are `.claude.json`, `.claude-staging-oauth.json`, `.claude-local-oauth.json` and `.claude-custom-oauth.json`. The three names in the request are exactly what 2.1.332 reads, and there is no fifth.
- The global config path is `` join(process.env.CLAUDE_CONFIG_DIR || <home>, `.claude${suffix()}.json`) ``. So an oauth-named config sits in the same folder as `.claude.json`: the config dir when `CLAUDE_CONFIG_DIR` is set and non-empty, else the home folder.
- The only other global config name is the legacy `.config.json` in the config dir, already watched.
- The suffix in use comes from the build's oauth config (`OAUTH_FILE_SUFFIX`). The production value is `""`, and `-custom-oauth` is chosen when `CLAUDE_CODE_CUSTOM_OAUTH_URL` is set. SSSF does not try to work out which one a call will pick; it watches all four.
- The global config path uses `||`, so an empty `CLAUDE_CONFIG_DIR` falls back to the home folder there, while the request reports the user settings file is then read from `<cwd>/settings.json`. The two disagree on an empty value. That is the reason to drop the key in `child_env` and not to plan paths for it.

The builder repeats this check (step 0) and says in its report what it found. If its bundle shows a name this list lacks, it adds that name too: the list is a floor.

## Threat model

The agent runs as the engineer's own user. Under `sandbox: none` without agentsh it can write any file the engineer can, including every watched settings file, the repo's `.env`, and the stored snapshot under `~/.config/sssf-sandbox/settings-watch/`. Under `local_guard: agentsh` it cannot write `~/.claude`, `~/.claude.json` or the snapshot folder, but it can write its tree's `.claude/` and the run's own `sessions/<adw_id>/claude-config`. In a VM it owns the VM's home and the clone.

What the agent gains from a settings file it writes: Claude Code applies the file's `env` to the next agent, and `env` sets `CLAUDE_CODE_SHELL_PREFIX` and `SSSF_REFUSE_RULES`, which turns off the refuse rules, or runs the agent's own program in front of every Bash call.

What this change stops:

- An agent of an earlier launch writes a watched file whose path the stored snapshot lacks, and the relaunch takes it as the baseline.
- An empty `CLAUDE_CONFIG_DIR`, from the operator's shell or from `.env` through `agent_env`, moves Claude Code's user settings to `<cwd>/settings.json`, which an agent can write and nothing watches.
- An agent writes an `env` key into an oauth-named global config, which nothing watches.

What the guard can't stop at its level: it is a compare at one moment, not a lock. It can't stop a write after the compare, a rewrite of the stored snapshot under `sandbox: none` without agentsh, or an agent that sets the oauth URL variables for its own child processes (those are not SSSF's agents). All of that is under Out of scope.

## Baseline

`main` at `91d99ca` ("Brief: the settings check stops a relaunch on a path its snapshot lacks, drops an empty CLAUDE_CONFIG_DIR, and watches the oauth global configs"). Every finding is judged against that commit.

On the baseline, in `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`:

- `snapshot_settings` ends with `{p: stored.get(p, current[p]) for p in current}`, so a stored-part path missing from an existing snapshot file gets today's value.
- `child_env` passes `CLAUDE_CONFIG_DIR=""` through, and `_plan` tests `if set_dir:`, so it plans `~/.claude` while Claude Code reads elsewhere.
- `settings_sources` has one `keys` source for the global config, `.claude.json`, and the comment above `SNAPSHOT_HOME` lists the oauth names as open.

## Bar

Against the baseline the change must:

- Stop a relaunch, before any `claude` process starts, when the stored snapshot file exists and lacks a stored-part path. The message names the snapshot file to delete and includes `_look_first`. This holds whether the missing path's file exists now or not.
- Give no agent an empty `CLAUDE_CONFIG_DIR`, from the operator's environment or from `.env` through `agent_env`. Under an agentsh guard the key is the run's config dir, as now.
- Stop the run when an `env` key (top-level or `projects[*].env`) of any oauth global config changes between the snapshot and a later call, on the host under `none`, under agentsh, with `CLAUDE_CONFIG_DIR` set, and in a VM.

It must never:

- Stop a run for a change to a non-`env` key of `.claude.json` or of an oauth global config, or for `remote-settings.json`.
- Stop a run on a machine that has none of the oauth files: absent counts as `{}`.
- Stop a VM relaunch whose home part is unchanged, or let a changed home part through.
- Change how the snapshot file is written, read or keyed. The first launch writes the same bytes as `main` for the sources `main` has, in the same order, with the three new paths after them.
- Keep an agent file, run agent code, or delete or overwrite an engineer file, where the baseline does otherwise. The change reads files and raises; it writes nothing new.
- Break any existing test.

Known and accepted: a host relaunch of a run whose snapshot was taken before this change stops once, because its stored file lacks the three oauth paths. The engineer checks, deletes the file and relaunches. A VM run is not affected by this, because the oauth paths are in its home part, which is never stored.

## Steps

### 0. Check the bundle

Before editing, read the installed `claude` bundle (the file `command -v claude` resolves to, and 2.1.332 if it is on disk under `~/.local/share/claude/versions/`). Search it as binary text for `-custom-oauth` and for `.config.json`, and confirm the suffix list and the path function described above. Report what you found. Watch every global config name the bundle uses; add any name missing from the list below.

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`: the oauth global configs

- Add a module constant beside `SNAPSHOT_HOME`, in the bundle's order after `.claude.json`:

  ```python
  # Claude Code's global config is `.claude<suffix>.json`; the bundle's suffix list is "", "-staging-oauth",
  # "-local-oauth", "-custom-oauth" (read from claude 2.1.332 and 2.1.335). All are watched.
  OAUTH_GLOBAL_CONFIGS = (".claude-staging-oauth.json", ".claude-local-oauth.json", ".claude-custom-oauth.json")
  ```

- In `settings_sources`, keep the signature. After the three home sources, append one `keys` source per oauth name, in the folder of `global_config`, with the same `part`:

  ```python
  folder = global_config.rsplit("/", 1)[0]
  out += [("global config env", f"{folder}/{name}", "keys", part) for name in OAUTH_GLOBAL_CONFIGS]
  ```

  They go **after** `legacy global config env`, so the stored file keeps `main`'s order for `main`'s sources. The source name stays `global config env`; the path in the message tells them apart.
- Nothing else is needed for the folder rule. `_plan` already passes `@home/.claude.json` in a VM, `<claude_dir>/.claude.json` under agentsh, `<set_dir>/.claude.json` when `CLAUDE_CONFIG_DIR` is set, and `<home>/.claude.json` otherwise. `_VM_SCRIPT` already resolves `@home/*`, and `_shown` already turns `@home/x` into `~/x`. `_fingerprint` already reads an absent `keys` file as `{}`. Do not change `_plan`, `_VM_SCRIPT`, `_shown` or `_fingerprint`.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`: a relaunch stops on a missing stored path

- Add one helper that builds the "not in the snapshot" stop, and use it in both places, so the two messages can't drift:

  ```python
  def _not_in_snapshot(name: str, path: str, tree, file) -> SettingsChanged:
      where = " (in the VM)" if path.startswith("@") else ""
      return SettingsChanged(
          f"the {name} {_shown(path)}{where} is not in the run's settings snapshot (the agent's environment "
          "or the main checkout differs from the one the snapshot was planned with, or an SSSF update "
          f"watches a path it didn't then). {_look_first(tree)}"
          f"Then delete {file} and relaunch to take a new snapshot.")
  ```

  The phrases `is not in the run's settings snapshot` and `Then delete <file> and relaunch` must stay: existing tests match the first.
- In `check_settings`, replace the inline `raise SettingsChanged(...)` under `if was is None:` with `raise _not_in_snapshot(name, path, tree, state["file"])`.
- In `snapshot_settings`, in the `if file.exists():` branch, after `stored` is loaded and before anything else, stop on the first stored-part source the file lacks:

  ```python
  for name, path, _kind, part in sources:
      if part == "stored" and path not in stored:
          raise _not_in_snapshot(name, path, tree, file)
  ```

  This runs before `_SNAPSHOTS[adw_id]` is set, so no state is kept for the launch. It runs after the `home_before` compare, which stays first and unchanged.
- Leave the `else:` branch (the first launch) as it is, byte for byte. Leave the last line as it is: after the new check every stored-part path is in `stored`, and a `home` part path is taken from `current`, as now. Do not rewrite, extend or delete the stored file.
- Update the `snapshot_settings` docstring: one sentence saying an existing snapshot file that lacks a stored-part path stops the launch.

### 3. `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`: no empty `CLAUDE_CONFIG_DIR`

- In `child_env`, after the `env.update(agentsh_guard.claude_env(...))` line and before `return env`, drop the key when its value is empty:

  ```python
  # An empty CLAUDE_CONFIG_DIR is dropped, not watched. Claude Code reads its user settings from
  # <cwd>/settings.json then, and its global config from the home folder (`CLAUDE_CONFIG_DIR || home`
  # in the bundle), so the files an empty value selects differ by file and may differ by version.
  # Unset is one known state: ~/.claude, which _plan watches.
  if not env.get("CLAUDE_CONFIG_DIR"):
      env.pop("CLAUDE_CONFIG_DIR", None)
  ```

  Placed last, it covers the operator's value, a `.env` value `agent_env` lists, and a guard call with an empty `config_dir`. `run` and `check_login` always pass a non-empty `config_dir` under agentsh, so the agentsh value is set as now.
- Extend the `child_env` docstring with one clause: an empty `CLAUDE_CONFIG_DIR` is never passed on.
- Do not change `_plan`'s `if set_dir:` test, `agent_pi.child_env`, `utils.agent_env` or `agentsh_guard.claude_env`.

### 4. `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`: the comment block above `SNAPSHOT_HOME`

- In the "keys only" line, name the four global config names: `.claude.json` and the three oauth names, in the same folder.
- Delete the line "Also open: the `.claude-custom-oauth.json`, `-local-oauth` and `-staging-oauth` global config names."
- In the config-dir sentence, add that an empty `CLAUDE_CONFIG_DIR` never reaches an agent (`child_env` drops it).
- In "Where the snapshot lives", add: a relaunch stops when the stored file lacks a stored-part path; it never takes that path's current value as the baseline.
- Change "as of claude 2.1.332" to name the versions the builder read.

### 5. `.claude/skills/sssf/tests/test_agent_cc.py`: tests

Add the tests in the settings-file section, under a new heading comment naming this spec. Each runs on the host with `LocalGuard(mode="none")` unless it says agentsh (then the existing `_agentsh(monkeypatch)` stand-in), in `tmp_path`, with the existing `fake` stand-in `claude`, `stand_in_home`, `_worktree`, `StandInVm` and `_vm_with_clone` helpers. No network. Do not weaken or delete an existing test.

To let the stand-in write more than one file, add an optional `FAKE_CC_WRITES` to `FAKE_CLAUDE`: a JSON object of path to text, each written like `FAKE_CC_WRITE` is. `FAKE_CC_WRITE` keeps working unchanged.

Red on `main`, green after:

1. `test_a_relaunch_stops_on_a_stored_path_the_snapshot_lacks`, parametrized on "the file holds an `env` key now" and "the file is absent now". Use `_worktree`; take the snapshot with `snapshot_settings("t1", str(wt), main, ...)`; load the stored file, remove the entry for `<main>/.claude/settings.local.json`, and write it back; in the first case write `{"env": {"CLAUDE_CODE_SHELL_PREFIX": "/x"}}` to that settings file; clear `agent_cc._SNAPSHOTS`; note the stored file's bytes. Then `agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(wt)))` raises `SettingsChanged` matching `not in the run's settings snapshot`. Assert the message holds the stored file's path, `settings.local.json` and `git status --ignored`; assert `argv.jsonl` does not exist; assert the stored file's bytes are unchanged. Also assert a direct `snapshot_settings(...)` call raises the same and leaves `"t1"` out of `_SNAPSHOTS`.
2. `test_a_vm_relaunch_stops_on_a_clone_path_the_snapshot_lacks`: the same with `_vm_with_clone`, removing `<clone>/.claude/settings.local.json` from the stored file. The message holds `run branch's commits` and the stored file's path.
3. `test_an_empty_config_dir_never_reaches_the_agent`:
   - `monkeypatch.setenv("CLAUDE_CONFIG_DIR", "")`; `"CLAUDE_CONFIG_DIR" not in agent_cc.child_env()`.
   - With `utils.DOTENV_KEYS` patched to `frozenset({"CLAUDE_CONFIG_DIR"})` (as `_dotenv_names_config_dir` does) and the empty value set, `"CLAUDE_CONFIG_DIR" not in agent_cc.child_env(allowed=["CLAUDE_CONFIG_DIR"])`.
   - With `_agentsh(monkeypatch)` and the empty value set, `agent_cc.child_env(guard=guard, config_dir=str(tmp_path / "cfg"))["CLAUDE_CONFIG_DIR"] == str(tmp_path / "cfg")`.
   - End to end: with the empty value set, `_call(tmp_path, fake)` then `fake.log()[0]["dirs"] == [None, str(stand_in_home)]`, and a `settings.json` then written under `stand_in_home / ".claude"` stops the next call.
   - A non-empty value still passes through: `child_env()["CLAUDE_CONFIG_DIR"]` equals it.
4. `test_an_oauth_global_config_env_key_stops_the_run`, parametrized over `agent_cc.OAUTH_GLOBAL_CONFIGS` written out as three literal names (so a dropped name fails the test), times three places: `none` (file in `stand_in_home`), agentsh (file in `tmp_path / "sessions" / "t1" / "claude-config"`), and `CLAUDE_CONFIG_DIR` set to a temp folder (file in that folder). Use `_two_calls_stop` with `{"env": {"A": "1"}}`. Add one case with `{"projects": {"/elsewhere": {"env": {"A": "1"}}}}`.
5. `test_other_keys_of_an_oauth_global_config_do_not_stop_the_run`, per name: the first call's stand-in writes `{"numStartups": 3, "projects": {"/x": {"allowedTools": []}}}`; the second call starts; `len(fake.log()) == 2`.
6. `test_a_vm_oauth_global_config_env_key_stops_the_run`, per name, with `_vm_with_clone`: snapshot, write `{"env": {"K": "v"}}` to `vm.home / name`, and the call raises with `~/<name> (in the VM)` in the message and no `@home`. A second part: a non-`env` key written there doesn't stop the call. A third: written between `read_vm_home` and `snapshot_settings(..., home_before=before)`, the `env` key stops the launch with `while worktree_setup ran`.

Stays green (pass on `main` except where they name an oauth file, and must pass after):

7. `test_claude_codes_own_rewrites_do_not_stop_the_second_call`: with `FAKE_CC_WRITES`, the first call's stand-in rewrites `.claude.json` (non-`env` keys), `.claude/remote-settings.json`, and one oauth global config (non-`env` keys); the second call starts.
8. `test_a_vm_relaunch_with_an_unchanged_home_does_not_stop`: a VM home that already holds `.claude/settings.json` and an oauth global config with an `env` key before the first launch; snapshot, call; clear `_SNAPSHOTS`; snapshot again with the same VM and call again: no stop, two `claude` starts, stored file bytes unchanged and holding only clone paths. Then change the home's `settings.json` and the next call stops.
9. `test_the_first_launch_writes_the_snapshot_file_as_before`: a tree with a `.claude/settings.json`, a home `.claude.json` with an `env` key; take the snapshot; the stored file's text equals `json.dumps({"version": 1, "paths": expected}, indent=1)`, where `expected` is built in the test with `hashlib` (not with `agent_cc._fingerprint`), in this key order: the tree's `settings.json`, `settings.local.json`, `<home>/.claude/settings.json`, `<home>/.claude.json`, `<home>/.claude/.config.json`, then the three oauth paths in `OAUTH_GLOBAL_CONFIGS` order. A `file` value is `"absent"` or `"sha256:" + sha256(bytes)`; a `keys` value is `"sha256:" + sha256(json.dumps(keep, sort_keys=True))` with `keep` `{}` for an absent file. Mode is `0o600`.

`test_a_clean_before_and_after_stores_exactly_the_two_clone_paths_absent` already pins that a VM stores only the clone's two paths; it must pass unchanged.

### 6. `.claude/skills/sssf/references/config.md`: the settings-files paragraph

All edits are in the paragraph that starts "Settings files are checked." and the "Still open:" paragraph after it.

- In the sentence that names `.claude.json` ("and the `env` keys only (top-level and every `projects[*].env`) of the global config `.claude.json` and the legacy `.config.json`"), merge the oauth names in: the global config is `.claude.json`, or `.claude-staging-oauth.json`, `.claude-local-oauth.json` or `.claude-custom-oauth.json` in the same folder. Do not add a sentence for them.
- After the sentence about a `CLAUDE_CONFIG_DIR` set in the repo's `.env`, say that an empty `CLAUDE_CONFIG_DIR` never reaches an agent: SSSF drops it, so the agent's Claude Code uses `~/.claude`, which is watched.
- After "every later launch compares against it", say that a relaunch whose snapshot file lacks a path the launch watches stops before any agent starts and never takes that path as it is now, and that a host run whose snapshot was taken before this change stops once that way.
- In the "To accept a change" sentence, where it names "the `env` keys of the config dir's `.claude.json` and `.config.json`", say "the global config's and `.config.json`'s `env` keys" so it covers the oauth names.
- In "Still open:", remove these three items, which this change closes: "the `.claude-custom-oauth.json`, `-local-oauth` and `-staging-oauth` global config names", "an empty `CLAUDE_CONFIG_DIR` (Claude Code then reads `<cwd>/settings.json`, which isn't watched)", and "a relaunch that takes a new baseline for any path the stored snapshot lacks". Leave every other item.

## Docs this change makes out of date

- The comment block above `SNAPSHOT_HOME` and the `child_env` and `snapshot_settings` docstrings (steps 2 to 4).
- `.claude/skills/sssf/references/config.md` (step 6). No other file under `.claude/skills/sssf/` names the oauth configs or the two other gaps.
- The repo keeps no CHANGELOG.
- For the documenter: the earlier write-ups in `app_docs/` for the settings-file check (spec 7ef4c269 and its follow-ups) describe these three gaps as open. Note in the new write-up that they are closed; do not edit the old ones.

## Verification

Run from `.claude/skills/sssf`, as the repo's guard chain does:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_cc.py tests/test_trial.py tests/test_secret_files.py -m 'not pushes and not host_only'
```

- On `91d99ca` this passes (139 passed for the first two files). After the change it passes with the new tests included.
- Before writing the fix, run the new tests of step 5, items 1 to 6, against the unchanged module and confirm each fails for its own reason: a `claude` start where a stop was expected, `CLAUDE_CONFIG_DIR` present and empty, or no stop for an oauth file. Items 7 to 9 pass afterwards; item 9's expected order proves the first five entries are `main`'s.
- `tests/test_secret_files.py` is included because it calls `agent_cc.child_env`. `tests/test_agentsh_guard.py` also calls it (`test_claude_code_child_env_under_agentsh`); the whole suite, that file included, is left to verify, outside agentsh and with no `-m`.
- Read the final diff of `agent_cc.py`: it touches only `settings_sources`, `snapshot_settings`, `check_settings`'s one raise, `child_env`, the new constant and helper, and comments.

## Out of scope

Old holes this change leaves open, each for its own change:

- A write after the compare and before `claude` reads, including from a process an earlier agent left running (the leftover-process rows).
- A file Claude Code reloads within one call.
- The stored snapshot under `sandbox: none` without agentsh, before a relaunch: an agent can still rewrite it, including adding an entry for a path so the new check finds one.
- Managed settings, and `sudo` on Vercel and E2B.
- `policy-limits.json` and `remote-settings.json`.
- pi's settings file, shell startup files, and the shell snapshot under `~/.claude/`.
- A `.claude.json` over 8 MiB, and the same for an oauth global config.
- A process `worktree_setup` leaves running in a resumed VM.
- A VM delete-and-relaunch taking a committed settings file as its baseline.
- A VM image that sets `CLAUDE_CONFIG_DIR` itself, empty or not: `child_env`'s value never crosses into a VM, and `_VM_SCRIPT` follows the image's.
- An agent that sets `CLAUDE_CONFIG_DIR` or `CLAUDE_CODE_CUSTOM_OAUTH_URL` for a `claude` it starts itself: that process is not an SSSF agent.
- A snapshot file keyed by another main checkout: the file is keyed by the checkout's path, so a moved checkout has no stored file and its launch counts as a first launch. The request says to change nothing in how the file is keyed.

## For the engineer

- `docs/open.md`: the row that starts "A Claude Code settings file an agent writes" still lists the three gaps. The request leaves that row to you.
- The hub's own install under `adws/adw_modules/` runs the old `agent_cc.py` until you update it from the skill.
- After that update, each host run in flight stops once at its next relaunch with "is not in the run's settings snapshot", because its stored file lacks the three oauth paths. Check the files the message lists, delete the named snapshot file, and relaunch. Say this in the commit message for the build: "A relaunch of a run whose snapshot was taken before this change stops once, because its stored file lacks the new paths."
