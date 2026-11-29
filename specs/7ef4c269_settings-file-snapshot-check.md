# Stop a run when an agent changes a Claude Code settings file another agent will load

Guard change. Closes most of `docs/open.md`'s P1 row "A Claude Code settings file in an agent's tree".

SSSF keeps every settings source Claude Code loads on `main`, adds no flag, and stops the run when
one of those files differs from a snapshot taken at run start, checked before each Claude Code
agent call.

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

Against `64f542b`, the change must:

- Stop the run before the next Claude Code agent call starts (no `claude` process is spawned) when,
  since the run's first snapshot, any watched file changed, appeared or went away: `.claude/settings.local.json`
  and `.claude/settings.json` in the tree, the same two in the main checkout of a worktree run, the
  user settings file in the mode's config dir, and an env or settings key in that dir's global config.
- Not stop when `.claude.json` changes in keys that set no env or settings.
- Check a resume of the same session (`--resume`) the same way.
- On a relaunch of the run, compare against the first launch's snapshot.
- In a VM, read the files inside the VM and stop on a change there.
- Name the file in the message and tell the engineer to look at what wrote it, and that their own
  edit mid-run stops the run the same way.

It must never:

- Add `--setting-sources` or `--settings`, or drop or reorder any flag `_command` passes. A test pins this.
- Change sign-in, model, tools, effort, budget, the secret-file denies, the refusal prefix, or the env `child_env` and `_with_refusals` build.
- Stop a run in which no agent touched those files, including the `.claude.json` Claude Code rewrites itself.
- Change any agent's prompt or rules, or what an agent may do apart from this.
- Keep an agent file, run agent code, or delete or overwrite an engineer file, where the baseline
  does otherwise. The check only reads the watched files. It writes one file of its own, under
  `~/.config/sssf-sandbox/settings-watch/`, and never replaces an existing snapshot.
- Store or print file contents. The snapshot holds SHA-256 values only (user settings can hold secrets).
- Break an existing test on the host.

## Files to change

All paths are from the repo root.

