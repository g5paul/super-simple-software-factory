# Launch the skill's own scripts through the launcher, in the docs and in `install.py`'s hints (v2)

Source brief: `specs/tasks/skill-scripts-through-launcher.md`. Chain: guard change, builder `guard_builder`. This replaces `specs/1a820ecc_skill-scripts-launcher.md` after spec review 1. Two things changed: the first-install test now plants `.python-version` and `.venv` as well as `[tool.uv]`, so it can fail, and the rich-stub control is gone; and Out of scope has two more old holes (the recipe form's `PATH` and `.env` exposure, and form S ignoring a `uv.toml` mirror).

## Problem

Spec `specs/8de6f879_launcher-docs-exec-modes.md` moved every launch of an `adws/` script to `sh adws/sssf_run.sh adws/<script>.py`. Its grep looked only for `uv run adws/`. The skill's own scripts under `.claude/skills/sssf/scripts/` are still launched with a bare `uv run` from the repo root, which reads the folder's `uv.toml`, `[tool.uv]`, `.python-version` and `.venv`. After `just merge`, an agent's `[tool.uv]` is in the main checkout. The bare form is in three places:

1. `install.py`'s printed hints (the review hint after `--update`, and the malformed-stamp refusal).
2. The cookbooks and `references/config.md`.
3. The usage text of the other `scripts/*.py`, `install.py`'s docstring (also its `--help` text), and the `--add-roster` message in `templates/adws/adw_modules/trial.py`.

## Baseline

`main` at `b466c27` ("bypass-reviewer: clone the hub with --no-hardlinks"). Every finding is judged against that commit.

What the baseline does, checked by hand while planning:

- `scripts/sssf_run.sh` and `templates/adws/sssf_run.sh` are byte-identical.
- `sh .claude/skills/sssf/scripts/sssf_run.sh .claude/skills/sssf/scripts/install.py --coding-agent claude_code` installs from a temp repo root that has a hostile `[tool.uv]` in `pyproject.toml`, with `UV_OFFLINE=1` and an empty `UV_CACHE_DIR`. So does `sh ~/.claude/skills/sssf/scripts/sssf_run.sh ~/.claude/skills/sssf/scripts/install.py ...` with the skill only under `$HOME`.
- In a repo that has the skill copy at `.claude/skills/sssf/` and a flagged file, `just keep <path>` and `just take <path>` clear it (`to review: 0`). In a repo whose justfile has `mod sssf 'sssf.just'`, the working form is `just sssf take <path>` and `just sssf keep <path>` (`just sssf::take <path>` works too; print the space form, which is what the template's own `just` variable and `install.py`'s next steps already use).
- The `take` and `keep` recipes hardcode `.claude/skills/sssf/scripts/install.py`. They fail in a repo with no skill copy there (skill in `~/.claude/skills`, or `install.py` run from the hub's source by hand).
- The `--update` output at the baseline prints `uv run .claude/skills/sssf/scripts/install.py --update --take <path>` and `--keep <path>`.
- `install.py` declares `dependencies = []`. A bare `uv run` of it never resolves a package, so a hostile `find-links` wheel alone never fires on it; a hostile `.python-version` or `.venv` does, because they pick the interpreter.

## Threat model

An agent in a run can write `uv.toml`, `.python-version`, `.venv/`, or a `[tool.uv]` table in `pyproject.toml`. `judge_commits` refuses the first three in a commit; `[tool.uv]` inside `pyproject.toml` is not refused, so it reaches the main checkout with `just merge`. There, `find-links` or `index-url` make a bare `uv run` install the agent's package in place of a dependency, and run its code as the engineer, outside any run, with the real `.env` readable. A `.python-version` or `.venv` that got into the folder another way (the after-call check doesn't apply the uv-file rule, and a refused file stays in the tree) makes a bare `uv run` start the agent's program as the interpreter.

The scripts with dependencies (`check_prices.py`, `e2b_template.py`, `openshell_image.py`) are exposed to all four. `install.py`, `make_adw.py` and `make_config.py` declare none, and are exposed to `.python-version` and `.venv`.

What this change can't stop at its level: the agent runs as the engineer's own user. This change only fixes what SSSF prints and documents. An engineer who types `uv run ...` from memory still reads the folder's config. An agent that can write `adws/sssf_run.sh`, the skill's `scripts/sssf_run.sh`, `justfile` or `sssf.just` owns every launch form; `protected_files` and the after-call checks cover those paths, not this change.

## Bar

Against `b466c27`:

1. `grep -rnE 'uv run [^-]*\.claude/skills/sssf/scripts/|uv run <skill>' .claude/skills/sssf` finds nothing outside `tests/` and the one warning sentence in `references/config.md`. (The out-of-scope `agentsh_install` lines use `uv run --directory`, which this pattern already skips.)
2. In a temp repo with SSSF installed from the head skill (skill copied to `.claude/skills/sssf/`), where `--update` leaves a file to review: the update's output names `just take <path>` and `just keep <path>`, and running exactly those two printed commands, with `<path>` replaced by the flagged path from the `!` line, clears the file (`to review: 0`). The same in a repo whose justfile has `mod sssf 'sssf.just'`, where the output names `just sssf take <path>` and `just sssf keep <path>`.
3. A first install run exactly as `cookbooks/install.md` now says works from a temp repo root that holds, one case each: `[tool.uv] find-links` in `pyproject.toml` pointing at a local folder with a fake `rich` wheel whose import writes a marker; a `.python-version` naming a program that writes the marker; a `.venv` whose `bin/python` and `bin/python3` write the marker. No marker is written in any case. Both skill places: in the repo, and under `~/.claude/skills`. The `.python-version` and `.venv` cases are the ones a bare `uv run install.py` would fail, so the test fails if the cookbook line goes back to the bare form. No test reaches the network.
4. A test fails on a bare `uv run` launch of a skill script in the skill's docs or printed hints.
5. Every existing test passes.

Never, where the baseline does otherwise: no agent file kept, no agent code run, no engineer file deleted or overwritten. This change adds no file write to `install.py`: only the text it prints changes. `--take` and `--keep` behave as at the baseline.

## The forms, and which line gets which

Three forms. `<script>` is a file under `.claude/skills/sssf/scripts/`.

- **R, the recipe**: `just take <path>`, `just keep <path>`, `just e2b-template`. Used where a template recipe already launches the script through `{{uv_run}}`. Shortest to type, and the same `uv` call as the launcher.
- **A, the repo's launcher**: `sh adws/sssf_run.sh .claude/skills/sssf/scripts/<script>.py ...`. Used in an installed repo, where `adws/sssf_run.sh` exists.
- **S, the skill's own launcher**: `sh .claude/skills/sssf/scripts/sssf_run.sh .claude/skills/sssf/scripts/<script>.py ...`. Used where `adws/sssf_run.sh` may not exist yet: before the first install, and for a by-hand `--update` of a repo installed before spec 8de6f879 (the update is what stamps `adws/sssf_run.sh`). The skill's copy is byte-identical and sits beside every skill script.

| File and line (at the baseline) | Now | Why |
|---|---|---|
| `cookbooks/install.md:8` first install | S | no `adws/` yet |
| `cookbooks/install.md:11` user-scope sentence | S with `~/.claude/skills/sssf/scripts/` for both paths, in its own `bash` block right after the first | the test runs both blocks as written |
| `cookbooks/install.md:44` old `just` can't parse the justfile | S, `--update` | recipes are down; the repo may predate `adws/sssf_run.sh` |
| `cookbooks/install.md:68` by-hand update after `rsync` | S, `--update` | same; the `rsync` on the line above just refreshed the skill's launcher |
| `cookbooks/install.md:87-88` take and keep | R: `just take <path>`, `just keep <path>`; one sentence after the block: `just sssf take` / `just sssf keep` under `mod sssf`, and with no `just`, A with `--update --take <path>` / `--keep <path>` | the recipes exist for this |
| `cookbooks/install.md:105` check until `to review` is 0 | A, `--update` | the update already ran, so `adws/sssf_run.sh` is there; `just sssf-update` refuses on a dirty tree, as the line says |
| `cookbooks/install.md:146` `uv run -q ... openshell_image.py --print` | A (no `-q`; stdout's first line is still the tag) | installed repo. The brief's grep misses this line because of `-q` |
| `cookbooks/install.md:156` `--container` new install | S | no `adws/` yet |
| `cookbooks/install.md:157` `--container` in an installed repo | A | installed |
| `cookbooks/onboard.md:38` first install | S | no `adws/` yet |
| `cookbooks/trial.md:18` `--add-roster` | A | installed |
| `cookbooks/create_adw.md:48` `make_adw.py` | A | installed |
| `cookbooks/create_config.md:8` `make_config.py` | A | it wires to prompts the install stamped |
| `cookbooks/run_adw.md:121` `uv run -q <skill>/scripts/openshell_image.py --print` | A, with `.claude/skills/sssf/scripts/` | installed. Also missed by the brief's grep |
| `cookbooks/run_adw.md:136` `e2b_template.py` | R: `just e2b-template` | the template justfile has the recipe |
| `references/config.md:813` `check_prices.py` in the hub | A | the hub has `adws/sssf_run.sh` since `d848619` |
| `references/config.md:995` warning sentence | merged, see step 3 | |
| `scripts/install.py:8` docstring, first install | `sh <skill>/scripts/sssf_run.sh <skill>/scripts/install.py [...]` (S) | no `adws/` yet |
| `scripts/install.py:9-10` docstring, `--update`, `--add-roster` | `sh adws/sssf_run.sh <skill>/scripts/install.py ...` (A) | installed |
| `scripts/install.py:531` stamp refusal, `:653-655` review hint | computed, see step 1 | |
| `scripts/make_adw.py:8`, `scripts/make_config.py:8`, `scripts/e2b_template.py:20`, `scripts/openshell_gateway.py:8-9`, `scripts/openshell_image.py:14` | `sh adws/sssf_run.sh <skill>/scripts/<script>.py ...` (A) | installed |
| `scripts/check_prices.py:8-9` | A with `.claude/skills/sssf/scripts/check_prices.py` | hub |
| `templates/adws/adw_modules/trial.py:78` | A: `sh adws/sssf_run.sh .claude/skills/sssf/scripts/install.py --add-roster chatgpt` | a trial runs in an installed repo |

## Steps for the builder

All paths are from the repo root. Read `.claude/skills/sssf/scripts/install.py` whole, and `.claude/skills/sssf/references/config.md` around lines 813 and 995, before writing.

### 1. `.claude/skills/sssf/scripts/install.py`

Only printed text and the docstring change. Add `import shlex`.

Add two small helpers near `loads_module`:

- `own_launch(root: Path) -> str`: how to launch this very `install.py` from `root` with no uv config read.
  - `here = Path(__file__).resolve()`; `in_repo = here == (root / ".claude/skills/sssf/scripts/install.py").resolve()`.
  - script: `.claude/skills/sssf/scripts/install.py` when `in_repo`, else `shlex.quote(str(here))`.
  - launcher: `adws/sssf_run.sh` when `(root / "adws/sssf_run.sh").is_file()`; else the skill's own, `.claude/skills/sssf/scripts/sssf_run.sh` when `in_repo`, else `shlex.quote(str(here.parent / "sssf_run.sh"))`.
  - returns `f"sh {launcher} {script}"`.
- `review_commands(root: Path) -> tuple[str, str]`: the take and keep lines to print.
  - The recipes file is `root / MODULE` when `loads_module(root)`, else `root / "justfile"`.
  - When `in_repo` (same test as above) and the recipes file is a file whose text has both `^take PATH:` and `^keep PATH:` (multiline regex): return `"{j} take <path>"`, `"{j} keep <path>"`, with `j = "just sssf"` when `loads_module(root)` else `"just"`.
  - Otherwise: `f"{own_launch(root)} --update --take <path>"` and the same with `--keep`. This covers a repo's own justfile without `mod sssf`, an older stamped justfile with no `take` recipe, no justfile, and an `install.py` run from outside the repo (the recipes would run the repo's copy, a different skill version, or nothing).

Use them:

- Line 531, the stamp refusal: print `f"  {own_launch(root)} --update"` in place of the `uv run` line.
- Lines 653-655, the review hint: print the two strings from `review_commands(root)`, keeping the trailing comments (`# use the skill's version`, `# keep yours, after copying in any skill change you want`).
- Docstring lines 8-10: the forms in the table above.

Change nothing else in the file: no new write, no change to what `--take`, `--keep` or `--update` do.

### 2. Cookbooks, other scripts, `trial.py`

Apply the table to:

- `.claude/skills/sssf/cookbooks/install.md`
- `.claude/skills/sssf/cookbooks/onboard.md`
- `.claude/skills/sssf/cookbooks/trial.md`
- `.claude/skills/sssf/cookbooks/create_adw.md`
- `.claude/skills/sssf/cookbooks/create_config.md`
- `.claude/skills/sssf/cookbooks/run_adw.md`
- `.claude/skills/sssf/scripts/make_adw.py`, `.claude/skills/sssf/scripts/make_config.py`, `.claude/skills/sssf/scripts/check_prices.py`, `.claude/skills/sssf/scripts/e2b_template.py`, `.claude/skills/sssf/scripts/openshell_gateway.py`, `.claude/skills/sssf/scripts/openshell_image.py` (usage text only)
- `.claude/skills/sssf/templates/adws/adw_modules/trial.py` (the message at line 78 only)

In `cookbooks/install.md`, the first install becomes two `bash` blocks at the top of "Run it": the in-repo form first, then, after the sentence about the user scope, the `~/.claude/skills` form. Each block holds one command line and nothing else, so the test can run it as written.

Do not touch `scripts/agentsh_install.py`, `templates/adws/adw_modules/agentsh_guard.py`, `templates/repo.yaml:104`, `references/config.md:858`, or either `sssf_run.sh`.

### 3. `.claude/skills/sssf/references/config.md`

- Line 813: the `check_prices.py` launch gets form A.
- Line 995: replace the sentence that starts "A bare `uv run adws/...` reads the folder's uv config" and the "Launch with ..." sentence after it with one statement covering both kinds of script. It must stay on that one line, contain the literal text `uv run adws/` exactly once in the file (the existing docs test in `tests/test_launch_modes.py` requires one hit, on a line that also contains `sh adws/sssf_run.sh adws/`), and contain `uv run .claude/skills/sssf/scripts/` exactly once. Wording to use:

  > A bare `uv run` of any SSSF script, `uv run adws/...` or `uv run .claude/skills/sssf/scripts/...`, reads the folder's uv config (`uv.toml`, `[tool.uv]`, `.python-version`, `.venv`) anywhere, in the main checkout too: after `just merge`, an agent's `[tool.uv]` in `pyproject.toml` is there. Launch an ADW with `sh adws/sssf_run.sh adws/<script>.py ...`, with `./adws/<script>.py ...`, or with the recipe. Launch a skill script with `sh adws/sssf_run.sh .claude/skills/sssf/scripts/<script>.py ...` or its recipe (`just take`, `just keep`, `just sssf-update`); before the first install, with the skill's own copy of the launcher, `sh .claude/skills/sssf/scripts/sssf_run.sh .claude/skills/sssf/scripts/install.py ...`.

  No second warning sentence anywhere else in the file. Leave the rest of the line as it is, including the sentences on keeping every `PATH` entry absolute and on `UV_DEFAULT_INDEX` / `UV_PYTHON_INSTALL_MIRROR`: they already cover the two limits listed under Out of scope.

### 4. `docs/open.md`

Delete the P3 row that starts "`install.py --update`'s review hint still prints a bare `uv run`" (line 210 at the baseline). Leave the other rows, including the one about listing a repo's own docs in the update's report.

### 5. Tests: new file `.claude/skills/sssf/tests/test_skill_script_launch.py`

Module docstring names the baseline `b466c27` and the run command, as the neighbouring tests do. Skip the `just` and `uv` tests when either is missing (`shutil.which`), as `tests/test_uv_no_config.py` does. Environment for every subprocess, the same as that file's `env` fixture: `UV_OFFLINE=1`, `UV_CACHE_DIR` under `tmp_path`, `JUST_NO_DOTENV=true`, and `UV_NO_CONFIG`, `UV_PYTHON`, `UV_CONFIG_FILE`, `UV_PROJECT_ENVIRONMENT`, `VIRTUAL_ENV` removed; plus `SSSF_REGISTRY` under `tmp_path`. No test-only config: installs use `--coding-agent claude_code`, which stamps the shipped roster.

A helper copies the head skill's `scripts/` and `templates/` into `<repo>/.claude/skills/sssf/` (those two folders are all `install.py` needs; this was checked).

Reuse `plant`, `fake_wheel` and `program` from `tests/test_uv_no_config.py`: import them if other tests in `tests/` already import from a sibling test module, else copy those three functions unchanged. `plant(case, folder, tmp_path, marker)` writes the hostile file for one case into `folder`.

Tests:

- **docs and hints**: walk the skill as `test_the_docs_launch_through_the_launcher` in `tests/test_launch_modes.py` does (same skip set, `tests/` skipped). Collect lines matching `uv run (?!--directory |--no-config )[^|;&]*(\.claude/skills/sssf|<skill>|\$dest)?/scripts/\w+\.py` or the brief's `uv run [^-]*\.claude/skills/sssf/scripts/|uv run <skill>`. The only hit allowed is one line of `references/config.md`, and that line contains `sh adws/sssf_run.sh .claude/skills/sssf/scripts/`. If the wider pattern catches a line that is a real launcher call, narrow the pattern, not the docs. This is the test that fails on a new bare line.
- **review hint, SSSF's justfile**: temp git repo, skill copied in, install by running the repo's copy with form S. Flag `adws/adw_modules/quality.py`: append a line to it and set its `sha256` in `adws/adw_sssf_config/stamp.json` to 64 zeros. Run `sh adws/sssf_run.sh .claude/skills/sssf/scripts/install.py --update`. Assert the output has `to review: 1`, has `just take <path>` and `just keep <path>`, and has no `uv run`. Take the printed keep line up to the `#`, replace `<path>` with the path from the `!` line, run it with `sh -c` in the repo, and assert `to review: 0`. Flag the file again the same way, do the same with the printed take line, assert `to review: 0`.
- **review hint, `mod sssf`**: the same, in a repo whose `justfile` is `mod sssf 'sssf.just'` plus one recipe of its own, written before the install. Assert the printed lines are `just sssf take <path>` and `just sssf keep <path>`, and that running them clears the file.
- **review hint, no recipe to call**: run the head skill's `install.py --update` from outside the repo (as `tests/test_update.py` does, with `sys.executable`), with a flagged file. Assert the printed lines start with `sh adws/sssf_run.sh `, name the absolute path of that `install.py`, end `--update --take <path>` / `--update --keep <path>` before the comment, and that running the keep line with `<path>` replaced clears the file. One more case: a repo with the skill copied in whose own `justfile` has no `mod sssf` line prints `sh adws/sssf_run.sh .claude/skills/sssf/scripts/install.py --update --take <path>`.
- **stamp refusal**: write `not json` to `stamp.json`, run `--update`, assert exit 1 and that stderr has `sh adws/sssf_run.sh` and no `uv run`.
- **first install as `install.md` says**, parametrized over the hostile case (`"pyproject"`, `".python-version"`, `".venv"`) and the skill's place (in the repo, user scope): six cases. Read the first two `bash` blocks of `cookbooks/install.md`; each must be one command line. `git init` a temp repo and call `plant(case, repo, tmp_path, marker)` on its root. In-repo: copy the skill in, run block 1 with `sh -c` from the repo root. User scope: copy the skill to `<tmp>/home/.claude/skills/sssf/`, set `HOME=<tmp>/home`, run block 2 with `sh -c` from a repo root that has no `.claude/`. Assert exit 0, `adws/sssf_run.sh` exists in the repo, and the marker does not exist. Why it can fail: with `.python-version` or `.venv`, a bare `uv run .claude/skills/sssf/scripts/install.py` starts the planted program, which writes the marker and exits 1; `tests/test_uv_no_config.py::test_the_shebang_runs_no_agent_code` relies on the same two cases. While building, run the baseline's bare line once by hand in the `.python-version` case to see the marker appear, and say in the test's docstring that it did. If it does not, report that in the build summary; do not add a control test.

There is no separate "fixture is live" test.

Also in `.claude/skills/sssf/tests/test_launch_modes.py`: extend the module docstring's "(no bare `uv run adws/` launch left)" to name the new file for skill scripts. Leave its tests as they are; the docs test must still pass with the merged `config.md` sentence.

Existing tests in `tests/test_update.py` run `install.py` from outside the repo and none asserts the old hint text (checked with grep), so they should pass unchanged. Fix any that do depend on it by asserting the new text, never by loosening.

## Docs this change makes out of date

Covered by the steps above: the six cookbooks, `references/config.md`, every script's usage text, `install.py`'s docstring (which is its `--help`), and `docs/open.md`. The repo keeps no CHANGELOG. `SKILL.md` has no `uv run` line.

For the documenter: any older write-up under `app_docs/` that quotes `uv run .claude/skills/sssf/scripts/install.py --update --take <path>` describes the hint before this change. Note it in the new write-up; the builder does not edit `app_docs/`.

## Verification

Run from the repo root (the form the repo's own quality command uses):

```
uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_skill_script_launch.py tests/test_launch_modes.py tests/test_update.py tests/test_sssf_update.py tests/test_trial.py tests/test_uv_no_config.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

Then:

```
grep -rnE 'uv run [^-]*\.claude/skills/sssf/scripts/|uv run <skill>' .claude/skills/sssf
```

must print only lines under `tests/` and the one `references/config.md` warning line.

```
grep -c 'review hint still prints' docs/open.md
```

must print `0`.

Leave the whole suite to the verify step; the repo's quality command runs all of `tests`.

The check needs `uv` and `just` on PATH (the tests skip without them); both are already what the repo's own recipes need.

## Out of scope

Old holes this change leaves open, for a reviewer to file as such:

- **The recipe form finds more programs on `PATH`, and loads `.env`.** The baseline's hint ran only `uv`. `just take` and `just keep` start `just`, `dotenv-command`'s `python3`, the recipe's `sh` and `uv`, each found on `PATH` before or without the launcher's cleaning, and `just` loads the main checkout's `.env` into the recipe. So the relative-`PATH` limit in `references/config.md` (line 995: "Keep every `PATH` entry absolute all the same") applies to the hint's commands, as it does to every other recipe. Form A and form S start `sh` and `uv` from `PATH` the same way. This change adds no cleaning.
- **Form S and form A ignore a `uv.toml` mirror.** Both pass `--no-config`, so a machine that reaches packages or Python downloads only through a mirror set in `uv.toml` must set `UV_DEFAULT_INDEX` or `UV_PYTHON_INSTALL_MIRROR` in the environment (or `UV_OFFLINE=1` with a warm cache), as `references/config.md` already says for SSSF's other `uv` calls. The first install has no dependencies, so it needs neither once a Python 3.11 or later is on the machine; `check_prices.py`, `e2b_template.py` and `openshell_image.py` do have dependencies.
- `scripts/agentsh_install.py` (lines 8 and 94), `templates/adws/adw_modules/agentsh_guard.py:61`, `templates/repo.yaml:104` and `references/config.md:858` print `uv run --directory <hub> .claude/skills/sssf/scripts/agentsh_install.py ...`. That runs in the hub's checkout, not the project's, but it is still a bare `uv run` that reads the hub folder's uv config. They should change in a later guard change (the template's `agentsh-install` recipe already launches it through `{{uv_run}}`); `agentsh_guard.py` is guard code and its message is asserted by `tests/test_agentsh_guard.py`.
- The text of `scripts/sssf_run.sh` and `templates/adws/sssf_run.sh`.
- A repo's own docs outside the skill copy that still say `uv run .claude/skills/sssf/scripts/...` (`docs/open.md` has a row for listing those in the update's report).
- An engineer typing a bare `uv run` from memory. Nothing refuses it; `config.md` warns.
- `cookbooks/install.md:122` and `:144` (`uv run --with ... python3 -` and the skill's test command) and every `uv run --with pytest` line in test docstrings: these launch no skill script.
- The `take` and `keep` recipes hardcode `.claude/skills/sssf/scripts/install.py`, so they don't work when the skill lives only in `~/.claude/skills`. The hint prints the launcher form with the script's real path in that case; the recipes themselves are unchanged.
- An installed repo's `adws/sssf_run.sh` or the skill copy's launcher changed by something that got past `protected_files`: every form here trusts them.

## For the engineer

- The hub's own `local.just` and `docs/sssf.md`, if either still shows a bare `uv run .claude/skills/sssf/scripts/...`.
- The hub's installed `adws/adw_modules/trial.py` gets the new `--add-roster` message at the hub's next `just sssf-update`; until then it prints the old bare form. Same for every project repo's copy.
- Decide whether the `agentsh_install` lines listed under Out of scope should move to a launcher form, and open a guard change if so.
