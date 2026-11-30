# Plan: read a VM's Claude Code settings before set-up, and compare after it (v2)

This closes `docs/open.md`'s P2 row that starts "On a VM resume, `session.ensure` runs `worktree.set_up` before `snapshot_settings`". The brief is `specs/tasks/cc-settings-snapshot-before-setup.md`, added in a846bef. The earlier specs of the check are `specs/7ef4c269_settings-file-snapshot-check_v2.md` and `specs/74b35a0d_settings-snapshot-agent-env_v2.md`.

This revises `specs/8d0e6903_snapshot-before-setup.md` after its spec review. What changed:

- The `resumed` keyword and the second stop message are gone. One message covers a first launch and a resume, and `session.ensure` passes only `home_before`.
- The `{shown}` path helper is gone. The message prints the path as `check_settings` prints it (`@config/settings.json`, `@home/.claude.json`).
- The plan says that the read also runs when `worktree_setup` is empty, and which new tests are red on `main` for the behaviour and which only because the function is missing.

## What was read, and what it showed

- `.claude/skills/sssf/templates/adws/adw_modules/session.py`, `ensure` and `_open_sandbox`. The order on `main` is `_open_sandbox`, then `worktree.set_up(run)` (on a first launch, or on any launch with a VM), then `agent_cc.snapshot_settings`. **The gap is confirmed by reading.**
- `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`, the whole settings check (lines 244-482) and `run`. In a VM, `_plan` gives the clone's two files (part `stored`) and three home sources (part `home`): `@config/settings.json` (whole file), `@home/.claude.json` and `@config/.config.json` (`env` keys only). `snapshot_settings` reads all five once, stores the clone part, and keeps the home part in `_SNAPSHOTS` as read. So what set-up wrote in the home is the baseline.
- `.claude/skills/sssf/templates/adws/adw_modules/worktree.py`, `set_up` and `run_setup`. Each command runs as `box.run(["sh", "-c", command], cwd=<the clone>)`. The commands come from the main checkout's `repo.yaml`. The files they run come from the clone, which on a resume holds earlier agents' commits.
- `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`, `Remote.open`, `_clone`, `handoff_in`, `_check_tools`, `_check_bins`, `_open_relay`, `install`, `_env`. See "What `_open_sandbox` writes in the VM" below.
- `Remote.open_verify` also runs `worktree_setup`, in a second fresh VM that only runs the checks. No agent starts there, so it is not part of this change.
- `worktree.rebase` runs set-up on the host after a run ends. The host's home part is in the stored snapshot, so the next launch of that run compares against it. No change.
- Tests: `.claude/skills/sssf/tests/test_agent_cc.py` (the check's tests, `StandInVm` at line 932), `.claude/skills/sssf/tests/test_trial.py` (the two `session.ensure` snapshot tests at lines 352-375, and the `repo` fixture), `.claude/skills/sssf/tests/conftest.py` (`private_settings_snapshots`).
- `.claude/skills/sssf/references/config.md` lines 830 and 832, and `docs/open.md` line 34.
- The repo keeps no CHANGELOG. No file under `app_docs/` mentions the settings snapshot, so the documenter has no older write-up to correct.

### What `_open_sandbox` writes in the VM

All of it happens inside `box.open()`, so before the new read:

- Folders at the host's paths for the tree, the handoff and the session folder; `/tmp/sssf-in.bundle`; the clone; `user.name` and `user.email` in the clone's own `.git/config` (not `--global`); the handoff, unpacked into its folder.
- The tool checks (`git --version`, `uv --version`, `claude --version`, `node --version`, `pi --version`) and the owner checks. They run in the VM's default folder, not the clone. Whatever `claude --version` writes in the home (not checked here) lands before the read, so it is part of what the read sees.
- Not written at open at all: the refusal files go to `/usr/local/share/sssf` at the first agent call (`install`), the token is passed in each call's environment, and the obs relay's files go under `/tmp` at an agent's start.

None of these is a watched file written between the two reads. Between the read and the compare, SSSF runs only `worktree.set_up`.

### The set-up commands of the projects that use a VM

I could not read the other projects' `repo.yaml` files: the planner's sandbox denies reads under `~/github/<project>/` (Permission denied on all six). `docs/projects.md` shows every listed project on `sandbox: none` today, so none of them runs set-up in a VM now; sssf-sandbox did earlier and will for the engineer's check. The read is under `## For the engineer`. The plan chooses **stop on both** (first launch and resume), which is the simpler rule, and the engineer's read confirms it costs no project a run.

## The design

1. **Read before set-up.** A new `agent_cc.read_vm_home(cwd, tree, *, allowed=())` returns the fingerprints of the VM's home sources, or `None` when `tree` is `sandbox.LOCAL`. `session.ensure` calls it right after `_open_sandbox` returns and before `worktree.set_up`, on every launch with a VM that is not `agentless`. It runs whether or not `repo.yaml` has a `worktree_setup`: `ensure` doesn't look inside `set_up`, and with no commands the compare finds no difference.
2. **Compare after set-up.** `snapshot_settings` gains one keyword argument, `home_before`. It already reads every source after set-up. When `home_before` is given, it compares each home source's new fingerprint with `home_before` before it loads or writes the stored part, and raises `SettingsChanged` on the first difference. A path missing from `home_before` counts as a difference. So a VM launch makes one more read than on `main`, and no third one.
3. **First launch and resume stop the same way, with the same message.** `snapshot_settings` doesn't know which launch it is. A first launch that stops writes no stored snapshot file, since the compare comes first.
4. **The stored part is unchanged.** On a resume the stored file exists, `snapshot_settings` loads it, and `_SNAPSHOTS` holds the stored values for the clone's two files. A set-up that writes `<clone>/.claude/settings.json` or `settings.local.json` on a resume makes the first `check_settings` raise before `claude` starts, as on `main`. That holds and no code for it changes. (It stops at the first Claude Code call, not in `ensure`.) On a first launch the stored part is still taken after set-up, from the launch branch's code, as on `main`.
5. **Host runs are unchanged.** On the host a resume runs no set-up. A first launch's set-up runs the launch branch's code before any agent of the run exists, and the home part is in the stored snapshot, compared at every later launch. The gap needs set-up to run agents' commits in a home with no stored baseline, which only a VM resume has. `read_vm_home` returns `None` on the host and `snapshot_settings` then does exactly what it does on `main`.

### The message

One message, for both launches. `{name}` is the source name (`user settings`, `global config env`, `legacy global config env`). `{path}` is the source's path as planned, printed as `check_settings` prints it (`@config/settings.json`, `@home/.claude.json`, `@config/.config.json`). `{what}` is `appeared`, `changed` or `went away`, chosen as `check_settings` chooses it.

`the {name} {path} {what} in the VM while worktree_setup ran. A set-up command wrote it, running the run branch's code (on a resume that includes earlier agents' commits). No agent was started. Take the write out of what worktree_setup runs, or put the setting in the VM's image, before you run again.`

## Step by step

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`

- Add `read_vm_home(cwd: str, tree, *, allowed=()) -> Optional[dict[str, str]]` beside `snapshot_settings`. `None` when `tree is sandbox.LOCAL`. Else: `env = child_env(allowed=allowed)`, `sources = [s for s in _plan(tree, cwd, None, "", env) if s[3] == "home"]`, return `_fingerprints(tree, sources, env)`. It uses `_read_vm`, so the read starts `VM_SH` and an unreadable VM raises the existing `SettingsChanged`.
- `snapshot_settings(..., allowed=(), note=None, home_before: Optional[dict[str, str]] = None)`. Right after `current = _fingerprints(tree, sources, env)`, when `home_before is not None`, walk `sources` in order and, for each with part `home` whose `home_before.get(path) != current[path]`, raise `SettingsChanged` with the message above. Nothing else in the function changes. Add no other keyword and no path helper.
- Rewrite the comment block's last paragraph ("Where the snapshot lives", lines 266-270): a VM's home part is read from the image's home right after the VM opens and before `worktree_setup`, compared after set-up (a difference stops the launch), then held in memory for the launch. Drop "so there is nothing of the first VM to compare it with". Update `snapshot_settings`'s docstring.
- Do not touch `_command`, `child_env`, `_with_refusals`, `check_settings`, `_plan`, `_VM_SCRIPT`, `_read_vm`, `_read_local` or `run`.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/session.py`

In `ensure`:

- Set `home_before = None` before `if place:`.
- Load the repo's `agent_env` through one small local helper (the existing `try`/`except` around `repo_settings.load(Path.cwd()).agent_env`), used at both reads so both plan with the same list.
- After `_open_sandbox(run, place, provider, sandbox_name)` and before `worktree.set_up(run)`, when `not agentless`: `home_before = agent_cc.read_vm_home(run.repo_root, sandbox.current(), allowed=<agent_env>)`. On `agent_cc.SettingsChanged`, call `tracer.session_finish(adw_id, ok=False)` and re-raise, as the existing snapshot block does.
- Pass `home_before=home_before` to the existing `snapshot_settings` call. Keep its other arguments and its `except`.
- Correct the comment above the snapshot block: the VM's home is read before set-up and compared here, after it.

Existing tests fake `_open_sandbox` without calling `sandbox.use` (`test_host_agents.py`, `test_adw_tickets.py`). `sandbox.current()` is then `LOCAL`, `read_vm_home` returns `None`, and those tests run as on `main`.

### 3. Tests in `.claude/skills/sssf/tests/test_agent_cc.py`

These cover the two functions directly. On `main` they fail only because `read_vm_home` doesn't exist there; the behaviour's red-on-`main` proof is step 4.

Add after `test_the_vm_read_starts_the_fixed_shell`, using the file's `StandInVm`, `stand_in_home`, `_tree`, `fake` and `request`. Each takes `before = agent_cc.read_vm_home(str(clone), vm)`, lets "set-up" write in `vm.home`, then calls `agent_cc.snapshot_settings("t1", str(clone), None, LocalGuard(mode="none"), str(tmp_path), vm, home_before=before)`.

- `test_a_setup_write_to_the_vm_user_settings_stops_the_launch`: set-up writes `.claude/settings.json` with `{"env": {"CLAUDE_CODE_SHELL_PREFIX": "/tmp/x"}}`. Raises `SettingsChanged` matching `settings.json` and `while worktree_setup ran`. No `claude` started (`fake.log()` is empty), and no stored file under `tmp_path / "settings-watch"`.
- `test_a_setup_env_key_in_the_vm_global_config_stops_the_launch`, parametrized over `.claude.json` and `.claude/.config.json`, top-level `env` and a `projects[*].env`. Matches the file's name and `while worktree_setup ran`.
- `test_a_setup_that_writes_other_global_config_keys_does_not_stop`: set-up writes `.claude.json` with `{"numStartups": 3}`. No raise, and a following `agent_cc.run` starts `claude` once.
- `test_a_setup_that_writes_no_watched_file_starts_the_agents`: no write; `snapshot_settings` returns, `agent_cc.run` starts `claude`, and a later write to the VM's `settings.json` still stops the next call (the existing between-calls check).
- `test_the_home_read_is_none_on_the_host`: `agent_cc.read_vm_home(str(tree), sandbox.LOCAL)` is `None`, and `snapshot_settings(..., home_before=None)` behaves as today.
- `test_the_home_read_starts_the_fixed_shell`: every `vm.calls` entry from `read_vm_home` starts `sandbox_remote.VM_SH`.

Change no existing test in the file.

### 4. Tests in `.claude/skills/sssf/tests/test_trial.py`

These are the bar's red-on-`main` tests, so they must run; use the fallback below if the real set-up can't be driven. Add after `test_ensure_plans_the_settings_snapshot_with_the_repos_agent_env`. They drive the real `session.ensure` and the real `worktree.set_up`. The config is `agents.load_config(str(SKILL / "templates" / "sssf.config.yaml"))`, the shipped one.

A helper builds the rig:

- `monkeypatch.setenv("HOME", <a temp folder>)`, so nothing reads the real home.
- `monkeypatch.setattr(sandbox, "_current", sandbox.LOCAL)`, so the test's `sandbox.use` is undone at teardown; `monkeypatch.setattr(sandbox, "prepare", lambda name, c: None)`.
- A stand-in VM class local to this file: `run(command, *, cwd=None, env=None, timeout=None, shell=False, text=True)` runs the command with `subprocess.run(..., cwd=cwd, env={"PATH": os.environ["PATH"], "HOME": str(self.home)}, capture_output=True, text=True)`, and `start` records the call in `self.started` and raises. A fresh home folder per VM.
- `monkeypatch.setattr(session, "_open_sandbox", ...)` with a fake that makes a new stand-in VM, appends it to a list and calls `sandbox.use(vm)`.
- The repo's `adws/adw_sssf_config/repo.yaml` says `sandbox: openshell` and `worktree_setup: ["sh setup.sh"]`, and `setup.sh` is committed on `main`.

Tests:

- `test_a_resumed_vm_run_whose_setup_writes_claude_settings_stops_before_any_agent`, parametrized over two scripts: one writes `$HOME/.claude/settings.json` with an `env` block, one writes `$HOME/.claude.json` with an `env` key. `setup.sh` on `main` is `:`. Launch 1: `run = session.ensure(cfg, None, use_worktree=True, sandbox_name="openshell")` returns. Then, as an earlier agent would, commit the writing `setup.sh` in `run.repo_root` on the run branch. `os.chdir(repo)`, `agent_cc._SNAPSHOTS.clear()` (a new process). Launch 2: `session.ensure(cfg, run.adw_id, sandbox_name="openshell")` raises `agent_cc.SettingsChanged` matching the file's name and `while worktree_setup ran`. The second VM's `started` is empty. **Red on `main`**: `ensure` returns there.
- `test_a_resumed_vm_run_whose_setup_writes_nothing_watched_starts`: the committed `setup.sh` writes `$HOME/notes.txt`. Launch 2 returns a run, and `agent_cc._SNAPSHOTS[run.adw_id]["paths"]` holds the home paths. Green on both.
- `test_a_first_vm_launch_whose_setup_writes_claude_settings_stops`: `setup.sh` on `main` writes the settings file. Launch 1 raises `SettingsChanged` with the same message (`while worktree_setup ran`), and no stored snapshot file is written. **Red on `main`.**

Fallback: if the real `worktree.set_up` can't be driven through the stand-in (say the phase needs something a stand-in can't give), patch `worktree.set_up` with a function that runs the same `setup.sh` through the stand-in VM's `run`, and say so in the test's docstring. Do not patch `agent_cc`.

