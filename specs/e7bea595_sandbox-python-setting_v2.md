# Plan: `sandbox_python`, a repo setting for the VM's Python

Closes `docs/open.md`'s P3 row "A repo can't give its OpenShell VM a Python older than SSSF's own scripts need".

This is the second version of the plan. It replaces `specs/e7bea595_sandbox-python-setting.md` after spec review 1, with three changes: the scripts' refusal looks for the pin file in the working folder and its parents, as uv does, with no git call; "Out of scope" and `config.md` name the limit for a repo on an older `openshell-setup` recipe; and `require_sdk`'s message takes neutral wording, so the setting has one reader.

All paths are from the repo root.

## Problem

The VM's Python is what `uv python find` picks in the main checkout (`sandbox_remote._host_python`). `sandbox_openshell.image_python` bakes it into the OpenShell image, and `Remote._env` passes it as `UV_PYTHON` on every VM command. The files that set it (`.python-version`, `.python-versions`, `.venv/`, `uv.toml`, the environment) also reach SSSF's own `uv run` scripts in that checkout. `openshell_gateway.py`, `openshell_image.py` and `e2b_template.py` declare `requires-python = ">=3.11"`, and uv honours a lower pin with only a warning. So a repo that pins 3.10 gets a 3.10 tag from `openshell_image.py --print` and then a `ModuleNotFoundError: tomllib` from `just openshell-setup`. Nothing a repo can set gives the VM 3.10 while the scripts keep 3.11 or later.

## Baseline

`main` at `d86985e` ("Add brief to let a repo set its VM's Python apart from the scripts'"). The code under change is the same as at `b701bbe`, the commit the request names; `d86985e` only adds the brief. Every finding is judged against `d86985e`.

At the baseline:

- `image_python(path)` returns `_host_python(repo_root(path), problems)`.
- `Remote.open` sets `self.python = _host_python(main, problems)`, with `main = worktree.main_checkout()`.
- `Remote._env` puts `UV_PYTHON=self.python` first when it is non-empty.
- `open_verify` copies `python` and `python_problem` to the verify VM's box.
- `RepoSettings` has `extra="forbid"`, so `sandbox_python:` in a `repo.yaml` fails to load.
- The three scripts run under whatever uv gives them and check nothing.

## Threat model

The agent runs as the engineer's own user on the host, or as the sandbox user in a VM whose commits land in the run's worktree on the host.

What the agent can do:

- Commit any file outside the protected paths. In a run's worktree that includes `.python-version`, `.python-versions`, `uv.toml`, `pyproject.toml` and, if the roster's `writes` allowed it, a `repo.yaml`. The baseline already answers this for uv's files: the lookup runs in the main checkout only. The new setting must get the same answer.
- Put any text in a file it can write. A value that reaches a Containerfile `RUN` line or an environment value unchecked would be a command injection into the engineer's `podman build`, which runs as the engineer with network access.
- Put any text in a `.python-version` in its worktree. The scripts' new refusal reads such a file when a script is started from that folder, so the refusal must never print the file's text.

What this guard can't stop at its level:

- A host agent with no local guard can write the main checkout's `repo.yaml` directly with a program of its own, since it is the engineer's user. `protected_files` and the commit judge catch a commit, not a write to another checkout. That is the baseline's position for every `repo.yaml` setting, and `host_agents: false` is the existing answer. This change adds a strict pattern so that the worst such a write can do through this setting is pick another valid major.minor.
- An engineer who merges a branch that changes `repo.yaml`. A merge is the engineer's decision.
- What the repo's own checks do under the chosen Python. They are the repo's code.

What must hold: the value is read from the main checkout only, is validated before any use, and reaches exactly two sinks, both of which already carry `_host_python`'s answer at the baseline: the Containerfile's `uv python install <v>` / `uv python find <v>` and the `UV_PYTHON` value.

## Bar

Must do, each with a test that is red on `d86985e` and green after:

