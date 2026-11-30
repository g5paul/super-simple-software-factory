# Plan: fix the settings snapshot's `.env` stop, its VM shell, and what its docs claim (v2)

Round three of guard run 7ef4c269 (spec `specs/7ef4c269_settings-file-snapshot-check_v2.md`). The code this plan changes is at head 8bd8678. The brief is `specs/tasks/cc-settings-snapshot-r3.md`.

This revises `specs/74b35a0d_settings-snapshot-agent-env.md` after its spec review. What changed:

- Step 4's `session.ensure` test now builds its config from the shipped `.claude/skills/sssf/templates/sssf.config.yaml` through `agents.load_config`, in a new test, with no inline `SSSFConfig`.
- The `test_sandbox_remote.py` test is dropped. It passed before and after, so it proved nothing about this change.
- The bare-`sh` list in the docs names functions, not line numbers.

## What was read, and what it showed

- `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`, whole. `snapshot_settings` plans with `operator_env()` on the host and `child_env()` in a VM (line 420). `check_settings` plans with the env `run` built: `child_env(request.agent_name, request.adw_id, request.agent_env, guard=..., config_dir=...)` (line 594). `_plan` reads only `CLAUDE_CONFIG_DIR` from that env, and only on the host without agentsh.
- `utils.agent_env` drops every key in `utils.DOTENV_KEYS` unless it is in `allowed` (repo.yaml `agent_env`), `SSSF_*`, `OBS_*` or `CLAUDE_CODE_OAUTH_TOKEN`. So a `.env` that names `CLAUDE_CONFIG_DIR` gives the snapshot one config dir and the check another. **Finding 1 is confirmed by reading.**
- Spec 7ef4c269 v2 does not mention `agent_env`. The agent's Claude Code keeps a `.env` `CLAUDE_CONFIG_DIR` when `repo.yaml` lists it under `agent_env`, so the snapshot must be planned with that list too. `session.ensure` doesn't pass it today.
- **`tree.run` does not resolve a bare `sh`.** `Remote._run` in `sandbox_remote.py` hands `argv[0]` to `run_process` unchanged. Only `Remote.start` uses `VM_SH`. So `_read_vm` must name `VM_SH` itself. **Finding 2 is confirmed by reading.**
- In a VM, `Remote._env` passes only `SSSF_*` and `OBS_*`, so `CLAUDE_CONFIG_DIR` never crosses from the host. The VM read already plans the same paths (`@config`, `@home`) in both functions. The VM needs only the shell fix.
- agentsh: `agentsh_guard.close` ends a call's session with an HTTP `DELETE /api/v1/sessions/<id>` (`_end_session`). Nothing in SSSF's code, `config.md`, `docs/fork.md` or `docs/open.md` shows that the delete ends the session's processes. The docs say **unverified**.
- `docs/open.md` already has rows for leftover processes: the row starting "An agent's processes can outlive its call in a VM" and the row starting "**Local mode only.** An agent's background write lands after the after-call check". The settings row (starting "A Claude Code settings file an agent writes") names the settings-file case but says the stops "were not re-read". No new row is needed. The settings row gets what the reviewer read, and points at the two rows.
- The repo keeps no CHANGELOG.

## Threat model

The agent runs as the engineer's own user on the host, and as the VM's agent user in a VM. It can write any file that user can write, start processes that outlive its call, and change its own environment. It cannot change the ADW process's memory, the repo's `.env` in the main checkout under agentsh, or `repo.yaml` without the after-call check seeing it.

What this guard can't stop at its level:

- A process an earlier agent left running writes a settings file after `check_settings` returns and before `claude` reads it, then puts it back. The check and the read are two moments, and nothing holds the file between them.
- An agent of a concurrent run, or the engineer, writing in the same window.
- Under `sandbox: none` without agentsh, a rewrite of the stored snapshot before a relaunch.
- In a VM on Vercel and E2B, `sudo`.
- A `sh` planted ahead of `/bin` on the VM's `PATH` for every VM command other than the settings read and `Remote.start` (listed under Out of scope).

## Baseline

`64f542b` at `64f542b` (`main` before guard run 7ef4c269 and before this run). Every finding is judged against that commit. This run builds on 8bd8678, and the two merge together, so the review sees both runs' changes at once.

## Bar

Against the baseline, the change must:

- **Not stop an untouched run, whatever the repo's `.env` holds.** With `CLAUDE_CONFIG_DIR` in `utils.DOTENV_KEYS` and set in the environment, and not in `agent_env`: `snapshot_settings` then `check_settings`, no file written, raises nothing. Red on 8bd8678, green after.
- **Still stop on the file the agent's Claude Code really reads.** In that same set-up, a write to `<stand-in home>/.claude/settings.json` raises `SettingsChanged` before a second `claude` starts.
- **Start the VM read with `sandbox_remote.VM_SH`** (`/bin/sh`). Red on 8bd8678 (argv starts `sh`), green after.
- **Keep 7ef4c269's bar.** Every test under "the settings-file check (spec 7ef4c269)" in `test_agent_cc.py` passes unchanged: a FIFO or a `/dev/zero` symlink stops the run, `remote-settings.json` doesn't, a path the snapshot never planned stops the run.

It must never:

- Change a real run. Every flag `_command` passes stays. Sign-in, model, tools, effort, budget, the secret-file denies and the refusal prefix are as on 64f542b. `test_command_passes_exactly_the_baseline_flags` and `test_two_untouched_calls_run_with_the_baseline_env` pin this and must pass unchanged.
- Change what an agent may do, apart from what 7ef4c269 closes. No prompt, roster or rule file is touched.
- Keep an agent's file, run an agent's code, or delete or overwrite an engineer's file, where the baseline does otherwise.
- Read or print the engineer's real `~/.claude/settings.json` or `~/.claude.json` in a test. Tests use the stand-in home (`stand_in_home`).
- Drop the stop for a path the snapshot never planned (`was is None`). It still fails closed.

## The change

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`

**a. `snapshot_settings` plans with the agent's environment.**

- Add a keyword parameter `allowed=()` (the repo's `agent_env` list), beside `note`.
- Replace `env = operator_env() if tree is sandbox.LOCAL else child_env()` with `env = child_env(allowed=allowed)`, on the host and in every VM.
- Don't pass `guard` or `config_dir` to that `child_env` call. Under agentsh `_plan` takes the config dir from `_claude_dir` and never reads the env, and `child_env(guard=...)` raises `AgentshRefused` when there is no token, which is not this function's stop to make.
- Why this equals the check's env for `_plan`: both come from `agent_env(operator_env(), allowed)`. `mark_agent`, the API-key strip and `_with_refusals` never touch `CLAUDE_CONFIG_DIR`. Under agentsh both sides use `_claude_dir`.
- Update the docstring: the paths are planned from the environment the agent's Claude Code gets (`child_env` with the repo's `agent_env`), never the operator's, so a `.env` key the agent doesn't get never moves the watched paths.

**b. `check_settings` passes the list on its own snapshot.** In the branch for callers that reached `run` without `ensure`, add `allowed=request.agent_env` to the `snapshot_settings` call.

**c. `_read_vm` starts `VM_SH`.**

- Add `from .sandbox_remote import VM_SH` to the imports. `sandbox_remote` imports only `obs_relay`, `session_files` and `sandbox`, so there is no cycle.
- The call becomes `tree.run([VM_SH, "-c", _VM_SCRIPT, "sh", *paths], env=env)`. The fourth word, `"sh"`, is the script's `$0` and stays.

**d. Comments.** In the header comment of the settings-file check, the sentence on the config dir says the dir is the one the agent's environment names: the run's `claude-config` under agentsh, else `CLAUDE_CONFIG_DIR` if the agent gets it (a `.env` key only when `agent_env` lists it), else `~/.claude`. Add one line that the VM read starts `/bin/sh` (`sandbox_remote.VM_SH`), since `tree.run` does not resolve a bare name.

Leave the `was is None` message as it is. After this change it fires only when the agent's environment changes within a launch (`agent_env` in `repo.yaml` edited mid-run, for one), and then its advice to relaunch is right.

`operator_env` is still imported for `child_env`. Remove nothing else.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/session.py`

In `ensure`, the `agent_cc.snapshot_settings(...)` call gains `allowed=`, the same list `agents.py` gives each request: `repo_settings.load(Path.cwd()).agent_env`. At that point the process is already in the run's tree (`worktree.enter` ran), which is where `agents.py` loads it from. `ensure`'s other `repo_settings.load` calls read the main checkout, so don't reuse them.

