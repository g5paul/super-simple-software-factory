# Start the VM's agents from root-owned binaries only

## Summary

Runs 2455ee08 and df1cf51c put the refusal files and their launcher where a VM's agents can't write. Three gaps are left around them. This run closes two and writes down the third:

1. **Agents start by absolute path.** In every VM mode `Remote.start` runs `claude` and `pi` by a path SSSF resolved through a fixed list of system folders, never through the VM's `PATH`. `setsid` and `sh`, which wrap every start, are fixed paths too. A `pi` that is an `env node` script is started as `<node> <pi>`, so `node` isn't looked up on `PATH` either.
2. **An owner check before the first agent.** `Remote.open` checks that each of those files, and every folder from it up to `/`, is root's. `Remote.install` does the same for the guard folder, its files and the launcher's Python. A failure stops the run and says what to rebuild.
3. **Node is unpacked owned by root** in the Containerfile and the E2B template (`tar --no-same-owner`), and both builds fail unless root owns every folder above `claude`, `pi`, `node` and the guard folder.
4. **pi's `shellCommandPrefix`** is written down as a known limit. No code closes it.
5. **Docs** say what the three runs close per VM mode and what is open.

`sandbox: none` is unchanged. **The OpenShell image changes once more**, on top of the two earlier runs. None has merged, so the engineer runs `just openshell-setup` once per repo for all three.

## Baseline

`main` at `869b58d`. Every finding is judged against `869b58d`. This run builds on `guard/refuse-files-r3` (head `fb7c3ce`), which holds 2455ee08 and df1cf51c, so the review judges three changes at once. "Red on head" means red on `fb7c3ce`.

## What the planner checked

- `specs/df1cf51c_vm-refusal-launcher_v2.md` against the code: `GUARD_PYTHONS`, `launcher`, `launcher_path`, `Remote.install` (base64 in root's argv, the interpreter check, the SHA-256 check), the Containerfile's launcher lines and the E2B template's root `npm install -g` are as it says. Nothing needs undoing.
- `Remote.start` (`sandbox_remote.py`, about line 1078) reduces an absolute `argv[0]` to its name and runs `setsid -w sh -c 'echo $$ > "$0"; exec "$@"' <sid> <argv>`. So `setsid`, `sh` and the agent are all found through the VM's `PATH`.
- `agent_cc.CLAUDE_PATH` and `agent_pi.PI_PATH` default to the bare names `claude` and `pi`. Both modules reach the VM only through `tree.start` and `tree.install`, so neither needs a code change.
- pi's entry is a script whose first line is `#!/usr/bin/env node` (the host's pi 1.4.0: `dist/bundle/cli.js`). Started by absolute path it would still find `node` through `PATH`. Claude Code's entry is a native binary (`CLAUDE_EXE` in `sandbox_openshell.py`).
- Where the binaries are. OpenShell and E2B: `npm install -g` as root with Node unpacked into `/usr/local`, so `/usr/local/bin/claude`, `/usr/local/bin/pi` and `/usr/local/bin/node`, from the image and the template. Vercel: its own image brings `claude` and `pi` (`docs/designs/remote-sandboxes.md`), and where it keeps them can't be read from SSSF's code.
- Both Node lines are `tar -xJ -C /usr/local --strip-components=1` with no owner flag.
- The test stand-ins (`FakeVercel`, `FakeE2B` in `tests/test_sandbox_remote.py`) run each VM command on the host with the host's `PATH`. On this host `/usr/bin/setsid` and `/bin/sh` are root's up to `/`, and `node`, `pi` and `claude` are in the user's home. Many tests start `sh`, `true`, `sleep` and `node` through `box.start`, so `start` must leave a name that isn't an agent's alone.
- The verification command starts on the head (599 tests collected).

## Threat model

The agent is a Claude Code or pi process in the run's VM, as the VM's user. It can:

- write any path that user can write: its home (`~/.local/bin`, `~/.pi/agent/settings.json`, `~/.profile`) and, where Node's tarball left uid 1001 as owner and the user is 1001, `/usr/local` and what is under it;
- leave a background process that acts between SSSF's steps;
- read its environment and argv, so it knows every path SSSF uses;
- on Vercel and E2B, most likely run `sudo`.

What this guard can't stop at its level:

- **`sudo` on Vercel and E2B.** Root rewrites any file here and answers the owner check as it likes. Everything this run adds there holds only against an agent without `sudo`.
- **The check runs in the VM as the VM's user.** It is started as `/bin/sh` with `PATH` set to the system folders, so `stat` and `readlink` are the system's. Where a provider wraps each command in a login shell, `~/.profile` runs first and can change that.
- **Login-shell startup files** (`LD_PRELOAD` in `~/.profile`, Claude Code's `bash -l` shell snapshot).
- **pi's settings file.** `shellCommandPrefix` and `npmCommand` in `~/.pi/agent/settings.json` run unchecked. See change 4.
- **Folders that root owns and a group or everyone may write.** The check reads owners only. Debian's `/usr/local` is `root:staff`, mode 2775.
- **What a root-owned wrapper script looks up itself.** If Vercel's `claude` or `pi` is a `/bin/sh` wrapper that calls `node` by name, that lookup is the wrapper's.
- **`bash` at the end of `sssf_refuse.py`** (`execvp("bash", …)`). It only gets a command the check allowed.
- **`sandbox: none`.** The agent runs as the engineer's own user and agentsh is the guard.

## Bar

Against `869b58d`, the change must:

- in every VM mode, start `claude` and `pi` by an absolute path resolved through `SYSTEM_PATH`, and `setsid` and `sh` by fixed paths, so one placed earlier on the VM's `PATH` in a user-owned folder is never run;
- stop the run before any agent starts, with the provider's rebuild message, when a binary SSSF will start, the launcher's Python, the guard folder or a guard file isn't root's, or any folder above one isn't;
- unpack Node with root as owner in both image scripts, and fail both builds unless root owns every folder above `claude`, `pi`, `node` and the guard folder;
- keep the earlier runs' bars: their tests pass, and a missing or mismatched refusal file or launcher stops the run before any agent starts;
- leave a real run as it is: with refuse rules a forbidden command is refused (exit 126) and an allowed one runs, for Claude Code and pi.

It must never:

- change anything under `sandbox: none`;
- change `sssf_refuse.py`, `sssf_rules.ts`, the agents' prompts, their rules, the arguments after the agent's own path, or the VM's policy;
- change how a name that isn't `claude` or `pi` is started by `Remote.start`, apart from `setsid` and `sh` being absolute;
- keep an agent's file, run an agent's code, or delete or overwrite an engineer's file, where the baseline does otherwise;
- claim in a doc, docstring or test name that anything here stops an agent with `sudo`;
- break an existing test on the host.

## Design

### Which paths

| Mode | `claude`, `pi`, `node` | From |
|---|---|---|
| OpenShell | `/usr/local/bin/claude`, `/usr/local/bin/pi`, `/usr/local/bin/node` | the image (`containerfile`) |
| E2B | the same three | the template (`scripts/e2b_template.py`) |
| Vercel | whatever `command -v` finds under `SYSTEM_PATH` | Vercel's image |

One mechanism serves all three: SSSF looks each name up once per VM with `PATH` set to `SYSTEM_PATH` (`/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin`), then checks owners. On OpenShell and E2B that gives the paths above. An old E2B template, with `claude` only in the user's home, gives "missing" and the rebuild message. `setsid` and `sh` are `/usr/bin/setsid` and `/bin/sh` in all three (Ubuntu and Debian images).

### The two VM calls

Both are constant scripts in `sandbox_remote.py`. Values travel as positional arguments. Both are run as `/bin/sh -c <script> sh <SYSTEM_PATH> …` as the VM's user, and the script's first act is `PATH=$1; shift`.

- `RESOLVE`: for each name, `command -v`, then one line `name<TAB>path<TAB>first line of the file if it starts with #!`. A name not found, or not found as an absolute path, prints `name<TAB>missing`.
- `OWNERS`: for each path, for the path itself and each parent up to `/`, and the same for `readlink -f` of it, one line `stat -c '%u %n'`. A path that doesn't exist prints `missing <path>`.

The host judges the answers with a pure function, so the rule is tested without a VM. An owner is good when its uid is in `ROOT_UIDS` (`("0",)`; the tests add their own uid).

### How an agent is started

- A native file, or a script whose first line names an absolute interpreter other than `/usr/bin/env`: `[path]`.
- A script whose first line is `#!/usr/bin/env node` (with or without flags after `node`): `[<resolved node>, path]`. `node` is resolved and checked the same way.
- A script on `/usr/bin/env <anything else>`: the run stops. SSSF can't start it without a `PATH` lookup.

## Files to change

All paths are from the repo root. The builder is `guard_builder`.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`

1. Constants beside `GUARD_DIR`: `SYSTEM_PATH`, `VM_SH = "/bin/sh"`, `VM_SETSID = "/usr/bin/setsid"`, `AGENT_BINS = ("claude", "pi")`, `ROOT_UIDS = ("0",)`, `RESOLVE`, `OWNERS`. Each with a one-line comment saying why.
2. `def judge_owners(text: str, uids) -> list[str]`: one problem per line whose uid isn't in `uids` ("`<path>` is owned by uid `<n>`, not root") and per `missing` line. Lines it can't read are problems.
3. `def owner_check_line(paths) -> str`: one shell line for an image build, run as root. For each path it takes `readlink -f`, walks up to `/`, and exits 1 naming the first file or folder whose `stat -c %u` isn't `0`. Both image scripts use it.
4. `Remote` class attributes: `bins_fix` (Vercel's default: "Vercel's image keeps it where the VM's user can write, or outside the system folders, and SSSF doesn't build that image. Use `--sandbox e2b` or `--sandbox openshell`."). In `__init__`: `self.bins: dict[str, list[str]] = {}` and `self.owned: set[str] = set()`.
5. `Remote._check_owners(self, paths, what)`: skips paths in `self.owned`; one `OWNERS` call through `self._must`; `judge_owners`; on a problem raises `SandboxFailed(f"{self.name} VM {self.vm} can't run {what} from files only root can change: {'; '.join(problems)}. No agent starts there. {self.bins_fix}")`; else adds the paths to `self.owned`.
6. `Remote._check_bins(self, names)`: for names not yet in `self.bins`, one `RESOLVE` call. A `missing` name, or a script on `env` with anything but `node`, raises the same `SandboxFailed` shape. A name on `env node` also resolves `node`. Then `_check_owners` on `VM_SETSID`, `VM_SH` and every resolved path. Then it fills `self.bins[name]` with the argv prefix from "How an agent is started".
7. `Remote.open`: after `self._check_tools()`, `self._check_bins([n for n in AGENT_BINS if n in tools_needed(cfg)])`. With no agent of a kind in the roster, that name isn't resolved. `_check_tools` keeps its `PATH` lookup: at `open` no agent has run.
8. `Remote.start`: take the name of `argv[0]` as today. When it is in `AGENT_BINS`: call `_check_bins([name])` if `self.bins` lacks it (a box whose roster is unknown), then replace `argv[0]` with `self.bins[name]`. Any other name is left as today. The process is created with `VM_SETSID` and `["-w", VM_SH, "-c", …]`. Update the comment that says the host's path means nothing in the VM.
9. `Remote.install`: after the SHA-256 check passes, `_check_owners` on every path in `files` and, when the launcher is among them, the first of `GUARD_PYTHONS` that exists (the `OWNERS` answer says which are missing; none existing keeps today's "has no python3" message). This runs on OpenShell too. Once per VM per path, through `self.owned`. Docstring: add the owner check and its limit (the VM's user answers it; `sudo` defeats it).
10. Module docstring and `TOOLS` comment: one sentence each on agents being started by resolved path.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`

1. `containerfile`: the Node line becomes `tar -xJ --no-same-owner -C /usr/local --strip-components=1`. Before the final `RUN node --version …` line add `RUN ` + `sandbox_remote.owner_check_line(["/usr/local/bin/claude", "/usr/local/bin/pi", NODE_EXE, sandbox_remote.launcher_path(), "/usr/local/bin/uv"])`.
2. `OpenShell.bins_fix`: names `_SETUP_HINT`, as `guard_fix` does.
3. Module docstring: root owns everything the image unpacks under `/usr/local`, and the build checks it.
4. `policy`, `image_tag`, `_create`: no change. The tag changes because the Containerfile's text does.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_e2b.py`

- `E2B.bins_fix`: "Rebuild SSSF's E2B template (`scripts/e2b_template.py`); the one this VM came from is older than this SSSF."

### `.claude/skills/sssf/scripts/e2b_template.py`

1. The Node step gets `--no-same-owner`.
2. Replace df1cf51c's `readlink`/`stat` step with `.run_cmd(owner_check_line(["/usr/local/bin/claude", "/usr/local/bin/pi", "/usr/local/bin/node"]), user="root")`, imported from `adw_modules.sandbox_remote` beside `PI_VERSION`. Keep a test that `/usr/local/bin/claude` resolves under `/usr/local` in the same step.
3. Docstring: Node is unpacked owned by root, and the build fails unless root owns every folder above `claude`, `pi` and `node`.

### `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py` and `agent_pi.py`

- No code change. On `CLAUDE_PATH` and on `PI_PATH`, one comment line: in a VM `Remote.start` runs the file named `claude` (or `pi`) that it resolved under the system folders, not this value.

### No change

- `sssf_refuse.py`, `sssf_rules.ts`, `sandbox.py`, `sandbox_vercel.py`, `agentsh_guard.py`, `templates/harness_engineering/subagents.ts`.

## Tests

Build configs from `.claude/skills/sssf/templates/sssf.config.yaml`. Write the new tests first and see them fail on the head.

### `.claude/skills/sssf/tests/test_sandbox_remote.py`

- **`box` fixture:** set `sandbox_remote.ROOT_UIDS` to `("0", str(os.getuid()))`, since the stand-in's guard folder and Python are the test user's. `SYSTEM_PATH` stays the default: the host's `/usr/bin/setsid` and `/bin/sh` are root's.
- **A `planted` fixture** on `box`: `sysbin/` holds `claude` (`#!/bin/sh`, prints `REAL-claude` and its arguments), `pi` (`#!/usr/bin/env node`, prints `REAL-pi`) and a `node` symlink to the host's. `userbin/` holds a `claude`, a `pi` and a `node` that each print `PLANTED`. `SYSTEM_PATH` is `f"{sysbin}:/usr/bin:/bin"` and the process `PATH` is `f"{userbin}:{sysbin}:{old}"`.
- **New `test_a_planted_claude_or_pi_earlier_on_path_is_never_started`** (parametrized: `claude`, `pi`, and an absolute host path for each). Red on head. `box.start([name, "x"])` prints `REAL-…` and never `PLANTED`. The recorded call's argv holds `sysbin`'s path, and for `pi` the resolved `node` before it.
- **New `test_every_start_wraps_the_agent_in_absolute_setsid_and_sh`.** Red on head. The recorded start call's command is `/usr/bin/setsid` and its shell is `/bin/sh`. With `userbin` holding a `setsid` and an `sh` that print `PLANTED`, `box.start(["true"])` exits 0 and prints nothing.
- **New `test_a_binary_under_a_folder_the_vm_user_owns_stops_the_run_before_any_agent`** (parametrized: `claude`, `python`, `guard`). Red on head. Skip when the test runs as uid 0. Set `ROOT_UIDS` back to `("0",)`.
  - `claude`: with `planted`, `box._check_bins(["claude"])` raises `SandboxFailed` naming `sysbin`'s folder and holding the provider's `bins_fix`; so does `box.start(["claude"])`, and no start call is recorded. Also through `open`: a box made with a roster from the shipped config and `SYSTEM_PATH` pointing at `sysbin` fails in `open()`.
  - `python`: `box.install(agent_cc.REFUSE_SHELL)` raises, naming `sys.executable`'s path.
  - `guard`: `GUARD_PYTHONS = ("/bin/sh",)`, so the Python passes; `install` raises, naming the mapped guard folder.
- **New `test_an_agent_missing_from_the_system_folders_stops_the_run`:** `SYSTEM_PATH` without `claude`, a `claude` only in `userbin`; `_check_bins(["claude"])` raises with `bins_fix`.
- **New `test_an_env_script_other_than_node_is_refused`:** `sysbin/pi` on `#!/usr/bin/env python3` raises.
- **New `test_judge_owners`:** table of answers: all `0` passes; one line with uid `1001` names that path; `missing` names it; a garbled line is a problem.
- **New `test_a_name_that_is_not_an_agents_starts_as_before`:** `box.start(["true"])` makes no `RESOLVE` call.
- **Earlier install tests:** the owner check adds one call per VM after the `sha256sum`. Update the call counts (`…copies_the_file_executable_once`, `test_e2b_root_commands_run_as_root_not_through_sudo`), keeping what each proves. The owner call isn't root's and writes nothing.

### `.claude/skills/sssf/tests/test_sandbox_openshell.py`

- **New `test_the_image_unpacks_node_owned_by_root_and_checks_the_folders`.** Red on head. `containerfile(F, "")` has `--no-same-owner` on the Node line, and before `RUN node --version` a `RUN` equal to `owner_check_line([...])` for the five paths.
- **New `test_owner_check_line_fails_on_a_folder_root_does_not_own`:** run the line with `sh -c` on the host for `/bin/sh` (exit 0) and for a file under `tmp_path` (exit 1, names a path). Skip as uid 0.
- **Extend `test_the_e2b_template_installs_claude_as_root_under_usr_local`.** Red on head. The Node step holds `--no-same-owner`; a root step equals `owner_check_line` for the three paths and comes before the final version step.
- **Update the pinned image tag** wherever one is pinned.
- **Stand-ins that call `install` or `open` on an `OpenShell` box** (`test_the_paths_the_agents_get_…`, `test_an_image_without_the_file_stops_before_any_agent`): answer the `OWNERS` call, and add a case where its answer names uid 1001 on `/usr/local`: the run stops with `just openshell-setup` in the message.

### `.claude/skills/sssf/tests/test_openshell_image.py`

- `test_prints_the_image_for_a_normal_layout`: also assert `--no-same-owner` is in the printed Containerfile.

### `.claude/skills/sssf/tests/test_agent_cc.py`, `test_agent_pi.py`

- No new test. They run in the check because the two modules' comments change.

## Docs the change makes out of date

- `.claude/skills/sssf/references/config.md`:
  - **agent_rules, the per-mode table and "Still open" (lines 819-828).** Add to "closed": a `claude`, `pi`, `node`, `setsid` or `sh` earlier on `PATH`; folders under `/usr/local` owned by uid 1001. Say how: resolved under the system folders, started by absolute path, owners checked before the first agent. Vercel and E2B rows keep "against an agent without `sudo` only". Remove "`claude`, `pi` … found through `PATH`" from "Still open" and leave `bash`. Add to "Still open": login-shell startup files, pi's settings file, group-writable root folders, a `CLAUDE_CODE_PATH` or `PI_PATH` whose file name isn't `claude` or `pi` (started by bare name, as on the baseline).
  - **Line 870, beside `npmCommand`.** pi 1.5.0 prepends `settings.shellCommandPrefix` to every bash command inside the tool's `execute` (`dist/core/tools/bash.js:173`, wired at `agent-session.js:2983-2992`), after SSSF's `tool_call` handler has judged `input.command` alone. In a VM pi's agent dir is the user's own `~/.pi/agent`, which agents can write, so one agent can set it and every later pi agent runs it unchecked. A known limit for pi agents in a VM.
  - **Sandbox, "What the image holds" (line 729).** The image changed once for 2455ee08, df1cf51c and this run together. Each repo runs `just openshell-setup` once after the update; its next run stops and says so.
  - **E2B.** Rebuild the template once after this update. An older one stops the run with the rebuild message.
  - **Vercel.** SSSF runs the `claude` and `pi` Vercel's image has under the system folders, and stops if they aren't there or aren't root's.
- `docs/open.md`:
  - Row 43 (`claude`, `pi` and `bash` found through `PATH`): rewrite to what is left: `bash`, and a `CLAUDE_CODE_PATH` or `PI_PATH` with another file name. Say what this run closed and that the Vercel and E2B runs in "For the engineer" confirm it.
  - Row 42 (`sudo`): add that the owner check is answered by the VM's user, and that `sudo -n true` on each provider settles the row.
  - One new row: give pi agents in a VM a settings file only root writes, which closes `shellCommandPrefix` and `npmCommand`. Bug, P2, Open, linked to config.md.
- `.claude/skills/sssf/cookbooks/run_adw.md` (E2B's template line) and `.claude/skills/sssf/cookbooks/update_modules.md`: one `just openshell-setup` and one template rebuild cover all three runs.
- `docs/guide/troubleshooting.md`: the new message "can't run … from files only root can change", per provider, beside the earlier runs' entries.
- `docs/designs/remote-sandboxes.md`, "As built: the tool check": one paragraph on the resolve and owner checks.
- Docstrings: listed with each module above.
- The repo keeps no CHANGELOG.
- `app_docs/`: not edited here. For the documenter: any write-up that says a VM's agents are started by bare name, or that the E2B template checks only `claude`'s own owner, now describes old behaviour.

## Out of scope

Holes this change leaves open, for a reviewer to file as old holes:

- `sudo` on Vercel and E2B.
- A root-owned pi settings file in a VM (`shellCommandPrefix`, `npmCommand`).
- Login-shell startup files beyond the agents' binaries (`LD_PRELOAD` in `~/.profile`, Claude Code's `bash -l` shell snapshot), which can also change what the owner check sees.
- Root-owned folders a group or everyone may write.
- `bash` found through `PATH` by `sssf_refuse.py`, and what a root-owned wrapper script looks up.
- A `CLAUDE_CODE_PATH` or `PI_PATH` whose file name isn't `claude` or `pi`.
- The tool check's version commands, which still use `PATH` at `open`.
- The other commands SSSF runs in a VM by bare name (`git`, `uv`, `sha256sum`, `sh` in `_must`).
- The host's stream check and its race.
- `sandbox: none` and agentsh.
- The text guard. Its patches are frozen.

## Verification

From the repo root, the five test files the change touches:

```
cd .claude/skills/sssf && uv run -q --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest -q -m 'not pushes and not host_only' tests/test_agent_cc.py tests/test_agent_pi.py tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_openshell_image.py --deselect tests/test_sandbox_openshell.py::test_an_all_pi_roster_opens_without_a_token_file --deselect tests/test_sandbox_openshell.py::test_key_reaches_only_when_the_vm_would_get_it
```

The two deselected tests fail under agentsh in a worktree on the baseline too (`Permission denied` on the main checkout's `repo.yaml`). The whole suite at verify runs them. Leave the whole suite to verify.

Also check by hand:

1. Red first: on `fb7c3ce` the planted-binary tests, the absolute `setsid` test, the three owner cases and the two image tests fail for the reason each description gives.
2. `git diff 869b58d -- .claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py .claude/skills/sssf/templates/adws/adw_modules/sssf_rules.ts` is empty, and the diff of `agent_cc.py` and `agent_pi.py` against `fb7c3ce` is comments only.
3. `uv run -q .claude/skills/sssf/scripts/openshell_image.py --print` shows a new tag, `--no-same-owner` and the owner-check `RUN` line.
4. `test_the_default_policy` is unchanged and green.
5. No doc says anything here stops an agent with `sudo`.

## For the engineer

None of this is the builder's.

1. **The hub's own install.** `adws/adw_modules/` is the hub's copy of the templates and is protected. After the merge, update it, then run `just openshell-setup` once. That one rebuild covers all three runs. Every repo on `sandbox: openshell` does the same once.
2. **E2B:** rebuild the template once. A VM from the old one now stops with the rebuild message.
3. **OpenShell proof**, in sssf-sandbox, which has the `SSSF-REFUSE-PROBE` rule: `stat -c '%U %n'` on `/usr/local` and the folders under it shows root, and df1cf51c's probe (an agent's `usercustomize.py`, then `echo SSSF-REFUSE-PROBE`) is refused.
4. **Vercel and E2B**, one run each with a refuse rule: the VM has `python3` at one of the launcher's fixed paths, the agents start from root-owned paths, a forbidden command is refused, and `sudo -n true` as the agents' user settles `docs/open.md`'s `sudo` row.
5. **Vercel is the unknown.** If the run stops because `claude`, `pi`, `/usr/bin/setsid` or `/bin/sh` is missing or not root's there, the message names the path. A root-owned folder outside `SYSTEM_PATH` means adding it to `SYSTEM_PATH`; a user-owned one means Vercel stays closed to that agent until SSSF builds its own image there.
6. **E2B's user and login shell.** `id -u` as the default user, and whether `commands.run` uses `bash -l`, settle how far the startup-file limit reaches there.
