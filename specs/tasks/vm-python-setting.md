# Let a repo set its VM's Python apart from the Python SSSF's scripts get

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at b701bbe. It touches `sandbox_openshell.py`, so it's guard work and goes through the guard chain. The code is in `.claude/skills/sssf/templates/adws/adw_modules/`: `sandbox_openshell.py` (`image_python`, `containerfile`, `image_tag`, the preflight around line 230, `Box.open` around line 455), `sandbox_remote.py` (`_host_python`, where `Remote.open` sets `self.python`, and `_env`, which passes it as UV_PYTHON), and `repo_settings.py` (`RepoSettings`). The scripts are `.claude/skills/sssf/scripts/openshell_image.py`, `openshell_gateway.py` and `e2b_template.py`, and `just openshell-setup` is in `templates/justfile`. The tests are in `.claude/skills/sssf/tests/`, beside the ones for `image_python`, `_host_python` and `repo_settings`.

This is `docs/open.md`'s P3 row that starts "A repo can't give its OpenShell VM a Python older than SSSF's own scripts need".

## What's wrong

The VM's Python comes from `_host_python`: what `uv python find` picks in the main checkout. `image_python` puts that version in the OpenShell image, and every VM run passes it as UV_PYTHON. The same files that set it (`.python-version`, `.python-versions`, `.venv/`, `uv.toml`, and the environment) also reach SSSF's own `uv run` scripts in that checkout. `openshell_gateway.py`, `openshell_image.py` and `e2b_template.py` say `requires-python = ">=3.11"`, and uv honours a lower pin with only a warning.

A project whose `pyproject.toml` allows Python 3.10 pinned 3.10 with `.python-version` on 2026-11-27, so that its runs would test that floor. `openshell_image.py --print` accepted it and printed a 3.10 image tag. Then `just openshell-setup` failed, because `openshell_gateway.py` ran under 3.10 and `import tomllib` raised ModuleNotFoundError. The project reverted the pin. Nothing a repo can set gives the VM 3.10 while SSSF's scripts get 3.11 or later:

- `.python-version` with `3.10` gives the image 3.10 and breaks the scripts.
- `.python-versions` listing `3.10` then `3.13` gives the same result.
- A 3.10 `.venv/` with no pin file keeps the scripts working, but the image tag stays on the default Python.

## The change

1. **A `repo.yaml` setting for the VM's Python.** It's named `sandbox_python` and holds a major.minor string such as `"3.10"`. It's off by default, and when it's off everything works as on `main`. When it's set, it replaces `_host_python`'s answer in every place that answer is used today: the OpenShell image (`image_python`, so the tag and the Containerfile follow it), and the UV_PYTHON every VM provider's run passes. SSSF's own scripts on the host keep whatever uv picks for them.
   - Read it from the main checkout, as `_host_python` reads uv's files today. A run's worktree, which an agent's commit can change, never decides it.
   - Validate it strictly before it reaches a Containerfile line or an environment value: the same major.minor pattern `_host_python` checks (`MAJOR_MINOR`). Anything else fails `repo_settings.load`.
2. **SSSF's own programs in the VM must still work under that Python.** The spec maps every SSSF program that runs inside a VM and which interpreter it gets, for example `sssf_refuse.py` through `CLAUDE_CODE_SHELL_PREFIX` and its `#!/usr/bin/env python3`, with the image's uv Python installed in `/usr/local/bin`. For each one, it shows whether a lower `sandbox_python` changes the interpreter the program gets. It then either keeps that program on an interpreter that meets its needs, or sets the setting's lowest allowed value from what the program needs, and says which and why. `repo_settings.load` refuses a value below that floor and names the floor.
3. **Fail early when SSSF's scripts would get a Python they can't run under.** When the Python uv picks for `openshell_image.py` or `openshell_gateway.py` is below the script's `requires-python`, the script refuses before it builds or registers anything. It names the version and the file uv took it from where it can tell (`.python-version` or `.python-versions` in the main checkout), and it says to use `sandbox_python` instead. `openshell_image.py --print` refuses the same way, so it can't print a tag that setup can never build. `e2b_template.py` gets the same check.
4. **Docs.**
   - `references/config.md` lists `sandbox_python` with the other `repo.yaml` settings: what it sets, its default, its floor and why.
   - `cookbooks/run_adw.md`'s sandbox section says the VM's Python is `sandbox_python` when it's set, and otherwise what uv picks in the main checkout. It says that pinning a version below 3.11 with `.python-version` breaks SSSF's scripts.
   - `cookbooks/install.md` step 12 points at `sandbox_python` for a repo whose oldest supported Python is below the default.
   - The template `repo.yaml` carries the setting, commented out, with a one-line note.
   - `docs/open.md`'s row says what this run closes.

## The bar

- **Red on `main`, green after.** One test for each of these:
  - With `sandbox_python: "3.10"` in a main checkout's `repo.yaml`, `image_python` returns `"3.10"`, `containerfile` installs 3.10, and the image tag differs from the default's. A VM run's environment (a stand-in `Remote`, as `test_sandbox_remote.py` builds one) carries `UV_PYTHON=3.10`.
  - With `sandbox_python` set in a run's worktree `repo.yaml` and not in the main checkout's, the image and UV_PYTHON follow the main checkout.
  - Values that aren't major.minor fail `repo_settings.load` before any Containerfile text is built: `"3.10; rm -rf /"`, `"3.10\nRUN x"`, `"3"`, `"3.10.4"`, `" 3.10"`, `3.1` given as a number, and an empty string.
  - A value below the floor from (2) fails with the floor named.
  - `openshell_image.py --print`, run under an interpreter below its `requires-python`, refuses with a non-zero exit and names the pin file. On `main` it prints a tag.
- **A real run is unchanged.** With no `sandbox_python`, the image tag, the Containerfile text and UV_PYTHON are byte for byte what `main` gives, for the hub's own checkout and for a repo with a `.python-version` at or above 3.11. Existing image tags stay valid, so no repo has to rebuild its image for this update.
- **Nothing an agent may do changes.** The VM's policy, the agents' prompts and their rules are as on `main`. An agent can't set `sandbox_python`: `repo.yaml` is already a protected path, and the value comes from the main checkout.
- **Every existing test passes on the host.**

## Running the tests

The planner and the builder run under agentsh on the host, so they can't start a VM or run podman. Use stand-ins for `uv python find` and for the VM, as the existing tests for `_host_python` and `image_python` do. Run only the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify.

## For the engineer

After the merge, in a real OpenShell VM: build an image with `sandbox_python: "3.10"` in a scratch repo, check that `python3 --version` in the repo's uv environment is 3.10, and check that an agent's Bash call still goes through `sssf_refuse.py`, or that the floor from (2) stopped 3.10.

## Out of scope

- A repo-chosen tool list for the image (`docs/open.md`'s P2 row "A repo can't choose what its OpenShell image holds").
- Running a repo's checks under more than one Python in one run.
- The text guard. Its patches are frozen.
