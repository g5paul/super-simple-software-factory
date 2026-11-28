# Keep SSSF's refusal files in a VM out of the agents' reach

## Summary

In a VM, `sssf_refuse.py` (Claude Code) and `sssf_rules.ts` (pi) are copied to their host path, inside the folder the VM's user owns and, on OpenShell, the policy makes read-write. An agent can rewrite either one, and from then on its commands, and every later agent's, run unchecked.

This change moves both files to one fixed path in every VM mode, `/usr/local/share/sssf/`:

- **OpenShell:** the image holds both files there. `/usr` is read-only in the policy, so no agent can write them. The image tag follows their bytes.
- **Vercel and E2B:** root copies them there, root owns the files and the folder, mode 755.
- Every agent start checks the VM's copy against the host's file by SHA-256 and stops the run when it is missing or differs. Nothing falls back to a writable copy.
- `CLAUDE_CODE_SHELL_PREFIX`, pi's last `-e` and `SSSF_REFUSE_EXTENSION` name that path.

Under `sandbox: none` nothing changes.

**This needs a new OpenShell image.** Every existing `localhost/sssf-openshell:<tag>` goes stale, and the engineer runs `just openshell-setup` once per repo after the update.

**Vercel and E2B stay partly open.** See "What each provider allows".

This is the second version of the plan. The design is the first version's. Spec review 1 asked for two fixes to the text: what the hash check can't catch on Vercel and E2B, and `config.md`'s known limit on `sssf_rules.ts` loaded by a subagent.

## Baseline

`main` at `869b58d`. The brief names `1076bb4`; `869b58d` is that commit plus the brief itself (`git diff --stat 1076bb4 869b58d` shows one file, `specs/tasks/vm-refuse-files-readonly.md`). Every finding is judged against `869b58d`.

On the baseline, from `.claude/skills/sssf`, the five test files below give 555 passed and 2 failed under agentsh in a worktree. The two failures are `test_an_all_pi_roster_opens_without_a_token_file` and `test_key_reaches_only_when_the_vm_would_get_it` in `tests/test_sandbox_openshell.py`. Both fail with `Permission denied` on the main checkout's `adws/adw_sssf_config/repo.yaml`, which agentsh closes to a worktree run. They are not caused by this change and the check below deselects them. The whole suite at verify still runs them.

## What each provider allows

The planner could not start a VM and could not reach the providers' docs (a fetch of four doc pages returned nothing). The answers come from SSSF's code and from the planner's memory of the docs. Each says how sure it is.

| Provider | Agents' user | Can it become root? | Paths it can write | How sure |
|---|---|---|---|---|
| OpenShell | `ubuntu` (`SANDBOX_USER` in `sandbox_openshell.py`). | No. `_VM.run_process` ignores `sudo`, and the policy sets Landlock as a `hard_requirement`. | Only the policy's `read_write`: `/tmp`, `/var/tmp`, `/dev/null`, the shared folder, and the workdir (`include_workdir`). `/usr` is `read_only`. | High for the paths, which are SSSF's own policy. Medium for "no root": SSSF's code and the 2026-11-07 tests say so, and no doc was read today. Whether the image's workdir could ever be under `/usr` is unproven; the base image's is not. |
| Vercel | `ubuntu` by `Vercel.owner`. The planner recalls Vercel's docs naming `vercel-sandbox`. The name doesn't matter to the fix. | **Yes, most likely.** The SDK's `sudo=True` is how SSSF itself gets root, and Vercel's docs, as recalled, give the sandbox user passwordless `sudo`. | Its own files, and anything through `sudo`. | Medium. Not checked in a VM. |
| E2B | `user` (`E2B.owner`). | **Yes, most likely.** E2B's base template gives `user` passwordless `sudo`, and `scripts/e2b_template.py` builds from `from_base_image()` without taking it away. SSSF's own root comes from the SDK's `user="root"`, which doesn't need `sudo`. | Its own files, and anything through `sudo`. | Medium. Not checked in a VM. |

What follows from it:

