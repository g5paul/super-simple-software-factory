# SSSF's host Python: meet the script's version, fail closed, and leave no bare lookup

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The code is in `.claude/skills/sssf/templates/`: `adws/adw_modules/utils.py` (`host_python`, `own_uv_run`, `HOST_PYTHON_FIND`), `adws/adw_modules/worktree.py` (`_rebase`, `_recheck`), `adws/adw_modules/trial.py` (`start`), `adws/adw_modules/sandbox_remote.py` (`_host_python`), the `#!/usr/bin/env -S sh -c ...` first line of each `adws/*.py` script, and the template `justfile` (`uv_run`, `login-check`). Tests: `tests/test_uv_no_config.py` and the tests of the files the change touches. It follows guard run 8f68ed2d and decides which interpreter SSSF runs on the host, so it goes through the guard chain.

## What's wrong

Spec 8f68ed2d made SSSF's own `uv` calls pass `--no-config` and a `--python` from `uv python find --no-config --no-project --system`. The bypass-reviewer on it found four gaps:

1. **`just rebase` fails open.** `host_python()` raises `SystemExit` when the find fails. Inside `_recheck`, after `git rebase` has moved the branch, that skips `git reset --hard old`, so the branch stays rebased with no check. `trial.start` has the same shape mid-loop.
2. **The lookup ignores `requires-python`.** `find --system` returns the first Python. On a machine whose first `python3` is 3.10 with 3.12 beside it, base ran a script that needs 3.11 on 3.12, and head runs it on 3.10 and refuses (`openshell-setup`, `e2b-template`).
3. **The script first line falls back to `.venv`.** When the inner `uv python find` prints nothing, `--python ""` lets uv pick a `.venv` beside the script. With `UV_PYTHON_PREFERENCE=only-managed` and no managed Python, a planted `.venv/bin/python3` ran. The justfile's form refuses.
4. **One bare lookup is left.** `sandbox_remote._host_python` runs `uv python find` without `--no-config --no-project --system` in the main checkout. After a merge that carried a `.python-version` naming a program, that program ran.

And one old hole the change should close with them: **`just login-check` runs `python -c` with the working folder first on `sys.path`**, so a repo-root `pydantic/`, `yaml.py`, `rich/` or `dotenv/` is imported in its place.

## The change

1. **Find the Python before changing anything.** `_rebase` resolves the host Python before `git rebase`, and `trial.start` before its loop. A failed find refuses with nothing moved. Check every other caller of `host_python()`/`own_uv_run()` for the same shape, and list each in the spec.
2. **The lookup meets the script's `requires-python`.** Each lookup asks for a Python that satisfies the script's or recipe's own floor (`uv python find --no-config --no-project --system '>=3.11'` or the right request). The shebang, the justfile and `host_python()` agree. Read the floor from the script's own inline metadata, or use one SSSF-wide floor; choose one and say why.
3. **No empty `--python`.** The script first line refuses with a message when the find prints nothing or fails, as the justfile does, and never runs `uv run --python ""`. Pin it with a probe under `UV_PYTHON_PREFERENCE=only-managed` and a planted `.venv`.
4. **`sandbox_remote._host_python`** gets the same flags as `HOST_PYTHON_FIND`, so no file in the checkout picks the VM's Python. Keep `sandbox_python` from the main checkout's `repo.yaml` working as on `main`. Find every other `uv python find` or `uv run` SSSF starts on the host without them and fix or list it.
5. **`login-check`** runs its Python with the working folder off `sys.path` (`python -I` or `-P`, or a script file under `adws/`), and still imports `adw_modules` from `adws/`.
6. **Docs.** `references/config.md` drops the shebang caveat and the `requires-python` sentence once they no longer hold. The P2 rows in `docs/open.md` that start "Harms from spec 8f68ed2d's `host_python()`" and the `login-check` part of "What stays open after SSSF's own `uv` calls" go.

## The bar

- **Red on `main`, green after:** with a stand-in `uv` whose `python find` fails, `just rebase <adw_id>` refuses and the branch, worktree and launch branch are byte for byte as before. The same for `trial.start`.
- **Red on `main`, green after:** `PATH` holds a 3.10 `python3` ahead of a 3.12 one and no managed Python. A script needing 3.11 runs on 3.12 through the justfile, the first line and `own_uv_run`. Use stand-in interpreters if real ones aren't there; the test must not need the network.
- **Red on `main`, green after:** under `UV_PYTHON_PREFERENCE=only-managed` with no managed Python and a planted `.venv/bin/python3` that writes a marker, `./adws/<script>.py` refuses and writes no marker.
- **Red on `main`, green after:** a `.python-version` naming a program in the main checkout; `sandbox_remote._host_python` doesn't run it.
- **Red on `main`, green after:** a repo-root `pydantic/__init__.py` that writes a marker; `just login-check` doesn't import it.
- **Unchanged:** everything `tests/test_uv_no_config.py` pins, and a machine whose first Python already meets the floor gets the same Python as on `main`.
- **Every existing test passes.**

## Running the tests

Run only `tests/test_uv_no_config.py` and the tests of the files the change touches (start with `tests/test_worktree.py` and the trial and sandbox_remote tests), from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- `carried` passing a uv file a refused commit left in the tree, a script lockfile beside an SSSF script, and a relative entry in the engineer's `PATH`. `docs/open.md` has each.
- A private index in the user's `uv.toml` (config.md gives `UV_DEFAULT_INDEX`).
- The hub's own root `justfile`, which agents may not write. If it needs the same change, the spec lists the lines.
