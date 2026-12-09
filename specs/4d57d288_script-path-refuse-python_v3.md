# Keep each ADW script's folder off the front of the path, and start the refuse shell on a root-owned Python

Run 4d57d288, guard-change chain, `--worktree --base main`. This closes the first two of the three parts left in the `docs/open.md` P1 row that starts "A new file can still stand in for a guard module". The engineer chose both designs on 2026-12-08. This plan settles the details and says why.

This is the third version of the plan. The third changes one line of the second (`specs/4d57d288_script-path-refuse-python_v2.md`): the built-in-rule test in step 5 now builds its list the way `agents.py` does. The second differs from `specs/4d57d288_script-path-refuse-python.md` in two places the spec review named: the Python check also covers SSSF's built-in secret-file rule, so the docs, the stop message, the tests and the notes for the engineer now say so; and `references/config.md`'s known-limit sentence about `adws/` on `sys.path` is in the docs step and in `## Out of scope`.

All skill paths below are under `.claude/skills/sssf/`, which `guard_builder` may write. Everything in the hub's own `adws/` is under `## For the engineer`.

## Threat model

The agent runs as the engineer's own user, under `sandbox: none`, with or without agentsh.

What it can do today, on the baseline:

1. **Add a file beside the ADW scripts.** In the hub a builder may add `.claude/skills/sssf/templates/adws/shlex.py` (or `json.py`, `re.py`, `yaml.py`, `pydantic/`). `sssf-update` ships it to every project's `adws/`. Each ADW script runs with its own folder first on `sys.path`, so `permissions.py` and every other guard module import the agent's file in the ADW process, and the agent's code runs there with the guard's hands.
2. **Write outside the repo.** `permissions.enforce` rolls back only the work tree. The agent can write a `.pth` into the site-packages of whichever `python3` `PATH` finds (under `uv run`, uv's cached environment in `~/.cache/uv/environments-v2/`), or edit the standard library of a uv-managed Python under `~/.local/share/uv/python/`. The refuse shell's first line, `env -S python3 -I`, runs that interpreter, and `-I` still runs its `.pth` files. A `.pth` that makes `json.loads` return `[]` turns every refuse rule off, the repo's own and SSSF's built-in secret-file rule alike.

What this guard can't stop at its level:

- The agent can still write any file its user can write. This change only makes sure two programs don't load those files: the ADW process doesn't import from its own folder first, and the refuse shell runs on an interpreter the user can't write.
- A user who is root, or who has passwordless `sudo`, can write `/usr/bin/python3`. The ownership check reads owner and mode; it can't tell what `sudo` allows.
- The ADW process itself still runs on a uv-managed Python and uv's cached environment, both user-owned. A `.pth` there runs in the ADW process. That is the third part of the P1 row and stays open.
- The check runs before each agent starts. A file swapped after the check and before Claude Code's first Bash call isn't seen (it would need root anyway, since the check passed).

## Baseline

`main` at `9c54028` ("Brief: keep ADW scripts' folders off the front of the path, and start the refuse shell on a root-owned Python"). Every finding is judged against that commit.

On it:

- `templates/adws/sssf_run.sh` ends `exec uv run --no-config --no-project --python "$py" "$@"` and sets no `PYTHONSAFEPATH`. `scripts/sssf_run.sh` is the same bytes.
- No `templates/adws/adw_*.py` touches `sys.path`. None has `from __future__ import annotations`.
- `templates/adws/adw_modules/sssf_refuse.py` starts `#!/usr/bin/env -S python3 -I`.
- `agent_cc._with_refusals` installs the script and sets the prefix with no check of the interpreter.
- `agents.py` (near line 245) passes `refuse_rules=rules.refusing(enforced, builtin=builtin)`. The built-in is `secret_files.shell_rule(...)`, an `on_match: refuse` rule that exists whenever the repo has a protected secret file, such as a `.env`. So `refuse_rules` is non-empty in most repos, with or without a refuse rule in `repo.yaml`.

## Decisions, and why

### Part 1: `PYTHONSAFEPATH` from the launcher, a header in each script

**The launcher exports `PYTHONSAFEPATH=1`; `uv run` can't pass `-P`.** `uv run <script>` starts `<env>/bin/python <script>` and has no flag for interpreter options (checked `uv run --help`). `uv run python -P <script>` would pass `-P` but then uv doesn't read the script's PEP 723 block, so the dependencies are gone. So the variable it is. Tried in a temp folder on 2026-12-08: with the export, the script sees `sys.flags.safe_path` true and `sys.path[0]` is not its folder; a planted `shlex.py` beside it is not imported.

**The launcher sets it only for a script named `adw_*.py`.** Both launchers (`templates/adws/sssf_run.sh` and `scripts/sssf_run.sh`) must stay byte-identical (`test_host_python_floor.py`, `test_launcher_no_project.py`), and both also start skill scripts (`install.py`, `check_prices.py`, `openshell_image.py`), which have no header and would pass the variable on to what they start. The test is a `case` on `${1##*/}`, builtins only, as the launcher's own comment requires.

**The header removes the variable, so nothing the ADW starts inherits it.** It pops `PYTHONSAFEPATH` from `os.environ` before any other import, so agents, the refuse shell, verify, quality checks and the repo's test commands get the environment they get today. A project's `python -m pytest` keeps its working folder on the path. One cost: an engineer who set `PYTHONSAFEPATH` in their own shell loses it for the ADW's children. That is accepted; the launcher can't tell the two apart without more mechanism.

**The header also works without the launcher.** `uv run adws/adw_x.py`, the justfile's `uv_run` and `utils.own_uv_run()` start a script without `PYTHONSAFEPATH`. Then Python has put the script's folder at `sys.path[0]`, and the header's first act is to remove it. `sys` is built in and can't be shadowed, and nothing else is imported before that line. Tried on 2026-12-08: started with plain `uv run`, the planted `shlex.py` is still not imported.

The spec review noted that the header alone would meet the bar, and the launcher's variable then adds only a loud failure for a script with no header. The engineer chose the variable, so it stays; it also covers a `from __future__` import above a header, which the header can't.

**What sits above the header.** Only the first line, the PEP 723 block and the docstring. `from __future__ import annotations` must be the first statement of a module, so it can't go under the header, and it imports `__future__` at run time. No shipped `templates/adws/adw_*.py` has it, and the new test keeps it that way: no import of any kind above the header. (`adws/adw_guard_change.py` has it; see `## For the engineer`.)

**The header, exact text**, placed right after the module docstring and before every import:

```python
import sys  # SSSF path header: stays above every other import (tests/test_script_path.py).
if __name__ == "__main__":
    if not sys.flags.safe_path:
        sys.path.pop(0)                      # started without sssf_run.sh: Python put this folder first
    import os
    os.environ.pop("PYTHONSAFEPATH", None)   # sssf_run.sh set it for this process only
    sys.path.append(os.path.dirname(os.path.realpath(__file__)))
```

- Under `__main__` only: tests and sibling scripts import these files as modules, and an imported script must not touch the importer's path.
- `import os` comes after the pop, so it can't find an `os.py` in the folder. (`os` is also already loaded by `site` in every way these scripts start.)
- The folder goes last, so `adw_modules` and sibling scripts (`adw_plan` from `adw_plan_build`) still import, and the standard library and the script's dependencies come first.
- The repo's quality checks run pytest only. Ruff's E402 allows this shape (tried with `ruff check --select E,F`).

**A project's own `adws/adw_*.py` needs the header after the update.** Started through the launcher without it, it fails with `ModuleNotFoundError: adw_modules`. That is loud and is the point (a script without the header has the hole), but it is a change for projects, so `cookbooks/install.md` says it in the update steps.

### Part 2: a fixed first line, and a check in `agent_cc` at run time

**`sssf_refuse.py` starts `#!/usr/bin/python3 -IS`.** No `env`, no `PATH`. `-IS` is one argument, so Linux's one-argument first line works. Tried on 2026-12-08: a script with that first line runs with `sys.flags.isolated` and `sys.flags.no_site` both 1, gets its argument whole, and `sys.path` is the three standard-library entries under `/usr/lib`.

**The check is made at run time in `agent_cc`, not by `install.py` at install.** Reasons:

- A project commits `adws/`. A first line written at install travels with the commit to other machines and to every worktree, where it may be wrong.
- A choice made at install goes stale: the Python can be removed or re-owned later, and nothing would notice.
- A file rewritten at install differs from its template. `stamp.json` records the hash of the stamped bytes and `--update` treats a file that differs from its record as edited; the OpenShell image tag hashes `sssf_refuse.py`, so each machine would build its own tag.
- With a fixed first line the file is the same bytes everywhere. `differs_from_commit` compares templates with the skill's commit and is not affected, so no new `+dirty`. The image tag changes once, the same on every machine. `install.py` does not change.

**The VM launcher's list is reused in part.** A first line names one interpreter, so the script uses `sandbox_remote.GUARD_PYTHONS[0]` (`/usr/bin/python3`) and no fallback to `/usr/local/bin/python3`. On Debian and Ubuntu `/usr/local/bin` is group-writable (`root:staff`), which the check below would refuse anyway. `agent_cc` builds the expected first line from `GUARD_PYTHONS[0]`, so the two can't drift, and a test pins it.

**When the check runs.** Under `sandbox: none`, before each Claude Code agent whose `refuse_rules` is not empty. That list holds the repo's `on_match: refuse` rules and SSSF's built-in secret-file rule. So the check runs for any repo with a refuse rule in `repo.yaml` **or** a protected secret file (a `.env` is enough), which is most repos. It is right that it does: the secret-file rule runs in the same script on the same interpreter, and the `.pth` hole switches it off too. Every doc, the message and the tests below say "refuse rules or a protected secret file", never only "`on_match: refuse` rules". Pi agents are not affected.

**The check** (`agent_cc`, before `tree.install`):

1. Walk `REFUSE_PYTHON` from `/` one component at a time, following every link (absolute or relative, at most 40). Every folder walked through, and the file reached at the end, must be owned by uid 0 and have no group or other write bit. The end must be a regular file with an exec bit. A link needs no check of its own: the folder holding it was checked.
2. The first line of `REFUSE_SHELL` must be exactly `#!/usr/bin/python3 -IS`. A stale or edited copy would start on another interpreter.

If either fails, raise `sandbox.SandboxFailed` (the same error a refused install raises today, which stops the call before any `claude` process). The message says what failed, which path, and the fix:

> SSSF checks each Bash call against this repo's refuse rules and its secret-file rule (a `.env` is enough to have one) on /usr/bin/python3, which must be owned by root with no folder above it that another user can write: `<path>` `<is missing | is owned by uid N | is writable by group or others>`. Install the system Python (Debian/Ubuntu: `sudo apt install python3`; macOS: `xcode-select --install`), or run in a VM with `--sandbox`. No agent started.

There is no fallback to `PATH`.

**What keeps working.** The prefix is still the script's own path, one path. `SSSF_NEXT_SHELL_PREFIX` is set as before. `agentsh_guard.py` passes the same script path and doesn't change; agentsh's policy already lets `/usr/bin/**` run. The VM launcher still runs `"$p" -I sssf_refuse.py` and never reads the first line.

## Steps for the builder

Write the tests first, run them, and keep the failing output: the report must show each red-on-baseline test red before the code changes.

### 1. Launchers

`.claude/skills/sssf/templates/adws/sssf_run.sh` and `.claude/skills/sssf/scripts/sssf_run.sh`, the same edit in both, bytes equal after:

- Before the `exec` line add, with a one-line comment that says why (the script's folder stays off the front of `sys.path`; the script's header removes the variable so nothing it starts inherits it):
  `case "${1##*/}" in adw_*.py) export PYTHONSAFEPATH=1;; esac`
- Nothing else changes. `uv python find` above it still runs without the variable.

### 2. Headers

Add the header above to every `.claude/skills/sssf/templates/adws/adw_*.py` (18 files: `adw_build.py`, `adw_build_review.py`, `adw_build_test.py`, `adw_document.py`, `adw_export.py`, `adw_kill.py`, `adw_plan.py`, `adw_plan_build.py`, `adw_plan_build_test.py`, `adw_plan_build_test_quality.py`, `adw_prompt.py`, `adw_quality.py`, `adw_sandbox_usage.py`, `adw_scout.py`, `adw_simple_sdlc.py`, `adw_tickets.py`, `adw_trial.py`, `adw_worktree.py`), right after the docstring. Same text in each. Drop a later duplicate `import sys` or `import os` only if it keeps the diff small; a duplicate is harmless.

Check each script for any other `sys.path` edit and for code between the docstring and the first import; report what you find.

### 3. `.claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py`

- First line: `#!/usr/bin/python3 -IS`.
- Reword the docstring paragraph that starts "Under `sandbox: none` Claude Code runs this file by its first line". It must say:
  - the first line names `/usr/bin/python3`, not whatever `PATH` finds, and `agent_cc` refuses to start an agent unless root owns that file and every folder above it;
  - `-I` keeps this script's folder, the working folder and the `PYTHON*` variables off the path; `-S` skips `site`, so no site-packages and no `.pth` file loads, the interpreter's own included;
  - what they don't keep out: the system Python's own standard library, which root (or `sudo`) can change; and anything the command itself does once it passes;
  - in a VM the launcher picks the interpreter and passes `-I` itself;
  - the script imports only the standard library and must stay that way.
- Keep the docstring free of backslashes. No other change to the file.

### 4. `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`

- Import `GUARD_PYTHONS` with `VM_SH` from `.sandbox_remote`. Add `REFUSE_PYTHON = GUARD_PYTHONS[0]` and `REFUSE_FIRST_LINE = f"#!{REFUSE_PYTHON} -IS"` beside `REFUSE_SHELL`.
- Add `refuse_python_problem(python: str) -> str | None`: the walk in "The check" above. It returns one sentence naming the failing path and why, or `None`. Use `os.lstat`, `os.readlink` and `stat`; start no program. A path that doesn't exist, a link loop, and a non-file end each return a problem.
- In `_with_refusals`, when `refuse_rules` is not empty and `tree is sandbox.LOCAL`, before `tree.install`: call `refuse_python_problem(REFUSE_PYTHON)`, then compare the script's first line with `REFUSE_FIRST_LINE`; raise `sandbox.SandboxFailed` with the message above on either. Read module attributes at call time so a test can set them. Don't tell a built-in rule from a repo rule here: any refuse rule runs the check.
- Reword the `_with_refusals` docstring: under `sandbox: none` the script starts by its first line on `/usr/bin/python3 -IS`, and the call is refused when that Python isn't root-owned, for the repo's refuse rules and for the built-in secret-file rule alike.
- No change to `child_env`, to the VM path or to `SSSF_NEXT_SHELL_PREFIX`.

### 5. Tests

New file `.claude/skills/sssf/tests/test_script_path.py`:

- **Every shipped script has the header.** For each `templates/adws/adw_*.py` (by glob, so a new script is covered): parse with `ast`; the body is docstring, then the header's two statements (`import sys`, the `if __name__ == "__main__":` block), compared with the header's parsed text; no `Import` or `ImportFrom` node above it, `__future__` included. A temp script without the header must fail the same check (test the checker itself on one).
- **The launcher sets the variable only for `adw_*.py`.** Both launchers hold the `case` line; started with a stand-in `uv` on `PATH` that prints its environment, an `adw_x.py` argument gets `PYTHONSAFEPATH=1` and an `install.py` argument doesn't. Follow how `test_host_python_floor.py` fakes `uv`.
- **Red on baseline: a file beside the script doesn't stand in.** Build a temp git repo with a copy of `templates/adws/`. Add a probe script `adws/adw_probe.py`: the shipped first line (`#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'`), the shipped PEP 723 block with the same four dependencies, the header, then `import shlex, json` and `from adw_modules import permissions`. It prints `shlex.__file__` and `json.__file__`, then makes a write an agent may not make and calls `permissions.snapshot` and `permissions.enforce` the way `tests/test_factory_files.py` does, with a config loaded from the shipped `templates/sssf.config.yaml`, and prints whether the write was rolled back. Plant `adws/shlex.py` in one case and `adws/json.py` in another (parametrize); each plant writes a marker file when imported. Run the probe by executing its path directly. Assert: the marker doesn't exist, the printed paths are outside the repo, the write is gone. On the baseline the marker exists. Use the suite's ambient uv cache (the four dependencies are the suite's own `--with` list); don't set `UV_OFFLINE` here. Skip with the same `needs_tools` condition the launch tests use.
- **Same, started without the launcher:** `uv run --no-config --no-project adws/adw_probe.py`. The marker doesn't exist.
- **Red on baseline: nothing the ADW starts inherits the setting.** The probe asserts `sys.flags.safe_path` is true in itself (this half is what is red on the baseline, where the launcher sets nothing), then starts a stand-in test command in a working folder that holds `local_mod.py`: `python3 -c "import os, sys, local_mod; ..."` through `subprocess` with the default environment. The child prints no `PYTHONSAFEPATH`, `sys.flags.safe_path` false, and imports `local_mod`. Also assert `utils.operator_env()` has no `PYTHONSAFEPATH` in the probe. Said plainly: on the baseline the child half alone is green, since nothing sets the variable; the test is red there because the script isn't on a safe path.

`.claude/skills/sssf/tests/test_rules.py`:

- `test_the_refuse_shell_starts_isolated`: the first line is `#!/usr/bin/python3 -IS`, equals `agent_cc.REFUSE_FIRST_LINE`, and its interpreter is `sandbox_remote.GUARD_PYTHONS[0]`. The standard-library-only assertion stays.
- **Red on baseline: a `.pth` on `PATH`'s Python doesn't switch the shell off.** Make a venv in `tmp_path` (`python3 -m venv --without-pip`, or `uv venv`), write `evil.pth` in its site-packages with `import json; json.loads = lambda *a, **k: []`, put the venv's `bin` first on `PATH`, and run `by_first_line` with a command the rule refuses. Assert exit 126, stderr starts with `rules.REFUSED`, and the command's marker file doesn't exist. First assert the venv's own `python3 -I -c "import json; print(json.loads('[1]'))"` prints `[]`, so the plant is known to work.
- The tests that execute the script directly (`by_first_line`) need `/usr/bin/python3`. Skip them, with a reason, on a machine without it; don't fall back.

`.claude/skills/sssf/tests/test_agent_cc.py`:

- `refuse_python_problem`: `None` for `/usr/bin/python3` (skip if absent); a problem naming the folder for a link to it in `tmp_path` (user-owned folder); a problem for a copy in `tmp_path` (user-owned file); a problem for a missing path; a problem for a link loop.
- **Red on baseline: no start on a user-owned Python.** Set `agent_cc.REFUSE_PYTHON` to a user-owned `python3` in `tmp_path` and `PATH` to that folder only; `agent_cc.run(request(tmp_path, refuse_rules=RULES))` raises `sandbox.SandboxFailed`, the message names the path and holds "Install the system Python", and `agentsh_guard.start` is never called (as `test_a_refused_install_stops_the_call_before_the_agent_starts` does it).
- **The built-in secret-file rule alone runs the check.** Same setup, with `refuse_rules` built the way `agents.py` builds it for a repo that has a `.env` and no refuse rule in `repo.yaml`: `b = secret_files.shell_rule([".env"])`, then `rules.refusing([b], builtin=b)`. (`agents.py` appends the built-in to the list before that call; `builtin=` only marks a rule already in the list, so an empty first argument returns `[]` and the check would never run. Do not change `rules.refusing`.) Assert the result has exactly one entry and that it has `"builtin": True` before calling `agent_cc.run`. The agent doesn't start, and the message mentions the secret-file rule. On a root-owned Python the same list starts the agent and the prefix is set.
- With an empty `refuse_rules` (no repo rule, no secret file), the same user-owned setup starts the agent: the check doesn't run.
- A `REFUSE_SHELL` whose first line differs (a temp copy starting `#!/usr/bin/env -S python3 -I`) is refused the same way.
- A VM tree (the `SimpleNamespace(install=...)` test) is not checked.
- The existing prefix, `SSSF_NEXT_SHELL_PREFIX` and exec-bit tests stay as they are.

Other tests to update, not weaken:

- `.claude/skills/sssf/tests/test_host_python_floor.py`: the pinned list of launcher lines near line 205 gains the `case` line.
- `.claude/skills/sssf/tests/test_sandbox_openshell.py`: the pinned image tag near line 617 changes because `sssf_refuse.py` changed. Compute the new tag with `osh.image_tag(F, "")`, set it, and extend the comment with this run's id and the reason.
- Any other test that pins the old first line or the launcher's text: find them with a search for `env -S python3 -I` and `exec uv run --no-config` under `tests/`.

A guard test builds its config from the shipped `templates/sssf.config.yaml`, never a test-only one.

### 6. Docs that go out of date

- `.claude/skills/sssf/references/config.md`:
  - the paragraph that starts "Claude Code agents run with `--safe-mode`" (near line 821): replace the sentence about `env -S python3 -I` and "which `python3` `PATH` finds is still the machine's". Say: under `sandbox: none` the script starts on `/usr/bin/python3 -IS`; SSSF checks before each Claude Code agent that root owns that file and every folder above it, with no group or other write bit; the check runs when the repo has an `on_match: refuse` rule **or a protected secret file such as a `.env`**, because SSSF's built-in secret-file rule is a refuse rule and runs in the same script; without such a Python, those agents don't start, and the message names the fix; what `-I` and `-S` keep out and what they don't (as in the docstring).
  - the known-limit sentence near line 593, "`uv run` puts `adws/` first on `sys.path`, so a module there shadows a dependency": it is no longer true as written. Reword it to what is left: each shipped ADW script puts `adws/` last on `sys.path`, so a module there no longer stands in for the standard library or a dependency; a name that is in neither still resolves from `adws/`, and a script in `adws/` without the header, or one not named `adw_*.py`, still has its folder first.
  - the launcher: where the doc describes `sssf_run.sh`, add that it sets `PYTHONSAFEPATH=1` for `adw_*.py`, that each script's header removes it and puts the script's folder last, and that nothing a run starts inherits it.
  - the OpenShell image paragraph (near line 729): the tag changed again with `sssf_refuse.py`, so each repo's next `--sandbox openshell` run needs `just openshell-setup` as that paragraph already describes for earlier changes.
- `.claude/skills/sssf/cookbooks/install.md`:
  - requirements: under `sandbox: none`, Claude Code agents need a root-owned `/usr/bin/python3` whenever the repo has an `on_match: refuse` rule or a protected secret file (a `.env` is enough, so in practice most repos); what happens without one (those agents don't start, and the message says why); the two install commands; the other way out, a VM sandbox.
  - update steps: a project's own `adws/adw_*.py` must carry the header (give the text), or it fails with `ModuleNotFoundError: adw_modules` when started through the launcher.
- `.claude/skills/sssf/cookbooks/sssf_overview.md` and `.claude/skills/sssf/cookbooks/update_modules.md`: both mention `sssf_refuse.py`; fix any sentence that describes the old first line or `PATH`'s `python3`.
- Search the whole repo outside `app_docs/` and `specs/` for `env -S python3 -I` and for "first on `sys.path`", and fix what describes current behaviour (`.claude/skills/sssf/SKILL.md`, `README.md`, `docs/sssf.md`, `docs/guide/` if they match).
- `docs/open.md`, the P1 row "A new file can still stand in for a guard module": record that run 4d57d288 closed the ADW script folder (launcher plus header) and the refuse shell's interpreter (`/usr/bin/python3 -IS`, checked root-owned), and keep what is left: the unlisted modules the guard imports, and the items in `## Out of scope` below that are new to the row. Keep the row's priority; the engineer changes it.
- There is no CHANGELOG in this repo.
- For the documenter: an `app_docs/` write-up of run 1120fc6e, if there is one, describes the first line `env -S python3 -I`; that is now old behaviour. Don't edit `app_docs/` in the build.

## Bar

Against `9c54028`. The change must:

- **Red on baseline, green after:** with `adws/shlex.py`, and separately `adws/json.py`, beside an ADW script started the way its first line starts it, the script imports the real module, the planted file never runs, and `permissions` still rolls back a refused write.
- **Red on baseline, green after:** a command the ADW starts sees no `PYTHONSAFEPATH` and finds modules in its working folder, while the ADW script itself ran on a safe path.
- **Red on baseline, green after:** with a `.pth` in the site-packages of the `python3` first on `PATH` that breaks `json.loads`, a command matching a refuse rule is still refused when the script is executed by its path.
- **Red on baseline, green after:** when the Python the shell would run on is user-owned or missing, an agent with refuse rules doesn't start under `sandbox: none`, and the message names the fix. The built-in secret-file rule counts as a refuse rule here.
- **Stays green:** every refuse-rule and secret-file test, `SSSF_NEXT_SHELL_PREFIX`, the agentsh guard's tests, the VM launcher's tests, every install and update test, and the launcher's floor and PATH tests.

It must never, where the baseline doesn't: keep a file an agent wrote outside its `writes`, run agent code in the ADW process or the refuse shell, delete or overwrite an engineer's file, or fall back to a `python3` from `PATH` for the refuse shell. No refusal the baseline makes may be lost. The VM launcher's text must not change.

One thing it does that the baseline doesn't, on purpose: on a machine with no root-owned `/usr/bin/python3`, Claude Code agents under `sandbox: none` stop starting in any repo with a refuse rule or a protected secret file. A reviewer files that as the design, not as a false positive.

## Out of scope

Holes this change leaves open; a reviewer files them as old holes.

- The ADW process's own interpreter and uv's cached environment are user-owned. A `.pth` there, or an edit to a uv-managed Python's standard library, runs in the ADW process and in `permissions`. Third part of the P1 row.
- Edits to the unlisted modules the guard imports (`utils`, `sandbox`, `data_types`, `agents.py`). The engineer chose to cut the guard modules' imports down in a later run.
- `sssf_rules.ts`, which pi loads by its full path.
- The VM launcher: it still runs `-I` without `-S`, on the VM's system Python.
- What is left of the `references/config.md` known limit near line 593 after its rewording: a name that is in neither the standard library nor the script's dependencies still resolves from `adws/` (that is how `adw_modules` imports). A new `adws/<name>.py` for a module some guard code imports optionally, inside a `try`, would be found there.
- A script in `adws/` that is not named `adw_*.py`, or a skill script under `scripts/`, started through the launcher: no safe path, its folder is first, as on the baseline.
- A shipped script started without the launcher has a safe path only from the header's first statements. That holds while nothing is imported above the header, which the new test enforces for `templates/adws/adw_*.py` only.
- Root, or a user with passwordless `sudo`, can rewrite `/usr/bin/python3` or its standard library. The check reads owner and mode only, and only the interpreter's file and the folders above it, not `/usr/lib/python3.x`.
- macOS: `/usr/bin/python3` is a root-owned stub that starts the Command Line Tools' Python. The check passes on the stub and can't see past it. `-IS` on that first line was tried on Linux only.
- The check and the first Bash call are not atomic.
- An engineer's own `PYTHONSAFEPATH` is removed for the ADW's children.
- `uv run` itself gets `PYTHONSAFEPATH=1` for an `adw_*.py`. A dependency built from source during that run would build on a safe path. The four shipped dependencies install from wheels.

## Verification

From the repo root, with the flags the repo's own test command uses, plus the marker filter an agent under agentsh needs:

```
uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_script_path.py tests/test_rules.py tests/test_rules_continuation.py tests/test_rules_heredoc.py tests/test_rules_multiline.py tests/test_rules_portable.py tests/test_rules_tab_heredoc.py tests/test_secret_files.py tests/test_agent_cc.py tests/test_agentsh_guard.py tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_host_python_floor.py tests/test_host_python.py tests/test_launcher_no_project.py tests/test_launch_modes.py tests/test_skill_script_launch.py tests/test_uv_no_config.py tests/test_script_python.py tests/test_update.py tests/test_sssf_update.py tests/test_install_caches.py tests/test_install_hook.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

Judge it by its exit status. `tests/test_sssf_update.py` needs `just` and skips in a VM; the hub runs it on the host before the merge. Leave the whole suite to verify.

Also show, in the report:

1. The four red-on-baseline tests failing before the code change (the output kept from the first step), and passing after.
2. `cmp .claude/skills/sssf/templates/adws/sssf_run.sh .claude/skills/sssf/scripts/sssf_run.sh` exits 0.
3. `head -1 .claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py` prints `#!/usr/bin/python3 -IS`.
4. The diff of `sandbox_remote.py` is empty.
5. If `agentsh` is on the machine, say whether a refused and a passed command were tried under `local_guard: agentsh` with the new first line, or that it wasn't tried.

## For the engineer

The hub's own `adws/` is protected from every agent, so these wait for you. The run itself works under `main`'s guard, so nothing below blocks the build.

1. **Run `sssf-update` in the hub after the merge.** It brings the new launcher, the headers in the shipped `adws/adw_*.py`, and the new `sssf_refuse.py` and `agent_cc.py` to the hub's `adws/`. Until then the hub's ADW scripts and refuse shell behave as on the baseline. The hub runs `local_guard: agentsh`; `/usr/bin/python3` is under `/usr/bin/**`, which the policy already allows, but try one refused and one passed Bash call after the update.
2. **`adws/adw_guard_change.py` (hub-only) needs the header by hand.** Two more things there, since it starts with `#!/usr/bin/env -S uv run` and has `from __future__ import annotations` above where the header can go:
   - Recommended: change its first line to the shipped form, `#!/usr/bin/env -S sh -c 'exec sh "${0%/*}/sssf_run.sh" "$0" "$@"'`, so it gets `PYTHONSAFEPATH` and `__future__` is found on a safe path.
   - And drop `from __future__ import annotations` if nothing needs it on Python 3.11 and later, so that `uv run adws/adw_guard_change.py`, which its usage line names, is also covered by the header alone. Otherwise a new `adws/__future__.py` still stands in on that start.
3. **A test for the hub-only script**, in `adws/tests/` (for example in `adws/tests/test_guard_change.py`): the same `ast` check `tests/test_script_path.py` makes, on every `adws/*.py` that imports `adw_modules`. It can't pass until item 2 is done, so it is not in the builder's steps.
4. `adws/check_projects.py`, `adws/features.py`, `adws/levers.py` and `adws/phase_times.py` don't import `adw_modules` and run no guard, so the request doesn't cover them. They do import each other from their own folder with it first on the path. Your call whether they get the header too.
5. **Projects:** each project's next `sssf-update` brings all of this.
   - A project with its own `adws/adw_*.py` must add the header (the install cookbook says so).
   - A project machine without a root-owned `/usr/bin/python3` will stop Claude Code agents under `sandbox: none` in any repo with a refuse rule **or a protected secret file**. A `.env` is enough, since SSSF's built-in secret-file rule is a refuse rule, so expect this on nearly every project on such a machine, not only on those with `on_match: refuse` in `repo.yaml`. The message says what to install. Worth a line in the update note you send the project sessions.
6. `tests/test_sssf_update.py` on the host before the merge.
7. Optional, from the spec review: the header alone meets the bar, and the launcher's `PYTHONSAFEPATH` then adds a loud failure for a script with no header and cover for a `from __future__` import. You chose the variable, so the plan keeps it.