- Read it just before the call. If `repo_settings.load` raises (`ValueError`, `yaml.YAMLError`, `OSError`), pass `()`: the first agent call reports the invalid `repo.yaml` as on the baseline, and an empty list can only make the check stricter.
- `repo_settings` and `Path` are already imported in `session.py` (check; add an import only if one is missing).

### 3. `.claude/skills/sssf/tests/test_agent_cc.py`

Add these under "the settings-file check (spec 7ef4c269)", built from the section's own stand-ins (`stand_in_home`, `_tree`, `_call`, `fake`, `StandInVm`). They call `agent_cc` directly with an `AgentRequest`, as the section's other tests do, and build no `SSSFConfig`. No test starts a real `claude`.

Helper: `_dotenv_names_config_dir(monkeypatch, tmp_path)` sets `utils.DOTENV_KEYS` to `frozenset({"CLAUDE_CONFIG_DIR"})` with `monkeypatch.setattr` (import `utils` from `adw_modules`), sets `CLAUDE_CONFIG_DIR` to `tmp_path / "dotenv-config"` with `monkeypatch.setenv`, and returns that path.

1. `test_a_dotenv_config_dir_the_agent_never_gets_does_not_stop_the_run`
   - Helper, then `agent_cc.snapshot_settings("t1", str(tree), None, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL)`.
   - Two `_call(tmp_path, fake, cwd=str(tree))`. Neither raises. `fake.log()` has two entries, each with `dirs == [None, str(stand_in_home)]` (the agent never got the key).
   - Write `<dotenv-config>/settings.json`. A third call still runs: Claude Code doesn't read that folder, so it isn't watched.
   - Write `stand_in_home / ".claude" / "settings.json"`. The next call raises `SettingsChanged` matching that path, and `fake.log()` still has three entries.
   - Red on 8bd8678: the first call raises "not in the run's settings snapshot".
2. `test_a_run_without_ensure_plans_its_own_snapshot_with_the_agents_env`
   - Helper, no `snapshot_settings` call. Two `_call`s don't raise. Red on 8bd8678 for the same reason.
3. `test_a_dotenv_config_dir_the_repo_passes_to_agents_is_the_one_watched`
   - Helper, then `snapshot_settings(..., allowed=["CLAUDE_CONFIG_DIR"])` and calls with `agent_env=["CLAUDE_CONFIG_DIR"]`.
   - An untouched call runs, with `dirs[0] == str(dotenv_config)`. A write to `<dotenv-config>/settings.json` stops the next call. Red on 8bd8678 (`allowed` is not a parameter).
4. `test_the_vm_read_starts_the_fixed_shell`
   - Give `StandInVm` a `calls` list that `run` appends each `command` to (a list copy). Existing tests don't read it.
   - `snapshot_settings` on a `StandInVm`, then one `agent_cc.run` with `sandbox.current` patched to it, as `test_a_vm_reads_its_files_inside_the_vm` does.
   - Assert `vm.calls` is not empty and every command's first word is `sandbox_remote.VM_SH`, and that `sandbox_remote.VM_SH == "/bin/sh"`. Import `sandbox_remote` from `adw_modules`.
   - Red on 8bd8678: the first word is `sh`.

Change no existing test's assertions. `test_a_path_the_snapshot_never_planned_stops_the_run` must pass as written.

### 4. `.claude/skills/sssf/tests/test_trial.py`

Leave `test_ensure_takes_the_settings_snapshot_unless_agentless` as it is. Add a new test after it, `test_ensure_plans_the_settings_snapshot_with_the_repos_agent_env`:

- **Config:** `cfg = agents.load_config(str(SKILL / "templates" / "sssf.config.yaml"))`, the shipped file, as `test_commit_check.py`'s `cfg` fixture loads it. No inline `SSSFConfig`, `ConfigDefaults` or `ObservabilityConfig`. The shipped file's `data_dir` (`adws/adw_data`) and `observability.db` (`adws/adw_data/sssf.db`) are already the values this file's tests use, so nothing needs overriding. If `ensure` needs another field changed to run in the fixture repo, change that one field on the loaded object with `model_copy(update=...)` and say which in a comment.
- **Repo:** the `repo` fixture, plus a `repo.yaml` at `repo_settings.PATH` holding `agent_env: [CLAUDE_CONFIG_DIR]`, committed before `ensure` (the worktree is cut from a commit).
- **Stand-in:** `monkeypatch.setattr(agent_cc, "snapshot_settings", lambda *a, **k: taken.append((a, k)))`.
- **Act:** `session.ensure(cfg, None, use_worktree=True)`, then `os.chdir(repo)` as the neighbouring test does.
- **Assert:** one call, and its keywords hold `allowed == ["CLAUDE_CONFIG_DIR"]`.
- Red on 8bd8678: `ensure` passes no `allowed`.