1. With `sandbox_python: "3.10"` in the main checkout's `repo.yaml`: `image_python` returns `"3.10"`, `containerfile` installs 3.10, the tag differs from the default's, and a stand-in `Remote`'s VM command environment carries `UV_PYTHON=3.10`. `uv python find` is not asked.
2. With `sandbox_python` set only in a run's worktree `repo.yaml`, the image and `UV_PYTHON` follow the main checkout. With it set only in the main checkout, a call made from the worktree still gets it.
3. `"3.10; rm -rf /"`, `"3.10\nRUN x"`, `"3"`, `"3.10.4"`, `" 3.10"`, the number `3.1` and `""` each fail `repo_settings.load`, and `image_python` raises before any Containerfile text exists.
4. A value below the floor fails `repo_settings.load` with the floor named.
5. `openshell_image.py --print` under an interpreter below its `requires-python` exits non-zero and names the pin file. Same for `openshell_gateway.py` and `e2b_template.py`.

Must never do, against the baseline:

- Change the image tag, the Containerfile text or `UV_PYTHON` when `sandbox_python` is unset. `containerfile` and `image_tag` are **not edited at all**; a reviewer checks that with `git diff d86985e -- .claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`. No repo rebuilds its image for this update.
- Read the setting from a run's worktree, from the environment, or from anything an agent's commit can change.
- Fall back to `_host_python` when the main checkout's `repo.yaml` can't be read or validated. It fails closed.
- Change the VM's policy, any agent's prompt or rules, or what an agent may write.
- Keep an agent file, run agent code, or delete or overwrite an engineer file, where the baseline does otherwise. The scripts' new check starts no program, reads at most 4096 bytes of a pin file in the working folder or a parent, prints none of it, and writes nothing.
- Add a test-only switch (an environment variable or flag) that fakes the interpreter version. Tests patch `sys.version_info` in-process.

Every existing test passes on the host.

## Design

### The setting and its floor

`RepoSettings.sandbox_python: Optional[StrictStr] = None`. `StrictStr` refuses the YAML number `3.1` (what an unquoted `3.10` parses to). A validator then requires a full match of the same pattern as `sandbox_remote.MAJOR_MINOR` (`\d+\.\d+`, `re.ASCII`), and then the floor.

The pattern is duplicated in `repo_settings.py`, not imported: `sandbox_remote` must stay importable with only `e2b` and `python-dotenv` installed (`e2b_template.py` imports it), so it can't import `repo_settings` (pydantic, yaml) at module level, and `repo_settings` importing `sandbox_remote` would pull the VM code into every settings load. A test pins the two patterns equal.

**Floor: `3.8`.** The decision asked for in the request's point 2 is: every SSSF program in the VM stays on an interpreter that meets its needs, and the floor is set so that this holds even if the mapping below shifted. The map of SSSF programs that run inside a VM:

| Program | How it starts in the VM | Interpreter it gets | Does a lower `sandbox_python` change it? |
|---|---|---|---|
| `sssf_refuse.py` | Claude Code runs it as `CLAUDE_CODE_SHELL_PREFIX` (`agent_cc`, passed by `Remote._env`); shebang `#!/usr/bin/env python3` | The first `python3` on the agent process's PATH. OpenShell: `/usr/bin/python3`, Ubuntu 24.04's apt Python 3.12, which the Containerfile installs. The image's uv Python goes in `/usr/local/bin` as `python3.<minor>` only, because `uv python install` is run without `--default`. Vercel and E2B: the image's own `python3` | No. `UV_PYTHON` is read by uv alone, and no `python3` name is added to PATH |
| `permissions._DIGEST`, `permissions._INDEX` | `python3 -I -c <text>` through `sandbox.current().run` | The same `python3` | No |
| `sssf_obs_relay.cjs` | `node` | Node | No |
| `sssf_rules.ts` and the obs extension | loaded by `pi` | Node | No |
| The repo's checks and `worktree_setup` | argv from `quality.py` / `repo.yaml` | Theirs. Under `uv run` they get `UV_PYTHON` | Yes, and that is the point of the setting. Not SSSF programs |

