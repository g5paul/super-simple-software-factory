# Start SSSF's own VM shells by fixed path, and name real paths in the settings stop messages

All paths are from the repo root. `M` stands for `.claude/skills/sssf/templates/adws/adw_modules`, `T` for `.claude/skills/sssf/tests`.

## Summary

1. Every shell SSSF itself starts in a VM starts as `VM_SH` (`/bin/sh`), never the bare name `sh`.
2. A settings stop about a VM home file names `~/.claude/settings.json`, `~/.claude.json` or `~/.claude/.config.json`, never `@config/` or `@home/`.
3. The set-up stop mentions a resume and earlier agents' commits only on a resumed launch.
4. `docs/open.md` and `config.md` say what closed and what stays open.

Closes `docs/open.md`'s P3 row starting "In a VM, `Remote.close` runs `git add -A && git diff --cached --binary HEAD` through a bare `sh`".

## Baseline

`main` at `8aed913` ("Add brief to start SSSF's VM shells by fixed path and name real paths in the settings stop messages"). Every finding is judged against it. Line numbers below are that commit's.

## Threat model

- An agent in a VM runs as the VM's user. It can't change the environment SSSF's own calls get (`Remote._env` passes only `SSSF_*`/`OBS_*` keys plus what SSSF adds), but it can write a file named `sh` into any folder on the VM's `PATH` that its user may write. On the baseline most SSSF calls start `"sh"` and take whichever `PATH` finds first, so that file runs as SSSF's call, with root where the call has `sudo=True`. It could forge or empty `sandbox-uncommitted.patch`, answer for the after-call check's scripts (`permissions.py`), keep an agent alive past its `pkill` stop, or forge the handoff and bundle packers' output.
- What this guard can't stop at its level: the agent is the VM's user (and on Vercel and E2B has `sudo`), so it can still replace `/bin/sh` itself with `sudo`, or plant any other program those scripts find through `PATH` (`git`, `tar`, `base64`, `cat`, `pkill`, `awk`, `mkdir`, `chown`). `Remote._check_bins` checks once, when the VM opens, that root owns `/bin/sh` and every folder above it; nothing re-checks later. On the host (`sandbox: none`) the agent runs as the engineer's own user and nothing here applies.

## Bar

Against `8aed913`:

- Must: every `run_process` / `create_process` call SSSF makes that starts a shell in a VM names `VM_SH` as the program. The only change to any call is that one word: command text, `$0`, arguments, cwd, env, sudo, input, timeout and deadline are byte-for-byte as on the baseline.
- Must: a VM home file's stop message names the tilde path and contains no `@config` or `@home`. The snapshot's keys, the read script and its input stay the markers.
- Must: the set-up stop's resume clause appears only when `session.ensure` says the launch is a resume.
- Must never: keep an agent's file, run agent code, or delete or overwrite an engineer's file where the baseline doesn't. Must never weaken the snapshot check: every existing settings test passes unchanged in meaning (8d0e6903's and 2630c195's included: a set-up write to a clone or home file stops the launch with no snapshot written; a change between calls stops the run; a FIFO or `/dev/zero` symlink stops it; `remote-settings.json` doesn't; a repo `.env` naming `CLAUDE_CONFIG_DIR` doesn't).
- Must never: change what a host run (`sandbox.LOCAL`) starts, sign-in, model, tools, effort, budget, the secret-file denies, the refusal prefix, or any agent prompt or rule.
- Every existing test passes on the host.

## The calls (change 1)

### `M/sandbox_remote.py`: replace the program `"sh"` with `VM_SH`

| Line | Where | What it does |
|---|---|---|
| 648 | `RemoteProcess._alive` | stream probe `_PROBE` |
| 705 | `RemoteProcess.stop_tree` | `pkill -KILL -s` the agent's session |
| 965 | `Remote._check_tools` | tool versions line |
| 977 | `Remote._check_tools` | `LOOKUP` of repo command names |
| 1069 | `Remote._clone` | `mkdir -p` + `chown -R` of tree, handoff, session dir (sudo) |
| 1072 | `Remote._clone` | `cat > /tmp/sssf-in.bundle` |
| 1101 | `Remote.close` | `git add -A && git diff --cached --binary HEAD` (the patch) |
| 1176 | `Remote._run` | `shell=True` wrapper; and see the rule below |
| 1248 | `Remote._open_relay` | writes `relay.cjs` |
| 1253 | `Remote._open_relay` | `setsid -w sh -c RELAY_SHELL`: the `"sh"` after `"-w"` becomes `VM_SH`; the program `"setsid"` stays |
| 1274 | `Remote._stop_relay` | `RELAY_STOP` |
| 1338 | `Remote.write_text` | `cat > "$0"` |
| 1373 | `Remote.install` | guard folder and file install (sudo) |
| 1379 | `Remote.install` | fixed-Python probe |
| 1407 | `Remote.handoff_out` | `tar | base64` |
| 1450 | `Remote.commits_out` | `git bundle create | base64` |
| 1531 | `Remote._patch_out` | uncommitted patch packer |
| 1621 | `Remote.open_verify` | `_VERIFY_CHECKOUT` |
| 1699 | `Remote._cpu_now` | `CPU_READ` |

