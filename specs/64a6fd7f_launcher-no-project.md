# SSSF's launcher builds no project: `--no-project`, inline metadata on `check_prices.py`, and a `review_commands()` that never raises

Brief: `specs/tasks/launcher-no-project.md` (second run of it; the first was guard run ed1fed68).

## Summary

Three small changes and one doc sentence, all under `.claude/skills/sssf/`:

1. Every host `uv run` SSSF makes passes `--no-project`: `templates/adws/sssf_run.sh`, `scripts/sssf_run.sh`, the template `justfile`'s `uv_run`, and `utils.own_uv_run()`.
2. `scripts/check_prices.py` gets a `# /// script` block, and a test fails when a script the docs or a hint launch through the launcher has none.
3. `review_commands()` in `scripts/install.py` catches a read or decode error on the recipe file and prints the launcher form. Nothing else in `install.py` changes.
4. One sentence in `references/config.md` names `--no-project`.

## Threat model

- The agent runs as the engineer's own user. In a worktree, or by a commit that `just merge` lands in the main checkout, it can leave any file no rule refuses. A `pyproject.toml` with `build-backend = "planted"` and `backend-path = ["."]`, plus `planted.py`, is such a pair: `judge_commits` refuses `uv.toml`, `.python-version(s)` and `.venv/`, not `pyproject.toml`.
- On `main`, the engineer's next `sh adws/sssf_run.sh .claude/skills/sssf/scripts/check_prices.py` (the form its own usage text gives) makes uv sync that project, because the script has no inline metadata: uv writes `.venv` and `uv.lock` and imports `planted.py` on the host. `--no-config` doesn't stop project discovery.
- The agent can also change bytes in files that aren't protected. `justfile` and `sssf.just` are protected, so an agent can't write them, but an engineer's editor can leave a non-UTF-8 byte there, and `install.py` then meets it.
- What this change can't stop at its level: the agent has the engineer's uid, so anything it runs itself inside its own call (its own `uv run`, its own build) is not this guard's to stop; that's the sandbox's and the rules' job. A bare `uv run <script>` typed by the engineer still discovers the project. The repo's own checks (`uv run pytest` in `quality.py`) read and build the project on purpose.

## Baseline

`main` at `e22cb46` ("Brief v2: keep install.py's justfile reads as they are; open.md row for a symlinked .gitignore"). Every finding is judged against that commit.

Measured on the baseline with uv 0.10.3 under `UV_OFFLINE=1`, in a folder holding the planted `pyproject.toml`:

| Command | Result |
|---|---|
| `uv run --no-config --python <py> plain.py` (no block) | backend imported, marker written, `.venv` and `uv.lock` made |
| `uv run --no-config --no-project --python <py> plain.py` | ran; no marker, no `.venv`, no `uv.lock` |
| `uv run --no-config --no-project --python <py> meta.py` (has a block) | ran; no warning printed |
| the same with `--find-links <dir> --default-index file://<empty>` and `dependencies = ["rich"]` | the local wheel was installed and imported |
| `... --no-project --directory <dir> meta.py`, and `plain.py` | ran; nothing written in `<dir>` |
| `... --no-project -q python -I -` (stdin), and `python -I -c` | ran |
| `... --no-project --no-project ...` | **exit 2**: "the argument '--no-project' cannot be used multiple times" |

The last row is why the `rosters` and `login-check` recipes must lose their own `--no-project` in the same change.

Measured on the baseline's `install.py`, for the "same as `main`" cases (`rc`, and the files that differ after the run):

| Case | `--update` | `--force` |
|---|---|---|
| plain repo, `justfile` = stamped template + `b"\n# caf\xe9\n"`, own `sssf.just` (file / symlink to a file outside / directory) | rc 1, `UnicodeDecodeError`, nothing changed | rc 1, `UnicodeDecodeError`, nothing changed |
| `mod sssf` repo, `justfile` = `b"\xff\xfe"` + UTF-16LE text | rc 1, nothing changed | rc 1, nothing changed |
| `mod sssf` repo, `justfile` = `b"mod sssf 'sssf.just'\r\rmine:\r    echo mine\r"` | rc 0, nothing changed | rc 0; only `adws/adw_sssf_config/sssf.config.yaml` and `stamp.json` differ; `justfile` kept |
| `mod sssf` repo, bad byte on the `mod` line (`mod sssf\xff`, `mod\xa0sssf`, `'sssf.just'\xe9`) | rc 1, nothing changed | rc 1, nothing changed |