So no SSSF program is moved by the setting, and each stays on the image's `python3`. That rests on one fact this run can't prove on the host (uv installing no bare `python3`), so the floor also covers the case where it stops holding: `sssf_refuse.py` needs 3.7 (`from __future__ import annotations`, and only `json`, `os`, `re`, `shlex`, `sys`), the two `permissions` snippets use only long-standing stdlib, and 3.8 is the oldest CPython uv installs. At 3.8 or later each of them still runs if a future image made the uv Python the `python3` on PATH. A test parses all three sources with `ast.parse(..., feature_version=(3, 8))` so later syntax can't slip in unnoticed.

The builder confirms the map before relying on it: grep `.claude/skills/sssf/templates/adws/adw_modules/` for `.install(` callers and for `python3` / `"uv"` in argv passed to `sandbox.current().run`, `_must` or `start`. If that finds an SSSF Python program started **through uv** in the VM, the floor becomes that program's requirement instead, the table in this spec's repo copy gets the row, and `references/config.md` says so. If it finds nothing more, the floor stays 3.8.

There is no ceiling. `"3.99"` passes the pattern and fails at `uv python install` in the image build, loudly, on the engineer's machine.

### One place decides the VM's Python

One new function in `sandbox_remote.py`, the only reader of the setting:

```python
def vm_python(main: Path, problems: list[str] | None = None) -> str:
    """repo.yaml's sandbox_python in the main checkout when set, else _host_python(main, problems)."""
```

- It imports `repo_settings` inside the function and calls `repo_settings.load(main)`. A `yaml.YAMLError` is re-raised as `ValueError(f"{main / repo_settings.PATH}: {error}")`; pydantic's `ValidationError` already is a `ValueError`; `OSError` passes through. Those are the three types every caller already catches.
- When the setting is unset it calls `_host_python(main, problems)` with both arguments positionally, exactly as the baseline call sites do, so existing tests that replace `_host_python` with a two-argument lambda keep working and the unset path is byte for byte the baseline's.
- Its docstring says, as `_host_python`'s does, that it is always called with the main checkout, never a run's worktree.

Call sites:

- `sandbox_openshell.image_python`: `sandbox_remote._host_python(repo_root(path), problems)` becomes `sandbox_remote.vm_python(repo_root(path), problems)`. Nothing else in the function changes. Tag and Containerfile follow through the existing `python` argument.
- `Remote.open`: `self.python = _host_python(main, problems)` becomes `vm_python(main, problems)` inside a `try` that turns `ValueError` / `OSError` into `SandboxFailed(f"cannot read sandbox_python for the VM's Python: {error}")`. This sits before `_create`, so no VM is made. `_env` and `open_verify` are untouched and follow `self.python`.
- `sandbox_openshell.require_sdk`: only the "image isn't built" message. The words `(with Python {python}, the Python uv picks in this repo)` become `(with Python {python})`, since the Python may now come from either place. No second lookup of the setting. If an existing test asserts the old words, change that one assertion and say so in the report.

### The scripts refuse a Python below their own floor

A new stdlib-only helper, `.claude/skills/sssf/scripts/script_python.py`, written in syntax 3.8 can parse (it runs under the too-old interpreter by definition: no `match`, no `tomllib`, `from __future__ import annotations` at the top). It starts no subprocess.

```python
def floor_of(script: Path) -> tuple[int, int] | None    # from the script's own `# requires-python = ">=X.Y"` line
def pin_file(start: Path, running: tuple[int, int]) -> Path | None
def check(script: Path) -> None      # returns, or prints to stderr and raises SystemExit(2)
```

- `floor_of` reads the PEP 723 line from the script itself, so the check and the declaration can't drift. No match: `check` returns (nothing to enforce).
- `check` compares `sys.version_info[:2]`, read at call time, with the floor. At or above: return, having read nothing else.
- Below: `pin_file(Path.cwd(), running)` looks where uv looks for a script's Python, which is the working folder and then each parent. In the first folder that holds a `.python-version` or a `.python-versions` it stops walking: it checks `.python-version`, then `.python-versions`, and returns the first of the two that pins the running major.minor, or `None` when neither does. "Pins" means: read at most 4096 bytes, decode with `errors="replace"`, skip blank and `#` lines, and a line fully matches `(\d+)\.(\d+)(\.\d+)?` with the running major.minor (the first such line for `.python-version`, any line for `.python-versions`). A file that can't be read (`OSError`) counts as not pinning. File text is never printed; only the path and the version from `sys.version_info`.
- For `just openshell-setup` the working folder is the main checkout, so this is the request's "`.python-version` or `.python-versions` in the main checkout". Started from a linked worktree, it names the worktree's own file, because that is the file uv read.
- The message, one paragraph on stderr, exit 2:
  `openshell_image.py needs Python 3.11 or later, and uv gave it 3.10, which <path>/.python-version pins. A pin there also sets the Python of SSSF's own scripts. Remove it, and to give the VM 3.10 set sandbox_python: "3.10" in adws/adw_sssf_config/repo.yaml.`
  When no pin file explains it: `..., and uv gave it 3.10. No .python-version or .python-versions in <cwd> or a parent folder pins it, so it comes from a .venv/, uv.toml or UV_PYTHON. ...` with the same last sentence.