### 5. `.claude/skills/sssf/references/config.md`

All in the section "Rules for every agent, `agent_rules`".

**a. The paragraph "Settings files are checked."** Add, in plain sentences:

- What it catches: a change an agent's own calls made, found before the next Claude Code call. It is a compare at one moment, not a lock.
- What it doesn't: a process an earlier agent left running can write a watched file after the check and before `claude` reads it, then put it back, in each mode.
  - On the host, `agent_cc.run` stops no processes when a call ends normally, and `stop_tree`'s walk on an abnormal end misses a `setsid` double fork.
  - In a VM, `pkill -KILL -s <session>` misses a process in a new session, and nothing is stopped after a clean end.
  - Under `local_guard: agentsh`, SSSF deletes the call's agentsh session when the call ends. Whether that ends the session's processes is unverified: neither SSSF's code nor the notes in this repo show it.
- The config dir sentence: it is the dir the agent's own environment names. A `CLAUDE_CONFIG_DIR` set in the repo's `.env` counts only when `agent_env` passes it to agents; otherwise the agent's Claude Code uses `~/.claude`, and that is what's watched.
- In a VM the read starts `/bin/sh`, not a `sh` from the VM's `PATH`.

**b. The "Still open:" paragraph that follows it.**

- The startup-files item reads again as on the baseline with the check's limit named: startup files in the agents' home (`~/.claude/`, `~/.bashrc`, `~/.profile`). Under `~/.claude/` the settings check watches only `settings.json` and the `env` keys of the global config; the Bash tool sources the shell snapshot under the config dir (`shell-snapshots/`), which no check watches.
- The item "a write to a Claude Code settings file after the check and before `claude` reads it" drops "SSSF's stops of leftover processes were not re-read for this change" and points at the paragraph above.
- Add an item for the bare `sh` calls: every VM command other than `Remote.start` and the settings read still starts `sh` by bare name through the VM's `PATH`. Name them by function:
  - In `sandbox_remote.py`: `Remote._run` with `shell=True`; `_open_relay` (`setsid -w sh`, and the script's write) and the relay's stop; `RemoteProcess`'s stream probe and its `pkill` stop; the tool lookups; `open`'s folder set-up and bundle write; `install`; `write_text`; the handoff, bundle and patch packers; the verify checkout; the CPU read. Before writing, list every `"sh"` in the file with a search and name the function each sits in, so none is missed.
  - `sandbox_openshell.py`'s `_exec_argv`: the outer `sh -c` around every exec, the settings read's included.
  - The `["sh", "-c", ...]` commands `permissions.py` and `worktree.py` hand to `tree.run`.
  - Say which matter most: the `pkill` stop is what stops an agent, and the `permissions.py` ones read the tree for the after-call check, so a planted `sh` can answer for them.

**c. The paragraph above (the one on spec fe7d1dba)** says SSSF "starts `setsid` and `sh` as `/usr/bin/setsid` and `/bin/sh`". It gains "for each agent start and the settings read; other VM commands are listed as open below".

### 6. `docs/open.md`

- The settings-file row (starting "A Claude Code settings file an agent writes"): replace "whether SSSF stops leftover processes when a call ends normally was not re-read for this change" with what was read: `agent_cc.run` stops nothing on a normal end; `stop_tree` on an abnormal end is escaped by a `setsid` double fork on the host and a new session in a VM; whether agentsh ends a session's processes on the session's delete is unverified. Say its fix is a separate change, tracked by the two leftover-process rows. Add the shell snapshot under `~/.claude/` to its list of what stays open. Add that a repo `.env` naming `CLAUDE_CONFIG_DIR` no longer stops a run (spec 74b35a0d).
- The two leftover-process rows ("An agent's processes can outlive its call in a VM" and "**Local mode only.** An agent's background write lands after the after-call check") each gain one clause: a leftover process can also write a Claude Code settings file between the settings check and `claude`'s read (see the settings row).
- The row starting "In a VM, `bash` is found through `PATH`" says spec fe7d1dba closed `sh`. Correct it: `sh` is absolute for agent starts and, from this change, the settings read; the bare `sh` calls listed in config.md stay open. No new row: these rows cover both gaps.

Keep each row's Type, Priority, Severity, Status and Since as they are.

## Docs this change makes out of date

- `config.md` and `docs/open.md`, as steps 5 and 6.
- The `snapshot_settings` docstring and the header comment in `agent_cc.py`, as step 1.
- No README, help text or CHANGELOG mentions the snapshot.
- For the documenter: no write-up under `app_docs/` covers 7ef4c269 yet (it hasn't merged). If one is written for the merged pair, it should describe the snapshot as planned from the agent's environment, and the VM read as starting `/bin/sh`.

## Verification

Run from the repo root. The planner and builder run under agentsh, so use the marker filter, and run only the touched files. Verify runs the whole suite.

1. The touched test files:

   `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_cc.py tests/test_trial.py -q -p no:cacheprovider -m 'not pushes and not host_only'`

   Exit status 0.
2. The new tests alone (this is the plan's check; it exits non-zero until they exist and pass):

   `uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_cc.py tests/test_trial.py -q -p no:cacheprovider -m 'not pushes and not host_only' -k 'dotenv_config_dir or without_ensure or fixed_shell or repos_agent_env'`

   Exit status 0, with five tests run.
3. Red on 8bd8678: before editing `agent_cc.py` and `session.py`, write the five new tests and run command 2. All five fail (four on the snapshot's environment or the missing `allowed`, one on `sh`). Say so in the report, with the failing lines.
4. `git diff 64f542b -- .claude/skills/sssf/templates/adws/adw_modules/agent_cc.py` shows no change inside `_command`, `child_env`, `_with_refusals` or `check_login`.
5. `git diff 8bd8678 --stat` names only: `agent_cc.py`, `session.py`, `test_agent_cc.py`, `test_trial.py`, `config.md`, `docs/open.md`, and this run's specs.
6. Verify (not the builder) runs the whole skill suite on the host. The bypass-reviewer couldn't finish it on 8bd8678.

## Out of scope

Holes this change leaves open. A reviewer files them as old holes.

- **Leftover processes.** A process an earlier agent left running writes a settings file between the check and `claude`'s read, on the host, under agentsh and in a VM. This run records it. Stopping those processes is a separate change.
- **The other bare `sh` calls**: in `sandbox_remote.py` (`Remote._run` with `shell=True`, the obs relay, and the `run_process`/`_must` calls step 5 lists), OpenShell's outer `sh -c` (`sandbox_openshell._exec_argv`, which also wraps the settings read's `/bin/sh`), and the `sh -c` commands `permissions.py` and `worktree.py` hand to `tree.run`. Recorded, not fixed.
- The `.claude-custom-oauth.json`, `-local-oauth` and `-staging-oauth` global config names, and `remote-settings.json`. Already recorded.
- The shell snapshot and other files under `~/.claude/` beyond `settings.json` and the `env` keys.
- `sudo` on Vercel and E2B, managed settings under `/etc/claude-code`, `policy-limits.json`.
- A file an agent changes and Claude Code reloads within the same call.
- The stored snapshot under `sandbox: none` without agentsh before a relaunch.
- On a relaunch, a path the stored snapshot lacks takes its value from that launch's first read (`stored.get(p, current[p])` in `snapshot_settings`). An engineer who relaunches with a different `CLAUDE_CONFIG_DIR` or `agent_env` gets a new baseline for the new paths. As on 8bd8678.
- The text guard. Its patches are frozen.

## For the engineer

Nothing in this plan needs a path outside the builder's `writes`. After the merge, in a scratch run:

- An agent that writes a gitignored `.claude/settings.local.json` with an `env` block stops the run before the next agent.
- The same with an `env` key in the run's `claude-config/.claude.json` under agentsh.
- One ordinary hub or sssf-sandbox run, to confirm nothing stops it. If the hub's `.env` names `CLAUDE_CONFIG_DIR`, that run is the live proof of finding 1.
- Whether agentsh ends a session's processes on the session's delete is unverified. A probe (a wrapped `setsid sleep` left behind, then the delete) would settle the sentence in config.md.