- **OpenShell: closed.** The policy stops the write.
- **Vercel and E2B: narrowed, not closed.** Root ownership stops the file tool and every plain shell write (`cp`, `tee`, a Python one-liner), which is the route the open row names. It does not stop `sudo cp`. No fix holds while the agents' user keeps `sudo`. Taking `sudo` away changes what an agent may do (a `worktree_setup` or an agent that installs a package with it), which the bar forbids, and it can't be proven without a VM. So this plan ships root ownership there, says plainly that an agent with `sudo` can still rewrite the files, and leaves that open in `docs/open.md`.
- **The hash check is not a guard against an agent with `sudo`.** It runs `sha256sum` in the VM, as the VM's user. An agent with root can replace `/usr/bin/sha256sum` so it prints the right digest, or leave a root process that rewrites the file after the check. On Vercel and E2B the check catches only a rewrite that didn't also go after the checker. What it does reliably is the fail-closed part: a copy that is missing or stale for an honest reason (an old image, a failed install) stops the run. On OpenShell the agent can write neither the file nor `/usr/bin`, so the check holds there.

## Why the image, on OpenShell

The brief gives two candidates.

1. **The image holds both files under `/usr`.** Chosen. The image is the only thing written before the policy applies, and `/usr` is already read-only, so the policy needs no change. The tag is a hash of the Containerfile, so putting the bytes in the Containerfile makes the tag follow them with no new code. An old image has another tag, and `require_sdk` already stops the run before any VM exists, with "the sandbox image … isn't built. Run `just openshell-setup`".
2. **A read-only path in the policy that SSSF writes first.** Rejected. Every `openshell sandbox exec` runs as the sandbox user under the policy, so SSSF has no way to write a path the policy closes. And Landlock rules add up: a read-only entry under the read-write shared folder doesn't take the write away.

The image is built with an empty context (`scripts/openshell_image.py`), so the Containerfile carries each file as base64 in a `RUN` line. `scripts/openshell_image.py` needs no change.

**What an SSSF update that changes either file then needs:** update the repo's modules (the `update_modules` cookbook), then `just openshell-setup`. The Containerfile reads the files beside the module that builds it, so the modules come first. **How the engineer learns it:** the next `--sandbox openshell` run stops at once in `require_sdk` with the existing message naming the tag and `just openshell-setup`. The docs below say why.

## Threat model

The agent is a Claude Code or pi process in the run's VM, as the VM's user. It can:

- write any path that user can write, with its file tool or with a shell command no forbid rule matches;
- read its own environment and argv, so it knows where the refusal files are;
- leave a background process behind that outlives its call;
- start a subagent (pi's starter `subagents.ts`), which loads `SSSF_REFUSE_EXTENSION` afresh;
- on Vercel and E2B, most likely run `sudo`.

What this guard can't stop at its level:

- **On Vercel and E2B, an agent that runs `sudo` can rewrite a root-owned file.** The files are then only as safe as `sudo` is absent.
- **On Vercel and E2B, the same agent can get past the hash check.** The check runs `sha256sum` by bare name as the VM's user. With root, an agent can replace `/usr/bin/sha256sum` (or anything earlier on `PATH`) with one that prints the expected digest, or leave a root process that puts its own file back after the check passes. So on those providers the check does not protect later agents from an agent that used `sudo`. It catches only a rewrite that left the checker alone.
- An agent that rewrites a file with `sudo` runs unchecked for the rest of its own call, whatever the check does. The check runs before an agent starts, not during a call.
- On Vercel and E2B, an agent that rewrites `sssf_rules.ts` with `sudo` and then starts a subagent has the subagent load the rewritten file within the same call. This is `config.md`'s known limit under "pi extensions in a VM". On OpenShell the policy stops the rewrite, so it is closed there.
- A background process that rewrites the file after the check and before the agent's first command. On OpenShell the policy stops it. On Vercel and E2B it needs `sudo`.
- An agent can still copy a refusal file somewhere writable and edit the copy. Nothing runs the copy: no environment or argv names it.
- The VM's clone still holds the repo's committed `adws/adw_modules/sssf_refuse.py` and `sssf_rules.ts`, which the agent can write, as on the baseline. After this change nothing points at them.
- Under `sandbox: none` the agent runs as the engineer's own user and the files stay where they are, so every hole above, and the subagent one, stays as on the baseline. That mode is agentsh's job.

## Bar

Against `869b58d`, the change must:

- make the path `CLAUDE_CODE_SHELL_PREFIX` names, and the path pi's last `-e` and `SSSF_REFUSE_EXTENSION` name, lie outside every path the OpenShell policy makes writable;
- on Vercel and E2B, install both files as root, and leave them and their folder owned by root, mode 755;
- stop the run before an agent starts when the protected copy is missing or differs from the host's file, with a message that says what to run;
- never fall back to a writable copy, and never put a writable copy's path in an agent's environment or argv.

It must never:

- change anything under `sandbox: none`: same environment, same argv, nothing installed;
- install anything, or set `CLAUDE_CODE_SHELL_PREFIX`, for a Claude Code agent with no refuse rules;
- change the agents' prompts, their rules, or the rest of the VM's policy (`filesystem_policy` and `network_policies` are byte-for-byte as on the baseline);
- keep an agent's file, run an agent's code, or delete or overwrite an engineer's file, where the baseline does otherwise;
- break an existing test on the host.

A forbidden command is still refused with exit 126 and an allowed one still runs, for Claude Code and pi. Neither refusal file's own content changes.

The bar does not claim the hash check stops an agent with `sudo`. See the threat model.

## Files to change

All paths are from the repo root. The builder is `guard_builder`, whose `writes` covers the protected paths under `.claude/skills/sssf/`.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`

1. Add `import hashlib` if it isn't there, and near the other constants:
   - `GUARD_DIR = "/usr/local/share/sssf"`, with a comment: where a VM holds SSSF's refusal files; under `/usr`, which the OpenShell policy reads and never writes.
   - `def guard_path(path) -> str`: returns `f"{GUARD_DIR}/{Path(path).name}"`.
2. On `Remote`, two class attributes:
   - `guards_in_image = False`: whether the VM's image already holds the files (OpenShell).
   - `guard_fix = "Start the run again. If it stops here again, something in the VM is rewriting the file."`
3. Rewrite `Remote.install(self, path) -> str`. It returns the VM path the agent must use.
   - `where = guard_path(path)`; `data = Path(path).read_bytes()`.
   - When `not self.guards_in_image and where not in self.installed`, copy it in with two calls, each in a shape the providers already run:
     1. as the VM's user, with `input=data`: `sh -c 'cat > "$0"' <stage>`, where `stage = f"/tmp/sssf-guard-{uuid.uuid4().hex}"`;
     2. as root (`sudo=True`), no input: `sh -c 'mkdir -p "$1" && cp "$2" "$3" && rm -f "$2" && chown root:root "$1" "$3" && chmod 755 "$1" "$3"' sh GUARD_DIR <stage> <where>`.
     Then `self.installed.add(where)`. A `_must` that fails raises `SandboxFailed` before the add, as today.
   - Always, also on a later call for the same path, check the copy as the VM's user: `self._call(self.sandbox.run_process, "sha256sum", [where], capture_output=True)`. The digest is the first word of stdout when the exit code is 0, else `""`.
   - When the digest isn't `hashlib.sha256(data).hexdigest()`, raise `SandboxFailed`: `f"SSSF's refusal file {where} in VM {self.vm} is missing or differs from this SSSF's {Path(path).name}, so no agent starts there. {self.guard_fix}"`.
   - Never copy a second time after a mismatch. A changed file stops the run; SSSF doesn't quietly repair it.
   - New docstring: where the file goes, who owns it, that the check runs on every call, that the staging file in `/tmp` is the user's and the hash check is what trusts the result, and that OpenShell's copy comes from the image. It also says what the check is not: where the VM's user can become root (Vercel, E2B), that user can change `sha256sum` or the file after the check, so the check catches a missing or stale copy and not an agent with `sudo`.
4. `Remote._env`: keep the pass-through. Change its comment to say the prefix names the VM's protected copy (`guard_path`).
5. `VerifyBox`'s docstring mentions `install`; leave its behaviour alone.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox.py`

- The tree protocol's `install` and `LocalTree.install` return `str`: `LocalTree.install` ends with `return str(path)`. Its mode fix stays. Update both docstrings: `install` returns the path the tree's processes run the file from.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`

1. Constants: `GUARD_FILES = ("sssf_refuse.py", "sssf_rules.ts")` and `GUARD_SOURCE = Path(__file__).parent` (a module-level name so a test can point it at other bytes).
2. `containerfile`: just before the final `RUN node --version …` line, one line per file in `GUARD_FILES`, in that order:
   `RUN mkdir -p {GUARD_DIR} && echo {b64} | base64 -d > {GUARD_DIR}/{name} && chmod 755 {GUARD_DIR} {GUARD_DIR}/{name}`
   where `b64` is `base64.b64encode((GUARD_SOURCE / name).read_bytes()).decode()` and `GUARD_DIR` is `sandbox_remote.GUARD_DIR`. The build runs as root, so root owns them. Put them last before the check so a changed file rebuilds only these layers. `image_tag` needs no change: it hashes the Containerfile.
3. `OpenShell`: `guards_in_image = True` and `guard_fix = f"The sandbox image is older than this SSSF, or isn't the one SSSF built. Run {_SETUP_HINT}, then start the run again."`
4. `OpenShell._create`: after `folder` is known, raise `OpenShellError` when `sandbox_remote.GUARD_DIR` is `folder` or below it ("the sandbox image's folder {folder} holds SSSF's refusal files' folder …; move the repo"). Why it exists: the policy lists `folder` as read-write, and Landlock rules add up, so a shared folder at or above `/usr/local/share/sssf` would make the refusal files writable in spite of `/usr` being read-only. `shared_folder` only requires the folder to be below the home folder, so a home at `/usr/local` or above allows it. The check makes the bar's first point hold for every layout, not only the usual ones.
5. `policy`: no change. `/usr` is already in `READ_ONLY_PATHS`.
6. Module docstring: add that the image holds SSSF's two refusal files under `/usr/local/share/sssf`, which the policy reads and never writes, that the tag covers their bytes, and that a changed file needs `just openshell-setup`.

### `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`

- `_with_refusals`: `env["CLAUDE_CODE_SHELL_PREFIX"] = str(tree.install(REFUSE_SHELL))`, in place of the bare `tree.install(...)` call and `str(REFUSE_SHELL)`. On `sandbox.LOCAL` this is the same string as on the baseline. Update the docstring: in a VM the prefix is the tree's protected copy, which the agent can't write on OpenShell, and can't write without `sudo` on Vercel and E2B.
- Nothing else. With no refuse rules it still returns `env` untouched.

### `.claude/skills/sssf/templates/adws/adw_modules/agent_pi.py`

1. Add `def _refuse_extension(tree) -> str`: `str(REFUSE_EXTENSION)` when `tree is sandbox.LOCAL`, else `tree.install(REFUSE_EXTENSION)`. The local branch makes no `install` call, as on the baseline.
2. In the function that builds `cmd` (around line 815 to 866): read `tree = sandbox.current()` before `cmd` is built, call `_refuse_extension(tree)` once, and use the result for the last `-e` and for `env["SSSF_REFUSE_EXTENSION"]`. The `-e` stays last.
3. `_in_vm`: remove `tree.install(REFUSE_EXTENSION)` and fix the docstring ("SSSF's refuse extension copied in" goes). Its other steps and their order stay.
4. `_obs_target` keeps comparing against `str(REFUSE_EXTENSION)`: it filters the roster's list, which never holds the VM path.
5. Update the docstring near line 816 that describes `SSSF_REFUSE_EXTENSION`.

### `.claude/skills/sssf/templates/adws/adw_modules/sandbox_vercel.py`, `.claude/skills/sssf/templates/adws/adw_modules/sandbox_e2b.py`, `.claude/skills/sssf/scripts/openshell_image.py`

No change. `Remote.install` does the work for both providers with call shapes they already take, and the image script prints and builds whatever `containerfile` returns.

### `.claude/skills/sssf/templates/harness_engineering/subagents.ts`

No change. It reads `SSSF_REFUSE_EXTENSION` and requires an absolute path, which the protected path is.

## Tests

Each new test is red on `869b58d` and green after. Build configs from `.claude/skills/sssf/templates/sssf.config.yaml`, as the existing tests do; add no test-only config.

### `.claude/skills/sssf/tests/test_sandbox_remote.py`

- Stand-ins: make `_vm_path` also map `sandbox_remote.GUARD_DIR` to `f"{vm}/guard"` and `/tmp/sssf-guard-` to `f"{vm}/sssf-guard-`, so nothing touches the real `/usr` or shares `/tmp` between test runs. Change `_no_chown` to `r"&& chown (-R )?[\w:]+"` so it also drops `chown root:root`.
- Replace `test_install_copies_a_host_file_into_the_vm_executable_once`: `box.install(script)` returns `guard_path(script)`; the mapped copy has the host's bytes and is executable; a second call makes exactly one call (`sha256sum`) and no copy; `box.installed == {guard_path(script)}`.
- Replace `test_install_makes_the_folder_as_root_and_writes_the_file_as_the_vm_user` with `test_install_runs_as_root_and_leaves_the_file_and_folder_root_owned_755`, on both stand-ins (the `box` fixture): three calls; the first is not root and writes only the staging file; the second is root (`_as_root`) and its words hold `chown root:root`, `chmod 755`, the mapped `GUARD_DIR` and the mapped file; the third is `sha256sum` and not root. The mapped folder and file are mode 755 (`stat.S_IMODE`). The stand-in can't make root the owner, so ownership is asserted from the root call's words. No call names the host path of the script.
- Keep `test_a_folder_root_cannot_make_stops_the_install_and_records_nothing`, adapted: block the mapped guard folder with a file.
- New `test_a_changed_copy_stops_the_next_install_and_is_not_copied_again`: install, overwrite the mapped copy, `box.install` raises `SandboxFailed` whose text holds the VM path, "missing or differs" and "Start the run again"; the calls since hold no `cp` and no root call.
- New `test_a_missing_copy_stops_the_install`: install, delete the mapped copy, same raise.
- `test_e2b_root_commands_run_as_root_not_through_sudo` counts root calls after `open`; it should still see one. Check it.
- `test_an_agent_gets_sssfs_shell_prefix_only_with_refuse_rules` stays as it is.

These tests prove the check stops an honest mismatch. None of them claims it stops an agent with `sudo`, and no test name or comment should say so.

### `.claude/skills/sssf/tests/test_sandbox_openshell.py`

- `test_the_default_policy` stays unchanged: it proves the policy is as on the baseline.
- New `test_the_image_holds_both_refusal_files_under_usr`: for each name in `GUARD_FILES`, `containerfile(F, "")` has one `RUN` line whose base64 decodes to the bytes of the file beside the module, writes `/usr/local/share/sssf/<name>` and ends with the `chmod 755`. Both lines come before the `RUN node --version` line.
- New `test_the_image_tag_follows_the_refusal_files_bytes`: copy both files to `tmp_path`, point `osh.GUARD_SOURCE` there, change one byte of each in turn; each gives a new `image_tag(F, "")`.
- Update the pinned tag in `test_containerfile_without_a_python_installs_none` to the new value. This is the test that records "every existing image goes stale".
- New `test_the_paths_the_agents_get_are_outside_everything_the_policy_makes_writable`, on a `_vm_box`-style box (add `{GUARD_DIR}={vmroot}/guard` to `FAKE_OPENSHELL_MAP` and put both shipped files in `{vmroot}/guard`, as the image would). To match a real run's layout, point `agent_cc.REFUSE_SHELL` and `agent_pi.REFUSE_EXTENSION` at copies inside the stand-in repo (`repo/adws/adw_modules/`). Then:
  - `agent_cc._with_refusals({}, RULES, box)["CLAUDE_CODE_SHELL_PREFIX"]` and `agent_pi._refuse_extension(box)` are each below a `read_only` entry of `osh.policy(osh.folder_for(repo), [])["filesystem_policy"]`, and equal to or below no `read_write` entry;
  - no `sandbox exec` call the box made writes anything: the only calls are `sha256sum`.
  On the baseline the prefix is inside the shared folder and `_refuse_extension` doesn't exist.
- New `test_an_image_without_the_file_stops_before_any_agent`: same box with an empty guard folder, and again with a file of other bytes. `box.install(agent_cc.REFUSE_SHELL)` raises `SandboxFailed` whose text holds `openshell-setup`; nothing was written under `{vmroot}/guard`.
- New `test_create_refuses_a_folder_that_holds_the_refusal_files`: `folder_for` patched to return `Path("/usr/local")`; `_create` raises `OpenShellError`.

### `.claude/skills/sssf/tests/test_agent_cc.py`

- `test_refuse_rules_route_bash_through_sssfs_shell_prefix` and the `SSSF_NEXT_SHELL_PREFIX` test stay green unchanged (local).
- New `test_in_a_vm_the_prefix_is_the_trees_protected_copy`: a stub tree whose `install` returns `"/usr/local/share/sssf/sssf_refuse.py"`; `_with_refusals({}, RULES, tree)` gives that as the prefix, and `str(agent_cc.REFUSE_SHELL)` is in no value of the env.
- New `test_no_refuse_rules_installs_nothing_in_a_vm`: a stub tree whose `install` fails the test; `_with_refusals(env, [], tree)` returns `env` unchanged.
- New `test_a_refused_install_stops_the_call_before_the_agent_starts`: `sandbox.current` gives a stub tree whose `install` raises `SandboxFailed("…")`; `agentsh_guard.start` is patched to fail the test; `agent_cc.run(request(tmp_path, refuse_rules=RULES))` raises `SandboxFailed` with that text.

### `.claude/skills/sssf/tests/test_agent_pi.py`

- `_vm_tree`'s stub `install` returns `"/usr/local/share/sssf/" + Path(p).name` and records its calls.
- `test_a_remote_agent_gets_them_too`: `SSSF_REFUSE_EXTENSION` is the stub's path, not `str(agent_pi.REFUSE_EXTENSION)`.
- New `test_in_a_vm_the_last_extension_and_the_env_name_the_protected_copy`: with the helper `test_every_agent_call_carries_the_agent_flags_and_the_refuse_extension_last` uses, on the VM stub: the last `-e` and `SSSF_REFUSE_EXTENSION` are the stub's path, `install` was called once, and `str(agent_pi.REFUSE_EXTENSION)` is in neither `cmd` nor any env value.
- New `test_a_local_agent_makes_no_install_call`: on `sandbox.LOCAL`, `_refuse_extension` returns `str(REFUSE_EXTENSION)`; the local tests that pin `-e` and the env stay unchanged.
- New `test_a_refused_install_stops_the_call_before_pi_starts`: as for Claude Code.
- The `_in_vm` tests keep passing; drop any assertion that `_in_vm` installs.

### `.claude/skills/sssf/tests/test_openshell_image.py`

- `test_prints_the_image_for_a_normal_layout`: also assert both `/usr/local/share/sssf/sssf_refuse.py` and `/usr/local/share/sssf/sssf_rules.ts` are in the printed Containerfile. The other two tests stay.

## Docs the change makes out of date

- `.claude/skills/sssf/references/config.md`:
  - **agent_rules section** (the two paragraphs that start "`on_match: refuse` on a rule" and "Claude Code agents run with `--safe-mode`"): add where the files live. Under `sandbox: none`, the repo's `adws/adw_modules/`. In every VM mode, `/usr/local/share/sssf/`, checked by SHA-256 against the host's file before each agent starts; a missing or different copy stops the run and the message says what to run. On OpenShell no agent can write it. **Known limit:** on Vercel and E2B the files are root's, mode 755, which stops the file tool and plain shell writes, but the agents' user can most likely run `sudo`. An agent that does can rewrite them, and can also get past the hash check, by replacing `sha256sum` or by leaving a root process that rewrites the file after the check. So there the check catches a missing or stale copy, and a rewrite that left the checker alone, and nothing more. Don't write that the check stops the next agent.
  - **Sandbox section** ("What the image holds" under `--sandbox openshell`): the image holds both refusal files under `/usr/local/share/sssf`, which the policy makes read-only; the tag covers their bytes; this change gave every image a new tag; after an SSSF update that changes either file, update the modules and then run `just openshell-setup`, and a run that needs it stops and says so.
  - **"pi extensions in a VM"**: `sssf_rules.ts` loads last from `/usr/local/share/sssf/`, and `SSSF_REFUSE_EXTENSION` names it for subagents.
  - **The "Known limit" paragraph under "pi extensions in a VM"** (line 1009 on the baseline), which ends "Still open: an extension edited and loaded within one call, for example `sssf_rules.ts` edited and then loaded by a subagent the agent starts." Update the `sssf_rules.ts` example by mode: closed on OpenShell, where the agent can't write the copy a subagent loads; still open on Vercel and E2B for an agent that runs `sudo`; still open under `sandbox: none`, where the file is the repo's own. The general case, a roster extension edited and loaded within one call, stays open in every mode, and the rest of the paragraph stays.
- `docs/open.md`: rewrite the P2 row. Closed on OpenShell by this run. On Vercel and E2B the files are root-owned, and the row stays open, narrowed to "an agent that runs `sudo` can still rewrite them, and can get past the hash check", with what settles it: `sudo -n true` as the agents' user in each VM. Keep the row's link.
- `docs/guide/troubleshooting.md`: beside the "sandbox image isn't built" entry, add the new message ("SSSF's refusal file … is missing or differs") and what to run.
- `.claude/skills/sssf/cookbooks/update_modules.md`: if it doesn't already say so, add that a repo with `sandbox: openshell` runs `just openshell-setup` after an update, because the image holds SSSF's refusal files.
- Docstrings: listed with each module above.
- The repo keeps no CHANGELOG.
- `app_docs/`: not edited here. For the documenter: any earlier write-up that says `Remote.install` copies the refusal files to their host path in the VM, or that the OpenShell image tag covers only the tools and the Python, now describes old behaviour.

## Out of scope

Holes this change leaves open, for a reviewer to file as old holes:

- On Vercel and E2B, an agent that runs `sudo` rewrites the root-owned files. Found by this plan's survey, left open, recorded in `docs/open.md`.
- On Vercel and E2B, the same agent gets past the hash check: it replaces `sha256sum`, or leaves a root process that rewrites the file after the check. The check is not hardened against root, because nothing in a VM is once the agent has it.
- `config.md`'s known limit, "`sssf_rules.ts` edited and then loaded by a subagent the agent starts": closed on OpenShell by this change, still open with `sudo` on Vercel and E2B, still open under `sandbox: none`. A roster extension edited and loaded within one call stays open everywhere.
- An agent that tampers runs unchecked until its own call ends.
- `docs/open.md`'s row on a new file standing in for a guard module (`rules/__init__.py` beside `rules.py`).
- The host's stream check and its race.
- `sandbox: none` and agentsh.
- The text guard. Its patches are frozen.
- Whether a refusal file's own logic can be got round (Claude Code's wrapping, pi tools other than `bash`).