In each, only the first `"sh"` (the program) changes. A `"sh"` that follows the script text is `$0`, only a name, and stays (965 has none; 977, 1069-1070, 1373-1375, 1379-1380, 1531, 1621 keep theirs). Already `VM_SH` on the baseline, unchanged: 1012, 1055, 1225.

**The rule in `Remote._run` (1176).** Besides `shell=True`, `_run` gets list argvs whose program is the bare `"sh"` from callers that also run on the host and must keep `"sh"` there: `M/permissions.py` 298 (`_ask`), 1406 (`_sh`), 2527 (`run_script`), `M/worktree.py` 354 (`run_setup`, each `worktree_setup` command), and any `quality.py` check whose argv starts with `"sh"`. Do not edit those callers. Instead `_run` builds its argv as now with `VM_SH` for `shell=True`, then, when `argv[0] == "sh"` exactly, sets `argv[0] = VM_SH`. Nothing else in `_run` changes: `subprocess.TimeoutExpired(command, ...)` and `CompletedProcess(command, ...)` keep the caller's `command`. `"bash"` and every other name pass as they are. Say this in a short comment at that line.

`Remote.start` is not changed: its wrapper is already `VM_SETSID -w VM_SH`, and the agent's own argv is not SSSF's shell.

### `M/sandbox_openshell.py`: `_exec_argv` (336)

`"--", "sh", "-c", _SHELL, "sh"` becomes `"--", sandbox_remote.VM_SH, "-c", _SHELL, "sh"` (the module already imports `sandbox_remote`). This is the outer shell around every OpenShell exec, the settings read's included; without it every call in the table still passes through a bare `sh` first. `_SHELL` is unchanged.

### Calls that stay, recorded as open

No call in `adw_modules/` needs `sh` found through `PATH`; none stays for that reason. What stays for other reasons (see `## Out of scope`): `M/sandbox_e2b.py` `run_process`/`create_process` hand E2B's SDK one command line, and E2B's own daemon picks the shell that reads it, which SSSF doesn't name; `M/sandbox_remote.py` 214 and 220 compare a `quality.py` argv's text and start nothing.

## Step by step

### 1. `M/sandbox_remote.py`

- Make the edits in the table and the `_run` rule.
- Update the comment above `VM_SH` (line 83) to say it starts every shell SSSF starts in a VM, not only the start wrapper.
- `_must`'s failure text now begins `/bin/sh -c ...`; that is expected.

### 2. `M/sandbox_openshell.py`

- The `_exec_argv` edit above.

### 3. `M/agent_cc.py`: display names and the resume clause

- Add a helper next to `_plan`:

  ```python
  def _shown(path: str) -> str:
      """A watched path as a stop message names it. A VM home marker becomes the path an engineer
      looks for: @config/x -> ~/.claude/x, @home/x -> ~/x. Any other path is already real."""
  ```

  `@config/settings.json` -> `~/.claude/settings.json`; `@home/.claude.json` -> `~/.claude.json`; `@config/.config.json` -> `~/.claude/.config.json`. Why this matches where the VM's Claude Code reads: `_VM_SCRIPT` resolves `@config/` to `${CLAUDE_CONFIG_DIR:-$HOME/.claude}` and `@home/` to `$HOME` in the VM's own environment; `Remote._env` passes only `SSSF_`/`OBS_` keys (`PASSED`), `Remote.start` adds only `cc_env` (`CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC` on OpenShell) and the token, so SSSF never sets `CLAUDE_CONFIG_DIR` in a VM and the config dir is `~/.claude`. Put that reasoning in the helper's docstring or the block comment above `_VM_SCRIPT`, with the one exception (an image that sets `CLAUDE_CONFIG_DIR` itself; see Out of scope).
- `snapshot_settings`:
  - new keyword `resumed: bool = False`.
  - the set-up stop uses `_shown(path)` where it prints `{path}` (the sentence already says "in the VM").
  - the cause sentence: when `resumed`, "A set-up command wrote it, running the run branch's code, which on a resume includes earlier agents' commits."; otherwise "A set-up command wrote it, running the launch branch's code." Then "No agent was started. {fix}" as now. The first-launch text must contain neither `resume` nor `earlier agents`.
