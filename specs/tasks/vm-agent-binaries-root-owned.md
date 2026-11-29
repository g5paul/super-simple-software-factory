# Start the VM's agents from root-owned binaries only

Run it with `--worktree --base 869b58d`, on the hub's own config, from the branch `guard/refuse-files-r3`. That branch is guard run df1cf51c's branch (`sssf/df1cf51c`, head fb7c3ce), which holds runs 2455ee08 and df1cf51c, neither merged. This run builds on both, and all three merge together, so each repo rebuilds its OpenShell image once. The baseline is `main` at 869b58d, before any of them, so the review judges the three changes at once. The code is in `.claude/skills/sssf/templates/adws/adw_modules/`: `sandbox_remote.py` (`Remote.start`, `Remote.install`, `launcher`, `GUARD_PYTHONS`), `sandbox_openshell.py` (`containerfile`), `agent_cc.py`, `agent_pi.py`, and `.claude/skills/sssf/scripts/e2b_template.py`. The specs of the two earlier runs are `specs/2455ee08_refusal-files-out-of-reach_v2.md` and `specs/df1cf51c_*.md`. Start from the later one and check it against the code.

This comes from the bypass-reviewer's report on df1cf51c, 2026-11-28. It found no bypass, but three gaps the two runs leave around the files they protect.

## What's wrong

1. **The VM's agents are found through `PATH` (Medium, sharpest on E2B).** `Remote.start` reduces an absolute `argv[0]` to its bare name, so the VM's shell picks `claude` or `pi` from `PATH`. If a provider runs commands under `bash -l` (E2B likely does, unverified), Debian's `.profile` puts `~/.local/bin` first, so a `claude` an agent planted there runs in place of the root-owned one. Claude Code's own updater can also put one there. Nothing at run time checks that the E2B template was rebuilt with df1cf51c's root-owned install, so an old template still runs `claude` from the agent's home.
2. **Node's tarball leaves `/usr/local`'s folders owned by uid 1001 (Low).** The Containerfile and the E2B template unpack Node with `tar -xJ -C /usr/local --strip-components=1` as root, which keeps the tarball's owners. The local OpenShell image has `/usr/local/{bin,lib,share,include}` and `/usr/local/lib/node_modules` owned by 1001 (checked 2026-11-28 on image c87bb09f3fc4). Those folders hold the guard folder's parent (`/usr/local/share/sssf`), the launcher's fallback Python (`/usr/local/bin/python3`), `claude`, `pi`, and Python's system site folders. OpenShell is safe: its user is uid 1000 and the policy keeps `/usr` read-only. On E2B the default user's uid isn't verified, and if it's 1001 the user can write every one of them without `sudo`. df1cf51c's template check tests only the final `claude` file's owner, not the folders above it.
3. **pi's `shellCommandPrefix` is undocumented (Medium, old).** pi 1.5.0 prepends `settings.shellCommandPrefix` to every bash command inside the tool's `execute` (`dist/core/tools/bash.js:173`, wired at `agent-session.js:2983-2992`), after SSSF's `tool_call` handler has judged `input.command` alone. In a VM, pi's agent dir is the user's own `~/.pi/agent`, so one agent can write that setting and every later pi agent runs it unchecked. `references/config.md` lists the `npmCommand` route through the same file (line 870) and not this one.

## The change

1. **Start each agent by an absolute, root-owned path in every VM mode.** `Remote.start` runs `claude` and `pi` by a fixed path in the VM, not a bare name found through `PATH`. The spec says which paths, for each provider, and where they come from (the image, the template). Before the first agent starts, the VM's install step checks that each binary SSSF will start resolves to a root-owned file, and that root owns every folder from it up to `/`. A check that fails stops the run with a message saying what to rebuild (`just openshell-setup`, the E2B template). The same check covers the launcher's Python and the guard folder. `sandbox: none` is unchanged.
2. **Unpack Node owned by root.** The Containerfile and the E2B template unpack it with `tar --no-same-owner` (or `chown -R root:root` after), so `/usr/local` and everything under it that SSSF relies on is root's. The template's build check, and the run-time check in (1), test the folders, not only the final file.
3. **Write down `shellCommandPrefix`.** `references/config.md` lists it next to `npmCommand` as a known limit for pi agents in a VM, with the line numbers above, and says the agent dir is writable there. `docs/open.md` gets one row: give pi agents in a VM a settings file only root writes, which would close both routes. That row is the fix, not this run's work.
4. **Docs.** `references/config.md` and `docs/open.md` say what the three runs close in each VM mode, and what's still open. The image changes once for all three runs, and the docs say the engineer runs `just openshell-setup` once per repo after the update.

## The bar

- **Red on the branch's head (fb7c3ce), green after,** through stand-ins as the earlier runs' tests build them:
  - A `claude` and a `pi` placed earlier on the VM's `PATH`, in a user-owned folder, are never the ones `Remote.start` runs.
  - A VM stand-in whose `claude`, launcher Python or guard folder sits under a folder the VM's user owns stops the run before any agent starts, with the rebuild message.
  - The Containerfile and the E2B template unpack Node with root as owner, and the template's check tests each folder above `claude`.
- **The earlier runs' bars still hold.** Their tests pass. A missing or mismatched refusal file or launcher stops the run before any agent starts.
- **A real run is unchanged.** With no refuse rules, the agents run as on 869b58d, apart from being started by absolute path. With refuse rules, a forbidden command is refused (exit 126) and an allowed one runs, for Claude Code and pi.
- **Nothing an agent may do changes,** apart from what this closes. The agents' prompts and rules are as on 869b58d.
- **Every existing test passes on the host.**

## Running the tests

The planner and the builder run under agentsh on the host, so they can't start a VM or run podman. Use stand-ins for the VM. Run only the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify.

## For the engineer

After the merge:
- In a real OpenShell VM in sssf-sandbox, which has the `SSSF-REFUSE-PROBE` rule: `stat -c '%U %n'` on `/usr/local` and the folders under it shows root, and the probe from df1cf51c's brief (an agent's `usercustomize.py`, then `echo SSSF-REFUSE-PROBE`) is refused.
- On Vercel and E2B, one run each with a refuse rule: the VM has `python3` at one of the launcher's fixed paths, the agents start from root-owned paths, a forbidden command is refused, and `sudo -n true` as the agents' user settles `docs/open.md`'s `sudo` row for that provider.

## Out of scope

- `sudo` on Vercel and E2B. It stays a known limit.
- A root-owned pi settings file in a VM. (3) records it as open.
- Login-shell startup files beyond the agents' binaries (`LD_PRELOAD` in `~/.profile`, Claude Code's `bash -l` shell snapshot). They stay listed as open.
- The host's stream check and its race.
- `sandbox: none` and agentsh.
- The text guard. Its patches are frozen.