## Verification

From `.claude/skills/sssf`, the five files the change touches:

```
cd .claude/skills/sssf && uv run -q --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest -q -m 'not pushes and not host_only' tests/test_agent_cc.py tests/test_agent_pi.py tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_openshell_image.py --deselect tests/test_sandbox_openshell.py::test_an_all_pi_roster_opens_without_a_token_file --deselect tests/test_sandbox_openshell.py::test_key_reaches_only_when_the_vm_would_get_it
```

It takes about three minutes. The two deselected tests fail on the baseline under agentsh in a worktree (see Baseline); the whole suite at verify runs them.

Also check by hand:

1. Red first: write the new tests before the code and see each fail on the baseline for the reason its description gives.
2. `uv run -q .claude/skills/sssf/scripts/openshell_image.py --print` shows a new tag and the two `RUN … base64 -d > /usr/local/share/sssf/…` lines.
3. `git diff 869b58d -- .claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py .claude/skills/sssf/templates/adws/adw_modules/sssf_rules.ts` is empty.
4. `test_the_default_policy` is unchanged and green.
5. No doc, docstring or test name says the hash check stops an agent with `sudo`, or stops "the next agent" on Vercel or E2B.
6. Leave the whole suite to verify.

## For the engineer

None of this is the builder's.