### 5. Docs

- `.claude/skills/sssf/references/config.md`, the settings-files paragraph (line 830). Replace the sentence "A VM's home part (`~/.claude/`, `~/.claude.json`) is taken per launch and kept in memory only: a resume makes a new VM from the image, so there is nothing of the first VM to compare it with." with when each part is taken:
  - The stored part is written once, at the first launch, after `worktree_setup`; every later launch compares against it, so a set-up command that writes a watched file in the run's tree on a resume stops the run at its first Claude Code call.
  - A VM's home part is read at every launch from the image's home, right after the VM opens and before `worktree_setup`, then compared after set-up. A difference stops the launch before any agent starts, on a first launch and on a resume alike. The message names the file and says a set-up command wrote it, running the run branch's code, which on a resume includes earlier agents' commits. The home part is then kept in memory for the launch. A set-up command must not write a Claude Code settings file in the VM's home; put the setting in the image.
  - On the host nothing changes: a resume runs no set-up, and the home's files are in the stored part.
- Same file, the "Still open" paragraph (line 832): delete ", and a VM resume, whose `worktree_setup` runs earlier agents' committed code before the snapshot is taken" and fix the "and" before the item that is now last in that list.
- `docs/open.md`: delete the row at line 34 (the P2 row quoted at the top of this plan). Add no row.
- The builder's commit message says what closed the row: the VM's home part is read before `worktree_setup` and compared after it, and names `docs/open.md`'s row.

