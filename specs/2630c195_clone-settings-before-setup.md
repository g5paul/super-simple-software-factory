# Plan: read a VM clone's Claude Code settings before set-up, so a relaunch can't take a planted file as its baseline

Run `2630c195`. A guard change, built by `guard_builder`. It closes `docs/open.md`'s P2 row that starts "On a VM run, the settings check's stop message tells the engineer to delete the run's snapshot file and relaunch".

## Summary

On a VM launch SSSF already reads the VM's home settings before `worktree_setup` and compares after it (8d0e6903). This plan makes that same read and compare cover the clone's two watched files too (`.claude/settings.json` and `.claude/settings.local.json`). A clone file that set-up wrote, changed or removed stops the launch before any agent and before a snapshot file is written. The three stop messages that advise deleting the snapshot say what to check first, by mode. On the host no mechanism changes.

## What was read, and what it showed

- `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`, lines 262-509: `settings_sources`, `_plan`, `_fingerprints`, `_read_vm`, `read_vm_home`, `snapshot_settings`, `check_settings`.
  - In a VM, `_plan` gives five sources: the clone's two files (part `stored`, absolute paths under `cwd`) and three home sources (part `home`, marked `@config/` or `@home/`).
  - `read_vm_home` (line 419) reads only the `home` ones (line 425 filters on `s[3] == "home"`).
  - `snapshot_settings` (line 429) compares only the `home` ones with `home_before` (line 445 skips `part != "home"`), then, when no snapshot file exists, stores the clone's fingerprints as read **after** set-up (line 465). **This is the hole, confirmed by reading.**
  - `check_settings` (line 485) raises on the first differing source only, and its message points at `git status`.
- `.claude/skills/sssf/templates/adws/adw_modules/session.py`, `ensure` lines 244-277 and `_open_sandbox`. The order is `_open_sandbox`, `read_vm_home`, `worktree.set_up` (on a first launch, or any launch with a VM), `snapshot_settings(home_before=...)`. On the host a resume skips `set_up` (line 265).
- `.claude/skills/sssf/templates/adws/adw_modules/worktree.py`, `set_up` and `run_setup`: each command runs in the VM with the clone as its folder. The commands come from the main checkout's `repo.yaml`; the files they run come from the clone, which on a resume holds earlier agents' commits.
- `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`, `Remote.open`, `_clone`, `handoff_in`, `handoff_out`, `_tar`.
- Tests: `.claude/skills/sssf/tests/test_agent_cc.py` (lines 748-1148, `StandInVm` at 932, the 8d0e6903 tests at 1061-1137), `.claude/skills/sssf/tests/test_trial.py` (`_StandInVm` and `_vm_rig` at 379-463), `.claude/skills/sssf/tests/conftest.py` (it gives each test its own `SNAPSHOT_HOME` and `_SNAPSHOTS`).
- `.claude/skills/sssf/references/config.md` lines 830 and 832, `docs/open.md` lines 33-34.
- The repo keeps no CHANGELOG. No file under `app_docs/` mentions the settings snapshot, so the documenter has no older write-up to correct.

### What `_open_sandbox` puts in the clone, and whether it can be a watched file

All of it happens in `box.open()`, before the new read.

- **The bundle's committed files.** `_clone` makes a git bundle of the run branch and clones it at the host worktree's path. Only commits travel: nothing uncommitted or gitignored on the host reaches the VM. **A committed `.claude/settings.json` (or a committed `.claude/settings.local.json`) is a watched file**, and it is in the clone before set-up. So it is part of the "before" read, as it should be: the repo's own committed settings must not stop a launch. With a stored snapshot, a commit that changed one still stops the run at the first Claude Code call, as on `main`. With no stored snapshot (after a delete), the committed file becomes the baseline. That is why the VM stop message tells the engineer to read the run branch's commits first; see "Out of scope".
- **The handoff.** `handoff_in` unpacks the host's `sessions/<adw_id>/context_handoff` at that same path in the VM. (`handoff_out` is the way back: it copies regular files only, never links, to the host after a call.) The handoff folder is `<data_root>/sessions/<adw_id>/context_handoff`; the clone is `<data_dir>/worktrees/<adw_id>`. Neither is inside the other, so **no handoff file can be a watched file**.
- `user.name` and `user.email` in the clone's own `.git/config`, and `/tmp/sssf-in.bundle`. Not watched.
- The tool and owner checks run in the VM's default folder, not the clone.

