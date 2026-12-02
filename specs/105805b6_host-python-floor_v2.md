# SSSF's host Python: meet the floor, fail closed, leave no bare lookup (revision 2)

Guard change. Builder: `guard_builder`. All paths are from the repo root. `S` below means `.claude/skills/sssf`.

Revision 2 answers spec review 1. The first plan cleaned `PATH` with `tr`, `grep` and `paste` and used `dirname` in the first line. Those four are themselves looked up on the uncleaned `PATH`, so a planted `bin/tr` ran where the baseline runs only `uv`. This revision cleans `PATH` with shell builtins only, uses `${0%/*}` in place of `dirname`, and adds planted tools to the bypass tests.

## Summary

Every place SSSF looks up the host Python gets one rule:

1. `PATH` is cleaned for the lookup: only entries that start with `/` are kept. The cleaning starts no program.
2. The lookup asks uv for `>=3.11` (one SSSF-wide floor).
3. A lookup that fails, prints nothing, or prints a path that is not absolute stops the caller before it changes anything.

The four lookups are `utils.host_python()`, the justfile's `uv_run`, the scripts' first line, and `sandbox_remote._host_python`. The first line moves into a launcher file, because the inline form does not fit (see "Decisions").

## Threat model

- The agent commits files into a run's worktree, and a merge can carry them into the main checkout. It can add `bin/python3`, `bin/tr`, `.venv/`, `.python-version`, `pydantic/__init__.py` and similar files. `judge_commits` refuses some of these, but the `carried` hole in `docs/open.md` lets them through.
- The agent cannot write `adws/`, `.claude/` or the justfile (protected paths), and cannot set the engineer's environment.
- The agent runs as the engineer's own user. This guard cannot stop an agent that writes outside git, edits the engineer's `PATH` or shell profile, or replaces `uv` itself. It only makes sure SSSF's own Python lookups never run a file the agent committed, and never look up a program the baseline did not.
- The engineer's `PATH` may hold a relative entry, `.` or an empty entry. SSSF's Python lookups must not follow them into the checkout. Programs the baseline already found through such an entry stay open (see "Out of scope").

## Baseline

`main` at `a5d8437`. Every finding is judged against that commit.

## Decisions

**One SSSF-wide floor, `>=3.11`.** Not read per script. Reasons: the justfile's `uv_run` and the scripts' first line are fixed strings that do not know which script they start; `host_python()` takes no script; and the only `requires-python` lines SSSF ships (`S/scripts/e2b_template.py`, `S/scripts/openshell_gateway.py`, `S/scripts/openshell_image.py`) all say `>=3.11`. A test pins that no shipped script asks for more than the floor. Cost, stated in the Bar: a machine with only 3.10 ran the chains on 3.10 at baseline and now gets a refusal that names `uv python install 3.12`.

**Clean `PATH` with builtins, don't filter uv's answer.** The lookup runs `uv` with `PATH` reduced to its absolute entries. Filtering after the fact is too late, because uv has already run the file. In shell the cleaning is a loop in a subshell, so `set -f` and `IFS` never leak into the recipe:

```
$(set -f; IFS=:; c=; for e in $PATH; do case "$e" in /*) c="${c:+$c:}$e";; esac; done; printf %s "$c")
```

`set`, `for`, `case` and `printf` are builtins in dash and bash, so the loop looks up nothing on `PATH`. Probed in this session with uv 0.10.3, dash as `sh`, and logging stand-ins named `tr`, `grep`, `paste`, `dirname`, `printf` and `python3` planted in the relative entry, with `PATH` set to uv's folder, just's folder, the relative entry, `/usr/bin`, `/bin`:

- Relative `bin`, then `.`, then an empty entry: the launcher and the justfile's `uv_run` (a line recipe, and a `set -euo pipefail` bash recipe with a heredoc) wrote no marker, with the floor met and with it unmet (`>=3.99`).
- Control: the first plan's `tr | grep | paste` pipeline on the same `PATH` ran all three planted tools.
- Control from the first session: with no cleaning, `PATH="bin:$PATH" uv python find --no-config --no-project --system '>=3.99'` ran `bin/python3`. That is the eec3c0d8 bypass.
- After `{{uv_run}}` in the bash recipe, word splitting and globbing still worked, so the subshell keeps `IFS` and `set -f` to itself.