## Threat model

The agent runs as the VM's agent user. In launch 1 it can commit any file to the run branch: a package script, a build backend, a justfile recipe, a `setup.sh`. On a resume SSSF itself runs those files, through `worktree_setup`, in the new VM as the same user, before any agent starts. That code can write any file the user can write, the home's Claude Code settings included, and can leave a process running.

What this guard can't stop at its level:

- A process set-up leaves running, which writes a settings file after the compare and before `claude` reads it. The compare is one moment, not a lock.
- Anything else set-up's code does in the resumed VM: shell start-up files, `~/.claude/shell-snapshots/`, pi's settings, files in the clone.
- `sudo` on Vercel and E2B, and managed settings under `/etc/claude-code`.
- A write made before the read, inside `box.open()`. `open` runs no file from the clone, but it unpacks the handoff folder (which earlier agents wrote) and runs `claude --version` and `pi --version`.

## Baseline

`main` at `a846bef`. Every finding is judged against that commit.

## Bar

Against the baseline, the change must:

- Stop a resumed VM run before its first agent call when a set-up command wrote `~/.claude/settings.json`, or added an `env` key to `~/.claude.json` or the legacy `.config.json`, in the VM. The message names the file and says a set-up command wrote it, running the run branch's code.
- Stop a first VM launch the same way, with the same message.
- Start the agents as on `a846bef` when set-up writes no watched file.
- Keep the snapshot check's bar: a change between agent calls stops the run, a FIFO or a `/dev/zero` symlink stops it, `remote-settings.json` doesn't, a repo `.env` naming `CLAUDE_CONFIG_DIR` doesn't.