- `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`: the inventory, the snapshot, the check, the call in `run`.
- `.claude/skills/sssf/templates/adws/adw_modules/session.py`: take or load the snapshot in `ensure`.
- `.claude/skills/sssf/templates/adws/adw_modules/agents.py`: only if step 6 shows the new stop would be retried.
- `.claude/skills/sssf/tests/test_agent_cc.py`: the new tests.
- `.claude/skills/sssf/references/config.md`: the agent_rules section and the Claude Code section.
- `docs/open.md`: the P1 row.
- `CHANGELOG.md` if the repo keeps one at the root or under `.claude/skills/sssf/` (list them first; add an entry in the file's own style, skip if none).

No new module: everything lives in `agent_cc.py`, which is already a protected guard path, so the
new guard code is protected from its first commit. `sandbox_remote.py` is not changed; the VM read
goes through the `Sandbox.run` every tree already has.

## Steps

### 1. Inventory (in the `agent_cc.py` module docstring and in `references/config.md`)

Read the loader in the installed bundle before writing code. Search the binary with bounded
output, for example `grep -a -o -E '.{300}getLegacyEnvMap.{400}' "$(readlink -f "$(command -v claude)")" | head -3`.
Never read or print the engineer's real `~/.claude/settings.json` or `~/.claude.json`.

What the planner confirmed in 2.1.332, and what is still to confirm:

| Source | Path | Confirmed |
|---|---|---|
| user settings | `<config dir>/settings.json`; config dir is `$CLAUDE_CONFIG_DIR`, else `~/.claude` | path form seen in the bundle |
| project settings at cwd | `<cwd>/.claude/settings.json` | to confirm |
| local settings at cwd | `<cwd>/.claude/settings.local.json` | to confirm whether cwd, the canonical git root, or both |
| project and local at the canonical git root | `<main checkout>/.claude/settings.json`, `<main checkout>/.claude/settings.local.json` | reviewers of run d13ff1b2 found `localSettings` there; confirm project |
| global config `env` | `<config dir>/.claude.json` when `CLAUDE_CONFIG_DIR` is set, else `~/.claude.json`; applied first, by `getLegacyEnvMap` (`applyConfigEnvironmentVariables`, source name `globalConfig`) | seen |
| legacy global config | `<config dir>/.config.json`, used in place of `.claude.json` when it exists | name seen next to `.claude.json` (`BIe=".config.json"`); confirm precedence |
| per-project env in the global config | `projects[<path>]` entries | to confirm which keys, if any, set env or settings |
| `--settings` | none: SSSF passes no such flag | by `_command` |
| remote managed settings cache | `<config dir>/remote-settings.json`, `policy-limits.json`, each with `.signature.json` files | seen; confirm whether an unsigned or agent-written copy is loaded under `-p` with token sign-in |
| managed settings | `/etc/claude-code/managed-settings.json`, `managed-settings.d/*.json` | seen; root only, not checked |

Per mode, the config dir and the trees are:

| Mode | Config dir | Tree paths |
|---|---|---|
| host, `local_guard: agentsh` | `<data_root>/sessions/<adw_id>/claude-config` (as `run` computes it) | cwd, and the main checkout when it differs |
| host, `local_guard: none` or `text` | `CLAUDE_CONFIG_DIR` from `child_env`, else `~/.claude`; global config `~/.claude.json` in the second case | same |
| OpenShell, Vercel, E2B | inside the VM: `${CLAUDE_CONFIG_DIR:-$HOME/.claude}` and `$HOME/.claude.json`, resolved in the VM with the env the agent gets | cwd in the VM (the clone is its own git root) |

Rules for the cache row: if the bundle shows Claude Code loads `remote-settings.json` without a
valid signature, and Claude Code does not write that file itself in an SSSF agent call, watch it
as a whole file. If Claude Code writes it itself, don't watch it (it would stop ordinary runs) and
record it as open in step 8. Say which in the docstring.

Any further file the loader reads env or settings from goes into the table and the watch list. If
the bundle can't settle a row, watch the path anyway when Claude Code never writes it itself, and
say "not confirmed" in the docstring.

### 2. `agent_cc.py`: sources and fingerprints

Add, near `child_env`:

- `SNAPSHOT_HOME = agentsh_guard.TOKEN_FILE.parent / "settings-watch"`. Same parent `check_login`
  already uses for the reason given there. Tests monkeypatch this to a stand-in folder.
- `class SettingsChanged(sandbox.SandboxFailed)`: already in `session.STOPS` through its base, so it prints plainly.
- `settings_sources(cwd, main, config_dir, global_config) -> list[tuple[str, str, str]]`: `(source name, absolute path, kind)`,
  kind `file` or `keys`. `file` for every settings file. `keys` for `.claude.json` and `.config.json`.
  The main checkout's two paths are listed only when `main` differs from `cwd`. No duplicates.
- `_fingerprint(kind, data: bytes | None) -> str`:
  - `file`: `"absent"` or `"sha256:<hex of the bytes>"`.
  - `keys`: parse as JSON; take the top-level `env`, each `projects[<path>]` key step 1 found to
    set env or settings, and any other such key step 1 found; drop empty values; hash the
    canonical JSON (`sort_keys=True`). An absent file and a file with none of those keys give the
    same value, so the `.claude.json` Claude Code creates and rewrites never stops a run. A file
    that doesn't parse, or whose top level isn't an object, gives `"unparsable"`, which differs
    from every snapshot value and so stops the run.
- `_read_local(paths) -> dict[str, bytes | None]`: `Path.read_bytes`, following links as Claude
  Code does; `None` when the path is missing; a directory or an unreadable file gives the bytes
  `b"<unreadable>"` so it differs from absent.
- `_read_vm(tree, paths, env) -> dict[str, bytes | None]`: one `tree.run(["sh", "-c", SCRIPT, "sh", *paths], env=env)`.
  `SCRIPT` sets `PATH=/usr/bin:/bin`, and prints one line per argument: `A` when missing, else
  `F <base64 -w0 of the file>`. `$HOME` and `${CLAUDE_CONFIG_DIR:-$HOME/.claude}` are expanded by
  that same shell, so pass home-relative paths as markers the script expands (for example the
  literal arguments `@config/settings.json`, `@home/.claude.json`), and have it print the resolved
  path first on each line. A non-zero exit, a missing line or bad base64 raises `SettingsChanged`
  saying the files couldn't be read in the VM. `env` is the agent's env, so `Remote._env` filters
  it exactly as `start` does. Check that no provider's `cc_env` sets `HOME` or `CLAUDE_CONFIG_DIR`
  (OpenShell's holds only `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC`); if one does, merge it in.

### 3. `agent_cc.py`: the snapshot

Stored at `SNAPSHOT_HOME/<key>/<adw_id>.json`, where `<key>` is the first 16 hex of the SHA-256 of
the main checkout's resolved path. Folder mode `0o700`, file `0o600`, written to a temp name in
the same folder then `os.replace`. Shape:

```json
{"version": 1, "host": {"<path>": "<fingerprint>"}, "tree": {"<path>": "<fingerprint>"}, "vm": {"<vm id>": {"<path>": "<fingerprint>"}}}
```

- Host runs use `host` only: every watched path.
- VM runs use `tree` for the clone's `.claude/` paths, kept across launches, and `vm[<box.vm>]` for
  the paths under the VM's home. A resume gets a new VM made from the host branch (design decision
  12): its home comes from the image, no agent of the run has written it, and the first VM is
  gone, so the home part can't be compared across VMs and is taken once per VM. The tree part is
  compared against the first launch. Say this in the docstring and in config.md.

Where no agent of the run can write it:

| Mode | Snapshot | Agent can write it? |
|---|---|---|
| host, agentsh | `~/.config/sssf-sandbox/settings-watch/` | no: `sssf-credentials` denies it in both policies |
| VM modes | same folder, on the host | no: the agents are in the VM |
| host, `none` or `text` | same folder, plus the copy in the ADW's memory for the launch | yes on disk, no in memory; open for a relaunch |

Functions:

- `snapshot_settings(adw_id, cwd, main, guard, data_root, tree) -> None`, called by `session.ensure`.
  Loads the stored snapshot if one exists, else reads the files and writes it. Either way it keeps
  the result in a module-level dict keyed by `adw_id`. It never overwrites an existing file, apart
  from adding a new `vm[<id>]` entry. For a VM tree whose `tree` part exists, it only adds the new
  VM's home part. Computes `config_dir` exactly as `run` does (move that expression into a small
  helper both call, so they can't drift).
- When a launch finds no stored snapshot for a run that already has a session (a run started
  before this change, or a first launch whose roster had no Claude Code agent), it takes one then
  and prints a console note saying the comparison starts from this launch.
- `check_settings(request, tree, env) -> None`: reads the watched files now, compares with the
  in-memory snapshot, and raises `SettingsChanged` on the first difference. If the module holds no
  snapshot for `request.adw_id` (a caller that never went through `session.ensure`, such as a
  direct test call), it takes one first through `snapshot_settings` and passes; say so in its
  docstring.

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
has), and only when `"claude_code" in sandbox_remote.harnesses(cfg)` (import as the module already
allows; if that import is circular use the same roster test `agentsh_guard`'s
`"claude_code" in guard.policies` relies on) and not `agentless`:

