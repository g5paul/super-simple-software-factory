# Launch the skill's own scripts through the launcher, in the docs and in `install.py`'s hints

Run it with `just guard-change specs/tasks/skill-scripts-through-launcher.md --worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The change is in `.claude/skills/sssf/scripts/install.py`, which is on the guard list because it copies every guard module into a project, so it goes through the guard chain. The rest is in the cookbooks, `references/config.md`, and the usage text of the other `scripts/*.py`. The engineer decided it on 2026-12-02, from the P3 row in `docs/open.md` that starts "`install.py --update`'s review hint still prints a bare `uv run`".

## What's wrong

Spec 8de6f879 moved every launch of an `adws/` script to `sh adws/sssf_run.sh adws/<script>.py`. The launcher cleans `PATH` of relative entries, finds a Python of at least 3.11 with `uv python find --no-config --no-project --system`, and runs `uv run --no-config --python <it> <script> <args>`. So it reads no `uv.toml`, no `[tool.uv]`, no `.python-version` and no `.venv`. A bare `uv run` reads all four from the folder it runs in. After `just merge`, an agent's `[tool.uv]` (`find-links`, `index-url`) is in the main checkout.

That spec's grep looked only for `uv run adws/`. The skill's own scripts are still launched bare, from the repo root, in three places:

1. **`install.py`'s printed hints.** When `--update` leaves a file to review, it prints `uv run .claude/skills/sssf/scripts/install.py --update --take <path>` and `--keep <path>`. A failed stamp check prints `uv run .claude/skills/sssf/scripts/install.py --update`. The operator copies these lines, in the main checkout. The template justfile already has `just take PATH` and `just keep PATH`, which launch through `{{uv_run}}`.
2. **The cookbooks and `config.md`.** `install.md` has 8 such lines (`--update`, `--take`, `--keep`, `--container`, the first install), and `create_adw.md`, `create_config.md`, `onboard.md`, `run_adw.md`, `trial.md` and `config.md` have more. Find them with `grep -rnE 'uv run [^-]*\.claude/skills/sssf/scripts/|uv run <skill>' .claude/skills/sssf`.
3. **The other scripts' usage text** (`make_adw.py`, `make_config.py`, `check_prices.py`, `e2b_template.py`, `openshell_gateway.py`, `openshell_image.py`) and `install.py`'s own docstring, and the message in `templates/adws/adw_modules/trial.py` that names `--add-roster`.

## The change

1. **Each bare launch of a skill script goes through a launcher.** In an installed repo, `sh adws/sssf_run.sh .claude/skills/sssf/scripts/<script>.py ...`, or the `just` recipe that does the same (`just take`, `just keep`, `just sssf-update`). Before the first install, `adws/sssf_run.sh` doesn't exist yet: use the skill's own copy, `sh .claude/skills/sssf/scripts/sssf_run.sh .claude/skills/sssf/scripts/install.py ...`, and check that it works from the repo root with the skill in either place the install cookbook names (in the repo, or in the user's `~/.claude/skills`). Say in the spec which form each line gets and why.
2. **`install.py`'s review hint names the recipes.** `just take <path>` and `just keep <path>`. A repo whose own justfile loads SSSF's recipes with `mod sssf` (`loads_module`) calls them differently: check how, and print the form that works in that repo. The stamp-check message gets the launcher form too.
3. **`config.md`** says in one place that a bare `uv run` of any SSSF script, under `adws/` or the skill's `scripts/`, reads the folder's uv config, and names the launcher. Merge it with the existing sentence from spec 8de6f879 rather than adding a second one.
4. **`docs/open.md`.** The P3 row above goes.

## The bar

- `grep -rnE 'uv run [^-]*\.claude/skills/sssf/scripts/|uv run <skill>' .claude/skills/sssf` finds nothing outside `tests/`, the warning sentence in `config.md`, and the lines this brief leaves out of scope below.
- In a temp repo with SSSF installed from the head skill, where `--update` leaves a file to review: the update's output names the recipe form, and running exactly the printed `take` and `keep` commands clears the file (`to review: 0`). The same in a repo whose justfile uses `mod sssf`.
- A first install run exactly as `install.md` now says works from a temp repo root, with `[tool.uv] find-links` in its `pyproject.toml` pointing at a folder with a fake `rich` wheel whose import writes a marker. No marker is written. Use a local find-links folder; no test reaches the network.
- `tests/test_launch_modes.py`'s docs test, or a new test beside it, fails on a bare `uv run .claude/skills/sssf/scripts/` line in the skill's docs or printed hints.
- Every existing test passes.

## Running the tests

Run `tests/test_launch_modes.py`, `tests/test_update.py`, and the tests of the files the change touches, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- `scripts/agentsh_install.py` and `templates/adws/adw_modules/agentsh_guard.py`, which launch `agentsh_install.py` with `uv run --directory <hub>`, in the hub's checkout, not the project's. `agentsh_guard.py` is guard code. List them in the spec if they should change.
- The text of `sssf_run.sh`, and the hub's own `local.just` and `docs/sssf.md`, which the engineer changes.
- A repo's own docs outside the skill copy (`docs/open.md` has a row for listing those in the update's report).
