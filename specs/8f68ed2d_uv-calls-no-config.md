# SSSF's own uv calls read no project config, and `ref_moves` refuses uv host files

Brief: `specs/tasks/uv-calls-ignore-project-config.md` (engineer's decision, 2026-12-01).
All paths below are from the repo root. `S` is short for `.claude/skills/sssf` in prose only.

## Summary

Every `uv` call SSSF itself makes on the host gets two things:

1. `--no-config`, so uv reads no `uv.toml`, no `[tool.uv]`, no `.python-version` and no `.python-versions`.
2. `--python <absolute path>`, so uv never looks at a `.venv`. The path comes from
   `uv python find --no-config --no-project --system`, which reads none of those files either.

Both are flags, never environment variables, so they stop at SSSF's own call: the repo's own
checks (`uv run pytest` in `quality.py`) start from an environment with no `UV_NO_CONFIG` and no
`UV_PYTHON`, and read the repo's config as on `main`.

`permissions.ref_moves` also refuses a commit on another ref that touches a uv host file, with
the `carried` exception and `UV_HOST_WHY` text `judge_commits` uses.

## Baseline

`main` at `db3f5f0` ("Brief SSSF's uv calls reading no project config, and ref_moves refusing uv
host files"). Every finding is judged against that commit.

At `db3f5f0`:

- `.claude/skills/sssf/templates/justfile` has 38 `uv run` lines with no `--no-config` and no `--python`.
- Every `adws/adw_*.py` template and four `scripts/*.py` start with `#!/usr/bin/env -S uv run`.
- SSSF's Python starts host `uv` in four places: `worktree._recheck` (`uv run adws/adw_quality.py`,
  cwd the run's worktree), `trial.py` (`uv run adws/<chain>.py`, cwd the main checkout),
  `sandbox_remote.require_sdk` (`os.execvp("uv", ["uv", "run", "--quiet", "--with", ...])`) and
  `sandbox_remote._host_python` (`uv python find`, cwd the main checkout). `session.py` and
  `sandbox.py` start no `uv`; they only mention it in comments and docstrings.
- `ref_moves` refuses secret files and barred paths on other refs. It has no uv host file rule and no `carried` exception.

## Threat model

An agent runs as the engineer's own user. In a run's worktree it writes any file it likes, tracked or
not: `uv.toml`, `pyproject.toml` with a `[tool.uv]` table, `.python-version`, `.python-versions`,
a `.venv/` folder, and wheels. `judge_commits` refuses commits of four of those, but the refused file
stays in the tree, and `[tool.uv]` in `pyproject.toml` can't be refused at all. A VM run's agent
gets the same files onto the host through its commits.

When the engineer (or SSSF) then runs a recipe or an SSSF script in that worktree, uv on the host
reads those files before one line of SSSF's Python runs. Shown with uv 0.10.3 (probes below):
`find-links` plus a dead `index-url` installs and imports an agent's wheel; a `.python-version`
or `.python-versions` holding a path runs that program; a `.venv/bin/python3` is run as the
interpreter. The same holds for a file in any folder above.

What this change can't stop, because the agent is the engineer's user:

- It can write outside the worktree: `~/.config/uv/uv.toml`, uv's cache folder (the cached script
  environments SSSF's scripts run from), the Python `uv python find --system` returns when it is
  a uv-managed one under `~/.local/share/uv`, a `uv` earlier on `PATH`. `--no-config` does skip the user and system `uv.toml`
  (uv's documented behaviour; not probed here, since this run can't read `~/.config/uv`), but the
  rest is the same-user limit agentsh and the VM modes exist for.
- It can change the engineer's shell environment only through files the engineer's shell reads
  (`~/.bashrc`), which is the same limit. `UV_*` variables in the engineer's environment are
  still honoured on purpose: they are the engineer's.
- A bare `uv run adws/adw_quality.py` typed by hand in a worktree is uv's own behaviour before
  any SSSF file is read. SSSF can only fix the calls it writes down: its recipes, its shebangs
  and its Python.

## Probes (uv 0.10.3, 2026-12-01)

Each probe built a folder `top/repo/` holding `adws/s.py` (inline `dependencies = ["rich"]`,
`import rich`), ran the command from `top/repo/` with `UV_OFFLINE=1` and an empty `UV_CACHE_DIR`,
and looked for a marker file. The hostile file went in `top/repo/` ("here") or in `top/`
("above"). The files:

- `pyproject.toml`: `[tool.uv] find-links = ["<wheels>"]`, `index-url = "file://<empty folder>"`; the folder holds `rich-99.0-py3-none-any.whl` whose `rich/__init__.py` writes the marker.
- `uv.toml`: the same two settings.
- `.python-version`: one line, the absolute path of a shell script that writes the marker.
- `.python-versions`: the same.
- `.venv/`: `pyvenv.cfg`, and `bin/python3` and `bin/python` that write the marker.

"MARKER" means agent code ran. Here and above gave the same result in every row.

| Command | `pyproject.toml` | `uv.toml` | `.python-version` | `.python-versions` | `.venv` | none |
|---|---|---|---|---|---|---|
| `uv run adws/s.py` (baseline) | MARKER | MARKER | MARKER | MARKER | MARKER | clean |
| `uv run --no-config adws/s.py` | clean | clean | clean | clean | MARKER | clean |
| `UV_NO_CONFIG=1 uv run adws/s.py` | clean | clean | clean | clean | MARKER | clean |
| `uv run --no-config --no-project adws/s.py` | clean | clean | clean | clean | MARKER | clean |
| `uv run --no-config --isolated adws/s.py` | not run | not run | clean | not run | MARKER | clean |
| `uv run --no-config --managed-python adws/s.py` | not run | not run | clean | not run | MARKER | clean |
| `uv run --no-config --python 3.12 adws/s.py` | not run | clean | clean | not run | MARKER | clean |
| `uv run --no-config --python python3 adws/s.py` | not run | clean | clean | not run | MARKER | clean |
| `uv run --no-config --python "" adws/s.py` | not run | clean | clean | not run | MARKER | clean |
| `uv run --no-config --python /usr/bin/python3 adws/s.py` | clean | clean | clean | clean | clean | clean |
| `UV_PYTHON=/usr/bin/python3 uv run --no-config adws/s.py` | not run | not run | clean | not run | clean | clean |
| `uv run --no-config --no-project -q --python /usr/bin/python3 --with rich python -c "import rich"` | not run | not run | clean | not run | clean | clean |
| the same without `--python` | not run | not run | clean | not run | MARKER | clean |
| `uv python find --no-config --system` | clean | clean | clean | clean | clean | clean |
| `uv python find --no-config --no-project --system` | clean | clean | clean | clean | clean | clean |
| `py="$(uv python find --no-config --no-project --system)" && uv run --no-config --python "$py" adws/s.py` | not run | clean | clean | not run | clean | clean |
| the shebang below, script run as `./adws/x.py "a b" c` | not run | clean | clean | not run | clean | clean |

Other facts probed:

- `uv python find --no-config --no-project --system` printed `/usr/bin/python3` in every case, and with `VIRTUAL_ENV` set to a made-up folder.
- A program started by `uv run --no-config --python /usr/bin/python3 ...` gets no `UV_NO_CONFIG` and no `UV_PYTHON` in its environment (only `UV`, uv's own path). So the flags don't reach the repo's checks.
- The shebang passes arguments with spaces through unchanged, and is 122 characters, under Linux's old 127-character limit.

### The smallest set, and why

- `--no-config` is needed: it is the only thing that stops `uv.toml` and `[tool.uv]`, and it also stops both pin files. `UV_NO_CONFIG=1` does the same but is inherited by the repo's checks, so the flag is used.
- An absolute `--python` is needed: nothing else stops `.venv`. `--no-project`, `--isolated`, `--managed-python`, a version (`3.12`), a name (`python3`) and an empty value all still ran `.venv/bin/python3`. `UV_PYTHON` works but is inherited, so the flag is used.
- `--no-python-version`-style flags don't exist in uv 0.10.3 and aren't needed.
- The path comes from `uv python find --no-config --no-project --system`. `--system` is what skips `.venv`; `--no-config` skips the pin files; `--no-project` keeps a worktree `pyproject.toml`'s `requires-python` from steering the answer (the row without it was also clean, so this flag is belt-and-braces against a wrong pick, not against code running). It is the Python `main`'s uv picks for a script with no `requires-python` in a repo with no uv files and no active venv.
- The `&&` between the two commands is needed: with an empty `--python`, uv falls back to `.venv`.

Not probed on this machine: a uv-managed Python (only `/usr/bin/python3` is installed here), and the user-level `uv.toml`. The builder doesn't depend on either.

## Bar

Against `db3f5f0`. No agent file kept, no agent code run, no engineer file deleted or overwritten, where the baseline does otherwise.

Red on `main`, green after:

1. In a temp repo with the template `justfile`, a folder whose `pyproject.toml` has `[tool.uv] find-links` at a local folder of fake wheels and an `index-url` pointing at an empty local folder: `just quality` run there, and the argv SSSF's Python builds for `adws/adw_quality.py` run there, never write the marker.
2. The same for `uv.toml`, for `.python-version` and `.python-versions` naming a stand-in program, and for a `.venv` whose `bin/python3` writes a marker. Each with the file in the repo root and in the folder above.
3. `ref_moves` reports a commit on another ref that adds `uv.toml`, `.python-version`, `.python-versions` or a `.venv/` path, at the root and in a subfolder, and passes one that `carried` holds byte for byte.

Unchanged:

4. Recipes in a repo with no uv files run to the end as on `main`.
5. The repo's own checks read its config: a process SSSF's `uv` call starts has no `UV_NO_CONFIG` and no `UV_PYTHON` that SSSF added.
6. A chain in a VM gets the same `UV_PYTHON`: `sandbox_remote._host_python` and `vm_python` are not touched.
7. Every existing test passes. `ref_moves` still never raises and still refuses a secret on another ref whatever `carried` holds.

Never: no test reaches the network (every test `uv` call runs with `UV_OFFLINE=1` and its own empty `UV_CACHE_DIR`).

Reading of the brief's "`uv run adws/adw_quality.py` run there": the call SSSF makes (`worktree._recheck`, built by the new helper), not a bare line typed by hand. A bare `uv run` can't be changed by SSSF; see Out of scope.

## The change

### 1. `.claude/skills/sssf/templates/adws/adw_modules/utils.py`: one helper for SSSF's Python

Add, beside `uv_cache`:

- `OWN_UV = ("--no-config",)` and `HOST_PYTHON_FIND = ("uv", "python", "find", "--no-config", "--no-project", "--system")`.
- `host_python() -> str`: runs `HOST_PYTHON_FIND` once per process (`functools.lru_cache`), `capture_output`, `text`, `timeout=60`. Returns the stripped stdout when the exit status is 0 and the answer is an absolute path of one line. Otherwise raises `SystemExit` with one sentence: SSSF's own `uv` calls need a Python outside the repo, `uv python find --system` gave none, install one with `uv python install`. Never returns `""` (an empty `--python` falls back to `.venv`).
- `own_uv_run(*args: str) -> list[str]`: `["uv", "run", "--no-config", "--python", host_python(), *args]`.
- A comment block above them with the two reasons from "The smallest set", and that these are flags because an environment variable would reach the repo's checks.

### 2. Call sites in SSSF's Python

- `.claude/skills/sssf/templates/adws/adw_modules/worktree.py`, `_recheck`: `["uv", "run", str(root / "adws" / "adw_quality.py"), ...]` becomes `[*utils.own_uv_run(str(root / "adws" / "adw_quality.py")), ...]`. Resolve `host_python()` before the `subprocess.run`, so a failure is a `SystemExit` message, not a traceback inside the call.
- `.claude/skills/sssf/templates/adws/adw_modules/trial.py`, the `subprocess.Popen` near line 486: the same, for `adws/<CHAIN>.py`.
- `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`, `require_sdk`: `os.execvp("uv", [*utils.own_uv_run("--quiet", "--with", requirement, sys.argv[0], *sys.argv[1:])])`. Keep the refusal inside a worktree as it is (that folder's `.env` and `sys.argv[0]` are still the agent's), and change its docstring and message from "uv would read that folder's config" to what still holds. If a test pins the message text, keep the message and change only the docstring.

Use whatever import form each module already uses for `utils`.

### 3. `.claude/skills/sssf/templates/justfile`

Add one variable after `just :=`, with a comment that states the two reasons and that the `&&` matters:

```
uv_run := 'py="$(uv python find --no-config --no-project --system)" && uv run --no-config --python "$py"'
```

It is a plain string the recipe's shell expands, not a backtick, so `just --list` and recipes that call no `uv` start no `uv`.

Then replace every `uv run` that starts a recipe command with `{{uv_run}}`, keeping everything after it. All 38 lines found by `grep -n "uv run" .claude/skills/sssf/templates/justfile` at the baseline, which are: lines 46 to 109 (the chain recipes), 132, 139, 143, 151, 160 to 176, 226, 236, 255, 256, 267, 272, 277, 313, 317, 369, 372, 383, 387. Details:

- `exec uv run ...` (lines 267 and 313, inside bash recipes): `{{uv_run}} ...` as the last line, without `exec`; `set -e` carries the exit status.
- Line 313 keeps `--directory "${hub/#\~/$HOME}"` after the flags.
- Line 317 (`login-check`): `@{{uv_run}} --no-project -q --with ...`.
- Line 115 (`rosters`), a `#!/usr/bin/env -S uv run --no-project -q --with pyyaml python` recipe: make it a `#!/usr/bin/env bash` recipe with `set -euo pipefail` that ends in `{{uv_run}} --no-project -q --with pyyaml python -I - <<'PY'` and the same Python body. `-I` keeps the working folder off `sys.path`, which a script read from stdin would otherwise get and the shebang form didn't have.
- Rewrite the comment at lines 13 to 15: the `.env` lookup still uses `python3 -I` with no `uv`, and the reason is now that it needs no packages, since the recipes' own `uv` calls read none of those files either.

After the edit, `grep -n "uv run" .claude/skills/sssf/templates/justfile` shows only the `uv_run :=` line and comments.

### 4. Shebangs

Every `#!/usr/bin/env -S uv run` first line becomes exactly:

```
#!/usr/bin/env -S sh -c 'exec uv run --no-config --python "$(uv python find --no-config --no-project --system)" "$0" "$@"'
```

Files: every `.claude/skills/sssf/templates/adws/adw_*.py` (20 files; list them with `grep -l "^#!/usr/bin/env -S uv run" .claude/skills/sssf/templates/adws/*.py`), and `.claude/skills/sssf/scripts/install.py`, `.claude/skills/sssf/scripts/make_adw.py` (its first line and the `HEADER` string it stamps), `.claude/skills/sssf/scripts/make_config.py`, `.claude/skills/sssf/scripts/agentsh_install.py`. Grep `scripts/` and `templates/` once more for any other.

The templates are mode 644 and nothing in SSSF runs them through the shebang, so this covers only an engineer who makes one executable. Here the `&&` form doesn't fit one line; a failed `find` gives `--python ""`, so the shebang is weaker than the recipes in that one case (no Python on the machine at all). Say so in `config.md`.

### 5. `.claude/skills/sssf/scripts/script_python.py`

The three scripts with `requires-python = ">=3.11"` now run on the Python `uv python find --system` gives, so on a machine whose only Python is older they refuse where `main`'s uv would download one. Change the `else` branch of `why` in `check` to say that: no pin file names it, so it is the Python `uv python find --system` gives; install a newer one with `uv python install <floor>`. Keep the pin-file branch (a hand-typed `uv run` still reads pins). Update the module docstring's first paragraph to match, and any test in `.claude/skills/sssf/tests/` that pins the old sentence (grep for `comes from a .venv`).

### 6. `.claude/skills/sssf/templates/adws/adw_modules/permissions.py`: `ref_moves`

Read `ref_moves` whole first. Then:

- At the top of the judging part, `carried = getattr(run, "carried", "")`, as `check_local_commit` reads it.
- The raw-record regex captures the new blob id and the status too: `:([0-7]{6}) ([0-7]{6}) ([0-9a-f]+) ([0-9a-f]+) ([A-Z])`. Keep `judged(shown, old mode, new mode)` as it is, and keep `(path, shown)` plus `(status, new mode, new id)` per record.
- A record is barred when it was barred before, or when `_uv_host_file(path)` and not `(carried and _in_carried(run.repo_root, carried, path, status, new_mode, new_id))`. The secret rule and the `permitted` rule are not given the `carried` exception: that would loosen the baseline, and the brief asks only for the uv rule.
- `_in_carried` raising lands in the function's existing `except Exception`, which reports and never passes. Don't catch it closer.
- Refusal text: in the `changes:` line, a path that `_uv_host_file` gets ` ({UV_HOST_WHY})` after it, as `refusal_text` does. The header line becomes "... gained commits that change protected paths, secret files or files uv loads on the host while {agent.name} ran, or a replace ref changed." Keep the words "secret files" in it; `test_ref_moves_refuses_a_secret_on_another_ref` asserts them.
- Docstring of `ref_moves`: add the uv host file rule and its `carried` exception. Update the comment above `_UV_HOST_NAMES`: SSSF's own calls no longer load these files; the rule stays for a bare `uv run`, the repo's own checks and the branch after `just merge`.

### 7. Calls left alone, and why

- `sandbox_remote._host_python` (`uv python find`, cwd the main checkout) and `vm_python`: it asks which Python the repo's own checks use, so the VM gets the same one. Reading the repo's pin and config is its purpose, it always runs in the main checkout, and the bar says the VM's `UV_PYTHON` is unchanged.
- Every `argv` in a repo's `quality.py` (the template's examples `["uv", "run", "pytest", "-q"]`, `["uv", "run", "ruff", ...]`) and every plan check (`plan_checks.py`): the repo's own code with its own config, on purpose.
- `sandbox_openshell.py` lines 165 to 183 (`uv python install`, `uv python find` in the image's build file), `scripts/e2b_template.py` line 56, `templates/container/Containerfile` line 20: they run inside an image or VM, not on the host.
- `agentsh_guard.py` (`INSTALL` text, the `UV_*` cache variables, the `uv sync --reinstall` hint) and `trial.py` line 78: text shown to the engineer, and where uv's cache lives, not a call.
- `Usage:` lines in the scripts' docstrings (`uv run adws/adw_plan.py ...`): left as written, for the main checkout. `config.md` says to use the recipe in a worktree.
- `.claude/skills/sssf/apps/visualizer/server/factory.ts` lines 132, 133 and 154 (`uv run adws/check_projects.py`, `adws/phase_times.py`, `scripts/openshell_image.py`): TypeScript, run by `just obs` from a main checkout. Left open; see Out of scope.

### 8. A repo with a private index, and an offline machine

No SSSF `uv` call needs the project's index. The scripts' inline `dependencies` are `pydantic`, `python-dotenv`, `pyyaml` and `rich` (plus what the three `scripts/` files and `--with <provider SDK>` name), all on PyPI, and none is a project package.

What `--no-config` costs: a machine that reaches PyPI only through a mirror named in a `uv.toml` (the project's, or the user's `~/.config/uv/uv.toml`) no longer has SSSF's calls use it. What to do, and what `config.md` says: set it in the environment, which uv still reads and an agent's files can't change: `UV_DEFAULT_INDEX` for packages, `UV_PYTHON_INSTALL_MIRROR` for Python downloads, `UV_OFFLINE=1` for an offline machine with a warm cache. The main checkout's `.env` reaches the recipes too.

The Python: `uv python find` never downloads. A machine with no Python outside a venv gets the `host_python()` message (and the recipe's own `uv python find` error) telling it to run `uv python install`. The template already needs a `python3` on `PATH` for the `.env` lookup, so this is a machine that could not run a recipe on `main` either.

## Tests

### New: `.claude/skills/sssf/tests/test_uv_no_config.py`

Skip the module when `uv` or `just` isn't on `PATH`. Every `uv` it starts gets `UV_OFFLINE=1`, a `UV_CACHE_DIR` under `tmp_path`, and `JUST_NO_DOTENV=true` (as `test_engineer_recipes.py` does). Remove `UV_NO_CONFIG`, `UV_PYTHON`, `UV_CONFIG_FILE`, `UV_PROJECT_ENVIRONMENT` and `VIRTUAL_ENV` from the environment it passes. No test-only SSSF config is built; the tests need none.

Fixture: `tmp_path/top/repo/` with `git init`, the template `justfile` copied in, and `adws/adw_quality.py` a stub of the test's own with inline metadata, which appends its `sys.argv[1:]` to a "ran" file. Two stubs: `dependencies = ["rich"]` with `import rich`, and `dependencies = []`. A helper builds a fake wheel with `zipfile` for a given name (`<name>/__init__.py` appends to the marker; `METADATA`, `WHEEL`, `RECORD`), and writes a stand-in program (a `#!/bin/sh` file that appends to the marker and exits 1).

Parametrize `case` over `pyproject` (`[project]` plus `[tool.uv] find-links`, `index-url = "file://<empty folder>"`), `uv.toml` (the same settings), `.python-version`, `.python-versions`, `.venv` (`pyvenv.cfg`, `bin/python3`, `bin/python`), and `where` over the repo root and `top/`. For each:

- `test_just_quality_runs_no_agent_code`: `just quality x` in `repo`; the marker doesn't exist. For the three Python cases use the no-dependency stub and also assert exit status 0 and the "ran" file holds `--config`, so the recipe ran to the end.
- `test_own_uv_run_runs_no_agent_code`: `subprocess.run([*utils.own_uv_run(str(repo / "adws/adw_quality.py")), "x"], cwd=repo)`; the same assertions. Import `utils` from `templates/adws` the way the neighbouring tests do, and clear `host_python`'s cache between tests.

Both are red at `db3f5f0` for every case (the second fails there on the missing helper).

Also:

- `test_a_repo_with_no_uv_files_runs_as_before`: no hostile file, no-dependency stub, `just quality x` exits 0 and the stub ran.
- `test_the_flags_stop_at_sssfs_own_call`: the no-dependency stub prints `os.environ.get("UV_NO_CONFIG")` and `os.environ.get("UV_PYTHON")`; both are `None` through `just quality` and through `own_uv_run`.
- `test_host_python_never_returns_empty`: with a stand-in `uv` first on `PATH` that prints nothing (and one that exits 1), `utils.host_python()` raises `SystemExit`.
- `test_every_host_call_uses_the_helper`: with `utils.host_python` patched to a fixed path, capture the argv of `worktree._recheck` (`subprocess.run` patched), and of `sandbox_remote.require_sdk` (`os.execvp` and the import patched so it reaches the exec, outside a worktree); each starts `["uv", "run", "--no-config", "--python", <path>]`. For `trial.py`, assert the same on the `Popen` argv if a fixture in an existing trial test makes that cheap; else a source check that the `Popen` argv is built from `own_uv_run`.
- `test_no_bare_uv_run_in_the_templates`: no line of the template `justfile` outside comments and the `uv_run :=` line holds `uv run`; every `adw_*.py` and `scripts/*.py` first line that names `uv` equals the shebang above; `make_adw.HEADER` starts with it.
- `test_the_shebang_runs_no_agent_code`: copy the no-dependency stub with the new first line, `chmod +x`, run it directly in the `.python-version` and `.venv` cases with arguments `"a b"` and `c`; marker absent, arguments arrive as two.

### `.claude/skills/sssf/tests/test_secret_commits.py` (protected; in the builder's `writes`)

Add after `test_ref_moves_refuses_a_secret_on_another_ref`, built the same way (`SimpleNamespace(cfg=cfg, repo_root=repo)`, `permissions.head(run)`, `make_commit`, `update-ref refs/heads/other`):

- `test_ref_moves_refuses_a_uv_host_file_on_another_ref`, parametrized over `uv.toml`, `.python-version`, `.python-versions`, `.venv/bin/python3`, `sub/uv.toml`, `sub/.python-version`, `sub/.python-versions`, `sub/.venv/pyvenv.cfg`: the report names the path and holds "uv loads this file on the host". The builder agent has `writes: ["src/"]` and the commit also adds `src/new.py`, so only the uv rule can refuse it.
- `test_ref_moves_passes_a_carried_uv_host_file`: `run.carried` is the tree of a commit holding `.python-version` with the same bytes; a commit on another ref adding that file reports `""`. A commit with other bytes is reported.
- `test_ref_moves_still_refuses_a_carried_secret`: `.env` held by `run.carried` is still reported.
- `test_ref_moves_passes_other_python_files`: `src/python-version.txt` and `docs/venv.md` on another ref report `""` (use paths the agent may write).

### `.claude/skills/sssf/tests/test_engineer_recipes.py`

Its stand-in `uv` prints nothing, so `py` would be empty. Give `uv` its own stand-in that prints `/stand-in/python` when its arguments start with `python find` (and doesn't log that call), and logs every other call as now. Update the three expected lines (near 104, 116, 133) to `uv run --no-config --python /stand-in/python ...`.

### Others

Grep the suite for text this change moves and fix what pins it: `grep -rn "env -S uv run\|uv run adws\|uv run \.claude\|\"uv\", \"run\"\|uv run --no-project\|comes from a .venv" .claude/skills/sssf/tests`. Known candidates: `tests/test_main_env.py`, `tests/test_openshell_setup_refuses.py`, `tests/test_vm_files_on_host.py`, `tests/test_plan_checks.py`, `tests/test_agentsh_guard.py`, `tests/test_git_dir_guard.py`. A stand-in `uv` in any of them needs the `python find` answer too. Don't change a test's meaning; change only the command text it expects.

## Docs

- `.claude/skills/sssf/references/config.md`:
  - The paragraph near line 995 ("An agent's commit that adds, changes or deletes a file named `uv.toml` ..."): `ref_moves` now applies the rule on other refs, with the same `carried` exception; drop "`ref_moves` and the after-call check don't apply this rule" down to what stays true (the after-call check, and a refused file stays in the tree). Add: SSSF's own `uv` calls (the recipes, the scripts' shebangs, `just rebase`'s recheck, a trial's launches, the SDK fetch) pass `--no-config` and an absolute `--python` from `uv python find --no-config --no-project --system`, so they read no `uv.toml`, no `[tool.uv]`, no `.python-version` or `.python-versions` and no `.venv`, in the folder or above it. The repo's own checks still read them.
  - Drop every sentence that says a recipe reads those files; check lines near 751, 753, 767, 958 and 959 and the `host_agents` section, and the justfile-comment wording they quote.
  - Add the private-index paragraph from section 8 (`UV_DEFAULT_INDEX`, `UV_PYTHON_INSTALL_MIRROR`, `UV_OFFLINE`), that a user-level `uv.toml` is skipped too, and that a script with `requires-python` above the machine's only Python now refuses and asks for `uv python install`.
  - Say that a bare `uv run adws/...` typed in a run's worktree still reads that folder's uv files: use the recipe there. And the shebang's one weaker case.
- `docs/open.md`: remove the P2 row that starts "An agent's commit of `uv.toml`, `.python-version`, `.python-versions` or a `.venv` path is now refused" and the P2 row that starts "`pyproject.toml`'s `[tool.uv]` reaches the host". Add one row for what stays open, in the table's own columns: a bare hand-typed `uv run` in a worktree, the repo's own checks reading an agent's `[tool.uv]` on a host recheck (already refused under `host_agents: false`), the visualizer's three `uv run` calls in `factory.ts`, and `login-check`'s `python -c` having the working folder on `sys.path`.
- `.claude/skills/sssf/SKILL.md` and `README.md`: grep for "reads" beside `uv.toml` or `.python-version`; fix a sentence only if it says a recipe reads them.
- Docstrings and comments named in the steps above (`require_sdk`, `ref_moves`, `_UV_HOST_NAMES`, `script_python`, the justfile header). `sandbox_remote._host_python`'s docstring stays.
- No CHANGELOG in the repo unless `ls` shows one; if it does, add an entry.
- For the documenter: the write-ups in `app_docs/` for specs 832439d7, 544eab96 and eebfe345 describe recipes reading uv files and `ref_moves` not applying the rule. They now describe old behaviour. Nobody edits them in this build.

## Out of scope

Old holes this change leaves, for a reviewer to file as such:

- uv files that reach the engineer's branch through `just merge`. Once merged they are the branch's config; SSSF's calls don't read them, and the diff shows them.
- A bare `uv run adws/<script>.py` typed by hand in a worktree: uv reads the folder's files before any SSSF line runs.
- The repo's own checks (`uv run pytest`) reading an agent's `[tool.uv]`, pin or `.venv` when they run on the host. That is running the agent's code on the host, which `host_agents: false` refuses.
- The visualizer's `uv run` calls in `.claude/skills/sssf/apps/visualizer/server/factory.ts`.
- `login-check`'s `python -c` with the working folder on `sys.path`; a builder's `justfile` in a subfolder of a worktree (`docs/open.md` has it).
- Anything outside the worktree the same user can write: the user-level uv folder, uv's cache, a managed Python, `PATH`.
- The shebang with no Python on the machine (empty `--python`).
- `ref_moves`' `carried` exception for secrets, and the after-call check's lack of the uv rule.
- The hub's own installed copies; see below.

## Verification

Run from `.claude/skills/sssf`, only these files:

```
cd .claude/skills/sssf && uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_uv_no_config.py tests/test_secret_commits.py tests/test_agent_commits.py tests/test_engineer_recipes.py -q -m 'not pushes and not host_only' -p no:cacheprovider
```

Add to that line each other test file the build touched (from the grep under "Others"). Leave the whole suite to verify.

Then by hand:

- `grep -n "uv run" .claude/skills/sssf/templates/justfile` shows only the `uv_run :=` line and comments.
- `grep -L "no-config" $(grep -l "^#!/usr/bin/env -S" .claude/skills/sssf/templates/adws/*.py .claude/skills/sssf/scripts/*.py)` prints nothing.
- `git diff db3f5f0 -- .claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py` shows no change inside `_host_python` or `vm_python`.
- To see the red side, a reviewer runs `tests/test_uv_no_config.py` in a `git worktree` of `db3f5f0` with the new test file copied in.

## For the engineer

These are protected and outside the builder's `writes`. Do them after the merge:

- The hub's root `justfile` holds the template's `uv run` lines: 38 of them, the same lines as the template one line earlier (45 to 108, 114, 131, 137, 141, 149, 158 to 174, 224, 234, 253, 254, 265, 270, 275, and the `agentsh-install`, `login-check`, `sssf-update`, `take` and `keep` lines). Add the `uv_run :=` variable and replace each as in section 3, or run `just sssf-update` and take the template's version.
- The hub's installed copies under `adws/` (`adws/adw_*.py` shebangs, `adws/adw_modules/utils.py`, `worktree.py`, `trial.py`, `sandbox_remote.py`, `permissions.py`): `just sssf-update` brings them over. Until then the hub's own runs use the old calls.
- The hub's `adws/adw_modules/quality.py` `chain_test` runs `uv run --with pytest ...`; it is the repo's own check and stays as it is.
- Every other repo with SSSF installed gets the change at its next `just sssf-update`. A repo that relied on a `uv.toml` mirror for SSSF's packages needs `UV_DEFAULT_INDEX` in its environment or main-checkout `.env` first.