Between the read and the compare SSSF runs only `worktree.set_up`.

### Host runs: do they have the same gap?

No. On the host a resume runs no set-up, so no run-branch code runs between the engineer's look and the new snapshot, and every watched file is on the disk the engineer looks at. A host run that isn't a worktree run has no set-up at all. So the read-before-set-up has nothing to do on the host, and **no host mechanism changes**.

There is a narrower weakness in the host message, and step 2 fixes it in the message only:
- `check_settings` names only the first differing file.
- It points at `git status`, which doesn't list a gitignored `.claude/settings.local.json`.

So an agent that writes two watched files gets one named. The engineer fixes that one, sees a clean `git status`, deletes the snapshot, and the relaunch takes the second as its baseline. The fix: the message names every differing file, and says `git status --ignored`.

## The design

1. **One read, one compare.** `read_vm_home` loses its `home` filter and is renamed `read_vm_settings`. It reads all five VM sources in the one `/bin/sh` call it already makes. `snapshot_settings`'s compare loop loses its `home` filter, and its argument is renamed from `home_before` to `before_setup`. No second function, no second loop.
2. **The names change because the old ones would lie.** A function called `read_vm_home` that returns clone paths is a trap in guard code. Callers: `session.ensure` (one call, one keyword) and the tests.
3. **The stop comes at launch, in both cases.** With no stored snapshot (first launch, or a relaunch after a delete), the compare stops before the file is written. With a stored snapshot, a set-up write on a resume now stops at launch too, with the set-up message, where `main` stopped at the first Claude Code call with the "since the run's first snapshot" message.
4. **A first VM launch whose set-up writes a clone settings file now stops.** On `main` that file became the baseline. The bar asks for the stop. A repo that needs the setting commits it in `.claude/settings.json`. The message says so.
5. **Messages by mode.** One small helper returns the "check this first" sentence for a host tree or a VM, and the three delete-advising messages use it.

## Step by step

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`

**a. Rename and widen the read** (line 419).

```python
def read_vm_settings(cwd: str, tree, *, allowed=()) -> Optional[dict[str, str]]:
    """The fingerprints of every watched source in a VM (the clone's files and the home's), read
    before `worktree_setup` so that `snapshot_settings` can compare them after it. None on the host."""
    if tree is sandbox.LOCAL:
        return None
    env = child_env(allowed=allowed)
    return _fingerprints(tree, _plan(tree, cwd, None, "", env), env)
```

**b. `snapshot_settings`** (line 429). Rename the keyword `home_before` to `before_setup`. In the compare loop drop the `part != "home"` test, so every source is compared:

```python
    if before_setup is not None:
        for name, path, _kind, part in sources:
            if before_setup.get(path) == current[path]:
                continue
            ...
```

The message keeps its head, word for word, so 8d0e6903's tests still match: `the {name} {path} {what} in the VM while worktree_setup ran. A set-up command wrote it, running the run branch's code (on a resume that includes earlier agents' commits). No agent was started.` Its last sentence depends on `part`:
- `home`, as on `main`: `Take the write out of what worktree_setup runs, or put the setting in the VM's image, before you run again.`
- `stored` (a clone file): `Take the write out of what worktree_setup runs before you run again; a setting the agents need belongs in a committed .claude/settings.json.`

The compare stays above the `file.exists()` branch, so a stop writes no snapshot file and leaves an existing one untouched. Update the docstring: the clone's part is compared too, on every VM launch.

**c. The check-first helper.** Add beside `_snapshot_file`:

```python
def _look_first(tree) -> str:
    """What to check before deleting the snapshot file, for the run's mode."""
```

- Host (`tree is sandbox.LOCAL`): look at each watched settings file as it is on disk now (`.claude/settings.json` and `.claude/settings.local.json` in the run's tree and the main checkout, and the config dir's `settings.json`); `git status` leaves out a gitignored one, `git status --ignored` lists it; the next launch takes them as they are.
- VM: read the run branch's commits since its base, including every script `worktree_setup` runs; the next launch makes a new VM from that branch and takes the new snapshot there; the tree on this machine doesn't show what set-up writes in a VM; a settings file the branch commits becomes the baseline.

