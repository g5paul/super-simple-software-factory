# Launch every chain through `sssf_run.sh`, and make the ADW scripts executable

Decided by the engineer on 2026-12-02, from two `docs/open.md` rows (P2 "The cookbooks launch chains with a bare `uv run adws/<chain>.py`", P3 "The ADW scripts' first line").

## What was found

- **Bare launches.** `grep -rn 'uv run adws/' .claude/skills/sssf` finds, outside tests:
  - 15 lines in the cookbooks and 2 in `references/config.md` (the 17 the request counts). `SKILL.md` has none.
  - 26 usage lines in the docstrings of the 18 `templates/adws/adw_*.py` (line 8 onward of each).
  - 2 lines in `scripts/make_adw.py` (the `HEADER` docstring, line 30, and the `run:` hint, line 114).
  - 1 line in `scripts/install.py` (line 740, the "no just?" hint). **Protected: the engineer's.**
  - `apps/visualizer/server/factory.test.ts:92` and two docstrings in `tests/test_git_dir_guard.py` are tests and stay.
- **Modes.** 16 of the 18 `templates/adws/adw_*.py` are 100644 in git; `adw_kill.py` and `adw_worktree.py` are 100755.
- **Does `shutil.copy2` keep the mode?** Yes. `install.py`'s `copy()` is `shutil.copy2`, which copies the permission bits, and `just sssf-update` copies the skill with `rsync -a`, which keeps them too. So once the templates are 100755:
  - a **new install** leaves every script executable, with no installer change;
  - `--update` leaves a script executable **only when it copies it**. A file whose bytes already equal the template takes the `sha256(dest) == entry["sha256"]` branch ("up to date") and is never touched, so its 100644 stays. The same holds for a script the repo changed (the "customized", "kept as reviewed" and "to review" branches).
  - This change also edits the docstring of all 18 scripts, so the first update after it replaces every untouched script and fixes the mode as a side effect. That is luck, not a rule: the installer still needs the fix below for the bar's "`--update` over a copy installed at 100644" case.
- **Does the install's own commit record the mode?** `install.py` makes no commit. The operator's `git add -A && git commit` (`cookbooks/install.md`, update step 5) records 100755 when `core.fileMode` is true, git's default on Linux and macOS. With `core.fileMode=false` git ignores the bit; the documented launch form `sh adws/sssf_run.sh adws/<script>.py` works at any mode, which is why the docs use it.
- **Protected.** `.claude/skills/sssf/scripts/install.py` is a shipped guard path the builder may not write. Its two changes, and the tests that only pass with them, are under `## For the engineer`. The builder's `writes` names `.claude/skills/sssf/`, so every other file below is the builder's.
- `templates/adws/sssf_run.sh` is not changed. It already ends `exec uv run --no-config --python "$py" "$@"`, which passes arguments through; the new test proves it.

## Builder steps

### 1. Cookbooks: every launch goes through the launcher

In each line below, replace `uv run adws/` with `sh adws/sssf_run.sh adws/` and change nothing else on the line (keep the `just` line beside it where there is one). Realign a trailing `#` comment only if the block's comments were aligned.

- `.claude/skills/sssf/cookbooks/install.md` lines 143, 196, 247
- `.claude/skills/sssf/cookbooks/update_modules.md` line 126
- `.claude/skills/sssf/cookbooks/onboard.md` line 54
- `.claude/skills/sssf/cookbooks/create_adw.md` line 122
- `.claude/skills/sssf/cookbooks/run_adw.md` lines 20, 21, 22, 23, 62, 91, 127
- `.claude/skills/sssf/cookbooks/sssf_overview.md` lines 78, 79

In `.claude/skills/sssf/cookbooks/run_adw.md`, directly after the first code block (the one with lines 20–23), add one short paragraph:

> Launch every chain this way, or with its `just` recipe, which does the same. `adws/sssf_run.sh` runs the script with `uv run --no-config` and a Python of 3.11 or later from outside the repo, so the launch reads no `uv.toml`, no `[tool.uv]`, no `.python-version` and no `.venv`. `./adws/<chain>.py` goes through the same launcher. Don't type a bare `uv run` of an `adws/` script: it reads the folder's uv config, in the main checkout too.

Write that paragraph so it does not contain the literal text `uv run adws/`.

Leave `uv run pytest`, `uv run .claude/skills/sssf/scripts/...` and every other `uv run` that is not followed by `adws/` as it is.

### 2. `.claude/skills/sssf/references/config.md`

Both are single very long lines; edit only the sentence named.