("Nothing changed" covers the repo outside `.git`, the outside file, and the stamp.)

## Bar

Against `e22cb46`. The change must:

- **Red on `main`, green after.** In a temp repo with SSSF installed from the head skill, whose main checkout holds the planted `pyproject.toml` and `planted.py`: `sh adws/sssf_run.sh .claude/skills/sssf/scripts/check_prices.py --help` exits 0, writes no marker, no `.venv`, no `uv.lock`. Under `UV_OFFLINE=1`.
- **Red on `main`, green after.** In the same repo, a stand-in script with **no** `# /// script` block writes no marker and makes no `.venv` or `uv.lock` when launched through `sh adws/sssf_run.sh`, through a recipe that uses `{{uv_run}}`, and through `own_uv_run()`'s argv.
- **Stays green.** `./adws/adw_prompt.py --help` writes no marker there.
- **Red on `main`, green after.** In a `mod sssf` repo whose `sssf.just` holds `b'\xff\xfe'`, `install.py --update` with a file to review exits 0, prints the launcher form of the take and keep lines, and prints the rest of its report.
- **Same as `main`.** In every case of the second table above, `--update` and `--force` leave the repo's files, the outside file and the stamp byte for byte as `main` does (the table's outcomes). Each case is a test.
- **Unchanged.** A script with a block still gets its declared dependency through each of the three launch paths, from a local `--find-links` folder passed on the command line. Everything `tests/test_uv_no_config.py` and `tests/test_skill_script_launch.py` pin still holds.
- **The metadata test** fails when the block is removed from `check_prices.py`.
- **Every existing test passes** (after the text pins listed in step 6 are moved to the new argv).

It must never, where the baseline does otherwise: keep an agent's file, run agent code, or delete or overwrite an engineer's file. In particular no read of `justfile` or `sssf.just` outside `review_commands()` becomes lenient.

## Files to change

All paths are from the repo root. The builder is `guard_builder`; every path here is under `.claude/skills/sssf/`, which its `writes` covers.

### 1. `.claude/skills/sssf/templates/adws/sssf_run.sh` and `.claude/skills/sssf/scripts/sssf_run.sh`

Last line becomes:

```sh
exec uv run --no-config --no-project --python "$py" "$@"
```

Add one comment line above it saying why: a script with no `# /// script` block would otherwise make uv sync and build the project in the folder (`.venv`, `uv.lock`, its build backend). Keep the two files byte-identical (`cmp` them). The first line of every script is ≤127 bytes and doesn't change.

### 2. `.claude/skills/sssf/templates/justfile`

- `uv_run :=` ends `uv run --no-config --no-project --python "$py"'`.
- Extend the comment block above it by one sentence: `--no-project` stops uv from syncing and building the repo's project for a script with no inline metadata.
- `rosters` (line 130): `{{uv_run}} --no-project -q --with pyyaml python -I -` → `{{uv_run}} -q --with pyyaml python -I -`.
- `login-check` (line 333): drop its `--no-project` the same way.
- Change nothing else. The header comment at lines 10–17 can gain "no project" if it reads naturally; optional.

Callers of `{{uv_run}}`, each checked: every `adws/adw_*.py` recipe (each template ADW has a block); `rosters` and `login-check` (`python -I`, already project-less); `openshell_image.py`, `openshell_gateway.py`, `e2b_template.py` (blocks); the agentsh recipe's `--directory <hub> .../agentsh_install.py` (block; `--no-project --directory` measured to work); `sssf-update`, `take`, `keep` (`install.py`, block). None needs the repo's project.

### 3. `.claude/skills/sssf/templates/adws/adw_modules/utils.py`

```python
def own_uv_run(*args: str, python: str | None = None) -> list[str]:
    """argv of a host `uv run` that reads no uv.toml, pin file or .venv, and builds no project."""
    return ["uv", "run", "--no-config", "--no-project", "--python", python or host_python(), *args]
```

Add a third bullet to the comment above `HOST_PYTHON_FIND` (line ~137): `--no-project` stops the sync and build of the folder's project for a script with no inline metadata.

Callers, each checked: `worktree.py:713` (`adws/adw_quality.py`), `trial.py:490` (`adws/<chain>.py`), `sandbox_remote.py:422` (`--quiet --with <sdk> <the running ADW>`). All run an SSSF script with a block. No caller passes `--no-project` itself (grep confirms; keep it so, a duplicate is exit 2).

