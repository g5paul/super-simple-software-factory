# Start the VM's agents from root-owned binaries only

## Summary

Runs 2455ee08 and df1cf51c put the refusal files and their launcher where a VM's agents can't write. Three gaps are left around them. This run closes two and writes down the third:

1. **Agents start by absolute path.** In every VM mode `Remote.start` runs `claude` and `pi` by a path SSSF resolved through a fixed list of system folders, never through the VM's `PATH`. `setsid` and `sh`, which wrap every start, are fixed paths too. A `pi` that is an `env node` script is started as `<node> <pi>`, so `node` isn't looked up on `PATH` either.
2. **One owner check, in `open`, before the first agent.** It checks that each of those files, the launcher's Python and the guard folder, and every folder from each up to `/`, is root's. A failure stops the run and says what to rebuild.
3. **Node is unpacked owned by root** in the Containerfile and the E2B template (`tar --no-same-owner`), and both builds fail unless root owns every folder above `claude`, `pi`, `node` and the guard folder.
4. **pi's `shellCommandPrefix`** is written down as a known limit. No code closes it.
5. **Docs** say what the three runs close per VM mode and what is open.

`sandbox: none` is unchanged. **The OpenShell image changes once more**, on top of the two earlier runs. None has merged, so the engineer runs `just openshell-setup` once per repo for all three.

This is the third version of the plan.

- **Spec review 1** asked for two changes, both made in version 2:
  - **One check per VM.** Every owner check is one pass at the end of `open`: one `RESOLVE` call and one `OWNERS` call. `start` only reads the result and fails closed without it. `install` gets no new call, so the earlier runs' install tests keep their call counts. Why once is enough: when root owns every folder above a file, only root can change that, and the threat model already concedes root.
  - **Out of scope names two more holes:** the site folders `python3 -I` still reads, and the obs relay's bare `setsid` and `node`.
- **Spec review 2** found one contradiction, fixed here with no design change. `Remote.start` leaves every name but `claude` and `pi` as it is today. So a `CLAUDE_CODE_PATH` or `PI_PATH` whose file name is something else (`/opt/x/claude-beta`) is still started by its bare name through the VM's `PATH`, as on the baseline. Version 2's doc text said that case "stops the run in a VM", which was wrong. It is back in "Out of scope", and the `config.md` text, the `docs/open.md` row and the two comments now say the same.

## Baseline

`main` at `869b58d`. Every finding is judged against `869b58d`. This run builds on `guard/refuse-files-r3` (head `fb7c3ce`), which holds 2455ee08 and df1cf51c, so the review judges three changes at once. "Red on head" means red on `fb7c3ce`.

## What the planner checked

- `specs/df1cf51c_vm-refusal-launcher_v2.md` against the code: `GUARD_PYTHONS`, `launcher`, `launcher_path`, `Remote.install` (base64 in root's argv, the interpreter check, the SHA-256 check), the Containerfile's launcher lines and the E2B template's root `npm install -g` are as it says. Nothing needs undoing.
- `Remote.start` (`sandbox_remote.py`, about line 1078) reduces an absolute `argv[0]` to its name and runs `setsid -w sh -c 'echo $$ > "$0"; exec "$@"' <sid> <argv>`. So `setsid`, `sh` and the agent are all found through the VM's `PATH`.
- `Remote.install` writes each guard file with a root command that does `chown root:root` on the folder and the file, then checks SHA-256. Root makes them, so their own owner needs no second check. What is above the folder does.
- `agent_cc.CLAUDE_PATH` is `CLAUDE_CODE_PATH` from the environment or `claude`, and `agent_pi.PI_PATH` is `PI_PATH` or `pi`. Both modules reach the VM only through `tree.start` and `tree.install`, so neither needs a code change.
- pi's entry is a script whose first line is `#!/usr/bin/env node` (the host's pi 1.4.0: `dist/bundle/cli.js`). Started by absolute path it would still find `node` through `PATH`. Claude Code's entry is a native binary (`CLAUDE_EXE` in `sandbox_openshell.py`).
- Where the binaries are. OpenShell and E2B: `npm install -g` as root with Node unpacked into `/usr/local`, so `/usr/local/bin/claude`, `/usr/local/bin/pi` and `/usr/local/bin/node`, from the image and the template. Vercel: its own image brings `claude` and `pi` (`docs/designs/remote-sandboxes.md`), and where it keeps them, and in what form, can't be read from SSSF's code.
- Both Node lines are `tar -xJ -C /usr/local --strip-components=1` with no owner flag.
- The test stand-ins (`FakeVercel`, `FakeE2B` in `tests/test_sandbox_remote.py`) run each VM command on the host with the host's `PATH`. On this host `/usr/bin/setsid` and `/bin/sh` are root's up to `/`, and `node`, `pi` and `claude` are in the user's home. Many tests start `sh`, `true`, `sleep` and `node` through `box.start`, so `start` must leave a name that isn't an agent's alone.
- The verification command starts on the head (597 tests collected).

