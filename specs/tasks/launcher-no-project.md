# SSSF's launcher builds no project: `--no-project`, and inline metadata on every skill script it runs

Run it with `just guard-change specs/tasks/launcher-no-project.md --worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The code is `adws/sssf_run.sh` (`templates/adws/sssf_run.sh` and `scripts/sssf_run.sh`, kept identical), the template `justfile`'s `uv_run`, `own_uv_run()` in `templates/adws/adw_modules/utils.py`, `scripts/check_prices.py`, and `review_commands()` in `scripts/install.py`. The launcher and `utils.py` decide what SSSF runs on the host, and `install.py` copies every guard module into a project, so it goes through the guard chain. The engineer decided it on 2026-12-02, from the bypass-reviewer's report on guard run 1a820ecc.

## What's wrong

1. **The launcher builds the project it runs in.** `sssf_run.sh` ends `exec uv run --no-config --python "$py" "$@"`. `--no-config` ignores `uv.toml` and `[tool.uv]`, but not project discovery. A script with a `# /// script` block runs in its own environment and never touches the project. A script without one makes uv sync the project in the folder, which creates `.venv` and `uv.lock` and runs the project's build backend. `scripts/check_prices.py` has no such block, and the docs launch it with `sh adws/sssf_run.sh .claude/skills/sssf/scripts/check_prices.py` (its own usage text, `references/config.md`).

   An agent can commit a `pyproject.toml` with `build-backend = "planted"` and `backend-path = ["."]`, plus `planted.py`. Nothing refuses either file, and `just merge` brings both to the main checkout. The engineer's next `check_prices.py` launch runs `planted.py` on the host. The bypass-reviewer showed this on base and head of 1a820ecc. The same holds for the bare `uv run` it replaced, so it's an old hole. Head's new `config.md` sentence, though, now tells the engineer the launcher reads nothing from the project, and for this script that's wrong.

   I checked the fix with uv 0.10.3 under `UV_OFFLINE=1`, in a folder holding that `pyproject.toml`:
   - `uv run --no-config --python <py> plain.py` (no metadata) ran the backend and wrote the marker.
   - `uv run --no-config --no-project --python <py> plain.py` wrote no marker and no `.venv`.
   - `uv run --no-config --no-project --python <py> meta.py`, with `dependencies = ["rich"]` in its block, still got `rich` and ran.

2. **`install.py --update` crashes on an unreadable recipe file.** `review_commands()`, new in 1a820ecc, calls `read_text()` on the repo's `justfile` or `sssf.just` with no guard. A file that isn't valid UTF-8, or one it can't read, raises after `save_stamp`. The update then exits 1 with a traceback and prints no take/keep lines and none of the rest of its report. Base printed the hint and exited 0. The chain's own review on 1a820ecc found this ("broken promise").

## The change

1. **Every launch of an SSSF script on the host passes `--no-project`.** That covers `sssf_run.sh` in both places, the template justfile's `uv_run`, and `own_uv_run()`. Check that each caller of each one runs an SSSF script and never needs the repo's own project. Two recipes, `rosters` and `login-check`, already pass `--no-project` to `{{uv_run}}`; drop the duplicate once `uv_run` carries it. The repo's own checks (`quality.py`'s `uv run pytest` and the like) are not launched through any of these, and they stay as they are. Name each `uv` call left alone, and say why.
2. **Every skill script the docs launch through the launcher carries a `# /// script` block.** `check_prices.py` gets one with its real `requires-python` and `dependencies`. Name every other `scripts/*.py` and `templates/adws/*.py` without one, and say how each is launched. `statusline.py` runs as `python3 <path>` from Claude Code's settings, `script_python.py` is imported, and `agentsh_prune.py` runs as root from a systemd unit. A test fails when a script that the docs or a printed hint launch through `sssf_run.sh` or `uv_run` has no block.
3. **`review_commands()` never raises on the recipe file.** A justfile or `sssf.just` that it can't read or decode as UTF-8 falls back to the launcher form, as when the recipes are missing, and the rest of the report prints. Check every other file `install.py` reads from the repo during `--update`, before or after `save_stamp`, for the same shape, and list each one in the spec.
4. **`references/config.md`.** The sentence from spec 1a820ecc on what the launcher reads also says it builds no project. It names `--no-project` and why: a script without inline metadata would otherwise sync and build the repo's project. Merge it into that sentence; don't add a second one.

## The bar

- **Red on `main`, green after:** in a temp repo with SSSF installed from the head skill, the main checkout's `pyproject.toml` names a planted build backend (`backend-path = ["."]`) whose import writes a marker. `sh adws/sssf_run.sh .claude/skills/sssf/scripts/check_prices.py --help` writes no marker and no `.venv` or `uv.lock`. Run it under `UV_OFFLINE=1`, so no test reaches the network.
- **Red on `main`, green after:** in the same repo, a stand-in script with no `# /// script` block, launched through `sssf_run.sh`, through a recipe that uses `{{uv_run}}`, and through `own_uv_run()`'s argv, writes no marker. This pins the launch paths themselves, apart from any one script's metadata.
- **Stays green:** a script's own first line (`./adws/adw_prompt.py --help`) writes no marker in that repo.
- **Red on `main`, green after:** in a `mod sssf` repo whose `sssf.just` holds the bytes `b'\xff\xfe'`, and in a repo whose `justfile` does, `install.py --update` with a file to review exits 0, prints the launcher form of the take/keep commands, and prints the rest of its report.
- **Unchanged:** a script with a `# /// script` block still gets its declared dependencies through each launch path (use a dependency already in uv's cache, or a local `find-links` folder passed on the command line, never one from the project). Everything `tests/test_uv_no_config.py` and `tests/test_skill_script_launch.py` pin still holds.
- **The metadata test** from change 2 fails when a block is removed from `check_prices.py`.
- **Every existing test passes.**

## Running the tests

Run `tests/test_uv_no_config.py`, `tests/test_skill_script_launch.py`, `tests/test_launch_modes.py`, `tests/test_update.py` and the tests of the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- The hub's own `local.just`, `docs/sssf.md`, `README.md` and `docs/guide/*`, which the engineer changes. The hub's root `justfile` is the stamped template and follows by `just hub-update`.
- `agentsh_install.py` and `agentsh_guard.py`'s `uv run --directory <hub>` hint, which runs in the hub's install clone.
- `install.py`'s `MOD_LINE` regex not matching `mod sssf # comment`. It's unchanged since base, and agents can't write the justfile.
- A repo's own `quality.py` commands, which read the repo's project on purpose.