The builder writes the final wording. The tests pin these substrings: host has `git status --ignored` and does not have `worktree_setup`; VM has `run branch's commits` and `worktree_setup`.

**d. The three messages.**

- Line 462 (unreadable snapshot): keep `is unreadable` and the advice to delete and relaunch; add `_look_first(tree)` before the advice.
- Line 503 (path not in the snapshot): keep `is not in the run's settings snapshot` and the advice; add `_look_first(tree)`.
- Line 509 (changed since the first snapshot): keep `{what} since the run's first snapshot` and the sentences about who may have written it. Name every differing file: collect all differing sources first, raise for the first as today, and when there are more, add `Also differs: <path>, <path>.` Then `_look_first(tree)`, then the delete-and-relaunch advice. On a VM, replace the hint `(`git status`, the run's trace)` with the run's trace and the run branch's commits, since `git status` on the host shows nothing of the VM.

Restructure `check_settings`'s loop only as far as this needs: build the list of differing `(name, path, was, is_)`; return when empty; if the first has `was is None`, raise the line-503 message; else raise the line-509 message with the rest listed. The order of sources, and so which file is named first, stays as on `main`.

**e. Comments.** Update the comment block above `SNAPSHOT_HOME` (lines 262-271) if it says when the stored part is read. Nothing else in the module changes: `_command`, `child_env`, `_VM_SCRIPT`, `_read_vm`, `_plan`, `settings_sources`, `_fingerprint` stay byte for byte.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/session.py`

In `ensure` (lines 244-277), rename only:
- `home_before` to `before_setup` (the local and the keyword passed to `snapshot_settings`);
- `agent_cc.read_vm_home` to `agent_cc.read_vm_settings`.

Update the two comments: line 258 becomes "The VM's settings files as the image and the branch's commits have them, before set-up runs the branch's code", and line 269 says the VM's files were read before set-up. No order changes. No other line changes.

### 3. `.claude/skills/sssf/tests/test_trial.py`

These go through the real `session.ensure` and `worktree.set_up` with `_vm_rig`, whose config is the shipped `templates/sssf.config.yaml`. They don't depend on the rename, so they are the honest red-on-`main` tests. In the stand-in the "clone" is the run's worktree, and set-up runs with it as its folder.

Add a list beside `_WRITES_SETTINGS`:

```python
_WRITES_CLONE = [("settings.local.json", 'mkdir -p .claude\necho \'{"env": {"CLAUDE_CODE_SHELL_PREFIX": "/tmp/x"}}\' > .claude/settings.local.json\n'),
                 ("settings.json", 'mkdir -p .claude\necho \'{"env": {"A": "b"}}\' > .claude/settings.json\n')]