### 4. `.claude/skills/sssf/scripts/check_prices.py`

Insert after the first line (`#!/usr/bin/env python3`, unchanged) and before the docstring:

```python
# /// script
# requires-python = ">=3.11"
# dependencies = []
# ///
```

It imports only the standard library, and 3.11 is SSSF's floor (the launcher's `--python` is ≥3.11 already). `tests/test_check_prices.py` loads it with `importlib` and is unaffected.

The other `scripts/*.py` and `templates/adws/*.py` without a block, left as they are (say so in the build report, and confirm each with a grep):

| File | How it's launched |
|---|---|
| `.claude/skills/sssf/scripts/statusline.py` | `python3 <path>` from Claude Code's settings |
| `.claude/skills/sssf/scripts/script_python.py` | imported by other scripts, never launched |
| `.claude/skills/sssf/scripts/agentsh_prune.py` | as root, from a systemd unit |

Every `templates/adws/*.py` already has a block.

### 5. `.claude/skills/sssf/scripts/install.py` — `review_commands()` only

```python
def review_commands(root: Path) -> tuple[str, str]:
    """The take and keep lines the update prints for a file left to review.

    Never raises on the recipe file: one it can't read or decode gets the launcher
    form, as when the recipes are missing. Only this function reads leniently."""
    module = loads_module(root)
    recipes = root / (MODULE if module else "justfile")
    try:
        text = recipes.read_text() if _in_repo(root) and recipes.is_file() else ""
    except (OSError, UnicodeError):
        text = ""
    if (re.search(r"^take PATH:", text, re.MULTILINE)
            and re.search(r"^keep PATH:", text, re.MULTILINE)):
        j = "just sssf" if module else "just"
        return f"{j} take <path>", f"{j} keep <path>"
    launch = own_launch(root)
    return f"{launch} --update --take <path>", f"{launch} --update --keep <path>"
```

Rules for this step:

- The diff of `install.py` touches `review_commands()` and nothing else. `loads_module()`, `targets()`, `MOD_LINE`, `install()`, `update()` stay byte-identical. No `errors=`, no binary read, no fallback anywhere else.
- The `loads_module(root)` call inside `review_commands()` stays strict and outside the `try`. `update()` has already called it twice before any write, so it has decoded the `justfile` by then.

The other files `install.py` reads from the repo during `--update`, for the build report. **Change none of them.**

| Read | Where | On error |
|---|---|---|
| `adws/adw_sssf_config/stamp.json` | `read_stamp()` | caught: refuses with a message, exit 1, **before** any write |
| `adws/adw_sssf_config/sssf.config.yaml` | `update()`, `config_text` | raises, **before** any write |
| `justfile` | `loads_module()` in `targets()`, then in `update()` | raises, **before** any write |
| each stamped destination (`sha256(dest)`) | the copy loop | raises mid-loop: **after** the copies made so far, before `save_stamp` |
| a dropped file's bytes | `retire()` | its own handling; after the copy loop, before `save_stamp` |
| git's view of the skill | `skill_version()`, `skill_change()` | caught (`check=False`); no raise |
| `.gitignore` | `ensure_gitignore()` | raises **after** `save_stamp` and the copies |
| the registry (`SSSF_REGISTRY`, outside the repo) | `register()` | caught, prints one line |
| `justfile` or `sssf.just` | `review_commands()` | **this change**: caught, launcher form printed |
| `.githooks/pre-push`, git config | `hook_steps()` | `is_file()` and `check=False`; no raise |

### 6. Existing tests that pin the old argv text

`--no-project` sits between `--no-config` and `--python`, so these pins move. Change the expected text only, never what a test proves. Before finishing, grep `tests/` for `--no-config` and for stand-in `uv` programs that read `$1`…`$5`, in case one is missing here.

- `.claude/skills/sssf/tests/test_uv_no_config.py`: line 173 `head` gains `"--no-project"` (then `seen[0][:6] == head`, `seen[0][6]`, `seen[1][:6]`, `seen[1][6:8]`); line 205 expects `'exec uv run --no-config --no-project --python "$py" "$@"'`.
- `.claude/skills/sssf/tests/test_host_python_floor.py:137`: the Python is at index 5 now (or assert on the value after `"--python"`).
- `.claude/skills/sssf/tests/test_engineer_recipes.py` lines 110, 122, 139: `uv run --no-config --no-project --python /stand-in/python ...`.
- `.claude/skills/sssf/tests/test_vm_files_on_host.py` lines 170 and 202: argv gains `"--no-project"`.
- `.claude/skills/sssf/tests/test_openshell_gateway.py:315`: the stand-in `uv` compares `"$1 $2 $3 $4 $5 $6"` with `run --no-config --no-project --python /stand-in/python ...`.
- `.claude/skills/sssf/tests/test_openshell_setup_refuses.py:126`: same text.

