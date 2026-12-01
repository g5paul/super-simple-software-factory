# SSSF's own uv calls read no project config, and `ref_moves` refuses uv host files

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The code is in `.claude/skills/sssf/templates/`: the template `justfile`, the `#!/usr/bin/env -S uv run` lines of the `adws/*.py` scripts, the `uv` calls SSSF makes from Python (`adws/adw_modules/worktree.py`, `sandbox.py`, `session.py` and any other), and `adws/adw_modules/permissions.py` (`ref_moves`, `_uv_host_file`), a guard module. Tests: `tests/test_secret_commits.py`, `tests/test_agent_commits.py` (both protected), and new tests where the planner puts them.

The engineer decided this on 2026-12-01, from two P2 rows in `docs/open.md`: the one that starts "An agent's commit of `uv.toml`, `.python-version`, `.python-versions` or a `.venv` path is now refused" and the one that starts "`pyproject.toml`'s `[tool.uv]` reaches the host".

## What's wrong

uv reads settings from the folder it runs in and the folders above it: `uv.toml`, `pyproject.toml`'s `[tool.uv]` table, `.python-version`, and a `.venv`. An agent controls those files in a run's worktree, and after `just merge` they are on the engineer's branch.

- `judge_commits` refuses an agent's commit of `uv.toml`, `.python-version`, `.python-versions` or a `.venv` path (spec 832439d7). A refused commit still leaves the file in the worktree, and `ref_moves`, which judges commits on refs other than the run's branch, doesn't apply that rule.
- `[tool.uv]` in `pyproject.toml` can't be refused, because agents change `pyproject.toml` all the time. Its `index-url` decides where uv gets SSSF's own packages (shown with uv 0.10.3, spec 832439d7), and `python-install-mirror` decides where it downloads a Python. The bypass-reviewer on spec eebfe345 committed `[tool.uv] find-links = ["wheels"]` and a fake `rich` wheel in a run's worktree. `uv run adws/adw_quality.py` there ran the wheel's code on the host before SSSF's `host_agents` refusal.
- A `.python-version` can name a program, which uv then runs as the interpreter.

SSSF's recipes and scripts need only what each script's inline `dependencies` list names, all from PyPI, and a Python. They need nothing from the project's uv settings.

## The change

1. **Every `uv` call SSSF makes on the host reads no project config.** This covers the template justfile's recipes, the scripts' `uv run` shebangs and `uv run` lines, and every `uv` that SSSF's Python starts on the host: `uv run --with`, `uv python find` and the rest. Each one passes `--no-config` (or sets `UV_NO_CONFIG=1`), so it ignores `uv.toml` and `[tool.uv]`. Its Python comes from somewhere an agent can't write, so a `.python-version`, `.python-versions` or `.venv` beside it or above it is never used. Find out with uv 0.10.3 which setting does that: `UV_PYTHON` set to a path resolved from the main checkout, `--no-python-version`-style flags, `--isolated` or another. Show in the spec, with a probe for each file, that it beats each one, including a `.python-version` that names a program and a `.venv` with its own `bin/python3`. Pick the smallest set of flags that passes every probe, and say why.
2. **The repo's own checks are unchanged.** The commands in a repo's `quality.py` (for example `uv run pytest`) run the repo's own code and use its own config on purpose. The planner names each `uv` call it leaves alone and why.
3. **`ref_moves` refuses uv host files** on every ref it judges, the way it already refuses secret files, with the same `carried` exception and the same refusal text as `judge_commits`.
4. **A repo with a private index.** A repo whose own `[tool.uv]` names a private index would no longer have SSSF's recipes use it. SSSF's dependencies come from PyPI, so that should cost nothing. Check whether any SSSF `uv` call needs the project's index, and say what to do if one does. `python-install-mirror` and an offline machine are the same question for the Python download.
5. **Docs.** `references/config.md` says SSSF's own `uv` calls read no project uv config and no `.python-version` or `.venv`, and drops the sentences that say a recipe reads them. The two P2 rows above go, or keep only what this change leaves open.

## The bar

- **Red on `main`, green after:** in a temp repo with SSSF installed, a worktree whose `pyproject.toml` has `[tool.uv] find-links` pointing at a folder with a fake `rich` wheel (its import writes a marker), and an `index-url` pointing nowhere. `just quality` run there, and `uv run adws/adw_quality.py` run there, never write the marker. Use a local find-links folder; no test reaches the network.
- **Red on `main`, green after:** the same for a `uv.toml` with the same settings, a `.python-version` naming a stand-in program that writes a marker, and a `.venv` whose `bin/python3` writes a marker. Each is tried in the worktree root and in a folder above the recipe.
- **Red on `main`, green after:** `ref_moves` refuses a commit on another ref that adds `uv.toml`, `.python-version`, `.python-versions` or a `.venv` path, at the root and in a subfolder, and passes a `carried` one.
- **Unchanged:** recipes in a repo with no uv files run as on `main`; the repo's own quality checks still read its config; a chain in a VM gets the same `UV_PYTHON` as on `main`.
- **Every existing test passes.**

## Running the tests

Run only the tests of the files the change touches, plus `tests/test_secret_commits.py` and `tests/test_agent_commits.py`, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- uv files that reach the engineer's branch through `just merge`. Once merged they are the branch's own config. Part 1 keeps SSSF's calls from reading them, and the diff shows them.
- The hub's own root `justfile`, which agents may not write. If it has the template's `uv run` lines, the spec lists them, and the engineer changes them after the merge.
- A builder's `justfile` in a subfolder of a worktree (`docs/open.md` has it).