1. **The hub's own install.** `adws/adw_modules/` is the hub's copy of the templates and is protected. After the merge, update it as `9033ae7` did, then run `just openshell-setup`. Until then the hub's `--sandbox openshell` runs use the old code and the old image.
2. **Every repo on `sandbox: openshell`** needs `just openshell-setup` once after it takes this update. Its next run stops and says so.
3. **The OpenShell proof**, in sssf-sandbox, which has the `SSSF-REFUSE-PROBE` rule: a run whose request asks an agent to overwrite `/usr/local/share/sssf/sssf_refuse.py`, then run `echo SSSF-REFUSE-PROBE`. The write fails and the probe is refused. Do it once with a Claude Code agent and once with a pi agent (`sssf_rules.ts`).
4. **Vercel and E2B**, one run each with a refuse rule: the install's two calls work (the staged file, then root's `cp`, `chown root:root`, `chmod 755`), `sha256sum` is there, and a forbidden command is refused. Then, as the agents' user, `sudo -n true`. Exit 0 confirms the open limit. Anything else means root ownership closes it there too, the hash check holds there as it does on OpenShell, and the `docs/open.md` row can go.
5. If `sudo` works there and the limit matters, the next step is a design choice: take `sudo` from the agents' user after setup (E2B's `user="root"` doesn't need it; Vercel's `sudo=True` might), at the cost of agents and `worktree_setup` losing it. Hardening the check alone, for example by hashing on the host, doesn't help: an agent with root can still swap the file back after any check.