Each of the three scripts calls it at module level, after its stdlib imports that exist on 3.8 and **before** `import tomllib` (gateway), before `from dotenv import ...` (e2b) and before the `adw_modules` import (image, e2b):

```python
sys.path.insert(0, str(Path(__file__).resolve().parent))
import script_python  # noqa: E402
script_python.check(Path(__file__))
```

The explicit `sys.path` insert is needed: the existing tests run the scripts with `python -I`, which leaves the script's folder off `sys.path`. Because the check is at import, `--print` refuses exactly as a build does, and `openshell_gateway.py` refuses before `size` or `restart` touch anything.

`just openshell-setup` (the template recipe) makes certificates and a `gateway.toml` before its first `uv run`. So that a doomed setup changes nothing, the recipe gains one line right after the `command -v openshell openshell-gateway podman` block and before `tls=`:

```
uv run .claude/skills/sssf/scripts/openshell_image.py --repo . --print >/dev/null
```

Its stderr carries the refusal, `set -e` stops the recipe, and a bad `sandbox_python` or folder layout is caught at the same point. A repo still on an older copy of the recipe doesn't have this line; see "Out of scope".

## Steps for the builder

Work only under `.claude/skills/sssf/` and `docs/open.md`. Do not touch the hub's installed copies (see "For the engineer").

1. `.claude/skills/sssf/templates/adws/adw_modules/repo_settings.py`
   - Add `StrictStr` to the pydantic import. Add module constants `PYTHON_MAJOR_MINOR = re.compile(r"\d+\.\d+", re.ASCII)` (comment: must equal `sandbox_remote.MAJOR_MINOR`, a test pins it) and `SANDBOX_PYTHON_FLOOR = "3.8"` with a two-line comment giving the reason above.
   - Add the field after `sandbox_allow`, with a comment in the file's style: `sandbox_python: Optional[StrictStr] = None`.
   - Add a `field_validator("sandbox_python")`: `None` passes; no full match raises `ValueError('sandbox_python must be a quoted Python major.minor such as "3.10"')` (the word "quoted" tells the engineer why `3.10` unquoted failed); `tuple(int(n) for n in value.split("."))` below the floor's tuple raises `ValueError(f"sandbox_python {value} is below {SANDBOX_PYTHON_FLOOR}, the lowest the VM's SSSF programs are checked against")`.
2. `.claude/skills/sssf/templates/adws/adw_modules/sandbox_remote.py`
   - Add `vm_python` directly after `_host_python`, as designed.
   - In `Remote.open`, replace the one `_host_python(main, problems)` call as designed.
   - Update the `PASSED` comment and `_host_python`'s docstring with one sentence each pointing at `vm_python`. Do not change `_host_python`'s body, `_env`, or `open_verify`.
3. `.claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py`
   - `image_python`: the one-call change, and its docstring says "repo.yaml's `sandbox_python` in the main checkout when set, else what the host's uv picks there".
   - `require_sdk`: the message wording only, as designed.
   - Module docstring: the sentence on "the repo's Python (`image_python`)" names the setting.
   - Leave `containerfile`, `image_tag`, `policy`, `_create` and everything below them unchanged.