`uv` for the lookup is found through the cleaned `PATH`; if it is only in a relative entry the lookup fails closed.

**The first line calls a launcher file.** The inline form with the cleaning, the floor and a message is over 255 bytes. Linux reads at most 255 bytes of a first line, and `env` then fails with `no terminating quote in -S string` (seen in the first session; the reviewer measured a terse form at 265). The new first line of every script is 65 bytes:

```
#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'
```

It looks up `sh` only, as the baseline first line does. `${0%/*}` is the script's folder. When `$0` has no `/`, the path does not exist and the script refuses. `sssf_run.sh` sits beside the scripts, in `S/templates/adws/` and `S/scripts/`, byte for byte the same. Both folders are protected, so whoever can write the launcher can already write the script. `install.py` copies `S/templates/adws/` whole (`add(TEMPLATES / "adws", root / "adws")`), so the launcher is stamped with no change to `install.py`. It is run as `sh <file>`, so it needs no execute bit.

**The justfile keeps an inline `uv_run`.** Recipes run in temp repos in many tests with only the justfile copied, so a launcher there would touch far more. The new form ends in `|| { ...; exit 1; }; uv run ...`, which exits the shell whether or not `set -e` is on. Every use of `uv_run` in the justfile starts its line (the reviewer confirmed). Probed: with an unmet floor a line recipe and a bash recipe both exited 1 and no later line ran.

**The VM's Python lookup has no floor.** The floor is for SSSF's own scripts. The VM's Python is the repo's. With no floor uv stops at the first Python, as at baseline, so a machine with 3.10 first still gives the VM 3.10.

## Steps

### 1. `S/templates/adws/adw_modules/utils.py`

- Add `HOST_PYTHON_FLOOR = "3.11"`. Keep `HOST_PYTHON_FIND` as it is (no floor in it).
- Add `lookup_path(path: str | None = None) -> str`: split `os.environ["PATH"]` (or `path`) on `os.pathsep`, keep entries that start with `/`, join. Order unchanged.
- Add `lookup_env(env=None) -> dict`: a copy of the environment with `PATH` set to `lookup_path()`.
- `host_python()`: raise `SystemExit` when `lookup_path()` is empty. Run `[*HOST_PYTHON_FIND, f">={HOST_PYTHON_FLOOR}"]` with `env=lookup_env()`. Keep the existing checks (exit 0, non-empty, one line, absolute). The message names the floor and `uv python install 3.12`. Still never cached.
- `own_uv_run(*args, python: str | None = None)`: use `python` when given, else `host_python()`.
- Update the comment block above `HOST_PYTHON_FIND`.

### 2. `S/templates/adws/adw_modules/worktree.py`

- `_rebase`: call `host_python()` after `repo_settings.load` and before `git("rebase", ...)`. Catch `SystemExit` and raise `WorktreeError` saying nothing was rebased and the branch is still at `old`. Pass the result to `_recheck`.
- `_recheck(root, path, record, adw_id, checks, python: str | None = None)`: build argv with `own_uv_run(..., python=python)`. The five-argument call must keep working (`tests/test_uv_no_config.py` uses it).

### 3. `S/templates/adws/adw_modules/trial.py`

- `start`: resolve `host_python()` right after `check(root, names, provider)`, before `new_id`, the first `print` and the loop. On `SystemExit` raise `TrialError` saying no attempt started. Use `own_uv_run(..., python=python)` inside the loop. Keep the text `own_uv_run(` within 200 characters of `subprocess.Popen(`; a test reads the source for it.

### 4. `S/templates/adws/adw_modules/sandbox_remote.py`

