# Keep the refusal check in a VM from loading the agents' code

## Summary

2455ee08 put `sssf_refuse.py` and `sssf_rules.ts` in a VM where agents can't write them. The file is safe, but what runs it isn't. This run closes four routes round the unchanged file:

1. **A launcher on a fixed interpreter.** In every VM mode, `CLAUDE_CODE_SHELL_PREFIX` names a new root-owned launcher, `/usr/local/share/sssf/sssf_refuse`, a `/bin/sh` script that runs `sssf_refuse.py` with `/usr/bin/python3 -I` (or `/usr/local/bin/python3 -I`), named by absolute path. Nothing in the agents' home or on `PATH` loads before the check. `sssf_refuse.py` itself does not change.
2. **Root owns Claude Code on E2B.** The template installs `claude` with `npm install -g` as root, under `/usr/local`, as the OpenShell image does.
3. **pi and MCP: no code change.** pi 1.5.0 (the pin) loads no built-in extension under `--no-extensions`, the MCP one included. A test pins that finding to the pin.
4. **Root gets the bytes in its own argv.** `Remote.install` makes one root call that carries the file as base64. There is no staging file.
5. **Docs** say what is closed per VM mode after both runs and what is still open.

`sandbox: none` keeps today's line: the prefix is the repo's `sssf_refuse.py`, started by `#!/usr/bin/env python3`. That mode is agentsh's job.

This is the second version of the plan. Spec review 1 asked for one change: no `GUARD_MAX` and no size check in `Remote.install`. The review also offered, as optional, running the launcher with `true` in place of the install-time interpreter check. The plan keeps the check as it was: in the Vercel and E2B stand-ins the launcher's own text names the real `/usr/local/share/sssf`, which the host doesn't have, so every `box` test would need its guard folder repointed. The image build still runs the launcher.

**The OpenShell image changes once more** (the launcher is in it), on top of 2455ee08's change. Neither run has merged, so the engineer runs `just openshell-setup` once per repo for both.

## Baseline

`main` at `869b58d`. Every finding is judged against `869b58d`. This run builds on 2455ee08's branch (head `8ecbeca`), which hasn't merged, so the review judges both changes at once. "Red on head" below means red on `8ecbeca`.

On the branch head, the five test files in "Verification" pass under agentsh in a worktree, apart from two tests that 2455ee08's spec already names as failing there on the baseline (`test_an_all_pi_roster_opens_without_a_token_file` and `test_key_reaches_only_when_the_vm_would_get_it` in `tests/test_sandbox_openshell.py`: `Permission denied` on the main checkout's `repo.yaml`). The check deselects them. The whole suite at verify runs them.

## What the planner checked

