# The settings-file check, part 2: a relative `CLAUDE_CONFIG_DIR`, the relaunch stop message, and the missing tests

Request: `specs/tasks/cc-settings-leftovers-2.md`. This is a guard change, built by `guard_builder`. It follows guard run 4d1ba475 (spec `specs/4d1ba475_cc-settings-leftovers.md`, merged at 1df7de9).

This is the second version of the plan. It replaces `specs/a222bb86_cc-settings-leftovers-2.md`. The spec review asked for one change: tests 13 and 16 must fail against 91d99ca, as the brief's bar requires. Tests 13 and 16 and Verification step 4 changed for that. One message wording also changed, for the review's optional note on a key that both the shell and `.env` set. Nothing else did.

## Summary

Four things change in the Claude Code settings-file check. None adds a mechanism.

1. A `CLAUDE_CONFIG_DIR` the agent would get that is not an absolute path stops a host run at the settings snapshot, before the first agent.
2. The relaunch stop for a stored snapshot that lacks stored paths names every missing path and all three causes, and the host checklist names the global configs by path.
3. Tests for the behaviours 1df7de9 added without a test, plus tests for 1 and 2.
4. Comments, docstrings and `references/config.md` are brought in line.

Files the builder touches, and no others:

- `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`
- `.claude/skills/sssf/tests/test_agent_cc.py`
- `.claude/skills/sssf/references/config.md`

## What the installed `claude` bundle shows

Checked before planning on `~/.local/share/claude/versions/2.1.335` (`claude --version` answers `2.1.335 (Claude Code)`).

- The config dir getter is `memo(() => (process.env.CLAUDE_CONFIG_DIR ?? join(homedir(), ".claude")).normalize("NFC"), ...)`. There is no `path.resolve`, no `~` expansion and no trim on that value. The global config path is `` join(process.env.CLAUDE_CONFIG_DIR || <home>, `.claude${suffix()}.json`) ``, also unresolved.
- So Claude Code uses a relative value as given, and each file open resolves it against the `claude` process's working folder. That is the agent's working folder, the worktree. The reviewer's stand-in modelled this correctly.
- One probe confirmed it: in an empty temp folder `wt`, with a stand-in `HOME`, `CLAUDE_CONFIG_DIR=cfg claude auth status` created `wt/cfg/.claude.json` and `wt/cfg/backups`. Nothing was written under the stand-in home.
- Not found: any place where the bundle resolves the value against another folder. One daemon-only path rejects a non-absolute value from a client's environment; it doesn't apply to `claude -p`.

The builder repeats this check as step 0 and says in its report what it found, with the version it read. If its bundle resolves a relative value against some other folder, it says so and stops on a relative value all the same.

## Threat model

The agent runs as the engineer's own user. Under `sandbox: none` without agentsh it can write any file the engineer can. On every host mode it can write its own working folder, the worktree, and so any `<worktree>/<value>/` folder.

What the agent gains from a settings file it writes: Claude Code applies the file's `env` to the next agent, and `env` sets `CLAUDE_CODE_SHELL_PREFIX` and `SSSF_REFUSE_RULES`. That turns off the refuse rules or runs the agent's program in front of every Bash call.

What this change stops:

- With a relative `CLAUDE_CONFIG_DIR` (set by the operator, or in `.env` and passed by `agent_env`), the check reads `<ADW working folder>/<value>/...`, the main checkout, while Claude Code reads `<worktree>/<value>/...`. An agent writes `<worktree>/<value>/settings.json` or `.claude.json` with an `env` key, the check sees nothing, and the next agent gets it. The agent can't set the value itself; it needs the operator's slip, such as `CLAUDE_CONFIG_DIR=~/.claude-x` in `.env`, which python-dotenv doesn't expand.
- After an SSSF update, an engineer who follows the stop message's checklist accepts as the new baseline a global config that an agent wrote while it wasn't watched. The message now names every unwatched-until-now path and tells the engineer to look at the global configs.