- `require_sdk`: resolve `own_uv_run(...)` before `os.environ["SSSF_SANDBOX_SDK"] = "1"`.
- These three (`_rebase` through `_recheck`, `trial.start`, `require_sdk`) are every caller of `host_python()` and `own_uv_run()`.
- `_host_python(tree, problems=None)`: run `list(utils.HOST_PYTHON_FIND)` (no floor) with `env` built from `utils.lookup_env()` minus `UV_DROPPED`. Return `""` when `lookup_path()` is empty or the printed path is not absolute. Keep `cwd=tree`, the `-I -S` version query, and the `problems` behaviour. Rewrite the docstring: no file in the checkout picks the interpreter now.
- Add `pinned_python(main: Path) -> tuple[str, str]`, returning `(version, why)`. Read at most 4096 bytes of `main / ".python-version"` as text (`errors="replace"`). Take the first line that, stripped, is neither empty nor starts with `#`, as uv does and as `script_python._pins` does. If it fully matches `(?:cpython-?|python)?(\d+)\.(\d+)(?:\.\d+)?` with `re.ASCII`, return `("<major>.<minor>", "")`. If the file is missing or has no such line return `("", "")`. Otherwise return `("", "<reason>")`, where the reason says the line is not a plain version and never includes the file's text. The text is never passed to any program.
- `vm_python(main, problems=None, notes: list[str] | None = None)`: order is `sandbox_python`, then `pinned_python(main)`, then `_host_python(main, problems)`. When the pin gives a reason and `notes` is not `None`, append the reason plus "so the VM gets the host Python's version". Do not put it in `problems`: `sandbox_openshell.image_python` raises on any problem.
- At the call site near line 918 (`self.python = vm_python(main, problems)`), pass a `notes` list and record the note in the same trace event that already carries the VM's Python or `python_problem`. Read that code before choosing the field name.
- This is the only bare `uv python find` SSSF starts on the host. `sandbox_openshell.py:167` writes `uv python find` into a Containerfile line that runs inside the image build, not on the host; leave it.

### 5. `S/templates/adws/sssf_run.sh` and `S/scripts/sssf_run.sh` (new, identical)

POSIX `sh`, tested under dash. It starts no program except `uv`. The form probed in this session:

```sh
#!/bin/sh
floor=3.11
refuse() { echo "SSSF: $1 Install one: uv python install 3.12" >&2; exit 1; }
clean=$(set -f; IFS=:; c=; for e in $PATH; do case "$e" in /*) c="${c:+$c:}$e";; esac; done; printf %s "$c")
[ -n "$clean" ] || refuse "PATH has no absolute folder."
py=$(PATH="$clean" uv python find --no-config --no-project --system ">=$floor") || refuse "uv found no Python $floor or later outside the repo."
case "$py" in /*) ;; *) refuse "uv printed no Python path.";; esac
case "$py" in *"
"*) refuse "uv printed more than one line.";; esac
exec uv run --no-config --python "$py" "$@"
```

Add a comment header saying why each line is there. It never runs `uv run --python ""`. The final `exec uv run` finds `uv` on the caller's own `PATH`, as the baseline first line does.

### 6. First lines

Replace line 1 of every `S/templates/adws/adw_*.py` (19 files) and of `S/scripts/make_adw.py`, `S/scripts/install.py`, `S/scripts/make_config.py`, `S/scripts/agentsh_install.py`, plus `HEADER` in `S/scripts/make_adw.py`, with the first line under "Decisions". Check the other `S/scripts/*.py` for a `uv` first line and treat them the same.

### 7. `S/templates/justfile`

