# Take the arm64 agentsh pin out until a working build exists

## Request

Guard run da35f082 made SSSF choose the agentsh pin by `platform.machine()`, and on `aarch64` it pins agentsh build `f04de696` (sha256 `e678f0fa3deb00bd2583a0242b7d64e0f5c35daeabc74a1dc0933257249568dd`). That build can't work on arm64: its ptrace engine reads registers with `PTRACE_GETREGS`, which arm64 Linux doesn't have. Every refusal hangs the agent until the watchdog kills it, and the checks agentsh runs at syscall exit are skipped, so the fork's symlink check never runs there.

This change takes the arm64 agentsh pin out. On `aarch64`, `pinned_sha256()` refuses, as it does on an unknown machine, with its own message. The agy and node choices by machine stay as run da35f082 made them.

## Baseline

`guard-fix-da35f082` at `ff1eb80` (the code commit under it is `f4f2073`, the tip of `sssf/da35f082`). Every finding is judged against it. The review is against `sssf/da35f082`.

## Threat model

The agent runs as the engineer's own user, on the host, with the text guard and (where it's on) agentsh around it.

- **What agentsh does on arm64 today.** With the baseline's pin, an engineer on the Mac's Lima VM can install build `f04de696` and `check_machine` accepts it. Then every action agentsh refuses fails at the register read, so the agent hangs and is killed (fails closed, but the run is lost). The checks at syscall exit are skipped when the read fails, so a symlink the agent swaps in between entry and exit isn't caught (fails open). An agent needs no special step to use this: it is how the build behaves.
- **What this change does.** It removes the claim that the build is safe. On `aarch64`, `check_machine` and `render_config` refuse before anything else, so no run starts under `local_guard: agentsh` there, and `agentsh_install.py` renders no config.
- **What this guard can't stop at its level.** `pinned_sha256()` reads `platform.machine()` in the runner's own process. An agent that can already write `adws/adw_modules/agentsh_guard.py` or change the runner's Python can make it say anything. Those files are covered by `protected_files` and the baseline's other checks, not by this change. The engineer can also set `local_guard: none`, which is the route this refusal names, and then the base guards alone run on arm64.

## Bar

Against the baseline at `ff1eb80`.

**Must (red on the baseline, green after):**

1. On `aarch64`, `check_machine` refuses a binary whose sha256 is `e678f0fa3deb00bd2583a0242b7d64e0f5c35daeabc74a1dc0933257249568dd`, with a message that says no aarch64 build is pinned.
2. On `aarch64`, `render_config` refuses the same way, and nothing writes a pin line.
3. `agentsh_guard` has no attribute `PINNED_SHA256_ARM64`.

**Must stay as on the baseline:**

4. On `aarch64`, `check_machine` still refuses a binary whose sha256 is the x86-64 value.
5. On `x86_64`, `render_config` and `check_machine` behave byte for byte as on main. The rendered config for `["sssf-a", "sssf-b"]` keeps sha256 `a64efd5c56fd73f2c3e61fda9a272de78ecf23f29475376584f44c32556f601c`, so an installed `x86_64` machine needs no reinstall.
6. On `riscv64`, agentsh refuses with a message that names it. That message stays byte for byte.
7. On `aarch64`, agy asks for the arm64 URL and checks the arm64 sha256, and the Dockerfile downloads `node-v24.11.1-linux-arm64.tar.xz`.

**Must never:** keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline doesn't. This change adds a refusal and removes a constant. It adds no file write, no subprocess and no new mechanism.

**Must not touch:** `agy_guard.py`, `agent_agy.py`, `agy_install.py`, `sandbox_openshell.py`, or any guard module other than `agentsh_guard.py`. They stay byte for byte as on `sssf/da35f082`.

