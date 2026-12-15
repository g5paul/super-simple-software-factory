# Design: the hub on the Mac, moved by git bundles

Status: plan, agreed with the engineer on 2026-12-14. Step 1 is built: `./sssf-bundle.sh` (which runs `tools/hub_bundle.py`), with its how-to in [moving-machines.md](../moving-machines.md). It follows the engineer's cmux routine (one folder per repo under a root, guide copies, stricter `receive`). One call covers the hub, the agentsh fork and `sssf-private`, and `receive` refuses a tree with uncommitted changes. Step 3 is done (2026-12-15): the VM, the moves and the arm64 agentsh build. Step 2b is under way: OpenShell's microVM runs in the VM, and step 4 is done (guard runs `da35f082` and `50d41528`: agy's pin and the image's node are chosen by `uname -m`, and the arm64 agentsh pin is held back because build `f04de696` can't read arm64 registers), and the SSSF run in the VM waits on step 5 ([OpenShell in the VM](#openshell-in-the-vm)). The Google roster is paused until step 5 passes ([agy-driver.md](agy-driver.md)). The steps under [The plan](#the-plan) are in order, and the open questions at the end are still open.

The engineer works on two machines: a Windows PC running WSL2 Ubuntu on x86-64, and an Apple Silicon Mac with an M5 chip. The hub runs only on the PC today. This plan lets the engineer move the hub's work between the two with git bundles and run SSSF on the Mac.

## Why bundles

The hub's local branches (`keep/*`, `guard/*`, unmerged work) aren't meant for the public `origin`, and the engineer's pushes are deliberate and manual. A bundle is one file that holds the history, so the branches move with no remote at all. The engineer's cmux setup already moves this way between the same two machines, and this plan copies its routine.

## The machines

| | PC | Mac |
|---|---|---|
| Where the hub lives | WSL2 Ubuntu, x86-64 | A Lima VM, Ubuntu 24.04 arm64 |
| agentsh | systemd service, `/usr/bin/agentsh` | The same, inside the VM |
| Guard runs (host, under agentsh) | Yes | Yes, inside the VM, after step 5 pins a working arm64 agentsh build. Until then they stay on the PC |
| Project runs (`sandbox: openshell`) | OpenShell on WSL2 | OpenShell on macOS, if the step 2 spike passes |
| Hub SDLC runs (`--sandbox openshell`) | OpenShell on WSL2 | OpenShell inside the VM, through nested virtualization |

**Why Lima.** The VM then has the PC's own setup: Ubuntu with apt, `/usr/bin/agentsh`, the `agentsh` user and service, `/etc/agentsh` and the prune timer. `agentsh_install.py` and the guard code work there unchanged. agentsh's platform table (`docs/platform-comparison.md` in its repo) rates agentsh inside a Lima VM at 100%, the same as Linux.

**Why not podman.** Podman is on the Mac, but its VM runs Fedora CoreOS. There `/usr` is read-only, so agentsh would have to move out of `/usr/bin`, which is a constant in `agentsh_guard.py` and a guard change. `podman machine reset` or `rm` deletes the VM and the hub with it. A podman container inside that VM is ruled out: in a rootless podman container every ptrace attach failed ([agentsh-local-sandbox.md](agentsh-local-sandbox.md)), and agentsh enforces through ptrace.

**Why not agentsh on macOS itself.** agentsh's native macOS mode, through Endpoint Security and Network Extension, is in alpha. Its exec checks are exec-only, signals are audit-only, and it needs Apple's approval for the entitlements. SSSF's guard code and the fork's unpublished patches are written against the Linux ptrace server, so it would be a new port.

**Nested virtualization.** Hub SDLC runs use `--sandbox openshell`, and OpenShell's microVM needs `/dev/kvm`. Inside Lima that takes nested virtualization, which Apple's Virtualization.framework offers on M3 and later with macOS 15 or later. The Mac has an M5, so the VM is made with Lima's `vmType: vz` and `nestedVirtualization: true`. Step 2b checks it works. If it fails, hub SDLC runs on the Mac go from a second hub clone on macOS instead, which breaks the one-copy rule.

**Sessions on the Mac.** The engineer runs every Claude Code session in a cmux-tui pane, on the Mac as on the PC. The hub session's pane opens a shell in the VM (`limactl shell`) and starts Claude Code there, so the VM needs its own Claude Code login and its own `~/.claude`: settings, deny rules and skills. The project sessions and the cmux session run on macOS. On the PC every session shares one machine, which is how the hub session messages them and lists them with `ListAgents`. A session in the VM may not reach one on macOS, so step 3 tests that. If it can't, the engineer relays messages, or the sessions use Remote Control.

## What moves, and how

| What | How it moves |
|---|---|
| The hub repo, every local branch | A bundle |
| The agentsh fork (`~/github/agentsh`) | A bundle. Its patches are unpublished, so the bundle also gives them a second copy |
| `sssf-private` | A bundle. It's a private repo, so its bundle never goes anywhere public |
| `CLAUDE.local.md`, `.git/sssf-private-names` | Untracked in the hub. Kept as copies in `sssf-private`, so they travel in its bundle |
| `.env` | The engineer's password manager, never a bundle |
| `sssf-install` | A fresh clone on each machine |
| `adws/adw_data` (runs, worktrees, caches; 14 GB on the PC) | Doesn't move. Each machine keeps its own run history |
| `scratch/` | Doesn't move. Its agy binary is x86-64 anyway |
| Claude's transcripts | Don't move. They're kept by folder path, so a session on the other machine starts fresh, and `CLAUDE.local.md` carries the rules |

**The daily rule,** from cmux: receive and merge when you arrive at a machine, before you change anything. Make a bundle when you leave it. Then only one machine has new work at a time.

**Names.** `sssf-hub-<UTC time>-<pc|mac>-<commit>.bundle`, and the same pattern for `agentsh-` and `sssf-private-`. The merge commit names its bundle and is the record of each move.

**Where bundles go.** One root folder per machine, and one folder under it for each repo: `hub`, `agentsh` and `private`. The root is `~/projects/sssf` on the Mac, which is `/Users/georgepaul/projects/sssf` on macOS and at the same path in the VM, and, on the PC, `/mnt/c/Users/gpaul/projects/sssf`, under the Windows home because a bundle from the Mac lands on the Windows side. The engineer copies a repo's folder between the roots. `make` also writes `moving-machines.md` and `moving-machines.html` at the root, so a machine without the repo can read the steps. Lima mounts the Mac's home folder read-only by default, so step 3 needs a writable mount of `~/projects/sssf`, checked by making a bundle from inside the VM.

`git bundle verify` passes a truncated bundle, because it doesn't read the pack. So `receive` also treats a failed fetch as a damaged copy.

**Two rules `tools/hub_bundle.py` enforces,** run as `./sssf-bundle.sh`:

- **No move during a run.** `make` refuses while an `adw_*.py` process runs or a worktree under `adws/adw_data/worktrees/` has uncommitted work. A run's worktree and its `sssf/<id>` branch stay on the machine that started it.
- **No surprise sandbox change.** `receive` fetches the bundle, prints STOP and exits 3 if it changes the `sandbox` or `local_guard` lines of the hub's `repo.yaml`, and never merges. The hub's `sandbox: none` with `local_guard: agentsh` holds on both machines.

## The plan

| # | Step | Where | Who |
|---|---|---|---|
| 1 | `./sssf-bundle.sh`, which runs `tools/hub_bundle.py` (with `tools/md_html.py`): `make`, `receive` and `list` over the hub, the agentsh fork and `sssf-private`, and its how-to ([moving-machines.md](../moving-machines.md)). **Built.** | PC | A simple-sdlc run with `--worktree --sandbox openshell` |
| 2 | OpenShell spike: one small simple-sdlc run in OpenShell on macOS, to check its image builds for arm64 | Mac | A Claude session on the Mac, from a brief written here |
| 2b | The same spike inside the Lima VM, made with nested virtualization on, to check `/dev/kvm` and OpenShell's microVM there. **Under way:** see [OpenShell in the VM](#openshell-in-the-vm) | Mac | The same session, once the VM from step 3 exists |
| 3 | Make the Lima VM with a writable mount of `~/projects/sssf` (the commands are steps Mac 1 to Mac 5 of [moving-machines.md](../moving-machines.md)) (checked by making a bundle from inside the VM), receive the hub from a bundle, check that Claude Code runs in the VM from a cmux-tui pane and whether it can message a session on macOS, and build agentsh for arm64 three times, recording its SHA-256. **Done on 2026-12-15.** The VM, the mount and the three repos came by steps Mac 1 to 8 of the guide. A bundle written in the VM showed on macOS with the same size and sha256. The hub session messages a macOS session over Remote Control. The arm64 build is under [The arm64 agentsh build](#the-arm64-agentsh-build) | Mac | The engineer and a session in the VM |
| 4 | arm64 pins: SSSF picks the agy pin and the image's node by `uname -m`. **Done** by guard runs `da35f082` and `50d41528`. The agentsh arm64 pin is held back, so `aarch64` refuses `local_guard: agentsh` | PC | Two guard runs |
| 5 | Fix the fork's arm64 ptrace engine and build it in the VM, until [deny-test.sh](agentsh/deny-test.sh) and [corpus.sh](agentsh/corpus.sh) pass there. Pin it with a guard run on the PC, install it in the VM, then run the hub's checks and one guard run. Until then the VM runs `--sandbox openshell` runs only | Mac, then PC for the pin | The agentsh session fixes the fork; the engineer runs the `sudo` lines; a session in the VM runs the rest |

Steps 1 and 2 don't depend on each other. Step 2b needs the VM from step 3. Step 4 needs step 3's SHA-256. The agentsh build links libseccomp through cgo, so it's built inside the arm64 VM rather than cross-compiled.

**The pins today** (since run `da35f082`, each chosen by `platform.machine()` at call time, and any other machine refuses). `agy_guard.py` pins agy 1.5.28 for `x86_64` (`AGY_SHA256`, `AGY_URL`) and `aarch64` (`AGY_SHA256_ARM64`, `AGY_URL_ARM64`; `agy_guard.pin()` picks), and `agentsh_guard.py` pins the agentsh build for `x86_64` only (`PINNED_SHA256`; `pinned_sha256()` refuses on `aarch64` with "SSSF pins no aarch64 agentsh build", since the arm64 pin `e678f0fa…68dd` is held back until a working build exists). The image's node is `linux-x64` on `x86_64` and `linux-arm64` on `aarch64` or `arm64` (`sandbox_openshell.node_build()`). What follows is the state before the run: agy's installer manifest has a `linux_arm64` build: on 2026-12-14 it served 1.5.30 for `linux_arm64`, `linux_amd64` and `darwin_arm64`. 1.5.28's arm64 build is still served, at the pinned URL with `linux-x64/cli_linux_x64.tar.gz` changed to `linux-arm/cli_linux_arm64.tar.gz`. So step 4 adds a 1.5.28 arm64 pin and keeps the version (the engineer, 2026-12-14). A version bump would mean checking agy's ACP behaviour again.

### The arm64 agentsh build

Built in the VM on 2026-12-15, for step 3. Held back, not pinned: its ptrace engine reads registers with `PTRACE_GETREGS`, which arm64 Linux lacks, so a denied syscall hangs the agent and the exit-time checks are skipped ([open.md](../open.md), the arm64 ptrace row). Step 5 builds a fixed one.

| Item | Value |
|---|---|
| Source | `f04de696`, the tip of `export/ae304995` in `~/github/agentsh`, taken with `git archive`. The same commit as the x86-64 pin |
| Recipe | [agentsh/build.sh](agentsh/build.sh): the PC's script for `f04de696`, with the build folder as its argument. `golang:1.25.4-bookworm` under rootless podman 4.9.3, CGO on, linked to libseccomp, `-trimpath` |
| Version | `agentsh 0.20.6-dev.fork+f04de696` |
| sha256 | `e678f0fa3deb00bd2583a0242b7d64e0f5c35daeabc74a1dc0933257249568dd`, the same in all three builds, 45,319,992 bytes each |
| Links | `libseccomp.so.2` and `libc.so.6` from `/lib/aarch64-linux-gnu` |
| Folder | `~/.local/share/agentsh-builds/unix-sockets-arm64/` in the VM, with `out1` to `out3`, the script and its log |

Its first try stopped at exit 100 in the container's `apt-get update`, before anything compiled. The same update then passed alone, and the rerun built all three. The VM reached Debian's mirror at about 80 kB/s.

### OpenShell in the VM

The state on 2026-12-15, written before the Lima VM restarts to grow it. The session that did step 3 ends at the restart, so a new session in the hub picks up here.

**Done in the VM:**

| What | State |
|---|---|
| OpenShell 0.1.7 | The arm64 tarballs from the v0.1.7 release: the CLI (`aarch64-unknown-linux-musl`), and the gateway, supervisor and VM driver (`aarch64-unknown-linux-gnu`). Each was checked against NVIDIA's `*-checksums-sha256.txt`, unpacked into `~/.local/opt/openshell/bin`, and linked from `~/.local/bin`. No root, as [config.md](../../.claude/skills/sssf/references/config.md#a-local-sandbox---sandbox-openshell) says. The PC runs the same version |
| podman | 4.9.3 from apt, rootless. It also holds `golang:1.25.4-bookworm` (838 MB) and the volumes `agentsh-gomod` and `agentsh-gocache` from the agentsh build, kept for a rebuild |
| `/dev/kvm` | The user is in the `kvm` group (`sudo usermod -aG kvm`), which holds from the restart on. The `sudo chgrp` made before it lasts only until the restart |
| Messaging | A session on macOS is reached only with Remote Control on in both sessions (`/remote-control`) |
| Not started | `just openshell-setup`: no gateway service, TLS keys, `gateway.toml` or image yet. No run |

**Memory.** Before the restart the Lima VM had 5 CPUs and 7.7 GB. A verify round runs a second OpenShell VM beside the build VM, at 4 vCPUs and 4096 MiB each (the gateway's default), so 8 GiB, more than the VM had. The base measured about 620 MB in use, Claude Code 290 MB of it. Step 5's guard runs put Claude agents on the base, a few hundred MB each. So the engineer chose 12 GB: about 4 for the base and 8 for two OpenShell VMs. 8 CPUs, so two VMs don't share 5.

**Still to do, in order:**

1. The engineer, on macOS:

   ```bash
   limactl stop sssf && limactl edit sssf --memory 12 --cpus 8 && limactl start sssf
   ```

2. The engineer, in a VM shell (`limactl shell sssf`): save the Claude token for agents in a VM. Every repo on a machine shares it, and it lasts about a year.
   1. Get a token. Take the PC's from the password manager, or make a new one: run `claude setup-token` in the VM shell. The VM has no browser, so it prints a sign-in link. Open the link in a browser on macOS and sign in with the Claude account the hub uses. If the page shows a code, paste it back into the VM shell. The command then prints a token that starts `sk-ant-oat`. Keep the token in the password manager.
   2. Save it without echoing it. Run this, paste the token at the prompt, and press Enter:

      ```bash
      mkdir -p ~/.config/sssf-sandbox && read -rs -p "Paste token, then Enter: " T && printf 'CLAUDE_CODE_OAUTH_TOKEN=%s\n' "$T" > ~/.config/sssf-sandbox/token.env && unset T && chmod 600 ~/.config/sssf-sandbox/token.env
      ```

   Check: `ls -l ~/.config/sssf-sandbox/token.env` shows `-rw-------`, and `grep -c '^CLAUDE_CODE_OAUTH_TOKEN=sk-ant-oat' ~/.config/sssf-sandbox/token.env` prints `1`. Neither prints the token.

3. The session: check that `id` lists `kvm`, that `/dev/kvm` is readable and writable, that `free -g` shows about 12 GB and `nproc` 8, and that `~/.config/sssf-sandbox/token.env` exists, without printing it. Then run `just openshell-setup` and check `openshell status`.
4. The session: one run, `just simple-sdlc "<request>" --worktree --sandbox openshell`, with the request below. Its verify rounds run the skill suite in a VM, about 25 minutes a round on the PC, so the run takes an hour or more. Watch the trace for `/dev/kvm` or microVM errors, which are what 2b checks.
5. The session reports the adw_id, status, cost, review findings and commits. It merges only on the engineer's yes, then marks 2b done here.

**The request.** The two tests fail on `main`, on the PC as well. Fixing them is a hub code change, so it goes through a run:

```text
In tools/tests/test_md_html.py, test_guide_prompts and test_guide_style fail on main. Since commit 24851509, "When you leave a machine" in docs/moving-machines.md has four numbered steps, with "Save the local files" as the new step 1, and its leaving prompt reads "Commit what is done, save the local files, then run ./sssf-bundle.sh make and tell me what to copy." The tests still expect three steps and the old prompt. Update the two tests to match the guide, and leave the guide as it is. The hub's quality checks don't run tools/tests, so run `uv run --with pytest pytest tools/tests -q -p no:cacheprovider` and make it pass.
```

**After the restart, 2026-12-15.** Steps 1 to 3 above passed: the user is in `kvm`, `/dev/kvm` is readable and writable, 11 GiB and 8 CPUs, and the token file is mode 600. `.env` is now mode 600 too; it was 664. Then three things came up:

| What | Effect | What was done |
|---|---|---|
| `.env` line `SSSF_CODEX_LIMITS=1` with the sample's trailing comment, which holds an apostrophe ("plan's") | `just` can't parse `.env`, so every recipe stops before it runs | The comment moved onto its own line in this machine's `.env`. Fixed in `.env.sample` and the skill's `templates/env.sample` on 2026-12-15, by hand on the PC. The other trailing comments parse |
| `just openshell-setup` doesn't register the gateway with the CLI | `openshell status` says "No gateway configured". On the PC the entry was made by hand in the first OpenShell test | Registered by hand: `openshell gateway add https://127.0.0.1:17670 --local --name openshell`. It now says Connected, mTLS, 0.1.7. `just openshell-setup` now does it (run 60837b09), so a new machine needs no hand step |
| The image's node is x86-64: `sandbox_openshell.py` downloads `node-v{NODE}-linux-x64.tar.xz` on every machine | The image build stops at `npm install -g @anthropic-ai/claude-code` with `/usr/local/bin/node: Syntax error: "(" unexpected`. No SSSF run can start in OpenShell on arm64 | Fixed by guard run `da35f082` (step 4): `node_build()` picks `linux-arm64` on `aarch64`. `sandbox_openshell.py` is guard code, so the run was on the PC. The Mac gets it with the next bundle and `just openshell-setup` |

**The microVM works.** With the gateway registered, `openshell sandbox create --from nvcr.io/nvidia/base/ubuntu:24.04 --no-keep` started a sandbox on nested KVM in about 3 seconds: `aarch64`, 4 vCPUs, 4 GiB, deleted after. So 2b's question, whether `/dev/kvm` and OpenShell's microVM work in the Lima VM, is answered yes. The SSSF run waits on the node fix.

**The new order:**

1. On the Mac: make the bundles, as "When you leave a machine" says.
2. On the PC: receive them. Then step 4's guard runs: `da35f082` took the agy arm64 pin and the image's node by architecture (`linux-arm64` on `aarch64`), and `50d41528` held back the arm64 agentsh pin after the bypass-reviewer found that build can't read arm64 registers. Each had the bypass-reviewer and the engineer's merge, as every guard change does. The setup's gateway registration and the sample's comment are not guard code: a simple-sdlc run, or the same session by hand for the comment.
3. Make the bundles on the PC, and receive them on the Mac.
4. On the Mac: `just openshell-setup`, then the run in step 4 of the list above. That finishes 2b. Then step 5, which starts with the agentsh fix.

**Before the PC.** The Mac's `main` has commits the PC lacks, this note among them. Make the bundles here before working on the PC, as "When you leave a machine" in [moving-machines.md](../moving-machines.md) says.

## Open questions

- **The project repos.** They live on macOS, so they need their own bundles or `origin` pushes. This plan covers only the hub and its two private companions.
- **Sessions across the VM boundary.** Settled on 2026-12-15, in step 3. `ListAgents` in the VM sees no session on macOS, because peer messaging reaches only sessions on the same machine, and macOS is another machine. With Remote Control on in both sessions, the hub session listed the cmux session on macOS, sent it a message, and got its reply. So a session that the hub session messages needs Remote Control on, and the engineer turns it on with `/remote-control`.
- **`sssf-private` on Google Drive.** The bundles cross by Google Drive. If Drive syncs the whole root, the private records go there too. The engineer decides whether `private/` stays in the synced root or moves by USB with `--dir`.
