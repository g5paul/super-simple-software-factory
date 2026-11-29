# Stop a run when an agent changes a Claude Code settings file another agent will load

Guard change. Closes most of `docs/open.md`'s P1 row "A Claude Code settings file in an agent's tree".

SSSF keeps every settings source Claude Code loads on `main`, adds no flag, and stops the run when
one of those files differs from a snapshot taken at run start, checked before each Claude Code
agent call.

This is the second plan of session 7ef4c269. It answers spec review 1: the Bar now fixes which
`.claude.json` keys and which cache file are watched, the stored snapshot holds only what is
compared across launches, and `ensure` takes the snapshot on every launch that isn't agentless.

## Baseline

`main` at `64f542b` ("Add brief to stop a run when an agent changes a Claude Code settings file").
Every finding is judged against that commit. On it, `agent_cc.run` starts `claude` without looking
at any settings file, so an agent that writes `.claude/settings.local.json` (or the other files
below) with an `env` block sets `CLAUDE_CODE_SHELL_PREFIX` and `SSSF_REFUSE_RULES` for every later
Claude Code agent, in every mode.

Installed Claude Code: 2.1.332 (`claude --version`; the bundle is the file `command -v claude`
resolves to).

## Threat model

The agent runs as the engineer's own user (host) or as the VM's agent user (VM). It can:

- Write any file in its tree, gitignored ones included. `permissions.py` never sees a gitignored path.
- Under `local_guard: agentsh`: write every run's `sessions/**` folder (rule `sssf-sessions`), and so
  the run's `claude-config/` (`settings.json`, `.claude.json`, `.config.json`). It cannot write the
  engineer's `~/.claude/settings.json` (`sssf-agent-config`), the main checkout's `.claude/` from a
  worktree (`sssf-main-config` is read-only), or `~/.config/sssf-sandbox/**` (`sssf-credentials`
  denies every operation, to Claude Code and pi agents alike).
- Under `sandbox: none` with `local_guard: none` or `text`: write any file the engineer can,
  `~/.claude/settings.json`, `~/.claude.json` and SSSF's own snapshot included. No file guard
  exists there on the baseline either.
- In a VM: write its whole home (`~/.claude/`, `~/.claude.json`) and its clone. It cannot write the host.
- Leave a process running after its call ends.

What this guard can't stop at its level:

- It is a check, not a lock. Anything that writes after the check and before `claude` reads the
  file wins: a process an earlier agent left running, or an agent of another run working at the
  same time (under agentsh any run's agent may write any run's `sessions/**`; a run on the main
  checkout may write the `.claude/` a worktree run also loads).
- An agent that changes a settings file during its own call. If Claude Code reloads settings
  inside a session, that agent unguards itself; this check only runs before a call.
- Under `sandbox: none` without agentsh, the snapshot on disk is as writable as the files it
  covers. The ADW process holds the snapshot in memory for the whole launch, so only a relaunch
  reads a copy an agent could have rewritten.
- In a VM on Vercel and E2B, `sudo` can replace the `sh` and `base64` the read uses. That stays
  with the existing `sudo` limit.
- Managed settings (`/etc/claude-code`) need root. Not checked; they stay with the `sudo` limit.

## Bar

### What is watched

This list is the floor. The builder may add a path or a key the bundle shows Claude Code loads
env or settings from, and says so in the `agent_cc.py` docstring. The builder may not drop one.

Whole files, by SHA-256 of their bytes, with "absent" as a value of its own:

1. `<cwd>/.claude/settings.json` (project).
2. `<cwd>/.claude/settings.local.json` (local).
3. `<main checkout>/.claude/settings.json` and `<main checkout>/.claude/settings.local.json`, when the main checkout differs from cwd. On the host only: a VM's clone is its own git root.
4. `<config dir>/settings.json` (user).
5. `<config dir>/remote-settings.json`, unless the bundle shows Claude Code writes that file itself
   in a `-p` call signed in as SSSF's agents are. In that case it is not watched, since an ordinary
   run would stop, and step 8 records it as open. The docstring quotes the bundle evidence either way.

Keys only, from the global config, since Claude Code rewrites the rest itself:

6. `<config dir>/.claude.json` when `CLAUDE_CONFIG_DIR` is set, else `~/.claude.json`: the
   top-level `env`, and `env` of every entry under `projects` (all entries, not cwd's alone).
7. `<config dir>/.config.json`, the legacy global config: the same keys.

The config dir is `$CLAUDE_CONFIG_DIR` as the agent gets it, else `~/.claude`, per mode as in step 1.

Not watched: `--settings` (SSSF passes none), and managed settings under `/etc/claude-code` (root only).

### Must

Against `64f542b`:

- Stop the run before the next Claude Code agent call starts (no `claude` process is spawned) when,
  since the run's first snapshot, anything in the list above changed, appeared or went away.
- Not stop when `.claude.json` changes only in other keys.
- Check a resume of the same session (`--resume`) the same way.
- On a relaunch of the run, compare against the first launch's snapshot, for everything except a VM's home (see step 3 for why that part can't be).
- In a VM, read the files inside the VM and stop on a change there.
- Name the file in the message and tell the engineer to look at what wrote it, and that their own
  edit mid-run stops the run the same way.

### Must never

- Add `--setting-sources` or `--settings`, or drop or reorder any flag `_command` passes. A test pins this.
- Change sign-in, model, tools, effort, budget, the secret-file denies, the refusal prefix, or the env `child_env` and `_with_refusals` build.
- Stop a run in which no agent touched those files, including the `.claude.json` Claude Code rewrites itself.
- Change any agent's prompt or rules, or what an agent may do apart from this.
- Keep an agent file, run agent code, or delete or overwrite an engineer file, where the baseline
  does otherwise. The check only reads the watched files. It writes one file of its own per run,
  under `~/.config/sssf-sandbox/settings-watch/`, once, and never rewrites it.
- Store or print file contents. The snapshot holds SHA-256 values only (user settings can hold secrets).
- Break an existing test on the host.

## Files to change

All paths are from the repo root.

- `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`: the inventory, the snapshot, the check, the call in `run`.
- `.claude/skills/sssf/templates/adws/adw_modules/session.py`: take or load the snapshot in `ensure`.
- `.claude/skills/sssf/templates/adws/adw_modules/agents.py`: only if step 6 shows the phase above the call retries the new stop.
- `.claude/skills/sssf/tests/test_agent_cc.py`: the new tests.
- `.claude/skills/sssf/references/config.md`: the agent_rules section and two one-line pointers.
- `docs/open.md`: the P1 row.
- `CHANGELOG.md` if the repo keeps one at the root or under `.claude/skills/sssf/` (list them first; add an entry in the file's own style, skip if none).

No new module: everything lives in `agent_cc.py`, already a protected guard path, so the new guard
code is protected from its first commit. `sandbox_remote.py` is not changed; the VM read goes
through the `Sandbox.run` every tree already has.

## Steps

### 1. Inventory (in the `agent_cc.py` module docstring and in `references/config.md`)

Read the loader in the installed bundle before writing code. Search the binary with bounded
output, for example `grep -a -o -E '.{300}getLegacyEnvMap.{400}' "$(readlink -f "$(command -v claude)")" | head -3`.
Never read or print the engineer's real `~/.claude/settings.json` or `~/.claude.json`.

Known for 2.1.332, from the planner and spec review 1:

- The setting sources are `userSettings`, `projectSettings`, `localSettings`, `flagSettings` and `policySettings`.
- `localSettings` resolves to `.claude/settings.local.json`, at the canonical git root (run d13ff1b2's reviewer).
- `getLegacyEnvMap` returns `legacyEnvMapAtLaunch ?? globalConfig.env`. It is applied first, as source `globalConfig`, before any setting source.
- `.config.json` is named beside `.claude.json` as a global config file (`BIe=".config.json"`).
- `remote-settings.json` and `policy-limits.json` are cached in the config dir with `.signature.json` files.
- Managed settings: `managed-settings.json` and `managed-settings.d/*.json`.

Left to confirm, none of which can lower the Bar's floor: whether the project file also resolves
at the git root (watched at both places regardless), whether `.config.json` wins over
`.claude.json` (both watched regardless), whether any `projects[<path>]` key other than `env`
sets env or settings (add it if so), and Bar item 5's question about `remote-settings.json`.

Per mode, the config dir and the trees are:

| Mode | Config dir | Tree paths |
|---|---|---|
| host, `local_guard: agentsh` | `<data_root>/sessions/<adw_id>/claude-config` (as `run` computes it) | cwd, and the main checkout when it differs |
| host, `local_guard: none` or `text` | `CLAUDE_CONFIG_DIR` from `child_env`, else `~/.claude`; global config `~/.claude.json` in the second case | same |
| OpenShell, Vercel, E2B | inside the VM: `${CLAUDE_CONFIG_DIR:-$HOME/.claude}` and `$HOME/.claude.json`, resolved in the VM with the env the agent gets | cwd in the VM |

### 2. `agent_cc.py`: sources and fingerprints

Add, near `child_env`:

- `SNAPSHOT_HOME = agentsh_guard.TOKEN_FILE.parent / "settings-watch"`. Same parent `check_login`
  already uses, for the reason given there. Tests monkeypatch this to a stand-in folder.
- `class SettingsChanged(sandbox.SandboxFailed)`: already in `session.STOPS` through its base, so it prints plainly.
- `settings_sources(cwd, main, config_dir, global_config) -> list[tuple[str, str, str, str]]`:
  `(source name, absolute path, kind, part)`. Kind is `file` or `keys`. Part is `stored` or `home`
  (see step 3). No duplicates.
- `_fingerprint(kind, data: bytes | None) -> str`:
  - `file`: `"absent"` or `"sha256:<hex of the bytes>"`.
  - `keys`: parse as JSON; build `{"env": <top-level env>, "projects": {<path>: <that entry's env>}}`,
    dropping empty and missing values, plus any key step 1 added; hash the canonical JSON
    (`sort_keys=True`). An absent file and a file with none of those keys give the same value, so
    the `.claude.json` Claude Code creates and rewrites never stops a run. A file that doesn't
    parse, or whose top level isn't an object, gives `"unparsable"`, which differs from every
    snapshot value and so stops the run.
- `_read_local(paths) -> dict[str, bytes | None]`: `Path.read_bytes`, following links as Claude
  Code does; `None` when the path is missing; a directory or an unreadable file gives the bytes
  `b"<unreadable>"` so it differs from absent.
- `_read_vm(tree, paths, env) -> dict[str, bytes | None]`: one `tree.run(["sh", "-c", SCRIPT, "sh", *paths], env=env)`.
  `SCRIPT` sets `PATH=/usr/bin:/bin`, and prints one line per argument: the resolved path, then `A`
  when missing or `F <base64 -w0 of the file>`. Home paths are passed as markers the script
  expands (`@config/settings.json` to `${CLAUDE_CONFIG_DIR:-$HOME/.claude}/settings.json`,
  `@home/.claude.json` to `$HOME/.claude.json`, or to the config dir's when `CLAUDE_CONFIG_DIR` is
  set). A non-zero exit, a missing line or bad base64 raises `SettingsChanged` saying the files
  couldn't be read in the VM. `env` is the agent's env, so `Remote._env` filters it exactly as
  `start` does. Check that no provider's `cc_env` sets `HOME` or `CLAUDE_CONFIG_DIR` (OpenShell's
  holds only `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`); if one does, merge it in.

### 3. `agent_cc.py`: the snapshot

Two parts:

- **Stored**: what is compared across launches. On the host, every watched path. In a VM, the
  clone's two `.claude/` paths. Written once to `SNAPSHOT_HOME/<key>/<adw_id>.json`, where `<key>`
  is the first 16 hex of the SHA-256 of the main checkout's resolved path. Folder mode `0o700`,
  file `0o600`, written to a temp name in the same folder then `os.replace`. Shape:
  `{"version": 1, "paths": {"<path>": "<fingerprint>"}}`. Once the file exists no code path
  writes it again.
- **Home**, VM runs only: the paths under the VM's home. Taken at each launch, held in the ADW
  process's memory, never stored. A resume gets a new VM made from the host branch (design decision
  12): its home comes from the image, no agent of the run has written it, and the first VM is
  gone, so there is nothing of the first launch to compare it with. Say this in the docstring and
  in config.md.

Where no agent of the run can write it:

| Mode | Snapshot | Agent can write it? |
|---|---|---|
| host, agentsh | `~/.config/sssf-sandbox/settings-watch/` | no: `sssf-credentials` denies it in both policies |
| VM modes | stored part in the same folder on the host; home part in the ADW's memory | no: the agents are in the VM |
| host, `none` or `text` | same folder, plus the copy in the ADW's memory for the launch | yes on disk, no in memory; open for a relaunch |

Functions:

- `snapshot_settings(adw_id, cwd, main, guard, data_root, tree) -> None`, called by `session.ensure`.
  Stored part: load the file if it exists, else read the watched files and write it. Home part
  (VM only): read it now. Keep both in a module-level dict keyed by `adw_id`. Computes
  `config_dir` exactly as `run` does (move that expression into a small helper both call, so they
  can't drift).
- A launch that finds no stored file for a run that already has a session (a run started before
  this change) takes one then and prints a console note saying the comparison starts from this launch.
- `check_settings(request, tree, env) -> None`: reads the watched files now, compares with the
  in-memory snapshot, and raises `SettingsChanged` on the first difference. `ensure` takes the
  snapshot on every launch that starts agents, so the module always holds one in a real run. When
  it holds none, the caller reached `run` without `ensure`: the existing tests, and any direct
  caller. Then it calls `snapshot_settings` first, which loads the stored file if there is one,
  and compares. The docstring says this branch serves direct callers only.

The message, one per stop, names the path, its source and what happened (changed, appeared, went
away), then: an agent of this run may have written it, so look at what wrote it before running
again (`git status`, the run's trace); if you changed it yourself during the run, that stops the
run the same way; once the file is as you want it, delete `<snapshot path>` and relaunch, and the
next launch takes a new snapshot. Don't print file contents.

### 4. `agent_cc.run`: the check

Build the env first, then check, then start:

```python
env = _with_refusals(child_env(...), request.refuse_rules, tree)
check_settings(request, tree, env)          # raises before any claude process exists
process = agentsh_guard.start(tree, HARNESS, cmd, cwd=request.cwd, env=env, ...)
```

It runs on every call, `resume` or not, in every mode. Nothing else in `run` or `_command` changes.
`check_login` is left alone.

### 5. `session.py`: take the snapshot at run start

In `ensure`, after the `if place:` block (the VM is open and `worktree.set_up` has run, no agent
has), on every launch where `agentless` is false. No roster condition: a pi agent that runs first
can write these files too.

```python
if not agentless:
    agent_cc.snapshot_settings(adw_id, run.repo_root, worktree.main_checkout(), run.local_guard,
                               cfg.defaults.data_root, sandbox.current())
```

A `SettingsChanged` raised here (the VM read failed) must end the session as failed:
`tracer.session_finish(adw_id, ok=False)` then re-raise, as the `check_root` branch above does.
`trial.start` builds runs its own way; read it, and call the same function there if it starts
agents without `ensure`.

### 6. How the stop travels

`agents.py` lines 263 to 267 on the baseline re-raise any `Exception` once `forward.ended` has
run, so the call itself doesn't swallow or retry the stop. Check only the phase above it: whether
anything that catches the re-raised error retries the agent call or turns it into a gate
correction. If so, add `agent_cc.SettingsChanged` to the stops that pass straight through there.
If not, `agents.py` is untouched. It is raised before the process starts, so it carries no spend.

### 7. Tests, in `.claude/skills/sssf/tests/test_agent_cc.py`

Use the file's `fake` fixture and `request` helper. Every new test monkeypatches
`agent_cc.SNAPSHOT_HOME` to a folder under `tmp_path`, sets `HOME` to a stand-in home under
`tmp_path`, clears the module's in-memory snapshot dict, and unsets `CLAUDE_CONFIG_DIR` unless the
test sets it. Put those in one fixture, and make it autouse for the file so the existing tests
never write under the real `~/.config/sssf-sandbox/`. Trees are real `git init` repos under
`tmp_path` where a main checkout matters. Config comes from the shipped
`templates/sssf.config.yaml` (or the shipped Claude Code roster beside it) where a test needs one.
No test starts a real `claude`.

Let the stand-in `claude` write a file when asked: extend `FAKE_CLAUDE` with an optional
`FAKE_CC_WRITE` env var (`<path>\t<text>`), written after it logs. An agent call "writes the file";
the next `agent_cc.run` must raise `SettingsChanged` and the argv log must hold one entry, not two.

Red on `64f542b`, green after:

1. `.claude/settings.local.json` written in the tree by call 1: call 2 raises, names the path, and no second `claude` started.
2. The same in the main checkout of a worktree run (`git worktree add`; `cwd` is the worktree).
3. The same for `.claude/settings.json`, in the tree and in the main checkout.
4. The same for the user settings file: once under `local_guard: none` (`<stand-in home>/.claude/settings.json`),
   once with an agentsh guard (`<data_root>/sessions/<adw_id>/claude-config/settings.json`). For the
   agentsh case, monkeypatch `agentsh_guard.start` to start the fake directly and `claude_token`
   to return a stand-in token, as the existing agentsh tests in this file do.
5. A top-level `env` key added to that dir's `.claude.json` (both modes of test 4), and a `.config.json` holding `env` appearing there.
6. `projects[<cwd>].env` added to `.claude.json`, and the same under another project path: each stops the run.
7. `remote-settings.json` appearing in the config dir stops the run. Skip-marked with the bundle evidence as its reason if Bar item 5's exception applies.
8. A file that existed at the snapshot and is then changed, and one that is deleted, each stop the run.
9. `.claude.json` rewritten with other keys only (`numStartups`, `projects` entries with no `env`): call 2 runs.
10. Resume: call 1 creates the session, the file changes, call 2 (the ledger exists, so `--resume`) raises.
11. Relaunch: take the snapshot, clear the module's in-memory dict (a new process), change a file, call
    `snapshot_settings` again as `ensure` would, then `run` raises. The stored file's bytes and mtime are unchanged by the second launch.
12. VM stand-in: a tree object that isn't `sandbox.LOCAL`, whose `run` executes the `sh -c` script
    locally with `HOME` pointed at a stand-in VM home and whose `install` returns a path, and
    `agentsh_guard.start` patched to start the fake locally. A file changed in the stand-in VM home
    stops the run. The stored file holds the clone's paths only, no home path. After a relaunch
    with a different stand-in home, the home part is the new one and a changed clone file still
    stops against the first launch. A failing `run` raises `SettingsChanged`.
13. The snapshot file holds no file contents: write a settings file holding a marker string, assert the marker isn't in the stored JSON.
14. `session.ensure` takes the snapshot when the roster has no Claude Code agent and skips it when
    `agentless`: patch `agent_cc.snapshot_settings` and assert the calls, building the run as the
    existing `ensure` tests do (find them with `grep -l "session.ensure" tests/`; if that needs a
    file other than `test_agent_cc.py`, put this test there and name the file in the report).

Pins that pass before and after:

15. `_command` passes exactly the baseline flags: assert neither `--setting-sources` nor `--settings`
    appears, and compare the whole argv of a first send and a resume with the literal list the baseline builds.
16. With no file touched, two calls run and the env the fake logs (`refuse`, `marks`, `has_api_key`) equals the baseline's.
17. A proxy for "deny, ask and anchored rules still refuse", which a stand-in `claude` can't
    evaluate. It pins that SSSF turns no source off: with a stand-in `settings.json` holding
    `permissions.deny`, `permissions.ask` and an anchored `Read(/b.txt)` in each watched location,
    the file bytes are untouched after `snapshot_settings` and `run`, the fake's argv has no flag
    naming a settings source, and `CLAUDE_CONFIG_DIR` and `HOME` in the fake's env are the
    baseline's (add both to what `FAKE_CLAUDE` logs). Under `local_guard: none` that covers the
    engineer's `~/.claude/settings.json` deny list. The real refusals are the engineer's scratch run.

### 8. Docs

- `.claude/skills/sssf/references/config.md`, section "Rules for every agent, `agent_rules`": a
  paragraph after the three guard-run paragraphs. It says which files and keys are checked (the
  Bar's list, per mode), when (a snapshot at run start, a compare before each Claude Code agent
  call, resume included), where the snapshot lives per mode and who can write it, why a VM's home
  part is per launch, what the stop message means and how to accept a change (delete the
  snapshot, relaunch), that an engineer's own edit mid-run stops the run (an interactive Claude
  Code session in the main checkout that saves a permission writes `.claude/settings.local.json`;
  `/model` and `/config` write the user file), and that no flag was added so every deny, ask,
  anchored rule and `sandbox` key still loads. In "Still open", replace the item "a Claude Code
  settings file in the agent's tree ..." with what stays open (below), and narrow "startup files
  in the agents' home (`~/.claude/`, `~/.bashrc`)" to the files this doesn't check.
- Same file, section "Running local agents under agentsh, `local_guard`": one sentence that the
  run's `claude-config/` settings and global config are checked before each call.
- Same file, section "Claude Code (`coding_agent: claude_code`)": one sentence pointing at the agent_rules paragraph.
- `agent_cc.py` module docstring: the inventory and the check, replacing nothing that still holds.
- `docs/open.md`: narrow the P1 row to what stays open, re-rated by the builder's findings, and
  keep the link. The commit message says what closed the rest: "a snapshot at run start and a
  compare before each Claude Code agent call (spec 7ef4c269)".

What stays open, to write in both docs after checking each against the code:

- **The window.** A leftover process of an earlier agent, or an agent of a concurrent run, writes
  after the check and before `claude` reads. Read `silence.Watchdog`, `sandbox.LocalProcess.stop_tree`,
  `rules.stop_tree`, `agentsh_guard.AgentshProcess._end_session` and `sandbox_remote.RemoteProcess.wait`
  and say, per mode, whether SSSF stops an agent's leftover processes when its call ends normally.
  The planner's reading, to confirm: the watchdog's `stop_tree` fires only while `claude` itself is
  still alive after its result; once `claude` exits on its own, a child that detached (`setsid`,
  `nohup`) is not stopped on the host or in a VM (`RemoteProcess.wait` runs no `pkill`), and whether
  agentsh's session DELETE ends them needs `_end_session` read to its end. Add no mechanism; record it.
- **Within one call.** An agent changes a file and Claude Code reloads it in the same session.
  Check the bundle for a settings watcher under `-p` and say what was found.
- **The snapshot on disk under `sandbox: none` without agentsh**, for a relaunch.
- **Managed settings and `sudo`** on Vercel and E2B, `remote-settings.json` if Bar item 5's
  exception applied, `policy-limits.json`, pi's settings file, shell startup files.

### 9. Notes for the documenter

No edit to `app_docs/`. If a write-up there says a Claude Code settings file in an agent's tree is
unchecked (search for `settings.local.json`), the documenter notes that this change checks it.

## Verification

Run from `.claude/skills/sssf`, under agentsh, stand-ins only:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_cc.py -m 'not pushes and not host_only' -q
```

Then the other files the change touches or leans on:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agentsh_guard.py tests/test_sandbox_remote.py tests/test_session_files.py tests/test_worktree.py tests/test_stops.py -m 'not pushes and not host_only' -q
```

- Tests 1 to 14 fail on `64f542b` (run the new tests against the baseline's `agent_cc.py` and
  `session.py` copied to a temp folder, or reason from the missing names; say which in the report) and pass after.
- Tests 15 to 17 pass on both.
- `git diff 64f542b -- .claude/skills/sssf/templates/adws/adw_modules/agent_cc.py` shows `_command`,
  `child_env` and `_with_refusals` unchanged.
- No test reads the real home: grep the new tests for `Path.home()` and `expanduser`; each use must be after `HOME` is patched.
- After the run of the test files, nothing new exists under the real `~/.config/sssf-sandbox/settings-watch/` (under agentsh a write there is refused, so a test that tried shows as a failure).
- The whole suite is left to the verify phase.

## Out of scope

Old holes, open on `64f542b` and left open here:

- Managed settings under `/etc/claude-code`, and `sudo` on Vercel and E2B (it can also replace the `sh` and `base64` the VM read uses).
- pi's settings file in a VM.
- Shell startup files in the agents' home (`~/.bashrc`, `~/.profile`).
- The text guard. Its patches are frozen.
- A write between the check and Claude Code's start, by a leftover process or a concurrent run's agent.
- An agent that changes a settings file and benefits within its own call.
- `sandbox: none` without agentsh: the agent can rewrite the stored snapshot before a relaunch, and anything else the engineer's user can.
- `policy-limits.json`, and `remote-settings.json` only if Claude Code writes it itself under `-p`.
- Settings or env that reach Claude Code by a route other than the Bar's list (memory files, plugins, MCP config: `--safe-mode` drops those, as on the baseline).
- A pi agent's writes are caught only at the next Claude Code call, like any other.

## For the engineer

- Nothing in this plan needs a protected path outside `.claude/skills/sssf/`. If the build adds a
  new test file or module after all, add it to `protected_files` and to `guard_builder`'s `writes`
  in `adws/adw_sssf_config/sssf.config.yaml`; the builder can't.
- After the merge, update the hub's own install (`adws/`) to the merged commit, as after earlier guard runs.
- In a scratch run: an agent that writes a gitignored `.claude/settings.local.json` with an `env`
  block stops the run before the next agent; the same with an `env` key in the run's
  `claude-config/.claude.json` under agentsh. In the same scratch repo, a deny rule, an ask rule
  and an anchored rule in each watched file still refuse the matching call. Then one ordinary hub
  or sssf-sandbox run, to confirm nothing stops it.
- A run started before the merge takes its snapshot at its first relaunch after it.
- To accept a settings change mid-run, delete the run's file under `~/.config/sssf-sandbox/settings-watch/` and relaunch.