## The change

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`

Read the module whole first. Three edits, all near the top.

**a. Remove the arm64 constant.** Delete these two lines (49 and 50 today):

```python
# aarch64: the same build f04de696 on export/ae304995, built on aarch64
PINNED_SHA256_ARM64 = "e678f0fa3deb00bd2583a0242b7d64e0f5c35daeabc74a1dc0933257249568dd"
```

Leave the `PINNED_SHA256` line above them as it is, comment included. After the edit the string `e678f0fa` appears nowhere in the module.

**b. `pinned_sha256()` refuses on `aarch64`.** Replace the `aarch64` branch. The function becomes:

```python
def pinned_sha256() -> str:
    """The pinned build's sha256 for this machine, read at call time. Never a fallback.
    Only x86_64 has a pin: aarch64 refuses until the fork has a build whose ptrace engine works there."""
    machine = platform.machine()
    if machine == "x86_64":
        return PINNED_SHA256
    if machine == "aarch64":
        raise AgentshRefused("SSSF pins no aarch64 agentsh build yet: build f04de696 is not pinned there because "
                             "its ptrace engine can't read arm64 registers. Set `local_guard: none` in "
                             "adws/adw_sssf_config/repo.yaml to run without agentsh")
    raise AgentshRefused(f"SSSF pins no agentsh build for this machine ({machine!r}); it supports x86_64 and "
                         "aarch64. Set `local_guard: none` in adws/adw_sssf_config/repo.yaml to run without agentsh")
```

The message must hold the words `pins no aarch64 agentsh build` (the new tests match on them) and the word `pinned` (the unedited test in bar item 4 matches on it).

Keep the last `raise` byte for byte. The request says every other machine refuses as it does on the branch now, and the `riscv64` test checks that message for `x86_64` and `aarch64`. Its "it supports x86_64 and aarch64" is now loose wording; see [Out of scope](#out-of-scope).

**c. Nothing else in the module.** `render_config` and `check_machine` already call `pinned_sha256()` first, so both refuse on `aarch64` with no further edit. Their docstrings ("this machine's sha256, from `pinned_sha256()`") stay true. Don't wrap the call, don't add a constant, a flag or a setting.

### 2. `.claude/skills/sssf/tests/test_agentsh_guard.py`

Edit only the section "the pin by machine (run da35f082)" at the end of the file. Fake the machine with the section's own `on_machine` helper (it patches `platform.machine`). No test needs real arm64. No test runs a program named `gh`.

Keep `X86_PIN`, `ARM_PIN`, `on_machine` and `stand_in_sha` as they are. `ARM_PIN` stays in the test file as the hash the tests name; the bar removes it from the guard code only.

Add one helper under `stand_in_sha`. No file has the arm64 build's sha256, so the tests fake the digest `check_machine` computes, in the guard module's own namespace only (never the global `hashlib`):

```python
def binary_hashes_as(monkeypatch, digest: str) -> None:
    """Make check_machine see BINARY's sha256 as `digest`."""
    fake = types.SimpleNamespace(sha256=lambda data: types.SimpleNamespace(hexdigest=lambda: digest))
    monkeypatch.setattr(agentsh_guard, "hashlib", fake)
```

`types` is already imported. Call the helper after the `machine` fixture has built its config (the fixture renders it at setup, on the host's real machine), and after any `stand_in_sha` call.

**Replace** `test_on_aarch64_check_machine_accepts_the_arm64_pin` with:

```python
def test_on_aarch64_check_machine_refuses_the_arm64_build(machine, monkeypatch):
    before = machine.config.read_bytes()
    on_machine(monkeypatch, "aarch64")
    binary_hashes_as(monkeypatch, ARM_PIN)
    with pytest.raises(agentsh_guard.AgentshRefused, match="pins no aarch64 agentsh build") as refused:
        agentsh_guard.check_machine(machine.guard)
    assert "local_guard: none" in str(refused.value) and "f04de696" in str(refused.value)
    assert machine.config.read_bytes() == before
```

On the baseline this is red: `check_machine` accepts the digest and then refuses on the config with "differs", which doesn't match.

**Replace** `test_on_aarch64_render_config_names_the_arm64_pin` with:

```python
def test_on_aarch64_render_config_refuses_and_writes_no_pin_line(monkeypatch):
    on_machine(monkeypatch, "aarch64")
    with pytest.raises(agentsh_guard.AgentshRefused, match="pins no aarch64 agentsh build") as refused:
        agentsh_guard.render_config(TEMPLATE.read_text(), ["sssf-a", "sssf-b"])
    assert "local_guard: none" in str(refused.value)
    assert ARM_PIN not in str(refused.value) and "# SSSF pins agentsh" not in str(refused.value)