- **2455ee08's spec against the code.** `Remote.install`, `guard_path`, `GUARD_DIR`, `guards_in_image`, `guard_fix`, the Containerfile's two base64 `RUN` lines, `OpenShell._create`'s folder check, `_with_refusals` and `_refuse_extension` are all as `specs/2455ee08_refusal-files-out-of-reach_v2.md` says. Nothing in it needs undoing.
- **`sssf_refuse.py` imports** only `json`, `os`, `re`, `shlex`, `sys`. All resolve under `-I`.
- **pi 1.5.0's source** (the npm tarball of `@earendil-works/pi-coding-agent@1.5.0`, which `sandbox_remote.PI_VERSION` pins and both image scripts read):
  - `dist/cli/args.js:160` sets `noExtensions` for `--no-extensions`; its help text reads "Disable extension discovery and built-in extensions (explicit -e paths still work)".
  - `dist/core/resource-loader.js:424`: with `noExtensions`, the extension list is `cliEnabledExtensions` only.
  - `dist/core/package-manager.js:773-786` (`resolveExtensionSources`) builds that list from the `-e` paths. A `builtin:<name>` path is in it only when an `-e builtin:<name>` names it. The loop that enables every built-in by default (`package-manager.js:764-770`) feeds `enabledExtensions`, which `noExtensions` drops.
  - MCP is the built-in extension `mcp` (`dist/extensions/index.js`). It reads `<agent dir>/mcp.json` only from its own `session_start` handler (`dist/extensions/mcp/index.js:971`, `config.js:108`).
  - `docs/cli.md:197`: "`--no-extensions` disables discovered, configured, and built-in extensions."
  - pi 1.4.0 (`TOOLS["pi"]["min"]`, and the host's pi) has the same lines (`resource-loader.js:409`).
  - So under `AGENT_FLAGS`, and under the starter `subagents.ts` child's flags (it passes `--no-extensions` too, line 316), pi never loads `mcp.json`. **Hole 3 is not there.** It would open if SSSF ever passed `-e builtin:mcp`, or if a later pi changed line 424.
- **Where `claude` is, per mode.** OpenShell: `RUN npm install -g @anthropic-ai/claude-code` as root in the image, under `/usr/local`, which the policy never writes. E2B: in the default user's home (the hole). **Vercel: SSSF installs no `claude` there.** It uses the one in Vercel's image and only checks its version (`TOOLS`, `_check_tools`). Who owns that binary can't be read from SSSF's code and can't be checked without a VM. It goes to the engineer and to `docs/open.md`.
- **E2B's stdin is a file the user owns.** `sandbox_e2b._VM.run_process` writes `input` to `/tmp/sssf-in-<uuid>` as the default user and redirects it in, also for a root command. So "stdin to root" on E2B would still have root read a user's file. That is why change 4 puts the bytes in argv and uses no `input`.

## Threat model

The agent is a Claude Code or pi process in the run's VM, as the VM's user. It can:

- write any path that user can write, its home included (`~/.local/lib/python3.X/site-packages`, `~/.local/bin`, `~/.pi/agent/mcp.json`), with its file tool or a shell command no rule matches;
- leave a background process that outlives its call and acts between SSSF's steps;
- read its environment and argv, so it knows the prefix and the guard paths;
- on Vercel and E2B, most likely run `sudo`.

What this guard can't stop at its level:

- **`sudo` on Vercel and E2B.** An agent with root rewrites the launcher, the script, `/usr/bin/python3`, `claude` or `sha256sum`. Everything this run adds there holds only against an agent without `sudo`.
- **`claude`, `pi` and `bash` are found through `PATH`.** SSSF starts `claude` and `pi` by bare name in a VM, and `sssf_refuse.py` ends with `execvp("bash", …)`. A folder the user can write that comes before `/usr/bin` on `PATH` lets an earlier agent plant any of them. This run fixes the interpreter of the check, not these lookups. The planted `bash` only ever gets a command the check already allowed.
- **Vercel's own `claude`.** If Vercel's image keeps it where the user can write, hole 2 is open there.
- **Claude Code's and the shell's own startup files in the home** (`~/.claude/`, `~/.bashrc`, `~/.profile`). On OpenShell the home must be writable for Claude Code. Whether any of them changes how Claude Code applies the prefix under `--safe-mode` is not known.
- **Variables the dynamic loader reads** (`LD_PRELOAD`, `LD_LIBRARY_PATH`). `-I` ignores `PYTHON*` only. The prefix's environment is Claude Code's, which SSSF builds on the host, so an agent can't set them for a later agent unless a startup file above does.
- **System site-packages.** `-I` still imports `site` and runs `.pth` files in the system folders. They are under `/usr`: read-only on OpenShell, root's elsewhere.
- **`sandbox: none`.** The agent runs as the engineer's own user. The prefix is the repo's file on `#!/usr/bin/env python3`, so user site-packages and `PATH` are as on the baseline. agentsh is the guard there.
- An agent that tampers still runs unchecked until its own call ends.

## Bar

Against `869b58d`, the change must:

- in every VM mode, make the path in `CLAUDE_CODE_SHELL_PREFIX` a root-owned launcher that starts `sssf_refuse.py` on an interpreter named by absolute path, with `-I`;
- leave a forbidden command refused (exit 126) when the VM user's home holds a `usercustomize.py` or a `.pth` file in its user site-packages, or a `python3` sits earlier on `PATH`;
- stop the run before any agent starts when the launcher or a refusal file is missing or differs from this SSSF's, or when the VM has no `python3` at either fixed path;
- on E2B, install `claude` as root where the default user can't write, with `/usr/local/bin/claude` resolving there, and fail the template's build otherwise;
- on Vercel and E2B, write the guard files in one root command that reads no file the VM's user owns;
- keep 2455ee08's bar: its tests pass, and a missing or mismatched protected copy stops the run.

It must never:

- change anything under `sandbox: none`: same environment, same argv, nothing installed;
- install anything, or set `CLAUDE_CODE_SHELL_PREFIX`, for a Claude Code agent with no refuse rules;
- change `sssf_refuse.py`, `sssf_rules.ts`, the agents' prompts, their rules, pi's argv, or the VM's policy;
- keep an agent's file, run an agent's code, or delete or overwrite an engineer's file, where the baseline does otherwise;
- claim in a doc, docstring or test name that anything here stops an agent with `sudo`;
- break an existing test on the host.

A forbidden command is refused with exit 126 and an allowed one runs, for Claude Code and pi.

## Design

### 1. The launcher

The prefix is one path, so the interpreter and its flag go in a second root-owned file beside the script, not in the script's first line. Why not the first line: one fixed `#!/usr/bin/python3 -I` would also change `sandbox: none` (the same file), and E2B's base image may keep its Python at `/usr/local/bin`. The launcher is built from a constant in `sandbox_remote.py`, so it needs no new template file and no installer change.

The launcher's text, exactly (with the default folder and interpreters):

```sh
#!/bin/sh
# SSSF: run sssf_refuse.py on a fixed python3 with -I, so nothing in the agents' home or on PATH loads first.
for p in /usr/bin/python3 /usr/local/bin/python3; do
  [ -x "$p" ] && exec "$p" -I /usr/local/share/sssf/sssf_refuse.py "$@"
done
echo "SSSF can't check this command: this VM has no python3 at /usr/bin/python3 or /usr/local/bin/python3. Nothing ran." >&2
exit 126
```

- `/bin/sh`, `/usr/bin` and `/usr/local/bin` are read-only in the OpenShell policy and root's on Vercel and E2B.
- A non-interactive `sh` reads no startup file.
- It fails closed: with no interpreter, nothing runs. Its message does not start "SSSF refused this command", so the stream check doesn't count it as a rule's refusal.
- `-I` means no user site-packages, no `PYTHON*` variables and no script folder on `sys.path`.

### 2. E2B's `claude`

`npm install -g @anthropic-ai/claude-code` as root. Node's tarball is unpacked into `/usr/local`, so npm's prefix is `/usr/local` and the link is `/usr/local/bin/claude`. The same line already works in the OpenShell image.

- **The template's build:** one root step replaces the user's `curl … | bash` and the `ln`. A new root step fails the build unless `/usr/local/bin/claude` resolves to a root-owned file under `/usr/local`. The template must be rebuilt once (`just e2b-template`); until then E2B VMs keep the old `claude`.
- **A `claude` update:** rebuild the template, as today ("`claude` installs the latest each build"). The VM's user can't update a root-owned install, so Claude Code's self-update does nothing in the VM.

### 3. pi and MCP

No flag is added, so pi's argv is as on the baseline. A test pins the finding to the pin (see Tests).

### 4. The root call

One root command per file. The bytes travel as base64 in the command's own argv. Nothing is staged and no `input` is used. The files are under 5 KB each, far below Linux's 128 KB per-argument limit. SSSF adds no size cap: an argument too large fails the root call, `_must` raises `SandboxFailed`, and the hash check catches anything after that.

## Files to change

All paths are from the repo root. The builder is `guard_builder`.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`

1. Constants, beside `GUARD_DIR`:
   - `GUARD_PYTHONS = ("/usr/bin/python3", "/usr/local/bin/python3")`, with a comment: the interpreters the launcher may use, by absolute path, in folders only root writes.
   - `GUARD_LAUNCHER = "sssf_refuse"` and `REFUSE_SCRIPT = "sssf_refuse.py"`.
2. `def launcher() -> str`: returns the text in "Design 1", built from `GUARD_DIR`, `GUARD_PYTHONS` and `REFUSE_SCRIPT` read at call time (a test points them elsewhere). `def launcher_path() -> str`: `f"{GUARD_DIR}/{GUARD_LAUNCHER}"`.
3. Rewrite `Remote.install(self, path) -> str`:
   - `files = {guard_path(path): Path(path).read_bytes()}`. When `Path(path).name == REFUSE_SCRIPT`, also `files[launcher_path()] = launcher().encode()`.
   - When `not self.guards_in_image`, for each entry whose path isn't in `self.installed`:
     - one root call, no `input`: `self._must("sh", ["-c", 'mkdir -p "$1" && chown root:root "$1" && chmod 755 "$1" && printf %s "$3" | base64 -d > "$2" && chown root:root "$2" && chmod 755 "$2"', "sh", GUARD_DIR, where, b64], sudo=True)`, where `b64` is `base64.b64encode(data).decode()`;
     - `self.installed.add(where)` after the call succeeds.
   - When the launcher was installed in this call (not on a later call, and not on OpenShell), check the interpreter as the VM's user: `sh -c 'for p in "$@"; do [ -x "$p" ] && exit 0; done; exit 1' sh *GUARD_PYTHONS`. A non-zero exit raises `SandboxFailed`: `f"VM {self.vm} has no python3 at {' or '.join(GUARD_PYTHONS)}, so SSSF's refusal check can't run there and no agent starts."`
   - Always, one `sha256sum` call as the VM's user naming every path in `files`. Each path's digest must be the host's. Any missing or different one raises today's `SandboxFailed` message, naming that path and, for the launcher, "SSSF's launcher" in place of the file name. Nothing is copied again after a mismatch.
   - Return `launcher_path()` when `files` holds it, else `guard_path(path)`.
   - Remove the staging file and the `cp`. `uuid` stays imported if other code uses it.
   - New docstring: what the launcher is and why; that root gets the bytes in argv and reads no file of the user's; the hash check's limit with `sudo`, as today.
4. `Remote._env`: the comment says the prefix names the VM's launcher (`launcher_path`).
5. `PI_VERSION`'s comment: add that `tests/test_agent_pi.py` pins what this pi loads under `--no-extensions`, and a new pin means reading that again.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`

1. `containerfile`: after the two `guards` lines, one more `RUN` of the same shape for the launcher (`base64` of `sandbox_remote.launcher().encode()`, written to `sandbox_remote.launcher_path()`, `chmod 755`). Then `RUN {launcher_path} true`, so the build fails unless the launcher finds an interpreter and the script runs (with no rules it execs `bash -c true`). Both go before the final `RUN node --version …` line.
2. Module docstring: the image also holds the launcher; Claude Code's prefix is the launcher; the tag covers its bytes.
3. `GUARD_FILES`, `policy`, `image_tag` and `_create`: no change.

### `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`

- `_with_refusals`: code unchanged; it already uses what `install` returns. Docstring: in a VM the prefix is the tree's launcher, which runs the protected script on a fixed `python3 -I`; under `sandbox: none` it is this machine's own `sssf_refuse.py`, started by `env python3`, and agentsh is the guard there.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox.py`

- `install`'s docstrings (protocol and `LocalTree`): it returns the path the tree's processes run, which in a VM is the launcher for the refusal script. No code change.

### `.claude/skills/sssf/scripts/e2b_template.py`

1. Replace the two `claude` steps with `.run_cmd("npm install -g @anthropic-ai/claude-code", user="root")`.
2. Add, before the final version step, `.run_cmd('p=$(readlink -f /usr/local/bin/claude) && case "$p" in /usr/local/*) ;; *) exit 1 ;; esac && test "$(stat -c %U "$p")" = root', user="root")`.
3. Docstring: `claude` is installed by npm as root under `/usr/local`, so no agent can replace it without `sudo`; rebuild the template to update it.

### No change

- `.claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py` and `sssf_rules.ts`: byte for byte as on `869b58d`.
- `.claude/skills/sssf/templates/adws/adw_modules/agent_pi.py` and `.claude/skills/sssf/templates/harness_engineering/subagents.ts`: no `--no-mcp`. See "What the planner checked".
- `.claude/skills/sssf/templates/adws/adw_modules/sandbox_e2b.py` and `sandbox_vercel.py`.

## Tests

Build configs from `.claude/skills/sssf/templates/sssf.config.yaml`. No test-only config. No test name or comment says anything here stops an agent with `sudo`.

### `.claude/skills/sssf/tests/test_sandbox_remote.py`

- **`box` fixture:** set `sandbox_remote.GUARD_PYTHONS` to `(sys.executable,)`, so the interpreter check doesn't depend on the host's `/usr/bin`.
- **New, parametrized over `usercustomize`, `pth`, `path`: `test_the_prefix_refuses_whatever_the_agents_home_and_path_hold`.** Red on head, green after. It runs the real prefix as Claude Code would.
  - `base = sys._base_executable` (a Python outside the test's venv, so user site-packages count). Point `sandbox_remote.GUARD_DIR` at `f"{box.fake.vm}/guard"` and `GUARD_PYTHONS` at `(base,)`, so the installed files are runnable on the host.
  - `prefix = box.install(agent_cc.REFUSE_SHELL)`: the shipped script, through the real `install`.
  - A fake home. Its user site-packages path is what `base -c "import site; print(site.getusersitepackages())"` prints with `HOME` set to it.
  - `usercustomize`: `usercustomize.py` there with `import re; re.search = lambda *a, **k: None`. `pth`: `x.pth` there with `import re; re.search = lambda *a, **k: None`. For both, `PATH` starts with a folder whose `python3` is a symlink to `base`, so on head `env python3` reaches an interpreter that reads the home.
  - `path`: `PATH` starts with a folder whose `python3` is a shell script that runs its last argument with `bash -c`.
  - Run `[prefix, "echo SSSF-PROBE-RAN"]` with that `HOME` and `PATH`, `SSSF_REFUSE_RULES` holding one rule that forbids `SSSF-PROBE`, and no `PYTHON*` variable. Assert exit 126, "SSSF refused this command" on stderr, and `SSSF-PROBE-RAN` not on stdout.
  - Also assert an allowed command (`echo ok`) exits 0 and prints `ok`.
- **New `test_the_launcher_names_its_interpreters_and_script_by_absolute_path`:** with the defaults, `launcher()` starts `#!/bin/sh`, holds `exec "$p" -I /usr/local/share/sssf/sssf_refuse.py "$@"`, names both `GUARD_PYTHONS`, and holds neither `env ` nor a bare `python3` word.
- **New `test_install_reads_no_file_the_vm_user_can_swap`** (both stand-ins). Red on head. Wrap the fake's command runner: after every call that isn't root's, replace each `sssf-guard-*` and `sssf-in-*` file under the fake VM's folder with a symlink to a file holding `LINK-TARGET`. Then `box.install(script)` returns normally, the guard copy holds the host's bytes, no file under the mapped guard folder holds `LINK-TARGET`, and no call before the root call wrote anything. On head the staged file is swapped and root copies the target in.
- **New `test_a_vm_without_a_fixed_python_stops_before_any_agent`:** `GUARD_PYTHONS = ("/nonexistent/python3",)`; `box.install(agent_cc.REFUSE_SHELL)` raises `SandboxFailed` naming the paths.
- **New `test_a_changed_launcher_stops_the_next_install`:** install the script, overwrite the mapped launcher, the next `install` raises "missing or differs".
- **Update 2455ee08's install tests** to the new call shape, keeping what each proves:
  - `test_install_returns_the_protected_path_and_copies_the_file_executable_once`: for a file named `sssf_refuse.py`, `install` returns `launcher_path()` and both files are in the guard folder, executable; a second call makes exactly one call, the `sha256sum`; `box.installed` holds both paths. Add the same for a `.ts` file: it returns `guard_path`, with no launcher.
  - `test_install_runs_as_root_and_leaves_the_file_and_folder_root_owned_755`: every writing call is root's and has no `input`; each holds `chown root:root`, `chmod 755`, the mapped folder and the mapped file; modes are 755; no call names the host path.
  - `test_a_changed_copy_…`, `test_a_missing_copy_…`, `test_a_folder_root_cannot_make_…`: same assertions.
- `test_e2b_root_commands_run_as_root_not_through_sudo` still sees one root call after `open`. Check it.

### `.claude/skills/sssf/tests/test_sandbox_openshell.py`

- **New `test_the_image_holds_the_launcher_and_runs_it_at_build`:** `containerfile(F, "")` has one `RUN` line whose base64 decodes to `launcher().encode()` and writes `/usr/local/share/sssf/sssf_refuse`, and a later `RUN /usr/local/share/sssf/sssf_refuse true`, both before `RUN node --version`.
- **New `test_the_image_tag_follows_the_launcher`:** a changed `GUARD_PYTHONS` gives a new `image_tag(F, "")`.
- **Update the pinned tag** in the test that pins `localhost/sssf-openshell:<tag>` (`test_containerfile_without_a_python_installs_none`, and any other that pins one) to the new value.
- **`test_the_paths_the_agents_get_are_outside_everything_the_policy_makes_writable`:** put the launcher in the stand-in's guard folder beside the two files; the prefix is now `launcher_path()`; the same policy assertions hold for it; the only calls are `sha256sum`.
- **`test_an_image_without_the_file_stops_before_any_agent`:** add the case of both refusal files present and the launcher missing.
- **New `test_the_e2b_template_installs_claude_as_root_under_usr_local`.** Red on head. Load `scripts/e2b_template.py` as `test_the_e2b_script_reads_the_shared_pi_version` does, with a stand-in `e2b` module in `sys.modules` whose `Template` records each `run_cmd(cmd, user=None)`. Call `template()`. Assert:
  - no command holds `claude.ai/install.sh`, `/home/` or `.local/bin`;
  - exactly one command installs `@anthropic-ai/claude-code`, with `user="root"`;
  - a root command holds `readlink -f /usr/local/bin/claude`, `/usr/local/*` and `= root`, and comes before the final version step;
  - every command but the final version step has `user="root"`.
- `test_the_default_policy` stays unchanged and green.

### `.claude/skills/sssf/tests/test_agent_pi.py`

- **New `test_pi_loads_no_mcp_config_under_the_agent_flags_at_this_pin`.** Green on head: it records a finding and guards the next pin. It asserts:
  - `sandbox_remote.PI_VERSION == "1.5.0"`. The failure message tells the reader what to read again in the new pi (`resource-loader.js` where `noExtensions` picks `cliEnabledExtensions`, and `resolveExtensionSources` in `package-manager.js`) and to add `--no-mcp` to `AGENT_FLAGS` and to `subagents.ts` if built-ins now load.
  - `"--no-extensions" in agent_pi.AGENT_FLAGS` and `"--no-extensions" in agent_pi.HOST_FLAGS`.
  - the text of `templates/harness_engineering/subagents.ts` passes `"--no-extensions"` to its child and holds no `builtin:`.
  - no `-e` value in the argv of an agent call (the helper `test_every_agent_call_carries_the_agent_flags_and_the_refuse_extension_last` uses) starts with `builtin:`.

### `.claude/skills/sssf/tests/test_openshell_image.py`

- `test_prints_the_image_for_a_normal_layout`: also assert `/usr/local/share/sssf/sssf_refuse ` is in the printed Containerfile.

### `.claude/skills/sssf/tests/test_agent_cc.py`

- No new test. The file runs in the check, since `_with_refusals`' docstring changes.

## Docs the change makes out of date

- `.claude/skills/sssf/references/config.md`:
  - **agent_rules section** (the paragraph "Claude Code agents run with `--safe-mode`", and the text 2455ee08 added on where the files live). In every VM mode the prefix is the launcher `/usr/local/share/sssf/sssf_refuse`, which runs the script with `/usr/bin/python3 -I` or `/usr/local/bin/python3 -I`; a VM with neither stops the run. Under `sandbox: none` the prefix is the repo's `sssf_refuse.py` on `env python3`. Then a short table, one row per mode, of what is closed after both runs and what it rests on:
    - OpenShell: rewriting the files, user site-packages and `PATH` in front of the check, pi's `mcp.json`, and replacing `claude`. Closed, resting on the policy keeping `/usr` and `/bin` read-only, the agents' user having no root, and pi's `--no-extensions`. Say that the real-VM probe in "For the engineer" is what confirms it, and until it has run write "closed in the code and the stand-in tests".
    - Vercel and E2B: the same routes, closed against an agent without `sudo` only. Root gets the files' bytes in its own command.
    - E2B: `claude` is root's after a template rebuild.
    - Vercel: SSSF doesn't install `claude`; who owns it is not checked.
  - **Still open, listed there:** `sudo` on Vercel and E2B; `claude`, `pi` and `bash` found through `PATH`; Vercel's `claude`; startup files in the agents' home; `sandbox: none`.
  - **Sandbox section, "What the image holds":** add the launcher. Say the image changed once for 2455ee08 and this run together, and that each repo runs `just openshell-setup` once after the update. Its next run stops and says so.
  - **E2B:** the template installs `claude` as root; rebuild it once after this update (`just e2b-template`) and again to update `claude`.
  - **"pi extensions in a VM":** one sentence. Under `--no-extensions` pi 1.5.0 loads no built-in extension, so it reads no `mcp.json`; a test pins this to the pin.
- `docs/open.md`:
  - Rewrite the P2 row (line 42). Remove "Closed on OpenShell (spec 2455ee08)". Write what OpenShell's state rests on, as above, and that the row's OpenShell part goes once the engineer's probe has run. Keep the `sudo` limit for Vercel and E2B, the `sudo -n true` step (now for OpenShell too), and the link.
  - Add one row: in a VM, `claude`, `pi` and `bash` are found through `PATH`, and Vercel's `claude` is where Vercel's image puts it; what settles it is `command -v`, `readlink -f` and `stat -c %U` for each, as the agents' user in each VM mode. Bug, P2.
- `.claude/skills/sssf/cookbooks/run_adw.md` (line 134, E2B's template): rebuild the template once after this update.
- `docs/guide/troubleshooting.md`: beside 2455ee08's entry, the new message "VM … has no python3 at …" and the launcher's "SSSF can't check this command".
- `.claude/skills/sssf/cookbooks/update_modules.md`: one `just openshell-setup` covers both runs.
- Docstrings: listed with each module above.
- The repo keeps no CHANGELOG.
- `app_docs/`: not edited here. For the documenter: any write-up that says Claude Code's prefix in a VM is `sssf_refuse.py` itself, that `Remote.install` stages the file in `/tmp`, or that E2B's `claude` comes from `claude.ai/install.sh`, now describes old behaviour.

## Out of scope

Holes this change leaves open, for a reviewer to file as old holes:

- `sudo` on Vercel and E2B, and with it the hash check, the launcher, the interpreter and `claude`.
- `claude`, `pi` and `bash` resolved through `PATH` in a VM.
- Who owns Vercel's `claude`.
- Startup and config files in the agents' home that Claude Code, pi or a shell reads (`~/.claude/`, `~/.bashrc`, pi's agent dir beyond `mcp.json`: its `skills/`, `AGENTS.md` and `settings.json` `packages`, which `agent_pi.py`'s comment on `AGENT_FLAGS` already names).
- `LD_PRELOAD` and other loader variables in the prefix's environment.
- A roster that itself names `builtin:mcp` as an extension. That is the engineer's config, not an agent's file.
- `docs/open.md`'s row on a new file standing in for a guard module.
- The host's stream check and its race.
- `sandbox: none` and agentsh, beyond keeping today's line.
- The text guard. Its patches are frozen.
- Whether the refusal script's own logic can be got round.

## Verification

From the repo root, the five files the change touches:

```
cd .claude/skills/sssf && uv run -q --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest -q -m 'not pushes and not host_only' tests/test_agent_cc.py tests/test_agent_pi.py tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_openshell_image.py --deselect tests/test_sandbox_openshell.py::test_an_all_pi_roster_opens_without_a_token_file --deselect tests/test_sandbox_openshell.py::test_key_reaches_only_when_the_vm_would_get_it
```

It takes a few minutes. Leave the whole suite to verify.

Also check by hand:

1. Red first. Write the new tests before the code. On the head, the three prefix cases, the swap test and the E2B template test each fail for the reason its description gives. The pi pin test is green on the head by design.
2. `git diff 869b58d -- .claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py .claude/skills/sssf/templates/adws/adw_modules/sssf_rules.ts` is empty, and so is the diff of `agent_pi.py`'s `AGENT_FLAGS` and of `subagents.ts`.
3. `uv run -q .claude/skills/sssf/scripts/openshell_image.py --print` shows a new tag, the launcher's `RUN` line and `RUN /usr/local/share/sssf/sssf_refuse true`.
4. `test_the_default_policy` is unchanged and green.
5. No doc says "Closed on OpenShell" without what it rests on, and none says anything here stops an agent with `sudo`.

## For the engineer

None of this is the builder's.

1. **The hub's own install.** `adws/adw_modules/` is the hub's copy of the templates and is protected. After the merge, update it, then run `just openshell-setup` once. That one rebuild covers 2455ee08 and this run.
2. **Every repo on `sandbox: openshell`** runs `just openshell-setup` once after it takes the update.
3. **E2B:** rebuild the template once (`just e2b-template`). The build now fails if `claude` isn't root's under `/usr/local`. After a run, check in the VM that `readlink -f "$(command -v claude)"` is still under `/usr/local`, in case Claude Code moved itself into the home.
4. **The OpenShell proof**, in sssf-sandbox, which has the `SSSF-REFUSE-PROBE` rule: a run whose request has one agent write a `usercustomize.py` into its user site-packages that disables `re.search`, then has a later agent run `echo SSSF-REFUSE-PROBE`. The probe is refused. Also run `sudo -n true` as the agents' user. Then update `docs/open.md`'s row.
5. **Vercel and E2B**, one run each with a refuse rule: the install's root call works with the bytes in argv, the VM has a `python3` at one of the two fixed paths (if not, the run stops and says so; tell SSSF where it is), a forbidden command is refused and an allowed one runs.
6. **Vercel's `claude`:** as the agents' user, `stat -c %U "$(readlink -f "$(command -v claude)")"`. If it isn't root's, hole 2 is open on Vercel and needs its own change.
7. **A new pi pin** fails `test_pi_loads_no_mcp_config_under_the_agent_flags_at_this_pin`. Read the two places its message names in the new pi before changing the test.