- **Line 995.** Replace the sentence
  `A bare `uv run adws/...` typed in a run's worktree still reads that folder's uv files: use the recipe there.`
  with
  `A bare `uv run adws/...` reads the folder's uv config (`uv.toml`, `[tool.uv]`, `.python-version`, `.venv`) anywhere, in the main checkout too: after `just merge`, an agent's `[tool.uv]` in `pyproject.toml` is there. Launch with `sh adws/sssf_run.sh adws/<script>.py ...`, with `./adws/<script>.py ...`, or with the recipe.`
  This is the one sentence in the skill that keeps the literal `uv run adws/`.
- **Line 751.** Replace `a bare `uv run adws/...` typed by hand still does.` with `a bare `uv run` of an `adws/` script typed by hand still does, in any checkout (see below).` so the line no longer holds the literal.
- In the same line 995, in the list `SSSF's own `uv` calls (the recipes, the scripts' first line through `adws/sssf_run.sh`, ...)`, no change is needed.

### 3. Script docstrings and `make_adw.py`

- In all 18 `.claude/skills/sssf/templates/adws/adw_*.py`, every docstring usage line that starts `    uv run adws/adw_` becomes `    sh adws/sssf_run.sh adws/adw_` (26 lines; `adw_trial.py` has 5, `adw_export.py` and `adw_worktree.py` 3 each). Docstring only: no code changes. In `adw_export.py` keep the three trailing `#` comments aligned with each other.
- `.claude/skills/sssf/scripts/make_adw.py`:
  - line 30 (`HEADER` docstring): `uv run adws/adw_{name}.py` → `sh adws/sssf_run.sh adws/adw_{name}.py`;
  - line 114: the hint prints `run: sh adws/sssf_run.sh adws/adw_{args.name}.py "your request"`;
  - after `dest.write_text(body)`, add `dest.chmod(dest.stat().st_mode | 0o111)` so a generated ADW is executable like the shipped ones.
- If any script's `--help` text is built from its docstring, it changes with it; nothing else to do.

### 4. Modes

Run, from the repo root:

```
chmod 755 .claude/skills/sssf/templates/adws/adw_*.py
```

Do not stage or commit. SSSF's own commit records the bit (`core.fileMode` is true here). Confirm with `git diff --summary -- .claude/skills/sssf/templates/adws/`, which must list `mode change 100644 => 100755` for these 16 files, and no mode change for any other file:

`adw_build.py`, `adw_build_review.py`, `adw_build_test.py`, `adw_document.py`, `adw_export.py`, `adw_plan.py`, `adw_plan_build.py`, `adw_plan_build_test.py`, `adw_plan_build_test_quality.py`, `adw_prompt.py`, `adw_quality.py`, `adw_sandbox_usage.py`, `adw_scout.py`, `adw_simple_sdlc.py`, `adw_tickets.py`, `adw_trial.py`.

Leave `sssf_run.sh` at 100644: it is always run as `sh .../sssf_run.sh`. If your edit tool rewrites a file at 0644, run the `chmod` after the docstring edits, and name the mode changes in your report so the reviewer looks for them.

### 5. New test file `.claude/skills/sssf/tests/test_launch_modes.py`

Module docstring in the style of the other test files (what it covers, then the "Run from the skill root" line). `SKILL = Path(__file__).resolve().parent.parent`. `pytestmark = pytest.mark.skipif(not shutil.which("uv"), reason="uv isn't installed")` for the tests that launch through uv; the mode and doc tests need no uv and must not be skipped (put the skip on the launching tests only). No new marker, no `conftest.py` change. Use `sys.executable` to run `install.py` and `make_adw.py`, as `tests/test_update.py` does. Read the first line from a template (`(SKILL/"templates/adws/adw_prompt.py").read_text().splitlines()[0]`), do not retype it.

Tests:

1. `test_every_template_script_is_executable` — for every `templates/adws/adw_*.py`: `stat().st_mode & 0o111 == 0o111`. Assert there are at least 18, so an empty glob can't pass.
2. `test_a_new_install_leaves_every_script_executable_and_git_records_it(tmp_path)` — `git init` in `tmp_path`, run `install.py --coding-agent claude_code` with `cwd=tmp_path`, then `git -c core.fileMode=true add -A` and `git ls-files -s -- 'adws/adw_*.py'`; every line starts with `100755`, and there are at least 18 lines.
3. `test_an_installed_script_runs_by_its_path(tmp_path)` — same install; `subprocess.run(["./adws/adw_prompt.py", "--help"], cwd=tmp_path)` exits 0 and prints `usage`. This is the bar's first check. It runs the real launcher and real `uv`, with the script's four dependencies, the same four the suite itself needs.
4. `test_make_adw_writes_an_executable_script(tmp_path)` — after an install into `tmp_path`, run `make_adw.py --name probe --agents scout` there; `adws/adw_probe.py` has `& 0o111 == 0o111`, and the printed hint contains `sh adws/sssf_run.sh adws/adw_probe.py`.
5. **The argument test.** A fixture builds `tmp_path/adws/` with a copy of `templates/adws/sssf_run.sh` (mode 0644, to show the mode does not matter) and `adws/adw_echo.py` (mode 0755): the templates' first line, an empty PEP 723 block (`# /// script`, `# dependencies = []`, `# ///`), then `import json, sys; print(json.dumps(sys.argv[1:]))`.

   ```python
   ARGS = ["two words", "it's", 'say "hi"', "", "--config", "path/to/other config.yaml",
           "a$b", "*", "back\\slash", "-x", "--", "last"]
   ```

   Parametrize over the launch forms, each with `cwd=tmp_path`, argv passed as a list (no `shell=True`):
   - `["sh", "adws/sssf_run.sh", "adws/adw_echo.py", *ARGS]`
   - `["./adws/adw_echo.py", *ARGS]`
   - `["sh", str(tmp_path/"adws/sssf_run.sh"), str(tmp_path/"adws/adw_echo.py"), *ARGS]` run with `cwd` set to another empty folder

   Assert exit 0 and `json.loads(stdout) == ARGS` exactly. Add one case with no arguments at all: the output is `[]`. Add one case where the script is 0644 and launched with `sh adws/sssf_run.sh`: it still runs.
