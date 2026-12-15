# Plan: arm64 pins — the agentsh build, the agy build and the image's node are chosen by the machine

Run `da35f082`. Step 4 of `docs/designs/hub-on-mac.md`. A guard change, built by `guard_builder`.

Second version of this plan. The first is `specs/da35f082_arm64-machine-pins.md`. The spec review (`spec_review_1.md`) kept the guard-code design and refused one thing: a suite-wide fixture in `tests/conftest.py` that faked `x86_64`, with an opt-out in `tests/test_openshell_image.py`. Both are gone here. Each new test patches the machine itself, and the existing tests that fail on arm64 are recorded as an open item for step 5.

## Summary

Three places in SSSF assume x86-64. Each one now reads the machine (`platform.machine()`) when it runs, picks the x86-64 value on `x86_64` and the arm64 value on `aarch64`, and refuses on anything else with a message that names the machine and the supported ones. No x86-64 value changes, and no x86-64 output changes by a byte.

| What | `x86_64` (as on main) | `aarch64` (new) | Other |
|---|---|---|---|
| agentsh pin (`/usr/bin/agentsh` sha256) | `4a47b236eb7b02558c081bd9222657d8a8c7bea57518198ec924ce64ccc3ab00` | `e678f0fa3deb00bd2583a0242b7d64e0f5c35daeabc74a1dc0933257249568dd` | refuse |
| agy 1.5.28 URL | `https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-x64/cli_linux_x64.tar.gz` | `https://storage.googleapis.com/antigravity-public/antigravity-cli/1.5.28-5974023193100288/linux-arm/cli_linux_arm64.tar.gz` | refuse |
| agy 1.5.28 binary sha256 | `ac7c7ffdd49aad6a38cf7c71177782c29d2e8d6d7c7508951ba8674cca3dfb16` | `3939d744421f1dc2a201064330fc7b861d1647ea0ba6b76a8cb5641171b70932` | refuse |
| node 24.11.1 in the OpenShell image | `linux-x64` | `linux-arm64` (also on `arm64`, macOS's name) | refuse |

Copy every value from this table. Don't retype a hash from memory.

## Threat model

The agent runs as the engineer's own user, on the host, under the text guard and (with `local_guard: agentsh`) the agentsh service.

- **What the pins stop.** A run starts only when `/usr/bin/agentsh` is the build SSSF reviewed, and an agy agent starts only when `~/.sssf/agy-bin/1.5.28/antigravity` is the binary SSSF reviewed. The agentsh files are root-owned, so an agent can't replace them. The agy binary is the engineer's own file, mode `0555`; an agent that rewrites it is caught by the sha256 check before the next start, not at the time.
- **What an agent can do to this change.** It can't change what `uname` reports to SSSF's process: the engineer starts that process, and `platform.machine()` on Linux is the `uname` system call, which no environment variable or file in the repo feeds. An agent can run its own children under `setarch`, which changes only what those children see.
- **If the machine were read wrong anyway,** every path fails closed. The wrong agentsh pin doesn't match the installed binary, so `check_machine` refuses. The wrong agy sha256 doesn't match the installed binary, so no agy agent starts, and the installer refuses the download. The wrong node build fails the image build. An unknown machine refuses outright. There is no fallback to x86-64.
- **What this guard can't stop at its level.** An agent that edits the checkout's `adws/adw_modules/agentsh_guard.py` or `agy_guard.py` changes the pin SSSF compares against. That is as on main: the text guard and `protected_files` cover `adws/`, the pin line in `/etc/agentsh/sssf.yaml` makes an edited agentsh constant refuse as "differs", and the agy pin has no such second copy. The new arm64 constants get the same cover and no more.
- **Two accepted hashes per binary.** Each machine accepts exactly one. The x86-64 pin is refused on `aarch64` and the arm64 pin is refused on `x86_64`, and both are tested.
- **The new import.** `import platform` is a standard-library import, resolved like the `hashlib` and `json` imports already in the same modules. It adds no new kind of exposure to a planted module.

## Baseline

`main` at `006664f` (`006664fe`, "Add the brief for openshell-setup registering its gateway with the CLI"). The branch `sssf/da35f082` starts there. Every finding is judged against that commit.

Measured on the baseline, on the PC (`x86_64`):

- `agentsh_guard.render_config(<templates/adws/adw_modules/agentsh_sssf.yaml>, ["sssf-a", "sssf-b"])` encodes to sha256 `a64efd5c56fd73f2c3e61fda9a272de78ecf23f29475376584f44c32556f601c`, and its last line is `# SSSF pins agentsh: /usr/bin/agentsh sha256 4a47b236eb7b02558c081bd9222657d8a8c7bea57518198ec924ce64ccc3ab00 config /etc/agentsh/sssf.yaml policies /etc/agentsh/policies server unix:///run/agentsh/agentsh.sock api http://127.0.0.1:18080`.
- `sandbox_openshell.image_tag(Path("/home/u/repo"), "")` is `localhost/sssf-openshell:a1d79498b0b3`, already asserted by `test_containerfile_without_a_python_installs_none` in `.claude/skills/sssf/tests/test_sandbox_openshell.py`. The tag is a hash of the whole Dockerfile text, so it proves the bytes.

## Bar

Against the baseline the change must:

1. On `aarch64`: `check_machine` accepts a binary whose sha256 is the arm64 agentsh value, `render_config`'s last line names that value, and `check_machine` refuses a binary whose sha256 is the x86-64 value.
2. On `aarch64`: `agy_install.py` downloads the arm64 URL and refuses a binary whose sha256 isn't the arm64 agy value; `agent_agy.check_install` uses the same sha256.
3. On `aarch64` and on `arm64`: the rendered Dockerfile downloads `node-v24.11.1-linux-arm64.tar.xz`.
4. On any other machine, such as `riscv64`: `check_machine`, `render_config`, `agy_install.py`, `agent_agy.check_install`, `containerfile` and `image_tag` each refuse with a message that names the machine and the supported ones.

It must never:

1. Change a byte of `render_config`'s output or of the Dockerfile on `x86_64`. The PC must pass `check_machine` with no reinstall and keep its cached image.
2. Change the URL or sha256 `agy_install.py` uses on `x86_64`.
3. Accept the arm64 agentsh value on `x86_64`, or the x86-64 one on `aarch64`.
4. Fall back to an x86-64 value on an unknown machine.
5. Take the machine from an environment variable, a config key, a flag or a file. It comes from `platform.machine()` only.
6. Create a folder or download anything in `agy_install.py` on an unsupported machine.
7. Change the agy version, the member name or the binary's install path.
8. Add anything that keeps an agent's file, runs an agent's code, or deletes or overwrites an engineer's file where the baseline does not.

## The design

One small function per pin, beside its constants, each reading `platform.machine()` at call time. No shared module, no table abstraction, no new config and no suite-wide test fixture.

The x86-64 constants keep their names and values (`PINNED_SHA256`, `AGY_SHA256`, `AGY_URL`), so the existing tests that patch them still work on the PC. The arm64 values get sibling names with an `_ARM64` suffix.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`

- Add `import platform` to the standard-library imports, in alphabetical place.
- Keep the `PINNED_SHA256` line's value. Add under it `PINNED_SHA256_ARM64 = "e678f0fa3deb00bd2583a0242b7d64e0f5c35daeabc74a1dc0933257249568dd"`, with a comment: the same build `f04de696` on `export/ae304995`, built on `aarch64`. Extend the `PINNED_SHA256` comment to say it is the `x86_64` build.
- After the `AgentshRefused` class, add:

  ```python
  def pinned_sha256() -> str:
      """The pinned build's sha256 for this machine, read at call time. Never a fallback."""
      machine = platform.machine()
      if machine == "x86_64":
          return PINNED_SHA256
      if machine == "aarch64":
          return PINNED_SHA256_ARM64
      raise AgentshRefused(f"SSSF pins no agentsh build for this machine ({machine!r}); it supports x86_64 and "
                           "aarch64. Set `local_guard: none` in adws/adw_sssf_config/repo.yaml to run without agentsh")
  ```

  It reads the two module names when called, as `PINNED_SHA256` is read today.
- `render_config`: the pin line uses `pinned_sha256()` where it uses `PINNED_SHA256`. Nothing else in the f-string changes. Update the docstring: the pin is the machine's.
- `check_machine`: make `pin = pinned_sha256()` the first statement, so an unsupported machine refuses with its own message before the service check, and before the `except Exception` around `render_config` could reword it. Compare `digest != pin`. Keep the "is not the pinned build" message as it is. Update the docstring.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`

- Add `import platform`.
- Under `AGY_URL`, add `AGY_SHA256_ARM64` and `AGY_URL_ARM64` with the table's values. Mark the two existing lines as `x86_64` and the two new ones as `aarch64` in comments.
- Reword the existing comment: a version change moves `AGY_VERSION`, `AGY_SHA256`, `AGY_URL`, `AGY_SHA256_ARM64`, `AGY_URL_ARM64` and `AGY_MEMBER` together, in one guard run.
- Add, near `binary_path`:

  ```python
  def pin() -> tuple[str, str]:
      """(URL, sha256) of the pinned build for this machine, read at call time. Never a fallback."""
      machine = platform.machine()
      if machine == "x86_64":
          return AGY_URL, AGY_SHA256
      if machine == "aarch64":
          return AGY_URL_ARM64, AGY_SHA256_ARM64
      raise AgyGuardError(f"SSSF pins no agy build for this machine ({machine!r}); it supports x86_64 and aarch64")
  ```

- `AGY_VERSION`, `AGY_MEMBER`, `BINARY_NAME` and `binary_path` don't change.

### 3. `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`

In `_install_problem`, before the `lstat`:

```python
try:
    _, pinned = agy_guard.pin()
except agy_guard.AgyGuardError as error:
    return str(error)
```

and compare `_sha256(binary) != pinned`. `check_install` then raises `AgyNotInstalled` with the machine's message, which every caller already handles (`agy_install.py`, `agy_login.py`, `agy_smoke.py` and the driver). No other change to this file.

### 4. `.claude/skills/sssf/scripts/agy_install.py`

- In `install()`, as the first statements, before any `_own_folder` call:

  ```python
  try:
      url, pinned = agy_guard.pin()
  except agy_guard.AgyGuardError as error:
      raise Refused(str(error)) from None
  ```

  Then `download(url, archive_path)` and compare `digest != pinned`, naming `pinned` in the refusal.
- Update the module docstring: it downloads the URL for this machine (`agy_guard.pin()`), checks against this machine's sha256, and refuses on a machine SSSF has no pin for.

On `riscv64`, `installed()` returns `False`, `install()` raises `Refused` first, and `main` prints `Refusing: …` and returns 1 with nothing created.

### 5. `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`

- Add `import platform`.
- Under `NODE`:

  ```python
  NODE_BUILDS = {"x86_64": "linux-x64", "aarch64": "linux-arm64", "arm64": "linux-arm64"}   # by `uname -m`; macOS says arm64


  def node_build() -> str:
      """node's build name for this machine. The sandbox VM runs on the host's own CPU, so the host's machine is the image's."""
      machine = platform.machine()
      if machine not in NODE_BUILDS:
          raise ValueError(f"the sandbox image has no node build for this machine ({machine!r}); "
                           "SSSF supports x86_64, aarch64 and arm64")
      return NODE_BUILDS[machine]
  ```

  Place the function after `OpenShellError` or beside `containerfile`, wherever reads best.
- In `containerfile`, the node line becomes `f"RUN curl -fsSL https://nodejs.org/dist/v{NODE}/node-v{NODE}-{node_build()}.tar.xz"`. No other line changes. Call `node_build()` once, before the list is built.
- In `require_sdk`, move `tag = image_tag(folder, python)` into the `try` just above it, so the `ValueError` becomes the existing `SystemExit(f"--sandbox openshell: {error}. See …")`.
- Module docstring: one clause saying node's build is chosen by the host's machine.

Leave `.claude/skills/sssf/scripts/e2b_template.py` as it is.

### 6. Tests

**Each new test patches the machine itself,** in its own body: `monkeypatch.setattr(platform, "machine", lambda: "aarch64")`, and likewise `"x86_64"`, `"arm64"` or `"riscv64"`. An `on_x86_64` test patches `"x86_64"` too, so it gives the same result on any host. Add no fixture to `.claude/skills/sssf/tests/conftest.py`, and don't touch `.claude/skills/sssf/tests/test_openshell_image.py`.

No test downloads or runs agy or node. No test runs a program named `gh`. Build any config from `.claude/skills/sssf/templates/sssf.config.yaml`, as the existing fixtures do. Write expected hashes and URLs as literals in the tests, copied from the table above, never read from the constants under test.

Give every new test a name that contains `on_aarch64`, `on_arm64`, `on_riscv64` or `on_x86_64`. The plan's check selects them by those words.

**`.claude/skills/sssf/tests/test_agentsh_guard.py`** — use the existing `machine` fixture and its stand-in binary. That fixture renders its config before the test body runs, so after patching the machine, rewrite the installed config with `render_config` where the test needs `check_machine` to pass:

- `on_aarch64`: patch `PINNED_SHA256_ARM64` to the stand-in binary's sha256 and `PINNED_SHA256` to `"0" * 64`, rewrite the installed config with `render_config`, and `check_machine` passes.
- `on_aarch64`: with the unpatched constants, `render_config`'s last line contains `sha256 e678f0fa…68dd` (the full literal) and not the x86-64 value.
- `on_aarch64`: patch `PINNED_SHA256` to the stand-in binary's sha256 and leave `PINNED_SHA256_ARM64` alone; `check_machine` raises `AgentshRefused` matching "pinned". This is "a binary whose sha256 is the x86-64 value is refused".
- `on_x86_64`: the mirror: patch `PINNED_SHA256_ARM64` to the stand-in's sha256 and `PINNED_SHA256` to `"0" * 64`; `check_machine` refuses.
- `on_x86_64`: with the unpatched constants, `render_config(TEMPLATE.read_text(), ["sssf-a", "sssf-b"])` encodes to sha256 `a64efd5c56fd73f2c3e61fda9a272de78ecf23f29475376584f44c32556f601c` (the baseline's bytes), and the module's two constants equal the table's literals.
- `on_riscv64`: `render_config` and `check_machine` each raise `AgentshRefused` whose message contains `riscv64`, `x86_64` and `aarch64`. For `check_machine`, set the fixture's service state to inactive first, to show the machine refusal comes before the service check.

**`.claude/skills/sssf/tests/test_agy_install.py`** — replace `agy_install.download` with a function that records the URL and copies the test's tarball to `dest`:

- `on_aarch64`: with the unpatched constants, the recorded URL is the arm64 literal, `main([])` returns 1, stderr names `3939d744…0932` (the full literal), and the target doesn't exist.
- `on_aarch64`: patch `AGY_SHA256_ARM64` to the stand-in's digest; `main([])` returns 0 and the binary is installed `0555`.
- `on_x86_64`: with the unpatched constants, the recorded URL is main's literal, and the refusal names `ac7c7ffd…fb16` (the full literal).
- `on_riscv64`: `main([])` returns 1, stderr contains `riscv64`, `x86_64` and `aarch64`, the download function was never called, and `~/.sssf` doesn't exist under the test's `HOME`.

**`.claude/skills/sssf/tests/test_agent_agy.py`** — with the file's existing stand-in install helper:

- `on_aarch64`: a binary matching the patched `AGY_SHA256_ARM64` passes the install check; one matching only `AGY_SHA256` raises `AgyNotInstalled`.
- `on_riscv64`: `check_install` raises `AgyNotInstalled` whose message contains `riscv64`.

**`.claude/skills/sssf/tests/test_sandbox_openshell.py`**:

- `on_aarch64` and `on_arm64` (parametrize): `containerfile(F, "")` contains `https://nodejs.org/dist/v24.11.1/node-v24.11.1-linux-arm64.tar.xz` and no `linux-x64`.
- `on_aarch64`: replacing `linux-arm64` with `linux-x64` in that text gives exactly the text rendered with the machine patched to `x86_64`, so only the node line differs, and the two tags differ.
- `on_x86_64`: `containerfile(F, "")` contains `node-v24.11.1-linux-x64.tar.xz`, and `image_tag(F, "")` is `localhost/sssf-openshell:a1d79498b0b3`. Leave `test_containerfile_without_a_python_installs_none` and its tag unedited as well: on the PC it is the byte-for-byte check against main.
- `on_riscv64`: `containerfile(F, "")` and `image_tag(F, "")` raise `ValueError` whose message contains `riscv64`, `x86_64`, `aarch64` and `arm64`. One more, modelled on the `require_sdk` test that uses `FAKE_PODMAN_HAVE`: `require_sdk()` raises `SystemExit` naming `riscv64`.

Don't edit any existing assertion. If an existing test fails on the PC, the code is wrong, not the test.

### 7. Docs

- `.claude/skills/sssf/references/config.md`:
  - "What the image holds" (the paragraph naming `node 24.11.1`): node's build is chosen by the host's machine, `linux-x64` on `x86_64` and `linux-arm64` on `aarch64` or `arm64`; any other machine refuses. The `x86_64` Dockerfile and tag didn't change, so no rebuild is needed there.
  - "Running local agents under agentsh": at the install text and at the bullet "the binary isn't the pinned build", say the pin is chosen by `uname -m`, and give both sha256 values with their machine names; any other machine refuses. Say an `x86_64` install needs no reinstall after this update.
  - The agy section: the `just agy-install` step and the "**The pinned version.**" bullet say the URL and sha256 are this machine's (`agy_guard.pin()`), and give both URLs and both sha256 values; any other machine refuses.
- `docs/designs/hub-on-mac.md`: mark step 4 done by guard run `da35f082` in the plan table and in the Status paragraph, and bring "The pins today" up to date (both pins for each of agentsh and agy, and the image's node by machine). In "OpenShell in the VM", note beside the node row that run `da35f082` fixed it. Leave the dated history as written.
- `docs/open.md`: close the "**OpenShell image.**" row that starts "The image's node is x86-64 on every machine", the way the file closes other rows, naming run `da35f082`. In the "**Hub on the Mac.**" row, change the clause that says the run waits on step 4. Add one new row for items 1 to 3 under "Out of scope" below. That row must say: on arm64 the existing tests that patch `PINNED_SHA256`, `AGY_SHA256` or `AGY_URL`, and the `a1d79498b0b3` tag test, fail until step 5 of the Mac plan deals with them.
- Docstrings, covered in the steps above: `render_config`, `check_machine`, `agy_install.py`'s module docstring, `sandbox_openshell.py`'s module docstring, and the header of `test_agy_install.py` if its description of the patched pin goes stale.
- The repo keeps no CHANGELOG. `SKILL.md` and the README need no change.
- **For the documenter, not the builder:** never edit `app_docs/`. Older write-ups there that say the agy pin is linux-x64 only, or that the image downloads `linux-x64` node, describe the behaviour before this run. `app_docs/a3e1d5fe_openshell-image-tag-flag.md` and `app_docs/cdc96b29_dashboard-agy-subscription.md` are the ones to check.

## Files the builder touches

- `.claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py`
- `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`
- `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`
- `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`
- `.claude/skills/sssf/scripts/agy_install.py`
- `.claude/skills/sssf/tests/test_agentsh_guard.py`
- `.claude/skills/sssf/tests/test_agy_install.py`
- `.claude/skills/sssf/tests/test_agent_agy.py`
- `.claude/skills/sssf/tests/test_sandbox_openshell.py`
- `.claude/skills/sssf/references/config.md`
- `docs/designs/hub-on-mac.md`
- `docs/open.md`

Every other guard module stays byte for byte as on main. So do `.claude/skills/sssf/tests/conftest.py`, `.claude/skills/sssf/tests/test_openshell_image.py`, `.claude/skills/sssf/scripts/e2b_template.py`, `.claude/skills/sssf/scripts/agentsh_install.py`, `.claude/skills/sssf/scripts/agy_login.py`, `.claude/skills/sssf/scripts/agy_smoke.py` and `.claude/skills/sssf/scripts/openshell_image.py`. The hub's installed copy under `adws/` is not the builder's to change: see "For the engineer".

## Verification

1. The new tests, from the repo root. Exit 0 with at least one test selected:

   ```bash
   uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agentsh_guard.py tests/test_agy_install.py tests/test_agent_agy.py tests/test_sandbox_openshell.py -q -p no:cacheprovider -k "on_aarch64 or on_arm64 or on_riscv64 or on_x86_64"
   ```

   On the baseline this exits 5 (no test selected). The arm64 and riscv64 tests would fail on main's code; the `on_x86_64` tests of unchanged behaviour would pass there.
2. The whole skill suite, which the repo's own test command runs (`pytest tests` in `.claude/skills/sssf`). It includes `tests/test_guard_imports.py` and `tests/test_guard_import_plants.py`, which must pass with the new `import platform` lines, and the unedited tag assertion `a1d79498b0b3`.
3. Every other guard module is untouched. `git diff --stat 006664f -- .claude/skills/sssf/templates/adws/adw_modules/` lists only `agentsh_guard.py`, `agy_guard.py`, `agent_agy.py` and `sandbox_openshell.py`. This is for the builder and reviewer to read, not a check command.
4. Stop any background command by the pid it printed (`kill <pid>`). Never `pkill -f` or `pgrep -f`.

## Out of scope

Old or accepted holes this change leaves open. The builder adds one `docs/open.md` row for items 1 to 3.

1. **Tracebacks on an unsupported machine in two scripts.** `agentsh_install.py` calls `render_config` and `openshell_image.py` calls `image_tag` outside a `try`, so on a machine such as `riscv64` each ends in a Python traceback whose last line is the refusal, and `agentsh_install.py` leaves an empty temp folder. Nothing is installed or built. Both scripts stay untouched to keep the guard diff small.
2. **The suite fails on arm64 until step 5.** This run's bar is the PC. On an `aarch64` host the existing tests that patch `PINNED_SHA256`, `AGY_SHA256` or `AGY_URL` patch the x86-64 names, which the code doesn't read there, so they fail. The `a1d79498b0b3` tag test fails too, rightly, because the real Dockerfile differs on arm64. The new tests patch the machine themselves and pass on either host. Step 5 of the Mac plan runs the suite in the VM and decides how those tests learn the machine. No fixture here hides it.
3. **The arm64 agy binary was hashed once,** by the hub session on 2026-12-15, from Google's tarball. agy's ACP behaviour on arm64 is unchecked until `just agy-smoke` runs in the VM.
4. **E2B and Vercel.** `e2b_template.py` keeps `linux-x64`: E2B's VMs are x86-64.
5. **macOS for agentsh and agy.** `arm64` (Darwin) is not a supported name for either pin: both are Linux only.
6. **An edited pin in the checkout,** as on main: the agy pin has no second copy outside the checkout, unlike the agentsh pin line in `/etc/agentsh/sssf.yaml`.
7. **Cross-architecture images.** The image's node follows the host's machine. A host that builds images for another CPU (emulation) isn't handled.
8. **`platform.machine()` under a changed personality** (`setarch linux32`): SSSF started that way reads `i686` or `armv8l` and refuses. It fails closed.

## For the engineer

- **The hub's own copy.** The hub runs the guard from `adws/adw_modules/`, which is protected and not in the builder's `writes`. After the merge, bring the hub's installed copy up to date the usual way (`just sssf-update`), on the PC and then, after the bundle, on the Mac. Until then the hub's own runs use main's single x86-64 pin, which is right for the PC and refuses in the VM.
- **No reinstall on the PC.** `render_config`'s bytes are unchanged on `x86_64`, so `/etc/agentsh/sssf.yaml` still matches, and the OpenShell image tag is unchanged.
- **On the Mac, after receiving the bundle:** `just agentsh-install` and its `sudo` lines install the arm64 build (step 5), `just openshell-setup` builds the arm64 image, and `just agy-install` fetches the arm64 agy.
- **The skill suite on the Mac** fails in the tests named under Out of scope item 2 until step 5 settles them. The new `on_*` tests pass there.
- **The bypass-reviewer and your merge,** as for every guard change.
