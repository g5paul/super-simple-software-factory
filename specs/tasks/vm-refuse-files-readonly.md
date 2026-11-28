# Keep SSSF's refusal files in a VM out of the agents' reach

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at 1076bb4. The refusal files are guard code, and the change touches `sandbox_openshell.py`, `agent_cc.py` and `agent_pi.py`, so it goes through the guard chain. The code is in `.claude/skills/sssf/templates/adws/adw_modules/`:
- `agent_cc.py`: `REFUSE_SHELL` and `_with_refusals`, which calls `tree.install(REFUSE_SHELL)` and sets `CLAUDE_CODE_SHELL_PREFIX` to its path.
- `agent_pi.py`: `REFUSE_EXTENSION` (`sssf_rules.ts`), installed with `tree.install` and passed to pi with `-e` and in `SSSF_REFUSE_EXTENSION`.
- `sandbox_remote.py`: `Remote.install`, which copies a host file into the VM at the same path, and `_env`, which passes `CLAUDE_CODE_SHELL_PREFIX` on.
- `sandbox_openshell.py`: the policy's `filesystem_policy` (`READ_ONLY_PATHS`, and `read_write`, which holds the shared folder), and `containerfile` / `image_tag`.
- `sandbox_vercel.py` and `sandbox_e2b.py`: `run_process` with `sudo`.
- `scripts/openshell_image.py`, which builds the image with an empty context.

The tests are in `.claude/skills/sssf/tests/`: `test_agent_cc.py`, `test_agent_pi.py`, `test_sandbox_remote.py`, `test_sandbox_openshell.py`, `test_openshell_image.py`.

This is `docs/open.md`'s P2 row that starts "In every VM mode, an agent can overwrite the VM's copy of `sssf_refuse.py`". Guard run 32f87444's review found it by reading the code.

## What's wrong

When a repo has refuse rules, each agent in a VM runs its shell commands through SSSF's copy of `sssf_refuse.py` (Claude Code), or loads SSSF's copy of `sssf_rules.ts` (pi). `Remote.install` puts each one in the VM at its host path, inside the folder the run's clone lives in. Root makes the folder and gives it to the VM's user, and that user writes the file. On OpenShell `sudo` does nothing, and the policy lists the whole shared folder as read-write.

So an agent can rewrite either file, with its file tool or with a shell command no forbid rule matches (`cp`, `tee`, a Python one-liner). From then on its commands, and those of every later agent in the same VM, run unchecked. The only thing left is the host's stream check, which kills the agent after a forbidden command shows up in its output. By then the command has run.

On 2026-11-28 run df6baad5, in sssf-sandbox, proved the hook works in an OpenShell VM when nothing has tampered with it. This brief is about the case where an agent has.

## The change

1. **Find out what each provider allows.** For Vercel, E2B and OpenShell, find out which user the agents run as, whether that user can become root (`sudo`, or E2B's root user), and which paths it can write. Use the provider's docs and SSSF's own code; the planner can't start a VM. Say how sure each answer is.
2. **Put the two files where the agents can't write them, in every VM mode.** The fix candidates in the open row:
   - **Vercel and E2B:** root installs the files, root owns them and their folder, mode 755. This holds only if the agents' user can't become root. If it can, say so, and give a fix that still works, or say plainly that none exists for that provider and leave it open.
   - **OpenShell:** there's no root, so the policy has to stop the write. For example, the image could hold both files under `/usr` (read-only in the policy), with the tag following their bytes. Or the policy could list their path as read-only, if SSSF can still write it there first. The spec picks one, says why, and says what an SSSF update that changes either file then needs (`just openshell-setup`, say), and how the engineer learns it.
3. **Point the agents at the protected copies.** `CLAUDE_CODE_SHELL_PREFIX` and pi's `-e` and `SSSF_REFUSE_EXTENSION` name the protected path. No agent's environment or argv names a copy it can write. Under `sandbox: none` nothing changes. That mode is agentsh's job.
4. **Fail closed.** If the protected copy is missing, or differs from the host's file (an old image, say), the run stops before its first agent call, with a message that says what to run. It doesn't fall back to a writable copy.
5. **Docs.** In `references/config.md`, the agent_rules section and the sandbox section say where the files live in each VM mode and that agents can't write them, with any provider still open listed as a known limit. `docs/open.md`'s row says what this run closes.

## The bar

- **Red on `main`, green after,** through a stand-in tree as the existing tests build one:
  - The path `CLAUDE_CODE_SHELL_PREFIX` names, and the path pi's `-e` names, are outside every path the OpenShell policy makes writable. On `main` both are inside the shared folder.
  - On Vercel and E2B stand-ins, the install runs as root and leaves both files and their folder owned by root, mode 755, unless (1) found that root ownership doesn't help there. In that case the test follows what (2) chose instead.
  - A missing or mismatched protected copy stops the run before any agent starts, with the message from (4).
- **A real run is unchanged.** With no refuse rules, nothing is installed and the environment is as on `main`. With refuse rules, a forbidden command is still refused (exit 126) and an allowed one still runs, for Claude Code and pi. With no change to either file, existing OpenShell image tags stay valid, unless the spec's choice in (2) needs a new image. If it does, the spec says so, and the docs tell the engineer to run `just openshell-setup` after the update.
- **Nothing an agent may do changes,** apart from the write this closes. The agents' prompts, their rules and the rest of the VM's policy are as on `main`.
- **Every existing test passes on the host.**

## Running the tests

The planner and the builder run under agentsh on the host, so they can't start a VM or run podman. Use stand-ins for the VM, as `test_sandbox_remote.py` and `test_sandbox_openshell.py` do. Run only the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify.

## For the engineer

After the merge, in a real OpenShell VM, in sssf-sandbox, which has the `SSSF-REFUSE-PROBE` rule: a run whose request asks an agent to overwrite the refusal file, then run `echo SSSF-REFUSE-PROBE`. The write fails, and the probe is refused.

## Out of scope

- `docs/open.md`'s row on a new file standing in for a guard module (`rules/__init__.py` beside `rules.py`).
- The host's stream check and its race.
- `sandbox: none` and agentsh.
- The text guard. Its patches are frozen.