4. `.claude/skills/sssf/scripts/script_python.py`: new, as designed. No PEP 723 header (it is imported, never run); if a test in `.claude/skills/sssf/tests/` requires a header on every file in `scripts/`, give it one with `requires-python = ">=3.8"` and no dependencies.
5. `.claude/skills/sssf/scripts/openshell_image.py`, `.claude/skills/sssf/scripts/openshell_gateway.py`, `.claude/skills/sssf/scripts/e2b_template.py`: add the three-line check at the place described; mark the imports after it `# noqa: E402` where they aren't already. In `openshell_gateway.py` move `import tomllib` below the check. Update `openshell_image.py`'s docstring ("the Python uv picks in the repo" becomes "`sandbox_python` when repo.yaml sets it, else the Python uv picks in the repo") and add one line to each script's docstring: it refuses under a Python below its `requires-python`.
6. `.claude/skills/sssf/templates/justfile`: the one `--print >/dev/null` line in `openshell-setup`, with a short comment in the file's style.
7. `.claude/skills/sssf/templates/repo.yaml`: after the `sandbox:` block, commented out, with a one-line note:
   ```yaml
   # The Python a VM run's checks get, apart from the Python uv picks for SSSF's own scripts. Unset: what uv picks here.
   # sandbox_python: "3.10"
   ```
8. Tests, both new files (leave `test_sandbox_openshell.py` and `test_host_python.py` as they are unless one fails for a reason this change intends, such as the `require_sdk` wording; then change the smallest assertion and say so in the report). Every temp repo in both files copies the shipped `.claude/skills/sssf/templates/sssf.config.yaml` to `adws/adw_sssf_config/sssf.config.yaml`, as `test_host_python.py`'s `host()` does; `--print` reads `data_dir` from it.
   - `.claude/skills/sssf/tests/test_sandbox_python.py`. Build repos as `host()` does (a temp HOME, `git init`, the shipped config, stand-in `uv` and interpreter scripts first on PATH that log their calls). Reuse those helpers by import if the tests folder already imports between test modules; otherwise copy the two helpers. Tests:
     1. `test_the_setting_sets_the_image_and_the_tag`: main `repo.yaml` has `sandbox_python: "3.10"`, stand-in uv answers 3.13. `image_python` is `"3.10"`; `containerfile(folder)` holds `uv python install 3.10` and `uv python find 3.10` and no `3.13`; `image_tag(folder) != image_tag(folder, "3.13")`; the stand-in uv's log is empty.
     2. `test_a_vm_run_gets_the_setting_as_uv_python`: a stand-in `Remote` built the way `test_sandbox_remote.py` builds one (its fake provider), opened in that repo; `box._env(None)["UV_PYTHON"] == "3.10"` and the env the fake recorded for a `run` carries it; the `sandbox` trace event's `python` is `"3.10"`.
     3. `test_the_worktree_never_decides`: a real `git worktree` of the repo. (a) the worktree's `repo.yaml` says `"3.10"`, the main checkout's has none: `image_python(worktree)` and an opened box's `UV_PYTHON` are the stand-in uv's 3.13. (b) the main checkout's says `"3.10"`, the worktree's says `"3.9"`: both are `"3.10"`.
     4. `test_a_value_that_is_not_major_minor_fails_the_load`, parametrized over the seven values in the Bar (write them with `yaml.safe_dump` so the newline and the number arrive as given): `repo_settings.load` raises `ValidationError`; `image_python` raises `ValueError`; `containerfile(folder)` raises; a box's `open()` raises `SandboxFailed`; the stand-in `podman` and `openshell` logs are empty.
     5. `test_a_value_below_the_floor_names_the_floor`: `"3.7"` and `"2.7"` fail the load and the message holds `repo_settings.SANDBOX_PYTHON_FLOOR`. `"3.8"` loads.
     6. `test_unset_is_the_baseline`: with no `repo.yaml`, and with a `repo.yaml` that has other keys only, `image_python` is the stand-in uv's answer, `image_tag(folder) == image_tag(folder, "3.13")`, uv was asked once in the main checkout, and `_env(None)` carries `UV_PYTHON=3.13` as before.
     7. `test_an_unreadable_repo_yaml_fails_closed`: `repo.yaml` holding `[`: `image_python` raises `ValueError`, `open()` raises `SandboxFailed`, and the stand-in uv was not asked.
     8. `test_the_pattern_is_host_pythons`: `repo_settings.PYTHON_MAJOR_MINOR.pattern` and `.flags` equal `sandbox_remote.MAJOR_MINOR`'s.
     9. `test_vm_programs_parse_at_the_floor`: `ast.parse(text, feature_version=<floor tuple>)` passes for `sssf_refuse.py`, `permissions._DIGEST` and `permissions._INDEX`.
   - `.claude/skills/sssf/tests/test_script_python.py`:
     1. For each of the three scripts: a temp git repo with `.python-version` holding `3.10`, `monkeypatch.chdir` into it, `monkeypatch.setattr(sys, "version_info", (3, 10, 0, "final", 0))`, `sys.argv` set (`--print --repo <repo>` for the image script), then `runpy.run_path(str(SCRIPT), run_name="__main__")` raises `SystemExit` with a non-zero code; stderr names the `.python-version` path, `3.10`, `3.11` and `sandbox_python`; stdout is empty (no tag). On `d86985e` the image script prints a tag here, so give that test stand-ins for `uv` as above so the red run is a clean "printed a tag".
     2. The same with `.python-versions` holding `3.10` then `3.13`: that file is named.
     3. No pin file in the working folder or any parent up to the temp root: refuses, names no file, says `.venv/`, `uv.toml`, `UV_PYTHON`. (Call `pin_file` directly with a start folder under `tmp_path`, and for the `check` path accept either wording if a real parent of the temp folder holds a pin.)
     4. From a linked worktree that has its own `.python-version` with `3.10`, while the main checkout has none: the worktree's file is the one named. And with the pin only in a parent folder of the working folder: the parent's file is named.
     5. A pin file holding `3.10`, then an escape code and 10 kB of text: the refusal prints the path and none of the text.
     6. At the real interpreter (no patch): `check` returns and reads no pin file (make `.python-version` a directory, which would raise if opened).
     7. `floor_of` reads `(3, 11)` from each of the three scripts.
     8. `script_python.py` itself parses with `feature_version=(3, 8)`, and its source holds no `subprocess`.
     9. The template `justfile`'s `openshell-setup` body has the `--print` line before `generate-certs`.