```python
agent_cc.snapshot_settings(adw_id, run.repo_root, worktree.main_checkout(), run.local_guard,
                           cfg.defaults.data_root, sandbox.current())
```

A `SettingsChanged` raised here (the VM read failed) must end the session as failed:
`tracer.session_finish(adw_id, ok=False)` then re-raise, as the `check_root` branch above does.
`trial.start` builds runs its own way; read it, and call the same function there if it starts
agents without `ensure`.

### 6. How the stop travels

Read `agents.py` around its `except` chain for the agent call (near lines 255 to 300 on the
baseline). `SettingsChanged` must end the run on the first raise, with no retry of the call and no
gate correction. If a plain `sandbox.SandboxFailed` there is retried or wrapped, add
`agent_cc.SettingsChanged` to the tuple of stops that re-raise at once (the one holding
`rules.RuleBreach`). It is raised before the process starts, so it carries no spend.

### 7. Tests, in `.claude/skills/sssf/tests/test_agent_cc.py`

Use the file's `fake` fixture and `request` helper. Every test monkeypatches `agent_cc.SNAPSHOT_HOME`
to a folder under `tmp_path`, sets `HOME` to a stand-in home under `tmp_path`, and unsets
`CLAUDE_CONFIG_DIR` unless the test sets it. Trees are real `git init` repos under `tmp_path`
where a main checkout matters. Config comes from the shipped `templates/sssf.config.yaml` (or the
shipped Claude Code roster beside it) where a test needs one. No test starts a real `claude`.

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
5. An `env` key added to that dir's `.claude.json` (both modes of test 4), and a `.config.json` appearing there.
6. A file that existed at the snapshot and is then changed, and one that is deleted, each stop the run.
7. `.claude.json` rewritten with other keys only (`numStartups`, `projects` entries with no env key): call 2 runs.
8. Resume: call 1 creates the session, the file changes, call 2 (the ledger exists, so `--resume`) raises.
9. Relaunch: take the snapshot, clear the module's in-memory dict (a new process), change a file, call
   `snapshot_settings` again as `ensure` would, then `run` raises. The stored file's bytes are unchanged by the second launch.