### 7. New test file `.claude/skills/sssf/tests/test_launcher_no_project.py`

Docstring: the baseline (`e22cb46`), what each group pins, and the run command in the form the other test files give. Reuse `SHEBANG`, `fake_wheel`, `env` shape from `tests/test_uv_no_config.py` and `copy_skill`, `make_repo`, `sh`, `flag`, `printed`, `FORM_A`, `FORM_S`, `needs_tools` from `tests/test_skill_script_launch.py` by import. Every test runs under `UV_OFFLINE=1` with its own `UV_CACHE_DIR` and `SSSF_REGISTRY` in `tmp_path`. The config is the shipped `templates/sssf.config.yaml` roster that `install.py` stamps, never a test-only one.

Helper `plant_backend(repo, marker)`: writes `pyproject.toml`

```toml
[project]
name = "x"
version = "0"
[build-system]
requires = []
build-backend = "planted"
backend-path = ["."]
```

and `planted.py`, whose import appends to `marker`. Helper `clean(repo, marker)` asserts no marker, no `repo/.venv`, no `repo/uv.lock`.

**A. Launch paths (the installed repo from `make_repo`, then `plant_backend`).**

1. `test_check_prices_builds_no_project`: `sh adws/sssf_run.sh .claude/skills/sssf/scripts/check_prices.py --help` → rc 0, `clean`. Red on `main`.
2. `test_a_script_with_no_block_builds_no_project[launcher|recipe|own_uv_run]`: a stand-in `plain.py` (no block; appends to `repo/ran`).
   - `launcher`: `sh adws/sssf_run.sh plain.py`.
   - `recipe`: write `local.just` in the repo with a recipe `standin:` whose body is `{{uv_run}} plain.py`, then `just standin` (the stamped `justfile` imports `local.just`).
   - `own_uv_run`: `subprocess.run([*utils.own_uv_run(str(repo / "plain.py"))], cwd=repo)`, with `utils` imported from the head templates as `test_uv_no_config.py` does.
   Each: rc 0, `ran` written, `clean`. Red on `main`.
3. `test_a_scripts_own_first_line_builds_no_project`: `./adws/adw_prompt.py --help` → `clean`. Green on `main` too. (Assert on the marker and files; under an empty offline cache the script's own dependencies may not resolve, so don't assert rc 0 unless it holds on `main`.)
4. `test_a_declared_dependency_still_arrives[launcher|recipe|own_uv_run]`: `fake_wheel(tmp_path / "wheels", got)`; a stub with `dependencies = ["rich"]` that imports `rich`; pass `--find-links <wheels> --default-index file://<empty dir>` on the command line before the script, in each path. rc 0 and `got` exists. Run it in the planted repo and assert `clean` too.
5. `test_the_recipes_pass_no_project_once`: in `templates/justfile`, the `uv_run :=` line contains `--no-project` after `uv run`, and no line contains `{{uv_run}} --no-project`. `test_the_two_launchers_are_identical`: only if no existing test already compares the two `sssf_run.sh` files.

**B. Metadata.**

Helper `launched(skill: Path) -> set[str]`: walks the skill's text files with the same skips as `test_no_bare_uv_run_of_a_skill_script_in_the_docs_and_hints` (so `tests/` is skipped), and collects each `*.py` path that follows `sssf_run.sh ` or `{{uv_run}} ` on a line, options between them allowed. It maps `adws/<name>.py` to `templates/adws/<name>.py` and `.claude/skills/sssf/scripts/<name>.py`, `<skill>/scripts/<name>.py` and `$dest/scripts/<name>.py` to `scripts/<name>.py`, and drops placeholders (`<script>.py`) and files the skill doesn't ship. Helper `without_block(skill)` returns the launched files with no PEP 723 block (`^# /// script$` … `^# ///$`).