## Threat model

The agent is a Claude Code or pi process in the run's VM, as the VM's user. It can:

- write any path that user can write: its home (`~/.local/bin`, `~/.pi/agent/settings.json`, `~/.profile`) and, where Node's tarball left uid 1001 as owner and the user is 1001, `/usr/local` and what is under it;
- leave a background process that acts between SSSF's steps;
- read its environment and argv, so it knows every path SSSF uses;
- on Vercel and E2B, most likely run `sudo`.

What this guard can't stop at its level:

- **`sudo` on Vercel and E2B.** Root rewrites any file here, changes any owner after the check, and answers the check as it likes. Everything this run adds there holds only against an agent without `sudo`.
- **The check runs in the VM as the VM's user.** It is started as `/bin/sh` with `PATH` set to the system folders, so `stat` and `readlink` are the system's. It runs in `open`, before any agent, so no agent's file exists yet. Where a provider wraps each later command in a login shell, `~/.profile` runs first.
- **Login-shell startup files** (`LD_PRELOAD` in `~/.profile`, Claude Code's `bash -l` shell snapshot).
- **pi's settings file.** `shellCommandPrefix` and `npmCommand` in `~/.pi/agent/settings.json` run unchecked. See change 4.
- **Folders that root owns and a group or everyone may write.** The check reads owners only. Debian's `/usr/local` is `root:staff`, mode 2775.
- **The site folders `python3 -I` reads.** `-I` still imports `site` and runs `.pth` files in the system site folders (`/usr/local/lib/python3.*/dist-packages`, `/usr/lib/python3/dist-packages`). The run-time check covers the Python file and the folders above it, not these.
- **An engineer's override with another file name.** With `CLAUDE_CODE_PATH` or `PI_PATH` set to a file not named `claude` or `pi`, the VM gets that bare name and finds it through `PATH`, as on the baseline. The engineer sets these, not an agent.
- **What a root-owned wrapper script looks up itself.** If Vercel's `claude` or `pi` is a `/bin/sh` wrapper that calls `node` by name, that lookup is the wrapper's.
- **`bash` at the end of `sssf_refuse.py`** (`execvp("bash", …)`). It only gets a command the check allowed.
- **`sandbox: none`.** The agent runs as the engineer's own user and agentsh is the guard.

## Bar

Against `869b58d`, the change must:

- in every VM mode, start `claude` and `pi` by an absolute path resolved through `SYSTEM_PATH`, and `setsid` and `sh` by fixed paths, so one placed earlier on the VM's `PATH` in a user-owned folder is never run;
- stop the run in `open`, before any agent starts, with the provider's rebuild message, when a binary SSSF will start, the launcher's Python or the guard folder isn't root's, or any folder above one isn't;
- never start a file named `claude` or `pi` that `open` didn't resolve and check;
- unpack Node with root as owner in both image scripts, and fail both builds unless root owns every folder above `claude`, `pi`, `node` and the guard folder;
- keep the earlier runs' bars: their tests pass with their call counts, and a missing or mismatched refusal file or launcher stops the run before any agent starts;
- leave a real run as it is: with refuse rules a forbidden command is refused (exit 126) and an allowed one runs, for Claude Code and pi.

It must never:

- change anything under `sandbox: none`;
- stop a run with no refuse rules because the VM has no `python3` at a fixed path (that stays `install`'s message, for a run that needs it);
- change `sssf_refuse.py`, `sssf_rules.ts`, the agents' prompts, their rules, the arguments after the agent's own path, or the VM's policy;
- change how a name that isn't `claude` or `pi` is started by `Remote.start`, apart from `setsid` and `sh` being absolute;
- add a VM call to `Remote.install`;
- keep an agent's file, run an agent's code, or delete or overwrite an engineer's file, where the baseline does otherwise;
- claim in a doc, docstring, comment or test name that anything here stops an agent with `sudo`, or that an override with another file name is resolved or refused;
- break an existing test on the host.

## Design

### Which paths

| Mode | `claude`, `pi`, `node` | From |
|---|---|---|
| OpenShell | `/usr/local/bin/claude`, `/usr/local/bin/pi`, `/usr/local/bin/node` | the image (`containerfile`) |
| E2B | the same three | the template (`scripts/e2b_template.py`) |
| Vercel | whatever `command -v` finds under `SYSTEM_PATH` | Vercel's image |

One mechanism serves all three: SSSF looks each name up once per VM with `PATH` set to `SYSTEM_PATH` (`/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin`), then checks owners. On OpenShell and E2B that gives the paths above. An old E2B template, with `claude` only in the user's home, gives "missing" and the rebuild message. `setsid` and `sh` are `/usr/bin/setsid` and `/bin/sh` in all three (Ubuntu and Debian images).

### The two VM calls, once per VM

Both are constant scripts in `sandbox_remote.py`. Values travel as positional arguments. Both run as `/bin/sh -c <script> sh <SYSTEM_PATH> …` as the VM's user, and the script's first act is `PATH=$1; shift`.

- `RESOLVE`, one line per argument:
  - a bare name: `command -v`, then `name<TAB>path<TAB>first line of the file if it starts with #!`. Not found, or not found as an absolute path: `name<TAB>missing`.
  - an absolute path: `path<TAB>path<TAB>first line…` when `[ -x ]`, else `path<TAB>missing`. This is the launcher's own test, so the Python checked is the Python the launcher runs.
- `OWNERS`: for each path, for the path itself and each parent up to `/`, and the same for `readlink -f` of it, one line `stat -c '%u %n'`. A path that doesn't exist is skipped and its nearest existing parent is walked in its place. That is how the guard folder is covered on Vercel and E2B before `install` has made it.

The host judges the answers with a pure function, so the rule is tested without a VM. An owner is good when its uid is in `ROOT_UIDS` (`("0",)`; the tests add their own uid).

### What the one pass covers

- `/usr/bin/setsid` and `/bin/sh`: always. Missing stops the run.
- `claude` and `pi`: each one the roster needs (`tools_needed`). Missing stops the run.
- `node`: when a resolved agent is an `env node` script. Missing stops the run.
- The first executable entry of `GUARD_PYTHONS`. With none, nothing is checked and nothing stops here: a run with no refuse rules never uses it, and `install` already stops a run that does.
- `GUARD_DIR`, or its nearest existing parent.

### How an agent is started

`start` takes the file name of `argv[0]`, as today.

- The name is `claude` or `pi`: `start` runs what `open` resolved.
  - A native file, or a script whose first line names an absolute interpreter other than `/usr/bin/env`: `[path]`.
  - A script whose first line is `#!/usr/bin/env node` (with or without flags after `node`): `[<resolved node>, path]`.
  - A script on `/usr/bin/env <anything else>`: the run stops in `open`. SSSF can't start it without a `PATH` lookup.
- Any other name: the bare name, found through the VM's `PATH`, as on the baseline. That is every test's `sh`, `true` and `node`, and it is also an engineer's `CLAUDE_CODE_PATH` or `PI_PATH` whose file name isn't `claude` or `pi`. This run does not resolve, check or refuse that case.

## Files to change

All paths are from the repo root. The builder is `guard_builder`.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`

1. Constants beside `GUARD_DIR`: `SYSTEM_PATH`, `VM_SH = "/bin/sh"`, `VM_SETSID = "/usr/bin/setsid"`, `AGENT_BINS = ("claude", "pi")`, `ROOT_UIDS = ("0",)`, `RESOLVE`, `OWNERS`. Each with a one-line comment saying why.
2. `def judge_owners(text: str, uids) -> list[str]`: one problem per line whose uid isn't in `uids` ("`<path>` is owned by uid `<n>`, not root"). A line it can't read is a problem. An empty answer is a problem.
3. `def owner_check_line(paths) -> str`: one shell line for an image build, run as root. For each path it takes `readlink -f`, walks up to `/`, and exits 1 naming the first file or folder whose `stat -c %u` isn't `0`. Both image scripts use it.
4. `Remote` class attribute `bins_fix`. The default is Vercel's: "Vercel's image keeps it where the VM's user can write, or outside the system folders, and SSSF doesn't build that image. Use `--sandbox e2b` or `--sandbox openshell`." In `__init__`: `self.bins: dict[str, list[str]] = {}`.
5. `Remote._check_bins(self, names)`:
   - one `RESOLVE` call through `self._must` for `[VM_SETSID, VM_SH, *names, "node", *GUARD_PYTHONS]`;
   - problems: `VM_SETSID`, `VM_SH` or a name in `names` missing; an agent on `env` with anything but `node`; `node` missing when an agent needs it;
   - one `OWNERS` call for `VM_SETSID`, `VM_SH`, each resolved agent, `node` when needed, the first executable `GUARD_PYTHONS` entry if any, and `GUARD_DIR`; then `judge_owners`;
   - any problem raises `SandboxFailed(f"{self.name} VM {self.vm} can't start its agents from files only root can change: {'; '.join(problems)}. Nothing ran in it. {self.bins_fix}")`;
   - else fills `self.bins[name]` with the argv prefix from "How an agent is started".
6. `Remote.open`: after `self._check_tools()`, `self._check_bins([n for n in AGENT_BINS if n in tools_needed(cfg)])`, with the same `cfg` `_check_tools` reads. `_check_tools` keeps its `PATH` lookup: at `open` no agent has run.
7. `Remote.start`: take the name of `argv[0]` as today. When it is in `AGENT_BINS`: replace `argv[0]` with `self.bins[name]`, and when `self.bins` lacks it raise `SandboxFailed(f"{self.name} VM {self.vm}: {name} wasn't checked when the VM opened, so SSSF won't start it.")` before anything else in `start` runs. Any other name is left as today. The process is created with `VM_SETSID` and `["-w", VM_SH, "-c", …]`. Rewrite the comment there: the host's path means nothing in the VM; a file named `claude` or `pi` runs from the path `open` resolved and checked; any other name is the VM's `PATH` lookup, as before.
8. `Remote.install`: no code change. Docstring: one sentence, that `open` checked who owns the folders above `GUARD_DIR` and the launcher's Python.
9. Module docstring and `TOOLS` comment: one sentence each on `claude` and `pi` being started by resolved path.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`

1. `containerfile`: the Node line becomes `tar -xJ --no-same-owner -C /usr/local --strip-components=1`. Before the final `RUN node --version …` line add `RUN ` + `sandbox_remote.owner_check_line(["/usr/local/bin/claude", "/usr/local/bin/pi", NODE_EXE, sandbox_remote.launcher_path(), "/usr/local/bin/uv"])`.
2. `OpenShell.bins_fix`: names `_SETUP_HINT`, as `guard_fix` does.
3. Module docstring: root owns everything the image unpacks under `/usr/local`, and the build checks it.
4. `policy`, `image_tag`, `_create`: no change. The tag changes because the Containerfile's text does.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_e2b.py`

- `E2B.bins_fix`: "Rebuild SSSF's E2B template (`scripts/e2b_template.py`); the one this VM came from is older than this SSSF."

### `.claude/skills/sssf/scripts/e2b_template.py`

1. The Node step gets `--no-same-owner`.
2. Replace df1cf51c's `readlink`/`stat` step with `.run_cmd(owner_check_line(["/usr/local/bin/claude", "/usr/local/bin/pi", "/usr/local/bin/node"]), user="root")`, imported from `adw_modules.sandbox_remote` beside `PI_VERSION`. Keep, in the same step, the test that `/usr/local/bin/claude` resolves under `/usr/local`.
3. Docstring: Node is unpacked owned by root, and the build fails unless root owns every folder above `claude`, `pi` and `node`.

### `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py` and `agent_pi.py`

- No code change. One comment on `CLAUDE_PATH`, and the same on `PI_PATH` with `pi`: "In a VM only this value's file name crosses. When it is `claude`, `Remote.start` runs the `claude` it resolved under the VM's system folders and checked. Any other file name is found through the VM's `PATH`, unchecked, as before."

### No change

- `sssf_refuse.py`, `sssf_rules.ts`, `sandbox.py`, `sandbox_vercel.py`, `agentsh_guard.py`, `templates/harness_engineering/subagents.ts`.

## Tests

Build configs from `.claude/skills/sssf/templates/sssf.config.yaml`. Write the new tests first and see them fail on the head.

### `.claude/skills/sssf/tests/test_sandbox_remote.py`

- **`_make_box`:** set `sandbox_remote.ROOT_UIDS` to `("0", str(os.getuid()))`, since the stand-in's guard folder and Python are the test user's. `SYSTEM_PATH` stays the default: the host's `/usr/bin/setsid` and `/bin/sh` are root's. The default `box` has no roster, so `open` resolves no agent.
- **A `planted` fixture** on `box`: `sysbin/` holds `claude` (`#!/bin/sh`; prints a version that passes `TOOLS` for `--version`, else `REAL-claude` and its arguments), `pi` (`#!/usr/bin/env node`; the same, with `REAL-pi`) and a `node` symlink to the host's. `userbin/` holds a `claude`, a `pi` and a `node` that each print `PLANTED`. `SYSTEM_PATH` is `f"{sysbin}:/usr/bin:/bin"` and the process `PATH` is `f"{userbin}:{sysbin}:{old}"`. It then calls `box._check_bins(["claude", "pi"])`, as `open` does for a roster with both.
- **New `test_a_planted_claude_or_pi_earlier_on_path_is_never_started`** (parametrized: `claude`, `pi`, and an absolute host path for each). Red on head. `box.start([name, "x"])` prints `REAL-…` and never `PLANTED`. The recorded call's argv holds `sysbin`'s path, and for `pi` the resolved `node` before it.
- **New `test_every_start_wraps_the_agent_in_absolute_setsid_and_sh`.** Red on head. The recorded start call's command is `/usr/bin/setsid` and its shell is `/bin/sh`. With `userbin` holding a `setsid` and an `sh` that print `PLANTED`, `box.start(["true"])` exits 0 and prints nothing.
- **New `test_a_binary_under_a_folder_the_vm_user_owns_stops_the_run_before_any_agent`** (parametrized: `claude`, `python`, `guard`). Red on head. Skip when the test runs as uid 0. Each case makes an unopened box with `_make_box`, sets `ROOT_UIDS` back to `("0",)`, and expects `open()` to raise `SandboxFailed` holding the provider's `bins_fix`, with no start call recorded.
  - `claude`: a roster from the shipped config, `SYSTEM_PATH` and `PATH` pointing at `sysbin`. The message names `sysbin`'s folder.
  - `python`: `GUARD_PYTHONS = (sys.executable,)`. The message names its path.
  - `guard`: `GUARD_PYTHONS = ("/bin/sh",)`, so the Python passes. The message names the stand-in VM's folder, the guard folder's nearest existing parent.
- **New `test_an_agent_missing_from_the_system_folders_stops_the_run`:** `SYSTEM_PATH` without `claude`, a `claude` only in `userbin`; `_check_bins(["claude"])` raises with `bins_fix`.
- **New `test_an_agent_open_did_not_check_is_never_started`:** on the default `box`, `box.start(["claude"])` raises `SandboxFailed` and records no start call.
- **New `test_an_env_script_other_than_node_is_refused`:** `sysbin/pi` on `#!/usr/bin/env python3` raises.
- **New `test_a_vm_without_a_fixed_python_still_opens`:** `GUARD_PYTHONS = ("/nonexistent/python3",)`; `open()` succeeds. df1cf51c's `test_a_vm_without_a_fixed_python_stops_before_any_agent` still passes through `install`.
- **New `test_judge_owners`:** table of answers: all `0` passes; one line with uid `1001` names that path; a garbled line is a problem; an empty answer is a problem.
- **New `test_a_name_that_is_not_an_agents_starts_through_path_as_before`:** `box.start(["true"])` runs with `true` as a bare name, and so does `box.start(["/opt/x/claude-beta"])` with a `claude-beta` stub on `PATH`: the recorded argv holds the bare name `claude-beta`. This pins the open case, so a doc can't call it closed.
- **New `test_open_checks_owners_in_two_calls_and_install_adds_none`:** `open` makes exactly one `RESOLVE` and one `OWNERS` call, neither as root; `box.install(script)` twice makes the calls it makes on the head.
- **Earlier install tests:** unchanged. Fix only a test that counts every call `open` makes.

### `.claude/skills/sssf/tests/test_sandbox_openshell.py`

- **New `test_the_image_unpacks_node_owned_by_root_and_checks_the_folders`.** Red on head. `containerfile(F, "")` has `--no-same-owner` on the Node line, and before `RUN node --version` a `RUN` equal to `owner_check_line([...])` for the five paths.
- **New `test_owner_check_line_fails_on_a_folder_root_does_not_own`:** run the line with `sh -c` on the host for `/bin/sh` (exit 0) and for a file under `tmp_path` (exit 1, names a path). Skip as uid 0.
- **Extend `test_the_e2b_template_installs_claude_as_root_under_usr_local`.** Red on head. The Node step holds `--no-same-owner`; a root step holds `owner_check_line` for the three paths and comes before the final version step.
- **Update the pinned image tag** wherever one is pinned.
- **Stand-ins that call `open` on an `OpenShell` box:** answer the `RESOLVE` and `OWNERS` calls. Add one case where the `OWNERS` answer names uid 1001 on `/usr/local`: `open` stops with `just openshell-setup` in the message. Tests that build a box without `open` and start `true` need no change.

### `.claude/skills/sssf/tests/test_openshell_image.py`

- `test_prints_the_image_for_a_normal_layout`: also assert `--no-same-owner` is in the printed Containerfile.

### `.claude/skills/sssf/tests/test_agent_cc.py`, `test_agent_pi.py`

- No new test. They run in the check because the two modules' comments change. A test there that starts `claude` or `pi` through a `Remote` stand-in must fill `bins` first; check for one.

## Docs the change makes out of date

- `.claude/skills/sssf/references/config.md`:
  - **agent_rules, the per-mode table and "Still open" (lines 819-828).** Add to "closed": a `claude`, `pi`, `node`, `setsid` or `sh` earlier on `PATH`; folders under `/usr/local` owned by uid 1001. Say how: resolved under the system folders, started by absolute path, owners checked once when the VM opens. Vercel and E2B rows keep "against an agent without `sudo` only". In "Still open", replace "`claude`, `pi` and `bash` found through `PATH`" with what is left: `bash`; and a `CLAUDE_CODE_PATH` or `PI_PATH` whose file name isn't `claude` or `pi`, which is started by its bare name through the VM's `PATH`, unchecked, as before. Add to "Still open": login-shell startup files; pi's settings file; group-writable root folders; the site folders `python3 -I` reads (`.pth` files in `/usr/local/lib/python3.*/dist-packages` and `/usr/lib/python3/dist-packages`), which the image build now leaves root's and no run checks; the obs relay's `setsid` and `node`, found through `PATH`.
  - **Line 1129** (`CLAUDE_CODE_PATH` in `.env` points at the binary): add that in a VM only the file name crosses, and a name other than `claude` is found through the VM's `PATH`, unchecked.
  - **Line 870, beside `npmCommand`.** pi 1.5.0 prepends `settings.shellCommandPrefix` to every bash command inside the tool's `execute` (`dist/core/tools/bash.js:173`, wired at `agent-session.js:2983-2992`), after SSSF's `tool_call` handler has judged `input.command` alone. In a VM pi's agent dir is the user's own `~/.pi/agent`, which agents can write, so one agent can set it and every later pi agent runs it unchecked. A known limit for pi agents in a VM.
  - **Sandbox, "What the image holds" (line 729).** The image changed once for 2455ee08, df1cf51c and this run together. Each repo runs `just openshell-setup` once after the update; its next run stops and says so.
  - **E2B.** Rebuild the template once after this update. An older one stops the run with the rebuild message.
  - **Vercel.** SSSF runs the `claude` and `pi` Vercel's image has under the system folders, and stops if they aren't there or aren't root's.
- `docs/open.md`:
  - Row 43 (`claude`, `pi` and `bash` found through `PATH`): rewrite to what is left: `bash`; the obs relay's `setsid` and `node`; and a `CLAUDE_CODE_PATH` or `PI_PATH` whose file name isn't `claude` or `pi`, started by bare name through `PATH` as on the baseline. Say what this run closed and that the Vercel and E2B runs in "For the engineer" confirm it.
  - Row 42 (`sudo`): add that the owner check is answered by the VM's user, once, and that `sudo -n true` on each provider settles the row.
  - One new row: give pi agents in a VM a settings file only root writes, which closes `shellCommandPrefix` and `npmCommand`. Bug, P2, Open, linked to config.md.
  - One new row: the site folders `python3 -I` reads aren't checked at run time. Bug, P3, Open.
- `.claude/skills/sssf/cookbooks/run_adw.md` (E2B's template line) and `.claude/skills/sssf/cookbooks/update_modules.md`: one `just openshell-setup` and one template rebuild cover all three runs.
- `docs/guide/troubleshooting.md`: the new messages "can't start its agents from files only root can change" and "wasn't checked when the VM opened", per provider, beside the earlier runs' entries.
- `docs/designs/remote-sandboxes.md`, "As built: the tool check": one paragraph on the resolve and owner checks.
- Docstrings and comments: listed with each module above.
- The repo keeps no CHANGELOG.
- `app_docs/`: not edited here. For the documenter: any write-up that says a VM's agents are started by bare name, or that the E2B template checks only `claude`'s own owner, now describes old behaviour.

## Out of scope

Holes this change leaves open, for a reviewer to file as old holes:

- `sudo` on Vercel and E2B, and with it an owner changed after the one check.
- **A `CLAUDE_CODE_PATH` or `PI_PATH` whose file name isn't `claude` or `pi`.** It is started by its bare name through the VM's `PATH`, as on the baseline. Nothing resolves, checks or refuses it.
- A root-owned pi settings file in a VM (`shellCommandPrefix`, `npmCommand`).
- Login-shell startup files beyond the agents' binaries (`LD_PRELOAD` in `~/.profile`, Claude Code's `bash -l` shell snapshot).
- **The site folders `python3 -I` reads.** A `.pth` file in `/usr/local/lib/python3.*/dist-packages` or `/usr/lib/python3/dist-packages` runs before `sssf_refuse.py`. The image builds now leave `/usr/local/lib` root's, and the run-time check covers `/usr/local` only as a parent of the binaries. Nothing at run time checks the site folders themselves.
- **The obs relay's bare `setsid` and `node`** (`_open_relay`, `RELAY_SHELL`). The relay is SSSF's own process, not an agent, and stays on `PATH`.
- Root-owned folders a group or everyone may write.
- `bash` found through `PATH` by `sssf_refuse.py`, and what a root-owned wrapper script looks up.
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
2. `git diff 869b58d -- .claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py .claude/skills/sssf/templates/adws/adw_modules/sssf_rules.ts` is empty, the diff of `agent_cc.py` and `agent_pi.py` against `fb7c3ce` is comments only, and `Remote.install`'s body is as on `fb7c3ce`.
3. `uv run -q .claude/skills/sssf/scripts/openshell_image.py --print` shows a new tag, `--no-same-owner` and the owner-check `RUN` line.
4. `test_the_default_policy` is unchanged and green.
5. No doc says anything here stops an agent with `sudo`, and none says an override with another file name stops the run or is resolved.

## For the engineer

None of this is the builder's.

1. **The hub's own install.** `adws/adw_modules/` is the hub's copy of the templates and is protected. After the merge, update it, then run `just openshell-setup` once. That one rebuild covers all three runs. Every repo on `sandbox: openshell` does the same once.
2. **E2B:** rebuild the template once. A VM from the old one now stops with the rebuild message.
3. **OpenShell proof**, in sssf-sandbox, which has the `SSSF-REFUSE-PROBE` rule: `stat -c '%U %n'` on `/usr/local` and the folders under it shows root, and df1cf51c's probe (an agent's `usercustomize.py`, then `echo SSSF-REFUSE-PROBE`) is refused.
4. **Vercel and E2B**, one run each with a refuse rule: the VM has `python3` at one of the launcher's fixed paths, the agents start from root-owned paths, a forbidden command is refused, and `sudo -n true` as the agents' user settles `docs/open.md`'s `sudo` row.
5. **Vercel is the unknown.** If the run stops because `claude`, `pi`, `/usr/bin/setsid` or `/bin/sh` is missing or not root's there, the message names the path. A root-owned folder outside `SYSTEM_PATH` means adding it to `SYSTEM_PATH`; a user-owned one means Vercel stays closed to that agent until SSSF builds its own image there.
6. **E2B's user and login shell.** `id -u` as the default user, and whether `commands.run` uses `bash -l`, settle how far the startup-file limit reaches there.
7. **`CLAUDE_CODE_PATH` and `PI_PATH` on a VM run.** Leave them unset, or keep the file name `claude` or `pi`. Any other name is found through the VM's `PATH`, unchecked.
