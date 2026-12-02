# Launch every chain through `sssf_run.sh`, and make the ADW scripts executable

Run it with `--worktree --sandbox openshell`, on the hub's own config. The change is in the skill's docs (`.claude/skills/sssf/cookbooks/*.md`, `references/config.md`), the modes of the `templates/adws/adw_*.py` files, and the installer (`scripts/install.py`) if it needs to keep a mode. None of it is guard code. The engineer decided it on 2026-12-02, from two `docs/open.md` rows: the P2 row that starts "The cookbooks launch chains with a bare `uv run adws/<chain>.py`" and the P3 row that starts "The ADW scripts' first line".

## What's wrong

Spec 105805b6 added `adws/sssf_run.sh`. It cleans `PATH` of relative entries, finds a Python of at least 3.11 with `uv python find --no-config --no-project --system`, and runs `uv run --no-config --python <it> <script> <args>`. So a launch through it reads no `uv.toml`, no `[tool.uv]`, no `.python-version` and no `.venv`. Each script's first line runs it, and the justfile's `uv_run` does the same.

1. **The docs launch around it.** 17 lines in the skill tell the operator to start a chain with a bare `uv run adws/<chain>.py`. Find them with `grep -rn 'uv run adws/' .claude/skills/sssf`. That form reads the folder's uv config. After `just merge`, an agent's `[tool.uv]` in `pyproject.toml` (`find-links`, `index-url`) is in the main checkout, and the operator's next launch installs and runs what it points at on the host.
2. **The first line never runs.** 16 of the 18 `templates/adws/adw_*.py` are mode 100644 (`adw_kill.py` and `adw_worktree.py` are 100755), so `./adws/adw_quality.py` exits 126. Three projects hit it after updating.

## The change

1. **Every doc launch goes through the launcher.** Each `uv run adws/<script>.py ...` in the cookbooks, `SKILL.md` and `references/` becomes `sh adws/sssf_run.sh adws/<script>.py ...`, which works at any file mode. Where a `just` recipe already does the same thing, the doc may name the recipe instead. The repo's own commands (`uv run pytest` in `quality.py` examples) stay as they are. Where `config.md` says "A bare `uv run adws/...` typed in a run's worktree still reads that folder's uv files: use the recipe there", it now says that a bare `uv run` reads the folder's uv config anywhere, in the main checkout too, and names the launcher.
2. **Every ADW script is executable.** Every `templates/adws/adw_*.py` is 100755 in git. `install.py` (new install and `--update`) leaves each installed script executable, including in a repo whose copy is 100644 today. Check whether `shutil.copy2` already keeps it, and whether the install's own commit records the mode.
3. **The launcher passes the arguments through unchanged.** Show with a test that `sh adws/sssf_run.sh adws/<script>.py` passes arguments with spaces, quotes, an empty string, and `--config path` through to the script exactly, and that `./adws/<script>.py` does the same.
4. **`docs/open.md`.** The two rows above go.

## The bar

- `grep -rn 'uv run adws/' .claude/skills/sssf` finds nothing outside tests and the sentence in `config.md` that warns about the bare form.
- In a temp repo with SSSF installed from the head skill, `./adws/adw_prompt.py --help` runs (exit 0), and `git ls-files -s adws/adw_*.py` shows 100755 for every script. The same after `install.py --update` over a copy installed at 100644.
- The argument test above passes.
- Every existing test passes.

## Running the tests

Run the tests of the files the change touches and `tests/test_update.py`, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- The hub's own root `justfile`, which runs `uv run adws/...` and which agents may not write. If it should change, the spec lists the lines and the engineer changes them.
- The text of `sssf_run.sh` and the guard modules.