What the guard can't stop at its level: it is a compare at one moment, not a lock. It can't stop a write after the compare, a rewrite of the stored snapshot under `sandbox: none` without agentsh, or an engineer who deletes the snapshot file without looking. It can't see how a later Claude Code version resolves the value; the stop on a relative value doesn't depend on that. All of this is under Out of scope.

## Baseline

`main` at `c896e80` ("Record guard run 4d1ba475's reviews, and brief the settings check's part 2"). Every finding is judged against that commit.

On the baseline, in `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`:

- `_plan` passes a non-empty `CLAUDE_CONFIG_DIR` to `settings_sources` as given, and `_read_local` opens the paths relative to the ADW process's working folder.
- `snapshot_settings` raises `_not_in_snapshot` for the first stored path the snapshot file lacks. `_not_in_snapshot` gives one cause, "the environment the agent gets differs from the one the snapshot was planned with".
- `_look_first(tree)` on the host names the two tree files, the main checkout's and the config dir's `settings.json`, and no global config.
- `tests/test_agent_cc.py` and `tests/test_trial.py` pass: 144 passed, 7 deselected, with the command under Verification.

## Bar

Against the baseline the change must:

- Stop a host run without agentsh, before any `claude` process starts and before a snapshot file is written, when the `CLAUDE_CONFIG_DIR` the agent would get is non-empty and doesn't start with `/`. Nothing is stripped first, so `" "`, `cfg`, `./cfg`, `.` and `~/.claude-x` all stop. The message shows the value, says where it came from (the operator's environment, or `.env` through `agent_env`), and says to make it absolute.
- Stop a relaunch whose stored snapshot lacks stored paths with one message that lists every missing path, gives all three causes, and whose host checklist names the five global configs by the paths the plan uses.
- Give every behaviour 1df7de9 added a test that fails against 91d99ca's `agent_cc.py`. The two that pin something 91d99ca also did, a clean VM relaunch and a clean host relaunch, pass on both; the brief asks for them under "stays green".

It must never:

- Stop a run with an absolute `CLAUDE_CONFIG_DIR`, an empty one (still dropped by `child_env`), or none.
- Stop a run under an agentsh guard for the operator's relative value; the run's own config dir replaces it there and is absolute.
- Stop a VM run for the operator's relative value. The operator's `CLAUDE_CONFIG_DIR` never reaches a VM (`_shown`'s docstring: `Remote._env` passes only `SSSF_`/`OBS_` keys), so there is nothing to disagree about. This is how this plan reads the request's "on the host".
- Change what is watched, how a fingerprint is made, the snapshot file's format, or the VM checklist.
- Change the text of `check_settings`'s "not in the run's settings snapshot" stop, apart from the cause in brackets and the longer host checklist.
- Keep an agent file, run agent code, or delete or overwrite an engineer file, where the baseline does otherwise. The change only adds stops and words.

Every existing test passes unchanged. The builder edits no existing test body.

## Out of scope

A reviewer files each of these as an old hole:

- The rest of the `docs/open.md` row that starts "A Claude Code settings file an agent writes": a write after the compare, leftover processes, managed settings, `policy-limits.json`, `remote-settings.json`, pi's settings, shell startup files, a `.claude.json` over 8 MiB, the stored snapshot under `sandbox: none` without agentsh, and a snapshot file keyed by another main checkout.
- The `keys`-only watch of the global configs, which leaves `mcpServers` and other keys unwatched.
- A VM image that sets `CLAUDE_CONFIG_DIR` itself, relative or not. `_VM_SCRIPT` follows the VM's own value, in whatever folder `tree.run` starts the shell, and nothing checks that it is absolute.
- A `CLAUDE_CONFIG_DIR` an agent sets for its own child processes. Those aren't SSSF's agents.
- An absolute value that passes through a link or `..` an agent controls.
- `agent_pi`'s own config folder variables.
- The shared cause text in `check_settings`'s within-launch "not in the run's settings snapshot" stop. It lists the SSSF version, which can't differ inside one launch. The brief asks for the shared text.
- `docs/open.md`, which the engineer changes.

## Steps

### Step 0: repeat the bundle check

Run `claude --version` and search the installed bundle for `CLAUDE_CONFIG_DIR`, as "What the installed `claude` bundle shows" does. Report the version and whether the value is resolved. Use that version in the `SNAPSHOT_HOME` comment (step 4).

### Step 1: stop on a relative `CLAUDE_CONFIG_DIR`

In `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`:

- Add `utils` to the `from . import ...` line, so the code reads `utils.DOTENV_KEYS` when called. Tests replace that attribute, so don't import the name itself.
- In `_plan`, in the host branch that reads `set_dir` (after the `claude_dir` return, so agentsh never reaches it, and after the VM return), raise before `settings_sources` when the value isn't absolute:

```python
set_dir = (env or {}).get("CLAUDE_CONFIG_DIR")
if set_dir and not set_dir.startswith("/"):
    source = ("a key the repo's .env names and repo.yaml's agent_env passes to agents (a shell "
              "export of the same name overrides .env's value)"
              if "CLAUDE_CONFIG_DIR" in utils.DOTENV_KEYS else "the operator's environment")
    raise SettingsChanged(
        f"CLAUDE_CONFIG_DIR is {set_dir!r}, from {source}, and is not an absolute path. Claude Code "
        f"uses the value as given, so the agent's Claude Code would read its settings under {cwd}, "
        "its working folder, where an agent can write them, and this check would read another folder. "
        "Set it to an absolute path (a `~` in .env is not expanded) or unset it, then run again. "
        "The run stops before `claude` starts.")
```

- `_plan` is the one place both callers pass through. `snapshot_settings` calls it before any file is read and before the snapshot file is written, so the stop comes at the snapshot, from `session.ensure`, before the first agent. `check_settings` calls `snapshot_settings` for a caller that reached `run` without `ensure`, and calls `_plan` itself before each call. `session.ensure` already catches `SettingsChanged` and closes the trace; no change there.
- Don't touch `child_env`'s code. An empty value is dropped there as now, and never reaches this branch.
- Extend `SettingsChanged`'s one-line docstring to cover this stop.

### Step 2: the relaunch stop names every path and every cause

In the same file:

- `_look_first(tree, sources)`: take the plan. On the host, merge the global configs into the existing first sentence, built from the `keys`-kind sources' paths, in plan order. The VM text is returned unchanged and ignores `sources`.

```python
def _look_first(tree, sources) -> str:
    if tree is sandbox.LOCAL:
        configs = ", ".join(s[1] for s in sources if s[2] == "keys")
        return ("First look at each watched settings file as it is on disk now: .claude/settings.json "
                "and .claude/settings.local.json in the run's tree and the main checkout, the "
                "config dir's settings.json (`git status` leaves out a gitignored one; "
                "`git status --ignored` lists it), and the `env` keys of the global configs "
                f"{configs}. The next launch takes them all as they are. ")
    ...  # the VM text, as now
```

  The existing tests need "git status --ignored" on the host and "run branch's commits" in a VM; both stay.

- `_not_in_snapshot(missing, where, tree, sources, file)`: `missing` is a list of `(name, path)`. One item gives the sentence the baseline gives, apart from the cause.

```python
_SNAPSHOT_CAUSE = ("the agent's environment, the main checkout or the SSSF version differs from the "
                   "launch that took the snapshot; a newer SSSF watches more files")

def _not_in_snapshot(missing, where, tree, sources, file) -> str:
    named = "; ".join(f"the {name} {_shown(path)}{where}" for name, path in missing)
    verb = "is" if len(missing) == 1 else "are"
    return (f"{named} {verb} not in the run's settings snapshot ({_SNAPSHOT_CAUSE}). "
            f"{_look_first(tree, sources)}Then delete {file} and relaunch to take a new snapshot.")
```

- `snapshot_settings`: replace the loop that raises on the first missing path with one that collects every `(name, path)` whose part is `stored` and whose path isn't in `stored`, and raises once when the list isn't empty.
- `check_settings`: pass `[(name, path)]` and `sources`. Its "changed since the run's first snapshot" stop passes `sources` to `_look_first`.
- The "settings snapshot ... is unreadable" stop passes `sources` to `_look_first`.

### Step 3: tests

All in `.claude/skills/sssf/tests/test_agent_cc.py`, appended to the settings-check section. Use the helpers already there: `stand_in_home`, `fake`, `request`, `_tree`, `_worktree`, `_call`, `_two_calls_stop`, `_agent_writes`, `_agentsh`, `StandInVm`, `_vm_with_clone`, `_snapshot_after_setup`. Every test runs on the host, `sandbox: none`, in a temp folder, with the stand-in `claude` and no network. No test builds a config file; none here needs one. If one does, it builds it from `.claude/skills/sssf/templates/sssf.config.yaml`, never a test-only one.

"Red on main" below means it fails against `c896e80`'s `agent_cc.py`. "Red on 91d99ca" means it fails against that commit's file.

For the relative value (red on main):

1. `test_a_relative_config_dir_stops_a_worktree_run_before_claude`, parametrized over the value (`cfg`, `./cfg`, `" "`, `.`, `~/.claude-x`) and the source (operator's environment; `.env` through `agent_env`). Make a worktree with `_worktree`. Set the value with `monkeypatch.setenv`. For the `.env` source also set `utils.DOTENV_KEYS` to `frozenset({"CLAUDE_CONFIG_DIR"})` and pass `agent_env=["CLAUDE_CONFIG_DIR"]`. Call `agent_cc.run(request(tmp_path, adw_id="t1", cwd=str(wt), agent_env=...))` and expect `SettingsChanged`. Assert `repr(value)` and "absolute" are in the message, that "agent_env" is in it only for the `.env` source and "operator's environment" only for the other, that `argv.jsonl` doesn't exist, and that `tmp_path / "settings-watch"` doesn't exist.
2. `test_a_relative_config_dir_stops_at_the_snapshot`, same parameters. Call `agent_cc.snapshot_settings("t1", str(wt), main, LocalGuard(mode="none"), str(tmp_path), sandbox.LOCAL, allowed=...)` directly and expect the same stop, with no snapshot file and `"t1"` not in `agent_cc._SNAPSHOTS`.

Stays green for the config dir (green on main and after):

3. `test_a_relative_operator_config_dir_does_not_stop_a_run_under_agentsh`: `CLAUDE_CONFIG_DIR=cfg` in the environment, `_agentsh` guard, two `_call`s run, and each logged `dirs[0]` is `tmp_path / "sessions" / "t1" / "claude-config"`.
4. An absolute value from the operator's environment is covered by test 12 below. An absolute value from `.env`, and no value, are covered by existing tests. Add nothing for them.

For the relaunch message:

5. `test_a_relaunch_of_a_snapshot_from_before_the_oauth_paths_names_them_all` (red on main). Take a host snapshot on a `_tree`, rewrite the stored file without the paths that contain "oauth", clear `_SNAPSHOTS`, call `snapshot_settings` again and expect `SettingsChanged`. Assert the message holds all three of `stand_in_home / ".claude-staging-oauth.json"`, `-local-oauth` and `-custom-oauth`; "not in the run's settings snapshot"; "SSSF version" and "watches more files"; the stored file's path; "git status --ignored"; and `stand_in_home / ".claude.json"` and `stand_in_home / ".claude" / ".config.json"`.
6. `test_the_host_checklist_names_the_global_configs_in_the_plans_folder` (red on main). With an absolute `CLAUDE_CONFIG_DIR` set, make the stored file unreadable ("not json") and relaunch. The "is unreadable" message names `<dir>/.claude.json`, the three `<dir>/.claude-*-oauth.json` and `<dir>/.config.json`. Then, in the same test or a second one, a between-calls change (`_two_calls_stop`'s pattern on a tree `settings.json`) gives a "since the run's first snapshot" message that names them too.
7. `test_an_unplanned_path_stop_gives_every_cause` (red on main). The set-up of `test_a_path_the_snapshot_never_planned_stops_the_run`. The message starts with "the user settings " and that one path, holds "is not in the run's settings snapshot", and holds "the agent's environment", "the main checkout" and "SSSF version".
8. `test_a_vm_relaunch_stop_keeps_the_vm_checklist` (green on main and after). Take a VM snapshot with `_vm_with_clone`, drop one clone path from the stored file, relaunch. The message names that path and "run branch's commits", and holds neither "git status --ignored" nor "oauth".

For what 1df7de9 added (green on main and after; red on 91d99ca unless it says otherwise):

9. `test_an_oauth_global_config_env_stops_the_run_in_a_vm`, three suffixes. `_vm_with_clone`, snapshot, one `_call`, write `vm.home / f".claude{suffix}.json"` with `{"env": {"A": "1"}}`, the next `_call` stops. The message names `~/.claude{suffix}.json` and "(in the VM)"; one `claude` was logged.
10. `test_a_setup_write_to_a_vm_oauth_config_stops_the_launch`, three suffixes. `read_vm_home`, write the file, `_snapshot_after_setup` raises with "while worktree_setup ran"; no `argv.jsonl`, no `settings-watch`.
11. `test_an_oauth_global_config_env_stops_the_run_under_agentsh`, three suffixes. `_two_calls_stop` on `tmp_path / "sessions" / "t1" / "claude-config" / f".claude{suffix}.json"` with the `_agentsh` guard.
12. `test_an_oauth_global_config_env_stops_the_run_under_a_set_config_dir`, three suffixes. `monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfg"))`, then `_two_calls_stop` on `cfg / f".claude{suffix}.json"`. Also assert the logged `dirs[0]` is that folder; this is the absolute-value pin.
13. `test_other_keys_in_an_oauth_global_config_do_not_stop_the_run`, three suffixes. One `_call`. Assert that all three of `stand_in_home / ".claude-staging-oauth.json"`, `-local-oauth` and `-custom-oauth` are keys of `agent_cc._SNAPSHOTS["t1"]["paths"]`: the file is watched, and only `env` counts. Then write `{"numStartups": 3, "oauthAccount": {"x": 1}, "projects": {str(tmp_path): {"allowedTools": [], "env": {}}}}` to `stand_in_home / f".claude{suffix}.json"`; a second `_call` runs, and two are logged. Red on 91d99ca at the assertion on the paths, which that commit doesn't plan.
14. `test_the_first_launchs_snapshot_file_byte_for_byte`. Snapshot an empty `_tree` on the host with nothing in the stand-in home. The stored file's bytes equal `json.dumps({"version": 1, "paths": expected}, indent=1).encode()`, where `expected` is, in this order: the tree's `.claude/settings.json` and `.claude/settings.local.json` and `<home>/.claude/settings.json`, each `"absent"`; then `<home>/.claude.json`, `<home>/.claude/.config.json`, and the staging, local and custom oauth files in the home, each `"sha256:" + hashlib.sha256(b"{}").hexdigest()`. The mode is `0o600`.
15. `test_an_empty_config_dir_runs_from_the_home_end_to_end`, parametrized over the source (operator's environment; `.env` with `agent_env`). `CLAUDE_CONFIG_DIR=""`, two `_call`s run, each logged `dirs` is `[None, str(stand_in_home)]`. Then write `stand_in_home / ".claude" / "settings.json"`; the third `_call` stops and names that path. Red on 91d99ca: its `claude` gets `""`.
16. `test_an_empty_config_dir_under_agentsh_uses_the_runs_folder`. `CLAUDE_CONFIG_DIR=""`, `_agentsh` guard, two `_call`s run, each `dirs[0]` is the run's `claude-config`. Then write `{"env": {"A": "1"}}` to `<claude-config>/.claude-custom-oauth.json`; the third `_call` stops and names that path, and two `claude`s are logged. Red on 91d99ca: it doesn't watch the oauth config, so the third call runs.
17. `test_a_vm_relaunch_with_an_unchanged_home_does_not_stop`. VM snapshot with `home_before`, one `_call`; clear `_SNAPSHOTS`; a new `StandInVm` on a second home with the same contents; `read_vm_home`, `_snapshot_after_setup`, one more `_call`. Two `claude`s logged, and the stored file's bytes and mtime are unchanged. Green on 91d99ca too: it pins a relaunch that never stopped. Say so in the report.
18. `test_a_clean_host_relaunch_does_not_stop`. Host snapshot, clear `_SNAPSHOTS`, snapshot again, one `_call`. The stored file's bytes and mtime are unchanged and one `claude` is logged. Green on 91d99ca too, for the same reason.

### Step 4: docs

Merge into existing sentences. Add no new sentence, except where a docstring has no sentence to merge into.

In `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`:

- The comment in `child_env`: Claude Code reads an empty value's user settings from `<cwd>/settings.json`, not the home.
- `child_env`'s docstring: it drops an empty `CLAUDE_CONFIG_DIR`.
- `snapshot_settings`'s docstring: a relaunch whose stored file lacks stored paths stops and names them all, and a relative `CLAUDE_CONFIG_DIR` stops at the plan.
- The block comment above `SNAPSHOT_HOME`: "as of claude 2.1.332" becomes the version step 0 read (2.1.335 on the planner's machine). In the sentence about the config dir the agent's environment names, say a value that isn't absolute stops the run. In "A relaunch stops when its stored snapshot lacks a stored path", say it names each one.

In `.claude/skills/sssf/references/config.md`, the settings-files paragraph (the one that starts "Settings files are checked."):

- "An empty `CLAUDE_CONFIG_DIR` is dropped from the agent's environment (Claude Code then uses the home)": add that one that isn't an absolute path stops a host run at the snapshot, before the first agent, with the reason in a clause (Claude Code opens it from the agent's working folder).
- "A relaunch stops once when its stored snapshot lacks a watched path ...": add that the message names every such path and that a newer SSSF watching more files is one cause.
- The "To accept a change" sentence: the host part names `.claude.json`, `.claude-staging-oauth.json`, `.claude-local-oauth.json`, `.claude-custom-oauth.json` and `.config.json`, and says the stop message's check-first list names them by path. Take out "but its check-first list leaves out", which stops being true.

The repo has no CHANGELOG. `README.md` and `SKILL.md` don't describe this check. No help text changes.

For the documenter: `app_docs/` write-ups of the settings check that quote the old stop message ("the environment the agent gets differs from the one the snapshot was planned with") or say a relaunch names one missing path now describe old behaviour. Note it in this change's write-up; don't edit the old ones.

## Verification

Run from `.claude/skills/sssf`:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_cc.py tests/test_trial.py -m 'not pushes and not host_only'
```

It passes on the baseline with 144 passed, 7 deselected. After the build every test passes, old and new. Judge it by its exit status. Leave the whole suite to verify.

Show red once against each older file. Don't check out or stash anything; use a copy:

1. Copy `.claude/skills/sssf` to a new temp folder.
2. In the copy, replace `templates/adws/adw_modules/agent_cc.py` with the output of `git show c896e80:.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`, keeping the new `tests/test_agent_cc.py`.
3. Run the command above for `tests/test_agent_cc.py` from the copy. Expected to fail: tests 1, 2, 5, 6 and 7. Everything else passes.
4. Do the same with `git show 91d99ca:...`. Expected to fail as well: tests 9, 10, 11, 12, 13, 14, 15 and 16, and the existing oauth, empty-dir and relaunch tests 1df7de9 added. Tests 3, 8, 17 and 18 pass there; they pin behaviour 91d99ca already had.
5. Put both lists of failing test names in the report. A test that is red where this plan says green, or green where it says red, is a finding to report, not something to adjust the test for.

By hand, once: read the stop message for `CLAUDE_CONFIG_DIR=~/.claude-x` from each source, and the relaunch message for a snapshot without the oauth paths. Each should tell an engineer what to do without reading the code.

## For the engineer

- `docs/open.md`: in the row that starts "A Claude Code settings file an agent writes", record that a relative `CLAUDE_CONFIG_DIR` on the host now stops the run, and add the two holes this plan leaves: a VM image that sets `CLAUDE_CONFIG_DIR` itself, and an absolute value that passes through a link an agent controls.
- The hub's own install under `adws/` is a copy of the skill. Update it after the merge, as da4dae2 did.
- If your shell or the hub's `.env` sets a relative `CLAUDE_CONFIG_DIR`, the next run stops with the fix in the message.