10. VM stand-in: a tree object that isn't `sandbox.LOCAL`, whose `run` executes the `sh -c` script
    locally with `HOME` pointed at a stand-in VM home and whose `install` returns a path, and
    `agentsh_guard.start` patched to start the fake locally. A file changed in the stand-in VM home
    stops the run; a new VM id takes a fresh home part while the `tree` part stays the first launch's;
    a failing `run` raises `SettingsChanged`.
11. The snapshot file holds no file contents: write a settings file holding a marker string, assert the marker isn't in the stored JSON.

Pins that pass before and after:

12. `_command` passes exactly the baseline flags: assert neither `--setting-sources` nor `--settings`
    appears, and compare the whole argv of a first send and a resume with the literal list the baseline builds.
13. With no file touched, two calls run and the env the fake logs (`refuse`, `marks`, `has_api_key`) equals the baseline's.
14. Deny, ask and anchored rules still reach the agent: nothing SSSF passes turns a source off. Since a
    stand-in `claude` can't evaluate rules, pin it as: with a stand-in `settings.json` holding
    `permissions.deny`, `permissions.ask` and an anchored `Read(/b.txt)` in each watched location,
    the file bytes are untouched after `snapshot_settings` and `run`, the fake's argv has no flag
    naming a settings source, and `CLAUDE_CONFIG_DIR` and `HOME` in the fake's env are the baseline's
    (add both to what `FAKE_CLAUDE` logs). Under `local_guard: none` that covers the engineer's
    `~/.claude/settings.json` deny list.

### 8. Docs

- `.claude/skills/sssf/references/config.md`, section "Rules for every agent, `agent_rules`": a
  paragraph after the three guard-run paragraphs. It says which files are checked (the step 1 table,
  per mode), when (a snapshot at run start, a compare before each Claude Code agent call, resume
  included), where the snapshot lives per mode and who can write it, what the stop message means
  and how to accept a change (delete the snapshot, relaunch), that an engineer's own edit mid-run
  stops the run (an interactive Claude Code session in the main checkout that saves a permission
  writes `.claude/settings.local.json`; `/model` and `/config` write the user file), and that no
  flag was added so every deny, ask, anchored rule and `sandbox` key still loads. In "Still open",
  replace the item "a Claude Code settings file in the agent's tree ..." with what stays open
  (below), and narrow "startup files in the agents' home (`~/.claude/`, `~/.bashrc`)" to the files
  this doesn't check.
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
- **Managed settings and `sudo`** on Vercel and E2B, the remote-settings cache if step 1 left it
  unwatched, pi's settings file, shell startup files.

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

- Tests 1 to 11 fail on `64f542b` (check out the baseline's `agent_cc.py` to a temp folder and run
  the new tests against it, or reason from the missing names; say which in the report) and pass after.
- Tests 12 to 14 pass on both.
- `git diff 64f542b -- .claude/skills/sssf/templates/adws/adw_modules/agent_cc.py` shows `_command`,
  `child_env` and `_with_refusals` unchanged.
- No test reads the real home: grep the new tests for `Path.home()` and `expanduser`; each use must be after `HOME` is patched.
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
- Settings or env that reach Claude Code by a route other than the files in the step 1 table (memory files, plugins, MCP config: `--safe-mode` drops those, as on the baseline).
- A pi agent's writes are caught only at the next Claude Code call, like any other.

## For the engineer

- Nothing in this plan needs a protected path outside `.claude/skills/sssf/`. If the build adds a
  new test file or module after all, add it to `protected_files` and to `guard_builder`'s `writes`
  in `adws/adw_sssf_config/sssf.config.yaml`; the builder can't.
- After the merge, update the hub's own install (`adws/`) to the merged commit, as after earlier guard runs.
- In a scratch run: an agent that writes a gitignored `.claude/settings.local.json` with an `env`
  block stops the run before the next agent; the same with an `env` key in the run's
  `claude-config/.claude.json` under agentsh. Then one ordinary hub or sssf-sandbox run, to confirm nothing stops it.
- A run started before the merge takes its snapshot at its first relaunch after it.
- To accept a settings change mid-run, delete the run's file under `~/.config/sssf-sandbox/settings-watch/` and relaunch.
