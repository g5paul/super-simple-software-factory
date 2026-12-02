# SSSF's host Python: meet the script's version, fail closed, and leave no bare lookup

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The code is in `.claude/skills/sssf/templates/`: `adws/adw_modules/utils.py` (`host_python`, `own_uv_run`, `HOST_PYTHON_FIND`), `adws/adw_modules/worktree.py` (`_rebase`, `_recheck`), `adws/adw_modules/trial.py` (`start`), `adws/adw_modules/sandbox_remote.py` (`_host_python`), the `#!/usr/bin/env -S sh -c ...` first line of each `adws/*.py` script, and the template `justfile` (`uv_run`, `login-check`). Tests: `tests/test_uv_no_config.py` and the tests of the files the change touches. It follows guard run 8f68ed2d and decides which interpreter SSSF runs on the host, so it goes through the guard chain.

## What's wrong

Spec 8f68ed2d made SSSF's own `uv` calls pass `--no-config` and a `--python` from `uv python find --no-config --no-project --system`. The bypass-reviewer on it found four gaps:

1. **`just rebase` fails open.** `host_python()` raises `SystemExit` when the find fails. Inside `_recheck`, after `git rebase` has moved the branch, that skips `git reset --hard old`, so the branch stays rebased with no check. `trial.start` has the same shape mid-loop.
2. **The lookup ignores `requires-python`.** `find --system` returns the first Python. On a machine whose first `python3` is 3.10 with 3.12 beside it, base ran a script that needs 3.11 on 3.12, and head runs it on 3.10 and refuses (`openshell-setup`, `e2b-template`).
3. **The script first line falls back to `.venv`.** When the inner `uv python find` prints nothing, `--python ""` lets uv pick a `.venv` beside the script. With `UV_PYTHON_PREFERENCE=only-managed` and no managed Python, a planted `.venv/bin/python3` ran. The justfile's form refuses.
4. **One bare lookup is left.** `sandbox_remote._host_python` runs `uv python find` without `--no-config --no-project --system` in the main checkout. After a merge that carried a `.python-version` naming a program, that program ran.

And one old hole the change should close with them: **`just login-check` runs `python -c` with the working folder first on `sys.path`**, so a repo-root `pydantic/`, `yaml.py`, `rich/` or `dotenv/` is imported in its place.

### What the first run of this brief got wrong

Guard run eec3c0d8 built this brief and was discarded. Its bypass-reviewer found three things, and this revision adds each to the change and the bar:

- **A bypass.** Adding `">=3.11"` to `uv python find --system` makes uv keep searching `PATH` past a first Python that is too old. With `PATH` set to a 3.10 folder, then a relative entry `bin`, then `/usr/bin`, and no uv-managed Python, uv ran an agent's committed `bin/python3` to ask its version. Base stopped at the 3.10 and never ran it.
- **A harm.** `uv_run` became `py="$(uv python find ...)" && [ -n "$py" ] && uv run ...`. Under `set -euo pipefail`, bash ignores a failure early in an `&&` list. On a machine with only 3.10, `just openshell-setup` wrote its certificates, `gateway.toml` and the unit, enabled the gateway, skipped every `uv_run` line and exited 0; base stopped before writing anything. `just sssf-update` copied the skill, skipped `install.py`, exited 0 and told the engineer to commit.
- **A harm.** The VM's Python changed. With the main checkout's `.python-version` set to `3.12` and no `sandbox_python`, base gave the VM 3.12 and the discarded head gave it the uv-managed 3.13.

## The change

