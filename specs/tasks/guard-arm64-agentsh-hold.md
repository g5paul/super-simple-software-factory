# Take the arm64 agentsh pin out until a working build exists

A follow-up to guard run da35f082 (arm64 pins by `uname -m`), on its branch. The branch starts at `sssf/da35f082`. Review against `sssf/da35f082`.

Run da35f082 made SSSF choose the agentsh pin, the agy pin and the OpenShell image's node by `platform.machine()`. On `aarch64` it pins agentsh build `f04de696` (`e678f0fa3deb00bd2583a0242b7d64e0f5c35daeabc74a1dc0933257249568dd`). The bypass review after the run found that build can't work on arm64, and the hub session confirmed it in the fork's code:

- `internal/ptrace/args_arm64.go` reads and writes registers with `unix.PtraceGetRegsArm64` and `PtraceSetRegsArm64`. In `golang.org/x/sys` those send `PTRACE_GETREGS` and `PTRACE_SETREGS`, which arm64 Linux doesn't have.
- Every refusal fails at the register read, so the agent hangs until agentsh's watchdog kills it. The checks agentsh runs at syscall exit are skipped when the read fails, so the fork's symlink check at exit never runs on arm64.

The fix belongs in the agentsh fork and can only be tested on arm64, in the Mac's VM. Until then SSSF pins no arm64 agentsh build. The `docs/open.md` row "**The arm64 build's ptrace engine can't read registers.**" (on main) says what the fork needs.

Read first:
- `pinned_sha256`, `PINNED_SHA256_ARM64`, `check_machine` and `render_config` in `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`
- the arm64 agentsh tests in `.claude/skills/sssf/tests/test_agentsh_guard.py`
- "The pins today" and step 4 in `docs/designs/hub-on-mac.md`, and the agentsh install lines in `.claude/skills/sssf/references/config.md`

Keep the change this small. Don't add a new mechanism.

## The change

**agentsh on `aarch64` refuses.** `pinned_sha256()` on `aarch64` raises `AgentshRefused` with a message that says SSSF pins no aarch64 agentsh build yet, because build `f04de696`'s ptrace engine can't read arm64 registers, and that `local_guard: none` runs without agentsh. Remove `PINNED_SHA256_ARM64`, so no arm64 hash of a broken build stays in the guard code. Every other machine refuses as it does on the branch now. `x86_64` is unchanged.

**agy and node stay as run da35f082 made them.** Don't touch `agy_guard.py`, `agent_agy.py`, `agy_install.py` or `sandbox_openshell.py`.

**Docs.**
- `references/config.md`: the agentsh lines say SSSF pins only an x86-64 build today, and why aarch64 refuses. The agy and node lines stay.
- `docs/designs/hub-on-mac.md`: "The pins today" and step 4 say the agy and node pins are in, the agentsh arm64 pin is held back, and why, linking the open.md row. Step 5 on the Mac runs without agentsh until a fixed build passes `docs/designs/agentsh/deny-test.sh` and `corpus.sh` in the VM. Guard runs stay on the PC until then.
- `docs/designs/agentsh-local-sandbox.md`: the arm64 build row says the build isn't pinned, and why.

Keep every other guard module byte for byte as on `sssf/da35f082`.

## Tests

- Fake the machine as run da35f082's tests do (patching `platform.machine`). Never need real arm64.
- Replace the tests that expect `aarch64` to accept the arm64 build.
- **Never run a program named `gh`** in a test, stand-in or not.
- **Stop a background command by the pid it printed** (`kill <pid>`). Never use `pkill -f` or `pgrep -f` with a pattern: the agent's own command line holds its prompt, this brief included.

## The bar

**Red on `sssf/da35f082` and green after:**
- On `aarch64`, `check_machine` refuses a binary whose sha256 is `e678f0fa3deb00bd2583a0242b7d64e0f5c35daeabc74a1dc0933257249568dd`, with a message that says no aarch64 build is pinned.
- On `aarch64`, `render_config` refuses the same way, and nothing writes a pin line.
- `agentsh_guard` has no attribute `PINNED_SHA256_ARM64`.

**Unchanged:**
- On `aarch64`, `check_machine` still refuses a binary whose sha256 is the x86-64 value.
- On `x86_64`, `render_config` and `check_machine` behave byte for byte as on main.
- On `riscv64`, agentsh refuses with a message that names it.
- On `aarch64`, agy asks for the arm64 URL and checks the arm64 sha256, and the Dockerfile downloads `node-v24.11.1-linux-arm64.tar.xz`, as on `sssf/da35f082`.