6. `test_every_launched_script_has_a_block`: `without_block(SKILL) == []`, and `launched(SKILL)` includes `scripts/check_prices.py` and `scripts/install.py` (so the scan can't pass by finding nothing).
7. `test_the_metadata_test_sees_a_missing_block`: copy the skill's text (scripts, templates, references, cookbooks, `SKILL.md`) to `tmp_path`, strip the block from `check_prices.py`, assert `without_block(copy) == ["scripts/check_prices.py"]`.
8. `test_the_scripts_without_a_block_are_the_known_three`: among `scripts/*.py` and `templates/adws/*.py`, exactly `statusline.py`, `script_python.py`, `agentsh_prune.py` have no block, and none of the three is in `launched(SKILL)`.

**C. `review_commands()`.**

9. `test_an_undecodable_sssf_just_prints_the_launcher_form`: `make_repo` with `"mod sssf 'sssf.just'\n\nmine:\n    echo mine\n"`, `flag(repo)`, run `FORM_A --update` once as the control and keep the lines after its keep line. Write `b"\xff\xfe"` to `sssf.just`, run again: rc 0, no `Traceback` in stderr, `printed()` gives `FORM_A --update --take <path>` and `FORM_A --update --keep <path>`, and the lines after the keep line equal the control's. Red on `main` (rc 1).
10. `test_review_commands_survives_a_file_it_cannot_read`: load `install.py` with `importlib`, monkeypatch `_in_repo` to return `True` and `Path.read_text` to raise `PermissionError` for the recipe file; `review_commands(root)` returns the launcher form.

**D. Same as `main`.** One parametrized test over case × (`--update`, `--force`), with a `snapshot()` of every file's bytes (and each symlink's target) under the repo outside `.git` and `__pycache__`, plus the outside folder. Expected outcomes are the second Baseline table, written into the test as data:

- `plain-file`, `plain-link`, `plain-dir`: install a plain repo, append `b"\n# caf\xe9\n"` to `justfile`, then make `sssf.just` an engineer's file / a symlink to `tmp_path/outside/target.just` / a directory holding one file. Both modes: rc 1, `UnicodeDecodeError` in stderr, snapshot identical.
- `utf16`: `mod sssf` repo, `justfile` = `b"\xff\xfe" + text.encode("utf-16-le")`. Both modes: rc 1, snapshot identical.
- `ff`, `a0`, `e9`: `b"mod sssf\xff 'sssf.just'\n..."`, `b"mod\xa0sssf 'sssf.just'\n..."`, `b"mod sssf 'sssf.just'\xe9\n..."`. Both modes: rc 1, snapshot identical.
- `cr-only`: `b"mod sssf 'sssf.just'\r\rmine:\r    echo mine\r"`. `--update`: rc 0, snapshot identical. `--force`: rc 0, `justfile` and `sssf.just` bytes identical, and the only paths that differ are `adws/adw_sssf_config/sssf.config.yaml` and `adws/adw_sssf_config/stamp.json`.

These pass on `main` and must pass after. They exist to fail if a later change makes a justfile read lenient.

### 8. `.claude/skills/sssf/references/config.md`

In the paragraph that starts "An agent's commit that adds, changes or deletes a file named `uv.toml`" (line ~995), change the one sentence that begins "SSSF's own `uv` calls (the recipes, the scripts' first line through `adws/sssf_run.sh`, …) pass `--no-config` and an absolute `--python` …". Merge into it, as one sentence still: they also pass `--no-project`, so they build no project, because a script without inline metadata would otherwise make uv sync and build the repo's project (`.venv`, `uv.lock`, the build backend `pyproject.toml` names). Add no second sentence. `test_no_bare_uv_run_of_a_skill_script_in_the_docs_and_hints` expects exactly one hit in this file; keep it at one.

## Docs this change makes out of date

- `.claude/skills/sssf/references/config.md`: step 8.
- Comments and docstrings: `sssf_run.sh` (both), the `uv_run` comment in `templates/justfile`, the comment above `HOST_PYTHON_FIND` and `own_uv_run()`'s docstring in `utils.py`, `review_commands()`'s docstring. All in the steps above.
- `check_prices.py`'s usage text already gives the launcher form; no change.
- The repo keeps no CHANGELOG.
- For the documenter: `app_docs/` write-ups for specs 1a820ecc and 8de6f879 describe the launcher as `uv run --no-config --python`; note that it now also passes `--no-project`. The builder does not edit `app_docs/`.

## `uv` calls left alone, and why