6. `test_the_docs_launch_through_the_launcher` — walk every file under `SKILL`, skipping the folders `tests`, `node_modules`, `dist`, `.venv` and the tool caches, files ending `.test.ts`, and `scripts/install.py` (see `## For the engineer`). Collect `(relative path, line)` for every line containing `uv run adws/`. Assert the result is exactly one hit, in `references/config.md`, and that this line also contains `sh adws/sssf_run.sh adws/`. Read files as text with `errors="ignore"`; skip binary suffixes (`.png`, `.jpg`, `.ico`, `.woff2`) and anything over 2 MB. Leave a comment that the `scripts/install.py` skip goes when the engineer changes its line 740.

`tests/test_uv_no_config.py` already asserts every template's first line and `make_adw.HEADER`; neither changes, so it should pass untouched. If an existing test pins a docstring or the `run:` hint text, update that assertion to the new text and say so in the report. Do not weaken any other assertion.

### 6. `docs/open.md`

Delete the two table rows, whole:

- the row starting `| The cookbooks launch chains with a bare `uv run adws/<chain>.py`, which skips spec 105805b6's launcher` (line 102);
- the row starting `| The ADW scripts' first line (`#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" ...'`) runs only when the script is executable` (line 103).

Then add one P3 row in the same table and format, so the engineer's half is not lost:

> `install.py --update` leaves a script at 100644 when its bytes already equal the template (the "up to date" branch never touches it), and `install.py`'s "no just?" hint still prints a bare `uv run adws/adw_prompt.py`. `install.py` is a guard path, so both changes and their two tests are in spec `8de6f879_launcher-docs-exec-modes` under "For the engineer". Until then `sh adws/sssf_run.sh adws/<script>.py` works at any mode.

Leave the row at line 97 (what stays open after spec 8f68ed2d) as it is: it is still true.

### 7. Other docs

- `docs/concepts.md` line 23: if the sentence names the launch as `uv run adws/...`, change it to `sh adws/sssf_run.sh adws/...`. Nothing else in that file.
- Leave `docs/sssf.md` (its `# uv run adws/...` comments describe the hub's own `justfile`, which is the engineer's), everything under `docs/designs/` (records of past designs), `specs/`, and `app_docs/`.
- The repo keeps no CHANGELOG. `README.md` and `SKILL.md` hold no bare launch.
- **For the documenter:** older write-ups in `app_docs/` that show `uv run adws/<chain>.py` as the way to launch describe the old form; note it in the new write-up, don't edit them.

## Verification