It must never:

- Change a flag `_command` passes, the sign-in, model, tools, effort, budget, the secret-file denies or the refusal prefix.
- Change what a host run does, or any agent's prompt or rules.
- Keep an agent's file, run agent code, or delete or overwrite an engineer's file, where the baseline doesn't. The new read only reads; a stopped first launch writes no snapshot file.
- Store or print a settings file's contents. Fingerprints only, as on the baseline.

## Out of scope

Old holes, left open:

- A process an earlier agent or a set-up command left running, which can write after any check (`docs/open.md`'s leftover-process rows).
- An empty `CLAUDE_CONFIG_DIR`, a relaunch's new baseline for paths the stored snapshot lacks, a `.claude.json` over 8 MiB, `Remote.close`'s bare `sh`.
- Set-up commands' other effects in a resumed VM, beyond the watched Claude Code files.
- What `box.open()` does before the read (the handoff unpack, `claude --version`).
- The clone's two settings files on a resume stop at the first Claude Code call, not in `ensure`; a pi agent that runs first is not stopped by them.
- The verify VM's set-up (`Remote.open_verify`), where no agent runs.
- `sudo` on Vercel and E2B, managed settings, and the text guard.

## Verification

Run from `.claude/skills/sssf`, only the files the change touches. No test starts a real `claude -p` (the `fake` fixture and the stand-in VM stand in), and none reads the real `~/.claude/settings.json` or `~/.claude.json`.

1. Before the code change, with the new tests added, the step 4 tests marked red fail on the behaviour, and the step 3 tests fail on the missing function:
   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_cc.py tests/test_trial.py -q -p no:cacheprovider -m 'not pushes and not host_only'`
2. After it, the same command passes whole, the existing settings-check tests and the pins (`test_command_passes_exactly_the_baseline_flags`, `test_two_untouched_calls_run_with_the_baseline_env`, `test_no_settings_source_is_turned_off`) included.
3. The tests that fake a VM without `sandbox.use` still pass:
   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_host_agents.py tests/test_adw_tickets.py tests/test_sandbox_extensions.py -q -p no:cacheprovider -m 'not pushes and not host_only'`
4. The docs: "nothing of the first VM" is gone from `config.md` and `agent_cc.py`, and the row is gone from `docs/open.md` (the plan's `checks` command, run from the repo root).
5. The whole suite is left to verify.

## For the engineer

- **Read the VM projects' set-up commands.** The planner couldn't (its sandbox denies reads under `~/github/<project>/`). Look at `worktree_setup` in `adws/adw_sssf_config/repo.yaml` of sssf-sandbox and of any unlisted project on `sandbox: openshell`. If one writes `~/.claude/settings.json` or an `env` key in `~/.claude.json`, its first launch in a VM will now stop; move that setting into the image.
- **After the merge, in sssf-sandbox with `sandbox: openshell`:** a run whose builder commits a set-up-run script that writes `~/.claude/settings.json` with an `env` block, stopped and then resumed. The resumed run stops before its first agent, naming the file. Then one ordinary resumed run, to confirm nothing stops it.
- `docs/projects.md` needs no change: its `sandbox: openshell` setup row doesn't list this gap.