9. Docs (all part of the change):
   - `.claude/skills/sssf/references/config.md`:
     - A `sandbox_python` row in the "Repo settings in `repo.yaml`" table after `sandbox_allow`: what it sets (the OpenShell image's Python and every VM run's `UV_PYTHON`), default (unset: what uv picks in the main checkout), floor 3.8 and why, read from the main checkout only, must be quoted, SSSF's host scripts not affected.
     - In the `--sandbox openshell` section (near line 727, beside its existing sentence on a repo still on an older copy of the recipe): the image's Python is `sandbox_python` when set; `openshell-setup` now checks the scripts' Python before it writes anything; and the known limit, in these terms: a repo still on an older copy of the recipe gets only `openshell_gateway.py`'s refusal for a low pin, after the recipe has written the certificates and `gateway.toml`. Nothing is built or registered, and the fix is the same.
     - In the paragraph near line 753 that says the Python lookup runs in the main checkout: the setting is read there too.
   - `.claude/skills/sssf/cookbooks/run_adw.md`, section "In a VM: `--sandbox vercel`, `e2b` or `openshell`": the VM's Python is `sandbox_python` when set, otherwise what uv picks in the main checkout; a `.python-version` below 3.11 breaks SSSF's scripts, which now refuse and name the file; changing the setting needs `just openshell-setup` again because the tag covers it.
   - `.claude/skills/sssf/cookbooks/install.md`, step 12: for a repo whose oldest supported Python is below the default, set `sandbox_python` before `just openshell-setup`, not a `.python-version`.
   - `docs/open.md`: rewrite the row in the file's own convention for a closed or narrowed row: this run adds `sandbox_python`, the scripts' refusal and the docs; what stays open is the engineer's VM proof below.
   - If `docs/designs/openshell-sandbox.md` has an as-built or decisions list that states where the image's Python comes from, add one line there.
   - No CHANGELOG exists in this repo.
   - For the documenter: any `app_docs/` write-up that says the image's Python is always what uv picks in the main checkout now describes the unset case only. The builder does not edit `app_docs/`.