```

New tests, each ending with `os.chdir(repo)`:

1. `test_a_first_vm_launch_whose_setup_writes_a_clone_settings_file_stops`, parametrized over `_WRITES_CLONE`. `_vm_rig` with the script; `session.ensure(..., sandbox_name="openshell")` raises `SettingsChanged` matching `f"{name}.*while worktree_setup ran"`; `vms[0].started == []`; no `*.json` under `agent_cc.SNAPSHOT_HOME`. **Red on `main`** (no raise, snapshot written).
2. `test_a_relaunch_after_the_snapshot_was_deleted_stops_on_a_clone_file_setup_writes`, parametrized over `_WRITES_CLONE`. Launch 1 with `":\n"`. Commit the writing script on the run branch as an agent would (as the existing resume test does). Delete every `*.json` under `agent_cc.SNAPSHOT_HOME`, clear `agent_cc._SNAPSHOTS`. `session.ensure(cfg, run.adw_id, sandbox_name="openshell")` raises with the same match; `len(vms) == 2 and vms[1].started == []`; no `*.json` under `SNAPSHOT_HOME`. **Red on `main`**: this is the row's attack.
3. `test_a_resumed_vm_run_whose_setup_writes_a_clone_settings_file_stops_at_launch`. As test 2 but the snapshot file is kept. Raises at `ensure` matching `while worktree_setup ran`; the snapshot file's bytes are the same as before the resume. **Red on `main`** (`ensure` returns there).
4. `test_a_first_vm_launch_whose_setup_writes_nothing_watched_takes_the_snapshot_as_before`. Set-up `'echo x > notes.txt\n'`. `ensure` returns; exactly one snapshot file exists; its JSON is `{"version": 1, "paths": {...}}` with exactly the two clone paths, both `"absent"`. Green on both.
5. `test_a_committed_settings_file_does_not_stop_a_vm_launch`. Before `_vm_rig`'s commit lands (or in a second commit on the repo before the first launch), commit `.claude/settings.json` holding `{}`; set-up `":\n"`. `ensure` returns, and the stored fingerprint for that path starts with `sha256:`. Green on both. It pins that the bundle's committed file is baseline, not a stop.

Keep the existing tests unchanged: they must pass as they are.

### 4. `.claude/skills/sssf/tests/test_agent_cc.py`

**Rename in the existing tests** (lines 1061-1137): `read_vm_home` to `read_vm_settings`, `home_before=` to `before_setup=`. Rename `test_the_home_read_is_none_on_the_host` and `test_the_home_read_starts_the_fixed_shell` to say "the before-set-up read". Change no assertion.

**New tests**, with `_vm_with_clone` and `_snapshot_after_setup`:

1. Parametrized over `settings.json` and `settings.local.json`: read, then write the clone file with an `env` block, then `_snapshot_after_setup` raises matching `f"{name}.*while worktree_setup ran"`; `argv.jsonl` and `settings-watch` don't exist.
2. A clone file that exists before the read and that set-up changes raises matching `changed in the VM while worktree_setup ran`; one that set-up removes raises matching `went away`.
3. With a stored snapshot (call `snapshot_settings` once without `before_setup`, clear `_SNAPSHOTS`): read, write a clone file, `_snapshot_after_setup` raises matching `while worktree_setup ran`, and the stored file's bytes and mtime are unchanged.
4. The clone stop's message has `committed .claude/settings.json` and not `VM's image`; the home stop's message has `VM's image` (an assertion added in a new test, not in the old ones).
5. `test_a_setup_that_writes_no_watched_file_starts_the_agents` already covers the clean case; add one assertion-only test that the stored file after a clean before/after holds the two clone paths as `absent`.
6. Messages, host: two calls where the agent writes both `.claude/settings.json` and `.claude/settings.local.json` in the tree between them (`_agent_writes` twice, or one writer for both). The stop matches `settings.json.*appeared since the run's first snapshot`, and the message has `Also differs`, the `settings.local.json` path, `git status --ignored`, the snapshot file's path, and no `worktree_setup`. **Red on `main`.**
7. Messages, VM: with `StandInVm`, snapshot, then write a clone file, then a call. The message has `run branch's commits`, `worktree_setup`, the snapshot file's path, and no `git status --ignored`. **Red on `main`.**
8. Unreadable snapshot: write `not json` into the stored file, clear `_SNAPSHOTS`, call `snapshot_settings` once on `sandbox.LOCAL` (message has `is unreadable` and `git status --ignored`) and once on a `StandInVm` (has `is unreadable` and `run branch's commits`).
9. `test_a_path_the_snapshot_never_planned_stops_the_run` stays; add to it, or beside it, that the message has `git status --ignored`.

Every test uses `stand_in_home` or a `StandInVm` home under `tmp_path`. None reads the engineer's real `~/.claude/settings.json` or `~/.claude.json`, and none starts a real `claude`: `fake` is the stand-in the file already uses.

The pins at lines 1150-1184 (`test_command_passes_exactly_the_baseline_flags`, `test_two_untouched_calls_run_with_the_baseline_env`, `test_no_settings_source_is_turned_off`) stay unchanged and must pass.

### 5. `.claude/skills/sssf/references/config.md`