- `check_settings`: in both messages ("is not in the run's settings snapshot" and "since the run's first snapshot") print `_shown(path)` and, when `path` starts with `@`, add ` (in the VM)` after it; e.g. "the user settings ~/.claude/settings.json (in the VM) changed since the run's first snapshot.", "the global config env ~/.claude.json (in the VM) appeared ...". A non-marker path prints as on the baseline.
- Nothing else changes: `_plan`, `settings_sources`, `_VM_SCRIPT`, `_read_vm`, `_fingerprints`, the `_SNAPSHOTS` keys and the stored file stay as they are. Update the header comment at 262-263 ("since `tree.run` does not resolve a bare name") to say the read names `VM_SH` itself and `Remote._run` now also maps a bare `sh`.

### 4. `M/session.py`

- In `ensure`, pass `resumed=bool(place and place["resumed"])` to `agent_cc.snapshot_settings` (the call at 273-276). No other change.

### 5. Tests

`T/test_sandbox_remote.py`:
- **A source walk** (red on `8aed913`): parse `M/sandbox_remote.py` and `M/sandbox_openshell.py` with `ast`; in every call's positional args and every list or tuple literal, fail on a string constant `"sh"` whose next sibling is the constant `"-c"` or a list literal starting with `"-c"`. That finds a program `sh` and never a `$0` (which follows the script). The failure message lists file and line.
- **A stand-in walk** (red on `8aed913`), over both providers: build the box with `_make_box`, wrap `sandbox_remote.Remote._call` (monkeypatch) to record the method name and positional args, then `open()` and drive: `run("echo hi", shell=True)`, `run(["sh", "-c", "echo hi"])`, `write_text`, `install` of a refusal file (`_refusal_file`), a started process's `_alive()` and `stop_tree()`, `_open_relay` and `_stop_relay`/`_close_relay` (as the `relaying` fixture sets them up; skip only that part without `node`), `handoff_out`, a commit through `run` so `commits_out` packs a bundle, `_patch_out`, `_cpu_now`, and `close()` with an uncommitted file. Assert: no recorded `run_process` call has program `"sh"`; every one whose args start with `"-c"` has program `sandbox_remote.VM_SH`; every `create_process` call with `"-w"` first has `VM_SH` right after it; and `close()` still wrote `sandbox-uncommitted.patch`. Assert the `run(["sh", ...])` and `shell=True` calls still return their output, and that `sandbox.LOCAL.run(["sh", "-c", "true"])` is untouched (the rule is `Remote`'s only).
- Fix any existing assertion that names the program `"sh"` in a recorded VM call.

`T/test_sandbox_openshell.py`:
- `osh._exec_argv("n", None, None)` ends `[sandbox_remote.VM_SH, "-c", osh._SHELL, "sh"]`, and after a box run through the `cli` fixture every `_exec_words(cli)` entry starts with `VM_SH` (red on `8aed913`).

`T/test_agent_cc.py` (with `StandInVm`, a stand-in home, never the real `~/.claude`):
- A set-up write to the VM's `~/.claude/settings.json` (as `test_a_setup_write_to_the_vm_user_settings_stops_the_launch`): the message contains `~/.claude/settings.json` and neither `@config` nor `@home`. Same for `.claude.json` -> `~/.claude.json` and `.claude/.config.json` -> `~/.claude/.config.json`.
- With `resumed` left out or False, the message has no `resume` and no `earlier agents` and says `launch branch`; with `resumed=True` it has both `resume` and `earlier agents' commits`.
- A VM home file changed between calls (snapshot, write `vm.home/.claude/settings.json`, then `agent_cc.run` with the fake `claude` as `test_the_vm_stop_message_says_to_read_the_branch_commits` does): the `check_settings` stop contains `~/.claude/settings.json (in the VM)` and no `@`-marker. One more for `~/.claude.json`'s `env` keys.
- A clone path's message is unchanged (still the real path, no `(in the VM)` suffix added to it).

`T/test_trial.py` (through the real `session.ensure`, with `_vm_rig`):
- extend `test_a_first_vm_launch_whose_setup_writes_claude_settings_stops`: message names `~/.claude/settings.json`, no `@config`/`@home`, no `resume`, no `earlier agents`.
- extend `test_a_resumed_vm_run_whose_setup_writes_claude_settings_stops_before_any_agent`: message has `earlier agents' commits` and the tilde path for both parametrized files.

Every guard test that needs a config builds it from `.claude/skills/sssf/templates/sssf.config.yaml`, as `_vm_rig` and `jbox` do. No test starts a real `claude -p`, a real VM, or reads the engineer's real settings.

### 6. Docs