## Verification

From `.claude/skills/sssf`, the changed files' tests only (the whole suite is verify's):

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_sandbox_python.py tests/test_script_python.py tests/test_host_python.py tests/test_openshell_image.py tests/test_openshell_gateway.py tests/test_sandbox_openshell.py tests/test_sandbox_remote.py tests/test_repo_yaml_mapping.py tests/test_openshell_setup_refuses.py tests/test_engineer_recipes.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

Judge it by exit status. Then:

- Red on the baseline, by reading: tests 1 to 5 and 7 of `test_sandbox_python.py` need the field (the baseline's `extra="forbid"` refuses it) and tests 1 to 5 of `test_script_python.py` need the helper. The reviewer may confirm with a scratch `git worktree` at `d86985e`. Do not use `git stash`.
- Unchanged when unset: `git diff d86985e -- .claude/skills/sssf/templates/adws/adw_modules/sandbox_openshell.py` shows no line of `containerfile` or `image_tag`; and `uv run -q .claude/skills/sssf/scripts/openshell_image.py --print` from the worktree root prints the same first line (the tag) before and after the change. Record the tag before editing.
- No podman, no VM: every test uses stand-ins on PATH.

## Out of scope

Holes and gaps this change leaves open, to be filed as old ones:

- **A repo on an older `openshell-setup` recipe.** The early `--print` line is in the template `justfile` only. The hub's own root `justfile` / `sssf.just`, until the engineer updates them, and any repo that hasn't taken the update, are refused for a low pin only by `openshell_gateway.py size`, after the recipe has written the certificates and `gateway.toml`. No image is built and no gateway is registered. `config.md` says so.
- A host agent that writes the main checkout's `repo.yaml` with its own program (no commit) can set any valid major.minor. Same as every other `repo.yaml` setting at the baseline.
- The ADW chain scripts under `adws/` and SSSF's other `uv run` scripts are not checked against a low pin; only the three scripts the row names are.
- The refusal names a pin file only when it is a `.python-version` or `.python-versions` in the working folder or a parent. A Python that comes from a `.venv/`, `uv.toml` or `UV_PYTHON` is refused with those named as a group, not singled out.
- No ceiling on the value, and no check that uv can install it. A bad one fails in `podman build`.
- On Vercel and E2B the VM's uv must download a `sandbox_python` the image lacks. Not tested here.
- The fact that `uv python install` adds no bare `python3` to `/usr/local/bin` is read from uv's help (`--default` is opt-in), not proven in a VM. The floor covers it; the engineer's proof below confirms it.
- A repo-chosen tool list for the image (`docs/open.md`'s P2 row), more than one Python per run, and the text guard, whose patches are frozen.
- The new test files are not added to `protected_files`.

## For the engineer

- **VM proof after the merge**, in a real OpenShell VM: in a scratch repo set `sandbox_python: "3.10"`, run `just openshell-setup`, and check that `uv run python --version` in the repo's environment in the VM says 3.10, that `command -v python3` there is still `/usr/bin/python3`, and that an agent's Bash call still goes through `sssf_refuse.py` (a refuse rule's command exits 126). Then pin `3.10` in `.python-version` and check `just openshell-setup` stops at its first `uv run` with the file named, before any certificate or `gateway.toml` is written.
- **The hub's own install** is protected and not part of this build: `adws/adw_modules/repo_settings.py`, `adws/adw_modules/sandbox_remote.py`, `adws/adw_modules/sandbox_openshell.py`, the root `justfile` / `sssf.just` (`openshell-setup`), and `adws/adw_sssf_config/repo.yaml` (the commented setting). Update them with the usual "Update the hub's own SSSF install" step after the merge. Until then the hub's runs behave as at the baseline, and its `openshell-setup` has the older-recipe limit above.
- **Optional:** add `.claude/skills/sssf/tests/test_sandbox_python.py` and `.claude/skills/sssf/tests/test_script_python.py` to `protected_files`, as the other guard tests are.
