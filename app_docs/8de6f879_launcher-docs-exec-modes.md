# Launch every chain through `sssf_run.sh`, and make the ADW scripts executable

Status: the spec and the docs/tracker changes are in this capture. The skill-side edits the spec asks for (cookbooks, `references/config.md`, template modes and docstrings, `make_adw.py`, the new test file) are not in it, because the capture leaves out `adws/` and `.claude/skills/sssf/`. Check `git status` before treating them as done.

## What the change is for

A chain launched with a bare `uv run adws/<chain>.py` reads the folder's uv config: `uv.toml`, `[tool.uv]`, `.python-version`, `.venv`. After `just merge`, an agent's `[tool.uv]` in `pyproject.toml` (for example `find-links` or `index-url`) sits in the main checkout, so the next bare launch installs and runs what it points at on the host. `adws/sssf_run.sh` (spec 105805b6) avoids that: it runs `uv run --no-config --python <py>` with a Python of 3.11 or later found outside the repo.

Separately, 16 of the 18 `templates/adws/adw_*.py` are mode 100644, so each script's first line (the `sssf_run.sh` launch) never runs. `./adws/adw_quality.py` exits 126. Three projects hit this after updating.

The spec (`specs/8de6f879_launcher-docs-exec-modes.md`) decides both fixes, from two `docs/open.md` rows the engineer marked Ready on 2026-12-02.

## What this capture changes

- `docs/concepts.md` line 25 (the operator-session paragraph): the launch is now `sh adws/sssf_run.sh adws/adw_<chain>.py`, not `uv run adws/adw_<chain>.py`.
- `docs/open.md`:
  - The P2 row "The cookbooks launch chains with a bare `uv run adws/<chain>.py`" and the P3 row "The ADW scripts' first line" are removed.
  - A new P3 row is added for the part the builder cannot touch: `install.py --update` leaves a script at 100644 when its bytes already match the template, and `install.py`'s "no just?" hint (line 740) still prints a bare `uv run adws/adw_prompt.py`.
- `specs/8de6f879_launcher-docs-exec-modes.md`: the spec itself, 219 lines.

## What the spec asks for (not in this capture)

1. **Docs.** Every `uv run adws/<script>.py` in the cookbooks (15 lines), `references/config.md` (2 lines), the 18 template docstrings (26 lines) and `make_adw.py` becomes `sh adws/sssf_run.sh adws/<script>.py`. One sentence in `config.md` keeps the bare form, to warn against it.
2. **Modes.** The 16 mode-100644 templates become 100755. `shutil.copy2` keeps the bit, so a new install gets it with no installer change. `--update` only copies a file whose bytes differ, so it does not fix a 100644 file whose bytes match. That needs the engineer's change to `install.py`.
3. **Argument test.** A new `tests/test_launch_modes.py` runs a probe script through `sh adws/sssf_run.sh` and through `./adws/<script>.py`. It checks that arguments with spaces, quotes, an empty string, `--config path` and shell metacharacters arrive exactly.
4. **Engineer's half (protected).** `scripts/install.py` must `chmod` installed ADW scripts on every branch, and its line 740 hint must change. Two tests wait on that change.
5. **Out of scope.** The hub's root `justfile` still uses `uv run adws/...` (lines listed in the spec, section D). The hub's own `adws/` has no `sssf_run.sh`, so the documented launch does not work inside the hub until `adws/` is updated from the skill.

## How to verify

- `git diff --stat` for this capture shows the three files above.
- Once the skill-side steps are applied, from `.claude/skills/sssf`: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_launch_modes.py tests/test_update.py tests/test_uv_no_config.py tests/test_host_python_floor.py tests/test_script_python.py -q -p no:cacheprovider -m 'not pushes and not host_only'`.
- From the repo root, `grep -rn 'uv run adws/' .claude/skills/sssf` should find only the warning sentence in `config.md`, `scripts/install.py:740` (until the engineer changes it), `apps/visualizer/server/factory.test.ts`, and `tests/`.
- `git diff --summary -- .claude/skills/sssf/templates/adws/` should list 16 `mode change 100644 => 100755` lines.

## Older write-ups

Older write-ups in `app_docs/` that show `uv run adws/<chain>.py` as the launch describe the old form. They are not edited; this write-up supersedes that form for launching.