Line 830, the settings-files paragraph:
- Replace the two sentences from "The stored part (the files in the run's tree) is written once" through "then compared after set-up." with: the stored part is written once, at the first launch; on the host that is after `worktree_setup`, and every later launch compares against it. On a VM launch, first or resumed, every watched file (the clone's two and the home's) is read right after the VM opens and before `worktree_setup`, then compared after set-up. At that read the clone holds only the run branch's committed files, and the handoff folder is outside the clone.
- Keep "A difference stops the launch before any agent starts, on a first launch and on a resume alike", and add: and before a snapshot file is written.
- Change "A set-up command must not write a Claude Code settings file in the VM's home; put the setting in the image." to cover both: not in the VM's home (put the setting in the image) and not in the clone (commit it in `.claude/settings.json`). Say plainly that a first VM launch whose set-up writes `.claude/settings.local.json` in the clone stopped being accepted with this change.
- Replace the last sentence, "To accept a change, delete the run's snapshot file and relaunch.", with: first check, by mode (host: every watched file on disk, `git status --ignored` for a gitignored one; VM: the run branch's commits, including what `worktree_setup` runs, because the host tree doesn't show what set-up writes in a VM); then delete the run's snapshot file and relaunch. Say the stop names every differing file.

Line 832, "Still open": remove the item "a VM run's delete-and-relaunch, which retakes the clone's part after `worktree_setup` has run the run branch's code, ". In its place put the residue this plan leaves: "a VM run's delete-and-relaunch takes a settings file the run branch commits as the new baseline (the stop message says to read the branch's commits first)". Leave "a relaunch that takes a new baseline for any path the stored snapshot lacks" as it is.

### 6. `docs/open.md`

- Delete the row at line 34 (it starts "On a VM run, the settings check's stop message tells the engineer to delete the run's snapshot file and relaunch").
- In the row at line 33, after "(spec 8d0e6903 reads the VM home before set-up and compares after it)", add that spec 2630c195 reads the clone's part there too and has each stop message say what to check before a delete. Add to its "What stays open" list: a VM delete-and-relaunch takes a settings file the run branch commits as the baseline.

The builder doesn't commit. Its Report's `commit_message` must say what closed the row, for example: `Read a VM clone's Claude Code settings before worktree_setup and compare after it, closing docs/open.md's P2 row on the delete-and-relaunch baseline`.

### Docs this change makes out of date

- `.claude/skills/sssf/references/config.md` lines 830 and 832 (step 5).
- `docs/open.md` rows 33 and 34 (step 6).
- The docstrings of `read_vm_settings`, `snapshot_settings` and `check_settings`, and the comments in `session.ensure` (steps 1 and 2).
- Nothing in `README.md`, `SKILL.md` or the other references names the snapshot or `read_vm_home`.
- For the documenter: no `app_docs/` write-up describes the old behaviour.

## Threat model

The agent runs as the engineer's own user on the host, and as the VM's user in a VM. In a VM it can:
- commit any file the repo's `protected_files` doesn't cover, including a script `worktree_setup` runs;
- write any file in the clone and the VM's home, including gitignored ones;
- cause a settings stop on purpose, so that the engineer follows the stop message.

It cannot write the snapshot file from a VM, or under agentsh.

What this guard stops: a Claude Code settings file in the clone or the VM's home that exists after set-up and didn't before, or differs. It stops it at launch, before any agent and before a baseline is stored.

What it can't stop at its level:
- A process set-up or an earlier agent leaves running, which writes after the compare.
- A set-up that writes a watched file and puts it back before the compare, or harms the VM in any way other than a watched file.
- The engineer deleting the snapshot without reading the branch. The message can say what to read; it can't make them read it.
- On the host under `sandbox: none` without agentsh, the agent rewriting the snapshot file itself.

## Baseline

`main` at `559d009` ("Add brief to read a VM's clone settings before set-up, so a relaunch can't take a planted file as its baseline"). Every finding is judged against it. The hole is on the baseline; base and head of 8d0e6903 behave the same.

## Bar

Against `559d009`, through VM stand-ins.

Must do:
- A VM launch with no stored snapshot (first launch, or relaunch after a delete) whose set-up writes `.claude/settings.local.json` with an `env` key in the clone stops before the first agent call and writes no snapshot file. The same for `.claude/settings.json`. Red on `main`, green after.
- A resumed VM launch with a stored snapshot whose set-up writes a clone settings file stops at launch and leaves the snapshot file as it was.
- A VM launch whose set-up writes no watched file starts its agents as on `main`, and its snapshot file holds what it holds on `main`.
- Each message that advises deleting the snapshot says what to check first for the run's mode, and the "changed since the first snapshot" message names every differing file.

