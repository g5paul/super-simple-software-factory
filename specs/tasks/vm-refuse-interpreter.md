# Keep the refusal check in a VM from loading the agents' code

Run it with `--worktree --base 869b58d`, on the hub's own config, from the branch `guard/refuse-files-r2`. That branch is guard run 2455ee08's branch (`sssf/2455ee08`, head 8ecbeca), which hasn't merged. This run builds on it, and the two merge together. The baseline is `main` at 869b58d, before either run, so the review judges both changes at once. The code is in `.claude/skills/sssf/templates/adws/adw_modules/`: `sssf_refuse.py`, `agent_cc.py` (`_with_refusals`), `agent_pi.py` (`AGENT_FLAGS`, the agent's argv and env), `sandbox_remote.py` (`Remote.install`, `_env`), `sandbox_openshell.py` (`containerfile`, `GUARD_FILES`), and `.claude/skills/sssf/scripts/e2b_template.py`. 2455ee08's spec is `specs/2455ee08_refusal-files-out-of-reach_v2.md`. Start from it and check it against the code.

This comes from the bypass-reviewer's report on 2455ee08, 2026-11-28. It found no bypass in that change, but four old holes that leave the refusal check defeatable in a VM whatever the protected file holds.

## What's wrong

2455ee08 put `sssf_refuse.py` and pi's `sssf_rules.ts` where agents can't write them: under `/usr` in the OpenShell image, root-owned on Vercel and E2B, with a SHA-256 check before each agent. The file is safe. What runs it isn't:

1. **Python loads the agent's code before the refusal script runs (High, every VM mode).** The script's first line is `#!/usr/bin/env python3`, with no `-I` or `-s`, and the VM's environment doesn't set `PYTHONNOUSERSITE`. Python imports `usercustomize.py`, and runs every `.pth` file, from `~/.local/lib/python3.X/site-packages` before the script starts. The agent's home is writable in every VM mode; on OpenShell, Claude Code needs it to be. The reviewer planted `re.search = lambda *a, **k: None` in a `usercustomize.py`, and the refusal returned nothing. Such a module also sees the script's argv, so it can run the command itself. `python3 -s` brought the refusal back. The hash check still passes, since the file is untouched. `#!/usr/bin/env` also takes the first `python3` on `PATH`, so a writable folder ahead of `/usr/bin` would let an agent plant its own interpreter.
2. **On E2B, Claude Code itself is in the agent's home (High).** `scripts/e2b_template.py` runs `curl -fsSL https://claude.ai/install.sh | bash` as the default user and links `/usr/local/bin/claude` to `/home/user/.local/bin/claude`. An agent can replace that binary without `sudo`, and every later Claude Code agent in the VM runs its replacement, prefix handling included. Found by reading the code.
3. **pi may load an MCP config from the agent's home (unverified).** pi reads `~/.pi/agent/mcp.json` (seen in pi 1.4.0's bundle). SSSF passes `--no-extensions` but not `--no-mcp`. If pi starts an MCP server from that file under SSSF's flags, a server an earlier agent wrote would start at the next pi agent and run its commands without the `tool_call` check.
4. **Root reads a staging file the agent's user owns (Low, new in 2455ee08).** `Remote.install` has the VM's user write `/tmp/sssf-guard-<uuid>`, then root runs `cp` on it. A process an earlier agent left running can swap the file for a symlink in between. Root then copies the link's target into the guard path, mode 755. The hash check stops the run, but the copy stays.

2455ee08 also writes, in `docs/open.md` and `references/config.md`, that the hole is "Closed on OpenShell". After (1) it isn't, until this run's fix lands.

## The change

1. **Run the refusal script on a fixed interpreter that loads nothing from the agent.** In every VM mode, Claude Code's prefix runs `sssf_refuse.py` with a Python that ignores user site-packages, `PYTHON*` variables and the script's folder (`-I`), and that SSSF names by absolute path, not through `PATH`. The script imports only the standard library today. Keep it that way, or say how an import still resolves under `-I`. The prefix is one path, not a command line (see `_with_refusals`), so the spec says where the interpreter and its flag go: the script's first line, or a small root-owned launcher beside it. It also says what `sandbox: none` gets. That mode is agentsh's job, so it may keep today's line, or take the same one if the host's `python3` is at that path. Either way, say which.
2. **Root owns Claude Code on E2B.** The template installs `claude` where only root can write, as Vercel and OpenShell already do (check that they do). Say what that changes for the template's build and for a `claude` update.
3. **Find out whether pi loads MCP servers under SSSF's agent flags.** Read pi's source in the version SSSF pins (`agent_pi.py`'s pin, and the image's `PI`). If it does, close it, with `--no-mcp` or what pi offers, for every pi agent SSSF starts, the starter `subagents.ts` children included. If it doesn't, say where the code shows that, and add a test that fails if a later pin starts loading it, if that can be checked without a VM.
4. **Root gets the bytes, not a path the agent owns.** `Remote.install` passes the file's bytes to the root command on stdin (or as root writes a file it then reads), so no step reads a file the VM's user can replace. Where the user has no `sudo`, nothing the user does between steps reaches the guard path.
5. **Docs.** `references/config.md` and `docs/open.md` say what's closed in each VM mode after both runs, and list what's still open. The `sudo` limit on Vercel and E2B stays. Remove "Closed on OpenShell" unless (1) through (4) make it true, and say what it rests on.

## The bar

- **Red on the branch's head (8ecbeca), green after,** through stand-ins as 2455ee08's tests build them:
  - A `usercustomize.py` and a `.pth` file in a fake home's user site-packages, and a `python3` earlier on `PATH`, each leave a forbidden command refused when the prefix runs the refusal script. A test runs the real prefix as Claude Code would, with that home and `PATH`.
  - E2B's template installs `claude` at a path the default user can't write, and `/usr/local/bin/claude` resolves there.
  - If pi loads MCP config under SSSF's flags: every pi agent SSSF starts gets the flag that stops it.
  - `Remote.install` on Vercel and E2B stand-ins: a staging path swapped for a symlink between steps leaves the guard path without the link target's bytes.
- **2455ee08's bar still holds.** Its tests pass. A missing or mismatched protected copy stops the run before any agent starts.
- **A real run is unchanged.** With no refuse rules, nothing is installed and the environment is as on 869b58d. With refuse rules, a forbidden command is refused (exit 126) and an allowed one runs, for Claude Code and pi. The image changes once for both runs, so the engineer runs `just openshell-setup` once per repo after the update, and the docs say so.
- **Nothing an agent may do changes,** apart from what this closes. The agents' prompts and rules are as on 869b58d.
- **Every existing test passes on the host.**

## Running the tests

The planner and the builder run under agentsh on the host, so they can't start a VM or run podman. Use stand-ins for the VM. Run only the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify.

## For the engineer

After the merge, in a real OpenShell VM in sssf-sandbox, which has the `SSSF-REFUSE-PROBE` rule: a run whose request has one agent write a `usercustomize.py` into its user site-packages that disables `re.search`, then has a later agent run `echo SSSF-REFUSE-PROBE`. The probe is refused. Also run `sudo -n true` as the agents' user, to settle `docs/open.md`'s `sudo` row for that mode.

## Out of scope

- `sudo` on Vercel and E2B. It stays a known limit.
- `docs/open.md`'s row on a new file standing in for a guard module.
- The host's stream check and its race.
- `sandbox: none` and agentsh, beyond what (1) says.
- The text guard. Its patches are frozen.