- `uv_run` becomes (one line, no single quotes inside; probed as written, with `>=3.11` in place of the probe's variable floor):

  ```
  uv_run := 'sssf_path="$(set -f; IFS=:; c=; for e in $PATH; do case "$e" in /*) c="${c:+$c:}$e";; esac; done; printf %s "$c")" && [ -n "$sssf_path" ] && py="$(PATH="$sssf_path" uv python find --no-config --no-project --system ">=3.11")" && [ -n "$py" ] || { echo "SSSF found no Python 3.11 or later outside the repo. Install one: uv python install 3.12" >&2; exit 1; }; uv run --no-config --python "$py"'
  ```

- Rewrite the comment above it: why the cleaning uses only builtins, why the floor, and why it ends in `exit 1` and not a bare `&&` list.
- `login-check`: `python -I -c "import sys; sys.path.insert(0, 'adws'); ..."`. `-I` keeps the working folder and `PYTHON*` variables off `sys.path`; the explicit insert still finds `adw_modules`. The `rosters` recipe already runs `python -I` under `uv run --with`, so the `--with` packages stay importable.
- Every recipe that uses `uv_run` was checked against the new form. Line recipes (`sh -cu` per line, so `exit 1` fails the recipe): `check`, `prompt`, `scout`, `plan`, `plan-build`, `plan-build-test`, `sdlc`, `build`, `build-test`, `build-review`, `plan-build-test-quality`, `document`, `quality`, `tickets`, `merge`, `rebase`, `discard`, `export`, the five `trial` recipes, `sandbox-usage`, `kill`, `login-check`, `take`, `keep`. Bash recipes under `set -euo pipefail` (`exit 1` ends the script): `rosters` (heredoc), `openshell-setup` (four uses; the first is before any file is written), `e2b-template`, `agentsh-install`, `sssf-update` (two uses; the second pipes into `grep`, and the lookup runs before the pipe). Confirm the recipe names against the file; no recipe body changes except `login-check`.

### 8. Docs and text the change makes out of date

- `S/references/config.md`: drop the first-line (shebang) caveat and the `requires-python` sentence that no longer hold. Say that SSSF's scripts need Python 3.11 or later, that the lookup skips relative `PATH` entries, and how the VM's Python is picked (`sandbox_python`, then a plain `.python-version` in the main checkout, then the host's first Python). Update the `sandbox_python` row and the "Closed:" sentence near line 753.
- `docs/open.md`: remove the P2 row that starts "Harms from spec 8f68ed2d's `host_python()`". Remove the `login-check` part of "What stays open after SSSF's own `uv` calls". Narrow the "relative entry in the engineer's `PATH`" row to what stays open (see "Out of scope"). Add rows for the new open items under "Out of scope" below.
- `S/scripts/script_python.py`: the docstring and the refusal text name `uv python find --system`; make them match the floor.
- Docstrings: `sandbox_openshell.image_python` (mentions `_host_python`), `require_sdk`, `_host_python`, `vm_python`, the test module docstring of `S/tests/test_uv_no_config.py`.
- No CHANGELOG exists. Do not edit `app_docs/`. For the documenter: any write-up of spec 8f68ed2d there describes the old inline first line and the old `uv_run`; note that in the new write-up.

### 9. Tests

New file `S/tests/test_host_python_floor.py`. It builds any config from `S/templates/sssf.config.yaml`. No test may need the network (`UV_OFFLINE=1`, its own `UV_CACHE_DIR`, `JUST_NO_DOTENV=true`; set `XDG_RUNTIME_DIR` to a temp folder, since `just` could not write its own in this session). Reuse `host` and `script` from `S/tests/test_host_python.py` where they fit.

Stand-ins. A stand-in `python3` is an `sh` script that prints a fixed version when queried and can append to a marker. A "searching" stand-in `uv` models uv 0.10.3: on `python find` it walks its own `PATH` in order, runs each `python3` it finds to ask the version, and prints the first that meets the request (the first of all when there is no request); it logs every call; on `run` it logs its argv. A "failing" stand-in `uv` exits 1 on `python find`. A "planted folder" holds marker-writing stand-ins named `python3`, `tr`, `grep`, `paste`, `dirname` and `printf`.

In every bypass test `PATH` starts with the folder of the `uv` in use and the folder of `just` (absolute), so those two are found before the planted folder; the planted folder comes next.

| Test | Red on `a5d8437` | Green after |
|---|---|---|
| `just rebase <adw_id>` with the failing `uv`, in a real temp repo with a run worktree behind its launch branch | branch stays rebased | refuses; `git rev-parse` of the branch, the worktree HEAD and the launch branch, and `git status --porcelain`, are as before |
| `trial.start` with the failing `uv` | an attempt's session folder exists | `TrialError`; no session folder, no `Popen` |
| 3.10 stand-in ahead of a 3.12 stand-in, searching `uv`: `just quality x`, `./adws/x.py`, `utils.own_uv_run` | `--python` is the 3.10 | `--python` is the 3.12 in all three |
| Real uv, `UV_PYTHON_PREFERENCE=only-managed`, an empty `UV_PYTHON_INSTALL_DIR`, a planted `.venv/bin/python3` and `python` that write a marker: `./adws/x.py` | marker written (seen in the first session) | exits non-zero, a message on stderr, no marker |
| `.python-version` naming a marker program in the main checkout: `sandbox_remote._host_python(main)` with real uv | marker written | no marker |
| Repo-root `pydantic/__init__.py` that writes a marker: `just login-check`, with a stand-in `uv` whose `run` execs the real Python on the rest of its argv | marker written | no marker (the recipe may still fail for other reasons; assert only the marker and that `-I` is in the logged argv) |
| Bypass, searching `uv`: `PATH` is uv's and just's folders, the 3.10 folder, then the planted folder as a relative entry, then the 3.12 folder. Parametrize the relative entry over `bin`, `.` (run from inside the planted folder) and the empty string (the same). Four lookups: `host_python()`, `just quality x`, `./adws/x.py`, `_host_python` | n/a | no marker for all twelve cases: not from `python3`, and not from `tr`, `grep`, `paste`, `dirname` or `printf` |
| Bypass, real uv, floor unmet: monkeypatch `HOST_PYTHON_FLOOR` to `"3.99"` for `host_python()`; for the justfile and the launcher use temp copies with `3.11` replaced by `3.99`. Same `PATH` shape with the planted folder as `bin` | n/a | refuses, no marker |
| Bypass, real uv, floor met: the same `PATH` with the real justfile and launcher | n/a | the script runs, no marker (pins that the cleaning itself starts no planted tool) |
| After `{{uv_run}}` in a bash recipe of a test justfile that imports the template's `uv_run` text: `for w in a b` and a glob | n/a | both behave normally (`IFS` and `set -f` did not leak) |
| Only 3.10 (stand-in `uv` whose `python find` fails when a request is given): the real `just openshell-setup` with logging stand-ins for `openshell`, `openshell-gateway`, `systemctl`, `podman` and a temp `HOME`. Build on the harness in `S/tests/test_openshell_setup_refuses.py` | n/a | exits non-zero; no `tls/`, no `gateway.toml`, no unit file, no `systemctl` line in the log |
| Only 3.10: the real `just sssf-update`, with a logging `rsync` if needed. Build on `S/tests/test_sssf_update.py` | n/a | exits non-zero; output never holds `git commit -m` or `nothing to commit` |
| `.python-version` is `3.12`, no `sandbox_python`: `vm_python(main)` | n/a | `"3.12"`, and `uv` is not called |
| `.python-version` is `tools/py` (a marker program): `vm_python(main, problems, notes)` | marker written | no marker; returns the host's version; `notes` holds one reason; `problems` is empty |
| `pinned_python` over `3.12`, `3.12.4`, `cpython-3.12`, `python3.12`, a `#` line then a blank line then `3.12`, `tools/py`, `/abs/py`, `3`, `>=3.11`, empty, a missing file | n/a | the first five give `3.12`; the rest give `""` |
| First Python meets the floor (real uv, the test machine's own `PATH`) | n/a | `host_python()` equals the output of `uv python find --no-config --no-project --system`; skip when that Python is below 3.11 |
| Every `requires-python` under `S/templates/adws/` and `S/scripts/` | n/a | none asks for more than `HOST_PYTHON_FLOOR` |
| Both `sssf_run.sh` files, and the `uv_run` line | n/a | the two files have identical bytes; the floor in them, in `uv_run` and in `HOST_PYTHON_FLOOR` agree; none of the three holds the words `tr `, `grep`, `paste` or `dirname` outside comments |

Changes to `S/tests/test_uv_no_config.py`, keeping what each test pins:

- `SHEBANG` becomes the new first line. Add an assert that it is at most 127 bytes.
- `make_repo` copies `S/templates/adws/sssf_run.sh` into the temp repo's `adws/`.
- `test_no_bare_uv_run_in_the_templates` also accepts the `exec uv run` line inside `sssf_run.sh` as the only other place `uv run` appears, and still pins every first line and `make_adw.HEADER`.

Other tests that pin the old call and need the same update: the stand-in `uv` in `S/tests/test_host_python.py`, `S/tests/test_sandbox_remote.py` (near line 390), `S/tests/test_sandbox_python.py`, `S/tests/test_openshell_gateway.py`, `S/tests/test_openshell_setup_refuses.py`, `S/tests/test_sssf_update.py`, `S/tests/test_engineer_recipes.py`, `S/tests/test_adw_tickets.py` (it names the first line). Teach each stand-in the extra `>=3.11` argument; change no assertion's meaning. `S/tests/test_sandbox_openshell.py` patches `_host_python` with a two-argument lambda; `vm_python` must keep calling it as `_host_python(main, problems)`.

## Verification

From `S`, as the test file's docstring says, run only the files the change touches:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_uv_no_config.py tests/test_host_python_floor.py tests/test_worktree.py tests/test_trial.py tests/test_sandbox_remote.py tests/test_host_python.py tests/test_sandbox_python.py tests/test_script_python.py tests/test_openshell_setup_refuses.py tests/test_openshell_gateway.py tests/test_sssf_update.py tests/test_engineer_recipes.py tests/test_adw_tickets.py -m 'not pushes and not host_only' -q
```

Judge it by exit status. Leave the whole suite to the verify phase.

Red on baseline: before the code change, run the new file once and record which rows of the table fail; they must be the rows marked red.

By hand, once: `./adws/adw_prompt.py --help` from a stamped temp repo starts under dash.

## Bar

Against `a5d8437`, the change must:

- Refuse `just rebase` and `trial.start` with nothing moved when the lookup fails.
- Run SSSF's scripts on a Python that is 3.11 or later, through the justfile, the first line and `own_uv_run`, when an older one is first on `PATH`.
- Never run `uv run --python ""`, and never run a `.venv` beside a script.
- Never run a `python3` from a relative `PATH` entry, `.` or an empty entry in any of the four lookups.
- Never look up a program on `PATH` that the baseline did not. The first line looks up `sh`; the launcher and `uv_run` look up `uv`. A `tr`, `grep`, `paste`, `dirname` or `printf` planted in a relative entry, `.` or an empty entry never runs.
- Never pass the text of `.python-version` to a program.
- Stop every recipe when the lookup fails, before the next line runs.
- Keep `vm_python` at `3.12` for a main checkout whose `.python-version` says `3.12`.
- Keep everything `S/tests/test_uv_no_config.py` pins, and give a machine whose first Python meets the floor the same Python as before.
- Keep every existing test passing.

It must never, where the baseline does otherwise: keep an agent's file, run an agent's code, or delete or overwrite an engineer's file.

Known differences from the baseline, each deliberate:

1. A machine whose only Python is 3.10 ran the chains on it. Now every SSSF script refuses with the install line. `openshell-setup` and `e2b-template` already refused there.
2. With no `sandbox_python` and no plain `.python-version` in the main checkout, the baseline's bare `uv python find` could follow the main checkout's `.venv`, a `requires-python` in `pyproject.toml`, a `.python-version` in a parent folder, or `.python-versions`. Now the VM gets the host's first Python. The fix for a repo that needs another is `sandbox_python` or a `.python-version`; `config.md` says so.
3. With `.python-version` set to `3.12` on a host that has no 3.12, the baseline gave the VM no version. Now the VM gets `3.12`.
4. A script started through a symlink in another folder, or with a `$0` that has no `/`, no longer finds its launcher and refuses.

## Out of scope

- `carried` passing a uv file that a refused commit left in the tree; a script lockfile beside an SSSF script. `docs/open.md` has each.
- A relative `PATH` entry reached by a lookup the baseline already makes: `uv` for the final `uv run` (the launcher's `exec uv run` and the justfile's `uv run` find `uv` on the caller's own `PATH`, as on the baseline), `sh` in the first line, `just`, `git`, and `dotenv-command`'s `python3`. This change adds no new program to that list.
- A private index in the user's `uv.toml` (`config.md` gives `UV_DEFAULT_INDEX`).
- `[tool.uv]` or `requires-python` in the main checkout's `pyproject.toml` no longer steer the VM's Python (difference 2); nothing replaces them.
- An absolute `PATH` entry that points inside the checkout. The engineer set it.
- The hub's own root `justfile` and root `adws/`.

## For the engineer

The builder cannot write these; they are protected and outside `S`.

- The hub's root `justfile` (and `sssf.just` if the hub loads one): the `uv_run :=` line and the `login-check` recipe need the forms in step 7. Running the stamp (`install.py --update`) after the merge does it if the file is the stamped copy.
- The hub's root `adws/`: line 1 of each `adws/adw_*.py` and the new `adws/sssf_run.sh` arrive with the same stamp. Until then the hub's own scripts keep the old first line. Tests that exercise the hub's root copies cannot pass before that.