- `docs/open.md`: delete the P3 row at line 34 ("In a VM, `Remote.close` runs ..."). In the row at line 45 (the `bash`/`setsid`/`node` row) replace "the other bare `sh` calls listed in config.md stay open" with: every shell SSSF starts in a VM now starts as `/bin/sh` (this spec, `ac9dc59b`); the programs those scripts name (`git`, `tar`, `base64`, `cat`, `pkill`, `awk`, `mkdir`, `chown`) and the bare `git`, `cat`, `test`, `tar` calls are still found through the VM's `PATH`, and on E2B the SDK's own shell reads each command line. Keep its `bash`, relay `setsid` and `node`, and `CLAUDE_CODE_PATH`/`PI_PATH` text.
- `.claude/skills/sssf/references/config.md`:
  - line 828: SSSF starts `sh` as `/bin/sh` for every shell it starts in a VM, not only "each agent start and the settings read"; drop "(other VM commands are listed as open below)".
  - line 832 ("Still open"): remove the clause from "every VM command other than `Remote.start` and the settings read still starts `sh` by bare name" through "so a planted `sh` can answer for them", and remove "`Remote.close`'s bare `sh`, which builds the uncommitted-work patch". Add in their place the two items that stay: the other programs SSSF's VM commands and scripts find through `PATH` (list as above; a planted `git` can still forge the patch, the bundle or an after-call answer), and E2B's own shell around each command line. Keep `bash`, the relay's `setsid` and `node`, and every other item.
  - line 830 (settings check): add one sentence that a stop about a VM home file names it as `~/.claude/...` or `~/.claude.json`, and that the set-up stop mentions a resume only on one.
- No README or CHANGELOG entry applies (the repo keeps no CHANGELOG; README doesn't describe these calls). Check `docs/designs/remote-sandboxes.md` for a sentence saying VM commands start a bare `sh`; correct it if there is one.
- For the documenter: the `app_docs/` write-ups for specs fe7d1dba, 74b35a0d and 2630c195 describe the other bare `sh` calls as open and quote the old set-up stop text; note in the new write-up that this change supersedes those parts. No edit to `app_docs/` is planned here.

## Verification

Run from the repo root, on the host, with stand-ins only:

```
uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_agent_cc.py tests/test_trial.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

- Before the code edits, the new tests in step 5 fail (the source walk lists the lines in the table; the message tests show `@config/settings.json` and "on a resume"). After, the command exits 0.
- `git diff 8aed913 -- .claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py .claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py` shows, apart from comments, only `"sh"` -> `VM_SH` program words and the `_run` rule: no script text, cwd, env, sudo, input or timeout changed. Read it; don't make it a scripted check.
- `permissions.py`, `worktree.py`, `sssf_refuse.py`, `rules.py`, the agents' prompts and `sssf.config.yaml` have no diff.
- The whole skill suite is left to the verify step (the repo's own quality check runs it).

## Out of scope

Old holes this change leaves open; a reviewer should file them as such:

- Programs other than `sh` found through the VM's `PATH`: `git`, `tar`, `base64`, `cat`, `test`, `pkill`, `awk`, `mkdir`, `chown`, `getconf` in SSSF's calls and scripts; `bash` from `sssf_refuse.py`; the relay's `setsid` and `node`; a `CLAUDE_CODE_PATH` or `PI_PATH` started by its bare name. A planted `git` can still forge `sandbox-uncommitted.patch`.
- On E2B, the shell E2B's daemon uses to read each command line, and its login files.
- A command a repo names itself that starts some other shell (`bash -c`, a script's `#!`), and whatever `sh` a `worktree_setup` command or check starts inside its own text.
- Which folders on a VM's `PATH` an agent can write; `/bin/sh` replaced after `_check_bins` by a user with `sudo` (Vercel, E2B); managed settings.
- A VM image that sets `CLAUDE_CONFIG_DIR` in its own environment: the read follows it, but the message still says `~/.claude/...`. No shipped image sets it.
- The settings check's other open gaps: leftover processes, unwatched home files, an empty `CLAUDE_CONFIG_DIR`, a `.claude.json` over 8 MiB, a file committed with `git add -f`, the delete-and-relaunch baseline.
- The text guard; its patches are frozen.

## For the engineer

- The hub's own install under `adws/adw_modules/` (`sandbox_remote.py`, `sandbox_openshell.py`, `agent_cc.py`, `session.py`) is protected and not in the builder's `writes`; update it from the templates after the merge, as `16a3fbe` did.
- After the merge, in sssf-sandbox with `sandbox: openshell`:
  1. A first-launch run whose `worktree_setup` writes `~/.claude/settings.json` stops; the message names `~/.claude/settings.json` and doesn't mention a resume.
  2. One ordinary run goes through, with `sandbox-uncommitted.patch` behaving as before when an agent leaves uncommitted work. This is also the first real check that OpenShell's exec accepts `/bin/sh` as the outer shell for every call (agent starts and the settings read already use it inside that wrapper).