```

On the baseline this is red: `render_config` returns text whose last line names `ARM_PIN`.

**Add:**

```python
def test_agentsh_guard_has_no_arm64_pin():
    assert not hasattr(agentsh_guard, "PINNED_SHA256_ARM64")
    assert ARM_PIN not in Path(agentsh_guard.__file__).read_text()
```

**Leave unedited** `test_on_aarch64_check_machine_refuses_the_x86_64_build`. It patches `PINNED_SHA256` to the stand-in's hash and matches `pinned`, which the new message holds. It is bar item 4, and passing unedited is the proof.

**Edit** `test_on_x86_64_check_machine_refuses_the_arm64_build`. `monkeypatch.setattr` on the removed attribute would raise, so the test fakes the digest instead and keeps its name true:

```python
def test_on_x86_64_check_machine_refuses_the_arm64_build(machine, monkeypatch):
    on_machine(monkeypatch, "x86_64")
    binary_hashes_as(monkeypatch, ARM_PIN)
    with pytest.raises(agentsh_guard.AgentshRefused, match="pinned") as refused:
        agentsh_guard.check_machine(machine.guard)
    assert ARM_PIN[:12] in str(refused.value)
```

**Edit** `test_on_x86_64_render_config_bytes_are_main_s`: change only its last line to

```python
    assert agentsh_guard.PINNED_SHA256 == X86_PIN
