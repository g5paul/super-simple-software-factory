# arm64 pins: SSSF picks the agentsh build, the agy build and the image's node by `uname -m`

Step 4 of `docs/designs/hub-on-mac.md`. The hub now also runs in a Lima VM on the engineer's Mac: Ubuntu 24.04 on arm64, where `uname -m` prints `aarch64`. Three things in SSSF assume x86-64 today, and on arm64 each one refuses or breaks. This run makes each of them choose by the machine, and leaves every x86-64 value as it is. The branch starts at main. Review against main.

Read first:
- `docs/designs/hub-on-mac.md`: "The plan", "The pins today", "The arm64 agentsh build" and "OpenShell in the VM"
- `PINNED_SHA256`, `render_config` and `check_machine` in `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`
- `AGY_VERSION`, `AGY_SHA256`, `AGY_URL`, `AGY_MEMBER` and `binary_path` in `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`, their use in `agent_agy.py`, and `.claude/skills/sssf/scripts/agy_install.py`
- `NODE` and the Dockerfile that `sandbox_openshell.py` renders
- the `docs/open.md` row that starts "**OpenShell image.**"

The engineer's goal is SSSF running on the Mac soon. Keep the change to the three items below. Don't add a new mechanism. Any smaller harm the review finds goes to `docs/open.md`.

## The values

| What | x86-64 (on main, unchanged) | arm64 (new) |
|---|---|---|
| agentsh build `f04de696` on `export/ae304995`, sha256 of `/usr/bin/agentsh` | `4a47b236eb7b02558c081bd9222657d8a8c7bea57518198ec924ce64ccc3ab00` | `e678f0fa3deb00bd2583a0242b7d64e0f5c35daeabc74a1dc0933257249568dd` (built three times in the VM with the same bytes, `0.20.6-dev.fork+f04de696`) |
| agy 1.5.28 URL | `https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-x64/cli_linux_x64.tar.gz` | `https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-arm/cli_linux_arm64.tar.gz` |
| agy 1.5.28 binary's sha256 (the tarball's one member, `antigravity`) | `ac7c7ffdd49aad6a38cf7c71177782c29d2e8d6d7c7508951ba8674cca3dfb16` | `3939d744421f1dc2a201064330fc7b861d1647ea0ba6b76a8cb5641171b70932` |
| node `24.11.1` in the OpenShell image | `node-v24.11.1-linux-x64.tar.xz` | `node-v24.11.1-linux-arm64.tar.xz` |

The hub session took the agy arm64 hash on 2026-12-15 from Google's tarball: one member, `antigravity`, an AArch64 ELF (machine `0xb7`), 307,516,416 bytes. Hashing the x86-64 tarball's member the same way gives the pin on main, so the two are the same kind of hash. The agy version stays 1.5.28 (the engineer, 2026-12-14): a version bump would mean checking agy's ACP behaviour again.

## The change

**1. agentsh.** The pin `check_machine` compares `/usr/bin/agentsh` against, and the one `render_config` writes into the server config's last line, is the x86-64 value on x86-64 and the arm64 value on arm64. Each check reads the machine when it runs, as `PINNED_SHA256` is read at call time today.

**2. agy.** `agy_install.py` downloads the URL for this machine and checks the binary against this machine's sha256. `agent_agy.py`'s installed-binary check uses the same sha256. The version, the member name and the binary's install path stay as they are. `AGY_VERSION`, `AGY_SHA256`, `AGY_URL` and `AGY_MEMBER` still move together in one guard run when the version changes; say so where the comment says it today.

**3. The OpenShell image.** The Dockerfile `sandbox_openshell.py` renders downloads node's `linux-arm64` build on an arm64 host and `linux-x64` on x86-64. The sandbox VM runs on the host's own CPU under KVM, so the host's machine is the image's. `e2b_template.py` stays as it is: E2B's VMs are x86-64.

**On any other machine,** each of the three refuses with a message that names the machine and the ones SSSF supports. It never falls back to the x86-64 value.

**Which names count.** Linux prints `x86_64` and `aarch64`. macOS prints `arm64` for its own `uname -m`, and OpenShell on macOS (step 2 of the plan) may build images there, so the image's node also takes `arm64`. The agentsh and agy pins are Linux only: there, `arm64` isn't needed.

**Docs.** `references/config.md`'s agentsh and agy install lines and the OpenShell image lines say the choice is by machine, and give both values. In `docs/designs/hub-on-mac.md`, mark step 4 done with the run's id. In `docs/open.md`, close the "**OpenShell image.**" row.

Keep every other guard module byte for byte as on main.

## What must not change on x86-64

The PC runs agentsh with today's pin, and its installed `/etc/agentsh/sssf.yaml` ends with today's pin line. On x86-64:
- `render_config` gives the same bytes as on main for the same input, so `check_machine` passes on the PC with no reinstall.
- The Dockerfile text is the same bytes as on main, so a cached image on the PC stays good.
- `agy_install.py` downloads the same URL and checks the same sha256.

## Tests

- **Fake the machine.** Tests choose arm64 or x86-64 by patching how the code reads the machine (for example `platform.machine`), never by needing real arm64. Every test of the arm64 values runs on the PC.
- **No test downloads agy or node, or runs either.**
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.

## The bar

**Red on main and green after:**
- On `aarch64`, `check_machine` accepts a binary whose sha256 is the arm64 agentsh value, and `render_config`'s last line names it.
- On `aarch64`, `check_machine` refuses a binary whose sha256 is the x86-64 agentsh value.
- On `aarch64`, `agy_install.py` asks for the arm64 URL and refuses a binary whose sha256 isn't the arm64 agy value.
- On `aarch64`, and on `arm64`, the rendered Dockerfile downloads `node-v24.11.1-linux-arm64.tar.xz`.
- On a machine such as `riscv64`, each of the three refuses with a message that names it.

**Unchanged:**
- On `x86_64`, `render_config` and the rendered Dockerfile are byte for byte main's, and `agy_install.py` asks for main's URL and checks main's sha256.
- On `x86_64`, `check_machine` refuses a binary whose sha256 is the arm64 agentsh value.