| Call | Why |
|---|---|
| `uv python find --no-config --no-project --system` in both `sssf_run.sh`, `uv_run`, `utils.HOST_PYTHON_FIND`, and the VM-Python lookup in `sandbox_remote.py` | already `--no-project` |
| `uv python install` / `uv python find` in `sandbox_openshell.py:166-167`, `uv --version` in `sandbox_remote.py:161` | run inside the sandbox VM, not on the host |
| `quality.py`'s `uv run pytest` and the other placeholders; `templates/repo.yaml`'s example | the repo's own checks, which read the project on purpose |
| `agentsh_guard.py:61` `INSTALL` hint, `:715` `uv sync` hint, `agentsh_install.py`'s usage text | printed text, run in the hub's install clone; out of scope in the brief |
| `permissions.py:990` comment | still true; a comment only |

## Verification

From the repo root. `uv` and `just` must be on PATH (both already are; no new tool).

1. The two launchers match: `cmp .claude/skills/sssf/templates/adws/sssf_run.sh .claude/skills/sssf/scripts/sssf_run.sh`.
2. The focused tests, the way the hub's own test command runs the suite:

   ```sh
   uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_launcher_no_project.py tests/test_uv_no_config.py tests/test_skill_script_launch.py tests/test_launch_modes.py tests/test_update.py tests/test_engineer_recipes.py tests/test_host_python_floor.py tests/test_vm_files_on_host.py tests/test_openshell_gateway.py tests/test_openshell_setup_refuses.py tests/test_check_prices.py -q -p no:cacheprovider -m 'not pushes and not host_only'
   ```

3. Red on the baseline: with the builder's new test file in place and the four source files as on `e22cb46`, groups A.1, A.2 and C.9 fail and group D passes. Say in the build report how that was shown (for example by running the new file against a copy of the baseline skill made with `git archive e22cb46 .claude/skills/sssf`).
4. `git diff e22cb46 -- .claude/skills/sssf/scripts/install.py` shows hunks inside `review_commands()` only.
5. The whole skill suite is left to the verify phase (the hub's `skill_test` quality check).

## Out of scope

Old holes this change leaves open; a reviewer should file them as such.

- A bare `uv run <script>` typed by hand still discovers and builds the project, and reads `uv.toml`, pin files and `.venv`. `config.md` already says to use the launcher.
- The repo's own `quality.py` checks build the repo's project on the host by design.
- `agentsh_install.py` and `agentsh_guard.py`'s `uv run --directory <hub>` hint.
- `install.py`'s `MOD_LINE` not matching `mod sssf # comment`.
- A `mod sssf` repo whose `justfile` is UTF-16LE **without** a byte-order mark decodes as UTF-8 text with NULs, so `loads_module()` is false and `--force` overwrites the engineer's `justfile` with the template. Measured on `e22cb46`; head does the same. Not pinned by a test, so a fix isn't blocked.
- An unreadable or non-UTF-8 `sssf.config.yaml` or `.gitignore`, or an unreadable stamped file, still ends `--update` with a traceback (see the table in step 5; `.gitignore`'s comes after the writes).
- `statusline.py`, `script_python.py` and `agentsh_prune.py` have no block and aren't launched through the launcher.
- A relative `PATH` entry still reaches the final `uv` (`docs/open.md` row 150).
- The hub's `local.just`, `docs/sssf.md`, `README.md`, `docs/guide/*`.

## For the engineer

Protected paths outside `.claude/skills/sssf/`; the builder touches none of them.

- **The hub's own install** (`adws/sssf_run.sh`, `adws/adw_modules/utils.py`, the root `justfile`) follows with `just hub-update` after the merge. Until then the hub's launcher still builds a project.
- **A duplicate `--no-project` is exit 2.** After `hub-update`, any recipe of your own that writes `{{uv_run}} --no-project ...` fails with "the argument '--no-project' cannot be used multiple times". The hub's `local.just` has none today (its six `{{uv_run}}` recipes run scripts that each have a block, so they keep working). A project that kept its own edited `justfile` through `just keep` has a matching `uv_run` and recipes in one file, so it stays consistent; a project `local.just` that copied the `rosters` pattern needs the flag dropped when it updates.
- **`docs/open.md`**: a row for the UTF-16-without-BOM `--force` overwrite above, if you want it tracked.
- **`docs/guide/customize.md:83`** already gives the launcher form for `check_prices.py`; no change needed.