From `.claude/skills/sssf` (the builder runs only these; the whole suite is verify's):

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_launch_modes.py tests/test_update.py tests/test_uv_no_config.py tests/test_host_python_floor.py tests/test_script_python.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

All pass. Then, from the repo root:

1. `grep -rn 'uv run adws/' .claude/skills/sssf` shows only: the one sentence in `references/config.md`, `scripts/install.py:740` (the engineer's), `apps/visualizer/server/factory.test.ts`, and files under `tests/`.
2. `git diff --summary -- .claude/skills/sssf/templates/adws/` lists exactly the 16 mode changes of step 4.
3. `git diff --stat` shows no change to `templates/adws/sssf_run.sh`, `scripts/install.py`, any file under `templates/adws/adw_modules/`, the root `justfile`, or `adws/`.
4. `docs/open.md` no longer has the two rows and has the new P3 row.

The repo's own test command (`uv run --directory .claude/skills/sssf ... pytest tests -q`) collects `tests/test_launch_modes.py`, so the plan adds no extra check.

What the builder's work does **not** reach, stated plainly: the bar's "the same after `install.py --update` over a copy installed at 100644" holds only for scripts the update replaces, and `grep` still finds `scripts/install.py:740`, until the engineer's change below.

## For the engineer

All of this touches protected paths; none of it is in the builder's steps.

### A. `.claude/skills/sssf/scripts/install.py`: keep every ADW script executable

A mode is not content, so set it on every branch, whether or not the file was copied. Add:

```python
def keep_executable(root: Path, pairs) -> None:
    """Every adws/adw_*.py runs by its first line, so it must be executable. copy2 keeps
    the template's mode, but an update never touches a file that is already current or
    that the repo changed, and a copy installed at 100644 would stay that way."""
    for _, dest in pairs:
        if dest.parent == root / "adws" and dest.name.startswith("adw_") \
                and dest.suffix == ".py" and dest.is_file() and not dest.is_symlink():
            mode = dest.stat().st_mode
            if mode & 0o111 != 0o111:
                dest.chmod(mode | 0o111)
```

Call it in `install()` after the copy loop (bind `targets(...)` to a name first, it is iterated inline today) and in `update()` after its loop, before `save_stamp`. It changes no stamp record: the hash is of the bytes. Optional: count the files it changed and print `  made executable: N` in the update report, so the operator knows why `git status` shows mode-only changes.

With `core.fileMode=false` git will not record the bit from `git add -A`. If that matters for a project, the update step in `cookbooks/install.md` can gain `git update-index --chmod=+x adws/adw_*.py`; not planned here, because the documented launch form works at any mode.

### B. `.claude/skills/sssf/scripts/install.py` line 740

```python
    print("     sh adws/sssf_run.sh adws/adw_prompt.py \"say hello\" --agent scout")
```

Then remove the `scripts/install.py` skip (and its comment) from `test_the_docs_launch_through_the_launcher` in `tests/test_launch_modes.py`.

### C. Tests that wait on A (add to `tests/test_launch_modes.py`)

```python
def test_update_makes_a_current_script_executable_again(tmp_path):
    """A copy installed at 100644 whose bytes equal the template: the update's
    'up to date' branch never copies it, so only the installer's own chmod fixes it."""
    git(tmp_path, "init", "-q")
    run_install(tmp_path, "--coding-agent", "claude_code")
    scripts = sorted((tmp_path / "adws").glob("adw_*.py"))
    for script in scripts:
        script.chmod(0o644)
    git(tmp_path, "-c", "core.fileMode=true", "add", "-A")
    assert all(l.startswith("100644") for l in git(tmp_path, "ls-files", "-s", "--", "adws/adw_*.py").splitlines())
    run_install(tmp_path, "--update")
    git(tmp_path, "-c", "core.fileMode=true", "add", "-A")
    lines = git(tmp_path, "ls-files", "-s", "--", "adws/adw_*.py").splitlines()
    assert len(lines) >= 18 and all(l.startswith("100755") for l in lines)
    assert subprocess.run(["./adws/adw_prompt.py", "--help"], cwd=tmp_path, capture_output=True).returncode == 0


def test_update_makes_a_script_the_repo_changed_executable(tmp_path):
    """A customized script is kept, bytes and all, and still gets the bit."""
    run_install(tmp_path, "--coding-agent", "claude_code")
    script = tmp_path / "adws" / "adw_scout.py"
    script.write_text(script.read_text() + "\n# ours\n")
    script.chmod(0o644)
    run_install(tmp_path, "--update")
    assert script.stat().st_mode & 0o111 == 0o111
    assert script.read_text().endswith("# ours\n")
```

(`git` and `run_install` are the helpers the builder's tests 2–4 already define; rename to match.) Then delete the P3 row step 6 added to `docs/open.md`.

### D. The hub's own root `justfile` (out of scope for the run)

These lines launch with a bare `uv run adws/...`. The template's recipes use `{{uv_run}}` for the same launches:

- lines 46, 48 (`demo`), 56, 60, 64, 68, 72, 76, 83, 87, 91, 95, 99, 103, 108 (the chain recipes)
- lines 131, 137, 141 (`adw_worktree.py` merge, rebase, discard), 149 (`adw_export.py`)
- lines 158, 162, 166, 170, 174 (`adw_trial.py`)
- lines 270 (`adw_sandbox_usage.py`), 275 (`adw_kill.py`)

Two more facts about the hub's own install, found while checking: `adws/sssf_run.sh` does not exist in the hub's `adws/`, and the hub's `adws/adw_prompt.py` is 100644. The hub's copy predates spec 105805b6's launcher, so the documented `sh adws/sssf_run.sh adws/...` does not work in the hub itself until its `adws/` is updated from the skill. `docs/sssf.md` lines 82, 165, 187, 205 and 215 quote the hub justfile's bare form in comments; change them with the justfile.