```

The sha256 of the rendered text (`a64efd5c…601c`) stays as written. Don't recompute it.

**Leave unedited** `test_on_riscv64_render_config_and_check_machine_refuse`.

Edit no other test in the file, and no other test file. `test_agent_agy.py`, `test_agy_install.py` and `test_sandbox_openshell.py` hold the agy and node tests of bar item 7 and must pass untouched.

### 3. `.claude/skills/sssf/references/config.md`

Two places. Both are single long lines, so edit inside the line and keep the rest of it.

- **The pin bullet under the `check_machine` refusals** (line 944 today, starts "- the binary isn't the pinned build"). Replace the sentence "The pin is chosen by `uname -m` (`agentsh_guard.pinned_sha256()`): `x86_64` `4a47b236…`, `aarch64` `e678f0fa…`, any other machine refuses." with one that says: SSSF pins only an x86-64 build today, `4a47b236eb7b02558c081bd9222657d8a8c7bea57518198ec924ce64ccc3ab00`, and `agentsh_guard.pinned_sha256()` refuses on every other machine by `uname -m`. On `aarch64` it refuses with its own message, because build `f04de696`'s ptrace engine can't read arm64 registers: every refusal would hang the agent, and the checks agentsh runs at syscall exit would be skipped. So `local_guard: agentsh` doesn't run on `aarch64` until a fixed build is pinned, and `local_guard: none` runs without agentsh. Keep the sentence that an `x86_64` install needs no reinstall. Remove the arm64 hash from this file.
- **The paragraph "It's opt-in, and tested on…"** (line 898 today). After "which is the build SSSF pins." add: "SSSF pins it for `x86_64` only; on `aarch64` a run under `local_guard: agentsh` refuses before any agent starts (see the refusals below)."

Leave the node sentence (line 771) and the agy install step (line 1213) as they are.

### 4. `docs/designs/hub-on-mac.md`

- **Status line (line 3).** Where it says step 4 is done "(guard run `da35f082`: the pins and the image's node are chosen by `uname -m`)", say instead: step 4 is done for agy and the image's node (guard run `da35f082`), and its arm64 agentsh pin was taken out again by guard run `50d41528`, because the build's ptrace engine can't read arm64 registers.
- **The comparison table's "Guard runs (host, under agentsh)" row (line 17).** The Mac cell becomes: "Not yet. They stay on the PC until a fixed arm64 agentsh build is pinned".
- **Step 4's row (line 66).** Say: the agy pin and the image's node are chosen by `uname -m`, done by guard run `da35f082`. The arm64 agentsh pin is held back (guard run `50d41528`).
- **Step 5's row (line 67).** Say: on the Mac the hub runs without agentsh (`local_guard: none`, or `--sandbox openshell`) until a fixed fork build passes `docs/designs/agentsh/deny-test.sh` and `corpus.sh` in the VM and a guard run pins it. Guard runs stay on the PC until then. Then: install agentsh in the VM, run the hub's checks and one guard run.
- **"The pins today" (line 71).** Rewrite its first two sentences: the agy and node pins are in, chosen by `platform.machine()` at call time (keep the names `AGY_SHA256_ARM64`, `AGY_URL_ARM64`, `agy_guard.pin()`, `sandbox_openshell.node_build()`). `agentsh_guard.py` pins one build, for `x86_64` (`PINNED_SHA256`), and `pinned_sha256()` refuses on `aarch64` and on any other machine. Say why: build `f04de696`'s `internal/ptrace/args_arm64.go` reads and writes registers with `PTRACE_GETREGS` and `PTRACE_SETREGS`, which arm64 Linux doesn't have, so every refusal hangs the agent until the watchdog kills it and the checks at syscall exit never run. Link the row: `[open.md](../open.md)`, the row "**The arm64 build's ptrace engine can't read registers.**". Keep the rest of the paragraph (the agy manifest history) as it is.
- **"The arm64 agentsh build" (line 75).** "Step 4 pins it, and step 5 installs it." becomes: "Not pinned and not to be installed: its ptrace engine can't read arm64 registers (see The pins today). The table is the record of the build." Keep the table, hash included.
- **"The new order", item 2 (line 145).** It is a record of the plan as it stood. Add one sentence at its end: "The arm64 agentsh pin was taken out again by guard run `50d41528`."

The open.md row lives on main, not on this branch. Don't add or edit it here: link to it by file and by its bold title.

### 5. `docs/designs/agentsh-local-sandbox.md`

In "**The arm64 build, 2026-12-15.**" (line 1250 today):

- Replace "Not pinned and not installed: step 4 of that plan pins it, and step 5 installs it." with: "Not pinned and not installed. Guard run `da35f082` pinned it and guard run `50d41528` took the pin out: the fork's `internal/ptrace/args_arm64.go` reads registers with `PTRACE_GETREGS`, which arm64 Linux doesn't have, so every refusal hangs the agent and the checks at syscall exit never run. A fixed build needs `deny-test.sh` and `corpus.sh` to pass in the VM first ([open.md](../open.md), \"The arm64 build's ptrace engine can't read registers\")."
- In the table row under it, add to the Build cell: "**Not pinned:** its ptrace engine can't read arm64 registers". Keep the version, the sha256 and the folder: they are the record of the build.

### 6. `docs/moving-machines.md`

Two cells in the "what's left" table (lines 729 and 730 today):

- Order 3 (step 4), the What cell: "Add the arm64 pins, so that SSSF picks the agy version and the image's node by `uname -m`. **Done**, without an agentsh pin: the arm64 agentsh build can't read registers ([hub-on-mac.md](designs/hub-on-mac.md))".
- Order 4 (step 5), the What cell: prefix "Waits on a fixed arm64 agentsh build. Until then the VM runs without agentsh and guard runs stay on the PC. Then: " before "Install agentsh in the VM…".

### 7. `docs/open.md`

One edit, in the row "**Local guards, all rosters.** Left open by guard run da35f082" (line 84 today). In its item (1), after "on an unsupported machine such as `riscv64`", add "and now on `aarch64` (guard run `50d41528` took the arm64 agentsh pin out)". The traceback from `agentsh_install.py` is now what the Mac's VM shows, so the row should say so. Change nothing else in the file.

## Docs this change makes out of date

All are steps above: `references/config.md` (two places), `docs/designs/hub-on-mac.md`, `docs/designs/agentsh-local-sandbox.md`, `docs/moving-machines.md`, `docs/open.md`, and the `pinned_sha256()` docstring. The repo keeps no CHANGELOG. `docs/guide/install.md` names only the x86-64 pin and stays true. `docs/fork.md` is a dated log and stays.

`app_docs/` has no write-up for run da35f082 today. If the documenter writes one for that run or this one, it should say the arm64 agentsh pin was added by da35f082 and taken out by 50d41528.

## Out of scope

Old holes this change leaves open. A reviewer files them as old.

- **The fork's ptrace engine on arm64.** The fix (`PTRACE_GETREGSET` and `SETREGSET` with `NT_PRSTATUS`, and `NT_ARM_SYSTEM_CALL` for the syscall number) is in the agentsh fork and is tested in the Mac's VM. Not here.
- **`agentsh_install.py` on a refusing machine.** It calls `render_config` outside a `try`, so on `aarch64` it now ends in a traceback whose last line is the refusal, and leaves an empty temp folder. Nothing is installed. This is the `docs/open.md` row "Local guards, all rosters", item (1), and `agentsh_install.py` is not in this change.
- **The other-machine message.** It still says "it supports x86_64 and aarch64". The request keeps that refusal as it is on the branch, and the `riscv64` test checks those words. agentsh supports only `x86_64` today; the wording can follow when an arm64 build is pinned.
- **Tests on a real arm64 host.** The existing tests that patch `PINNED_SHA256` (the `machine` fixture among them) render the config on the host's real machine, so on arm64 they now refuse at fixture setup. This is item (2) of the same open.md row, and it grows: the whole agentsh suite needs an `x86_64` host, or a machine fixture, until a pin exists.
- **An arm64 build already installed.** Nobody has installed one. If one were, `check_machine` refuses on `aarch64` before it reads the binary, and nothing removes the binary.
- **`platform.machine()` is trusted.** As on the baseline.
- **agy and node on arm64.** Unchanged. agy's ACP behaviour on arm64 is still unchecked (item (3) of the same row).

## Verification

Run from the repo root. Judge each by its exit status.

1. The three bar tests, by node id. Exit 0 after the build. On the baseline this exits 4 (the node ids don't exist):

   ```bash
   uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest "tests/test_agentsh_guard.py::test_on_aarch64_check_machine_refuses_the_arm64_build" "tests/test_agentsh_guard.py::test_on_aarch64_render_config_refuses_and_writes_no_pin_line" "tests/test_agentsh_guard.py::test_agentsh_guard_has_no_arm64_pin" -q -p no:cacheprovider
   ```

2. Every machine test across the four suites, which covers the unchanged items (x86-64, riscv64, agy, node):

   ```bash
   uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agentsh_guard.py tests/test_agy_install.py tests/test_agent_agy.py tests/test_sandbox_openshell.py -q -p no:cacheprovider -k "on_aarch64 or on_arm64 or on_x86_64 or on_riscv64 or no_arm64_pin"
   ```

3. The whole skill suite, which the repo's own test command runs (`pytest tests` in `.claude/skills/sssf`). It includes `tests/test_guard_imports.py` and `tests/test_guard_import_plants.py`.
4. For the builder and the reviewer to read, not a check command: `git diff --stat f4f2073 -- .claude/skills/sssf/templates/adws/adw_modules/ .claude/skills/sssf/scripts/` lists only `agentsh_guard.py`.
5. The arm64 hash is gone from the guard code and from `config.md`: a search for `e678f0fa` under `.claude/skills/sssf/` finds it only in `tests/test_agentsh_guard.py`. `test_agentsh_guard_has_no_arm64_pin` checks the module.
6. Stop any background command by the pid it printed (`kill <pid>`). Never `pkill -f` or `pgrep -f`.

## For the engineer

Nothing for the builder is held back: every protected path this plan edits is under `.claude/skills/sssf/`, which `guard_builder` may write.

- The hub's own copy, `adws/adw_modules/agentsh_guard.py`, has neither run's change yet (it has no `PINNED_SHA256_ARM64`). It gets both when you update the hub's modules after the merge. On the PC nothing changes: the rendered config's bytes are the same, so no `just agentsh-install` is needed.
- On the Mac's VM, keep `local_guard: none` (or `--sandbox openshell`) until a fixed fork build passes `docs/designs/agentsh/deny-test.sh` and `corpus.sh` there. A guard run then adds the pin back, with the new build's sha256.
- The `docs/open.md` row this plan links is on main. It reaches this branch at the merge.