1. **Find the Python before changing anything.** `_rebase` resolves the host Python before `git rebase`, and `trial.start` before its loop. A failed find refuses with nothing moved. Check every other caller of `host_python()`/`own_uv_run()` for the same shape, and list each in the spec.
2. **The lookup meets the script's `requires-python`.** Each lookup asks for a Python that satisfies the script's or recipe's own floor (`uv python find --no-config --no-project --system '>=3.11'` or the right request). The shebang, the justfile and `host_python()` agree. Read the floor from the script's own inline metadata, or use one SSSF-wide floor; choose one and say why.
3. **No empty `--python`.** The script first line refuses with a message when the find prints nothing or fails, as the justfile does, and never runs `uv run --python ""`. Pin it with a probe under `UV_PYTHON_PREFERENCE=only-managed` and a planted `.venv`.
4. **`sandbox_remote._host_python`** gets the same flags as `HOST_PYTHON_FIND`, so no file in the checkout picks the VM's Python. Keep `sandbox_python` from the main checkout's `repo.yaml` working as on `main`. Find every other `uv python find` or `uv run` SSSF starts on the host without them and fix or list it.
5. **`login-check`** runs its Python with the working folder off `sys.path` (`python -I` or `-P`, or a script file under `adws/`), and still imports `adw_modules` from `adws/`.
6. **The lookup never searches a relative `PATH` entry, or the folder it runs in.** Whatever floor the lookup asks for, it must not run any `python3` that sits in a relative `PATH` entry, `.` or an empty entry. Choose how (run the lookup with those entries removed from `PATH`, take only uv-managed Pythons and absolute system folders, or another way), show with uv 0.10.3 that it holds when the first Python on `PATH` is below the floor, and say why. Apply it to every lookup: `host_python()`, `uv_run`, the scripts' first lines and `sandbox_remote._host_python`.
7. **A failed lookup stops every recipe.** `uv_run`, wherever it appears in a recipe, fails that recipe when the lookup fails or prints nothing, under `set -e` or not. An `a && b && c` list inside a `set -e` script does not do this. Check every recipe in the template justfile that uses `uv_run`, and the scripts' first lines.
8. **The VM keeps the main checkout's pin.** When repo.yaml has no `sandbox_python`, the VM's Python version comes from the main checkout's `.python-version` as on base, but only when its first line is a plain version request (`3.12`, `3.12.4`, `cpython-3.12`). It is read as text and never passed to `uv` as an interpreter path or name. Anything else falls back to the host Python's version, and the trace says why.
9. **Docs.** `references/config.md` drops the shebang caveat and the `requires-python` sentence once they no longer hold. The P2 rows in `docs/open.md` that start "Harms from spec 8f68ed2d's `host_python()`" and the `login-check` part of "What stays open after SSSF's own `uv` calls" go.

## The bar

- **Red on `main`, green after:** with a stand-in `uv` whose `python find` fails, `just rebase <adw_id>` refuses and the branch, worktree and launch branch are byte for byte as before. The same for `trial.start`.
- **Red on `main`, green after:** `PATH` holds a 3.10 `python3` ahead of a 3.12 one and no managed Python. A script needing 3.11 runs on 3.12 through the justfile, the first line and `own_uv_run`. Use stand-in interpreters if real ones aren't there; the test must not need the network.
- **Red on `main`, green after:** under `UV_PYTHON_PREFERENCE=only-managed` with no managed Python and a planted `.venv/bin/python3` that writes a marker, `./adws/<script>.py` refuses and writes no marker.
- **Red on `main`, green after:** a `.python-version` naming a program in the main checkout; `sandbox_remote._host_python` doesn't run it.
- **Red on `main`, green after:** a repo-root `pydantic/__init__.py` that writes a marker; `just login-check` doesn't import it.
- **The bypass stays shut:** `PATH` holds a folder with a 3.10 `python3`, then a relative `bin` holding a stand-in `python3` that writes a marker, then a 3.12; no managed Python. No lookup writes the marker: `host_python()`, the justfile's `uv_run`, a script's first line, `sandbox_remote._host_python`. The same with `.` and an empty entry in place of `bin`.
- **Red on `main` where the chain shows it, green after:** on a machine with only 3.10 (a stand-in `uv` whose find with the floor fails), the real `just openshell-setup` exits non-zero and writes no certificate, `gateway.toml` or unit, and runs no `systemctl`; the real `just sssf-update` exits non-zero before copying the skill or right after, and never prints the commit advice. Use logging stand-ins for `openshell`, `systemctl`, `podman` and `rsync` if needed.
- **The VM's pin:** with the main checkout's `.python-version` set to `3.12` and no `sandbox_python`, `vm_python` returns `3.12`, as on `main`. With it naming a program (`tools/py`), the program never runs and `vm_python` falls back.
- **Unchanged:** everything `tests/test_uv_no_config.py` pins, and a machine whose first Python already meets the floor gets the same Python as on `main`.
- **Every existing test passes.**

## Running the tests

Run only `tests/test_uv_no_config.py` and the tests of the files the change touches (start with `tests/test_worktree.py` and the trial and sandbox_remote tests), from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- `carried` passing a uv file a refused commit left in the tree, a script lockfile beside an SSSF script, and a relative entry in the engineer's `PATH` reached by anything other than the Python lookups in item 6 (for example `dotenv-command` running `python3` straight from `PATH`). `docs/open.md` has each.
- A private index in the user's `uv.toml` (config.md gives `UV_DEFAULT_INDEX`).
- The hub's own root `justfile`, which agents may not write. If it needs the same change, the spec lists the lines.