Must never do:
- Keep an agent's file as a baseline where `main` doesn't. No agent code runs that doesn't run on `main`. No engineer file is deleted or overwritten: the snapshot file is still written once and never rewritten.
- Change a host run's mechanism. Only its message text changes.
- Change a real run when set-up writes no Claude Code settings file. Every flag `_command` passes stays; sign-in, model, tools, effort, budget, the secret-file denies and the refusal prefix are as on `main`.
- Change what an agent may do, its prompts or its rules, apart from what this closes.
- Break the snapshot check's own bar: a home file set-up writes stops the launch; a change between agent calls stops the run; a FIFO or a `/dev/zero` symlink stops it; `remote-settings.json` doesn't; a repo `.env` naming `CLAUDE_CONFIG_DIR` doesn't.
- Fail any existing test on the host.

One accepted difference from the baseline, asked for by the request: a first VM launch whose set-up writes a clone settings file stops, where `main` took the file as the baseline.

## Out of scope

A reviewer files these as old holes:
- A process set-up or an earlier agent leaves running, which can write after any check.
- A VM delete-and-relaunch takes a settings file the run branch **commits** as the new baseline. The file is in the branch's diff and in the host worktree, and the message now says to read the commits. Comparing the clone with the run's base commit is a separate change.
- A set-up that writes a watched file and restores it before the compare.
- The other gaps the snapshot rows list: an empty `CLAUDE_CONFIG_DIR`, a `.claude.json` over 8 MiB, `Remote.close`'s bare `sh`, unwatched home files, a relaunch taking a new baseline for a path the stored snapshot lacks, the stored snapshot under `sandbox: none` without agentsh.
- Set-up commands' other effects in a VM, beyond Claude Code's settings files.
- `Remote.open_verify`'s set-up in the checks VM, where no agent starts.
- `sudo` on Vercel and E2B, and managed settings.
- The text guard. Its patches are frozen.

## Verification

Run from `.claude/skills/sssf`. The builder is under agentsh on the host and can't start a VM, so everything goes through the stand-ins. Judge each command by its exit status.

1. Before the code change, add the new `test_trial.py` tests (step 3) and run them on the unchanged code. Tests 1, 2 and 3 must fail, tests 4 and 5 must pass:
   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_trial.py -q -p no:cacheprovider -m 'not pushes and not host_only' -k "vm_launch or vm_run or relaunch"`
2. After the change, the two touched test files pass whole:
   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_cc.py tests/test_trial.py -q -p no:cacheprovider -m 'not pushes and not host_only'`
3. No caller of the old names is left in the skill: a search for `read_vm_home` and `home_before` under `.claude/skills/sssf/` finds nothing. (`adws/adw_modules/` is the hub's own install and still has them until the engineer updates it.)
4. The docs: the row is gone from `docs/open.md` and the item is gone from `config.md`'s "Still open" (the plan's `checks` command, run from the repo root).
5. Leave the whole suite to the verify step. Don't start a real `claude -p` from a test, and don't read or print the engineer's real `~/.claude/settings.json` or `~/.claude.json`.

## For the engineer

- **The hub's own install.** `adws/adw_modules/agent_cc.py` and `adws/adw_modules/session.py` are the hub's installed copies and are protected. Update the hub's install after the merge, as after 8d0e6903 (`2c949ba`). Until then the hub runs the old code.
- **Check the set-up commands of any project that runs in a VM.** A first VM launch now stops if `worktree_setup` writes `.claude/settings.json` or `.claude/settings.local.json` in the clone. `docs/projects.md` showed every project on `sandbox: none` at 8d0e6903; sssf-sandbox is the one to look at.
- **The real check**, in sssf-sandbox with `sandbox: openshell`:
  1. Run a builder that commits a set-up-run script writing a gitignored `.claude/settings.local.json` with an `env` block.
  2. Stop the run, delete its snapshot file, and resume. The resumed run stops before its first agent, naming the file.
  3. One ordinary resumed run, to confirm nothing stops it.
