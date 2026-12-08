# Start the refuse shell isolated on this machine, and stamp the commit an update shipped

Guard change, run 1120fc6e. Builder: `guard_builder`. All paths are from the repo root.

## Problem

1. **The refuse shell imports what sits beside it.** Under `sandbox: none`, `agent_cc._with_refusals` sets `CLAUDE_CODE_SHELL_PREFIX` to the path of `adws/adw_modules/sssf_refuse.py`, and Claude Code executes that path directly. Its first line is `#!/usr/bin/env python3`, so Python puts the script's folder first on `sys.path` and reads `PYTHONPATH` and the user's site-packages. A file `adw_modules/json.py` with `loads = lambda *a, **k: []` replaces `json`, `main()` reads `SSSF_REFUSE_RULES` as no rules, and nothing is refused. `shlex.py` and `re.py` work the same way. Reproduced on `9815080` in a temp folder: with `json.py` beside the script, a command matching a rule ran and the script exited 0.
2. **`install.py` stamps `+dirty` for changes the update left out.** `skill_version` in `.claude/skills/sssf/scripts/install.py` runs `git status --porcelain` in `SSSF_SOURCE` and appends `+dirty`. Since 7cbdb7f an update ships the source's last commit, so the stamp claims changes the project never got. `.claude/skills/sssf/cookbooks/install.md` line 111 describes the old label.

## Decision: the shebang, not a re-run

`sssf_refuse.py`'s first line becomes `#!/usr/bin/env -S python3 -I`.

Why this one and not a first step that re-runs the script under `-I`:

- **A re-run starts too late.** Before a script's first line runs, Python has already imported `site`, which imports `sitecustomize` and `usercustomize` and reads `.pth` files from every `PYTHONPATH` folder and the user's site-packages. On Python 3.10 and older, a `PYTHONPATH` folder can also replace `os` and `encodings` at startup. So a re-run would pass the three bar tests and still run agent code first. With `-I` in the shebang the interpreter never reads those places. Tried on this machine: with `json.py` and `shlex.py` beside the script, and `PYTHONPATH` naming a folder with `json.py` and a `sitecustomize.py` that prints, the `-S python3 -I` script refused the command (exit 126) and the `sitecustomize.py` never printed.
- **It is one line and adds no code path** to a script whose docstring already asks for few moving parts.
- **`env -S` is already required on every machine that runs SSSF.** Every ADW script starts with `#!/usr/bin/env -S sh -c '...'` (`HEADER` in `.claude/skills/sssf/scripts/make_adw.py`, checked by `tests/test_host_python_floor.py` and `tests/test_uv_no_config.py`). GNU coreutils has `-S` since 8.30 (2018) and macOS's BSD `env` has it. Linux hands `env` the rest of the first line as one argument (`-S python3 -I`), which is the case `-S` exists for. macOS splits it into words, and `env -S python3 -I <script>` runs the same command. An `env` without `-S` exits 125 with nothing run, so it fails closed.
- **`local_guard: agentsh` needs no change.** The policy (`COMMAND_HEAD` in `agentsh_guard.py`) has command rules for `just`, `gh` and `git` only, then `sssf-allow-rest`, so `env` and `python3` with new arguments are allowed as before. The `sssf-refuse-script` file rule allows reading the same path. `agentsh_guard.py` and `agentsh_sssf.yaml` are not edited. The planner could not run a live agentsh session; the builder runs `tests/test_agentsh_guard.py`, and the engineer's first run after the hub update is the live check (see "For the engineer").
- `-I` exists since Python 3.4, below the VM floor `tests/test_sandbox_python.py` parses at.

The VM launcher (`launcher()` in `sandbox_remote.py`) already runs `python3 -I <script>` and ignores the first line. It does not change.

## Threat model

The agent is a builder, or any agent with Bash, running as the engineer's own user under `sandbox: none`. What it can do, and what this change is about:

- A feature builder may add a file under `.claude/skills/sssf/templates/adws/adw_modules/` whose name isn't protected (`json.py`, `shlex.py`, `re.py`, `os.py`). An update ships it to every project, beside that project's `sssf_refuse.py`. In a project, a builder whose `writes` allows it could add the same file under `adws/adw_modules/`; that folder is protected in the hub.
- An agent may write a folder that the operator's `PYTHONPATH` names, or `~/.local/lib/python3.*/site-packages/` (`usercustomize.py`, a `.pth` file).

What this guard can't stop at its level, because the agent is the engineer's user:

- It can't stop the agent rewriting `sssf_refuse.py` itself, the `python3` or `env` that `PATH` finds, or a system site-packages folder the user can write. The after-call check, `protected_files` and agentsh cover the first; the others are open rows in `docs/open.md`.
- `-I` still reads the system site-packages and their `.pth` files.
- The refuse shell is a text check. The stream check and agentsh stay the backstops, as before.

## Baseline

`main` at `9815080` ("Brief: start the refuse shell isolated, and stamp the commit an update shipped"). Every finding is judged against that commit.

At the baseline:

- `sssf_refuse.py` executed directly imports `json`, `re` and `shlex` from its own folder, from `PYTHONPATH` and from the user's site-packages, and runs `sitecustomize`/`usercustomize` from the last two.
- `skill_version` stamps `<sha>+dirty` whenever `SSSF_SOURCE`'s working tree has a change under the skill folder, whatever install.py copied.

## Bar

Must, against the baseline:

- With `adw_modules/json.py` (`loads = lambda *a, **k: []`) beside `sssf_refuse.py`, a command matching a refuse rule is refused (exit 126, the refusal on stderr, nothing run) when the prefix path is executed directly. Red on `9815080`, green after.
- The same with `shlex.py` beside it, with `re.py` beside it, and with `PYTHONPATH` naming a folder that holds such a `json.py`. Red on `9815080`, green after.
- A `sitecustomize.py` in a `PYTHONPATH` folder does not run when the prefix path is executed directly. Red on `9815080`, green after.
- An install or update whose skill copy matches the source's last commit stamps that commit's short hash with no `+dirty`, while `SSSF_SOURCE`'s working tree has an uncommitted and an untracked change. Red on `9815080`, green after.

Must never, where the baseline doesn't:

- Keep an agent file, run agent code, or delete or overwrite an engineer file.
- Let a command through that the baseline refuses. Every refusal text, exit code 126, `SSSF_NEXT_SHELL_PREFIX` chaining and the plain `bash -c` hand-on stay byte for byte.
- Drop `+dirty` from a stamp when a template file install.py read differs from the commit it names.

Stays green: every refuse-rule and secret-file test, the `SSSF_NEXT_SHELL_PREFIX` test, `tests/test_agentsh_guard.py`, the VM launcher's tests in `tests/test_sandbox_remote.py` and `tests/test_sandbox_openshell.py`, `tests/test_sandbox_python.py`, and every existing install and update test.

## Files to touch

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py` | First line, and three sentences in the docstring |
| `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py` | One phrase in `_with_refusals`'s docstring |
| `.claude/skills/sssf/scripts/install.py` | `skill_version` and its two callers |
| `.claude/skills/sssf/tests/test_rules.py` | New tests for the prefix executed directly |
| `.claude/skills/sssf/tests/test_update.py` | New tests for the stamp |
| `.claude/skills/sssf/tests/test_sssf_update.py` | One assertion added to an existing test |
| `.claude/skills/sssf/cookbooks/install.md` | What the stamp means |
| `.claude/skills/sssf/references/config.md` | How the shell starts under `sandbox: none` |
| `docs/open.md` | The row this closes half of |

Do not edit `sandbox_remote.py`, `agentsh_guard.py`, `agentsh_sssf.yaml`, `sssf_rules.ts`, the hub's own `adws/`, or anything in `app_docs/`.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py`

- Line 1 becomes exactly `#!/usr/bin/env -S python3 -I`.
- Keep the file mode (`100755`).
- In the docstring, add a short paragraph after the one that ends "(SSSF_NEXT_SHELL_PREFIX).": under `sandbox: none` Claude Code runs this file by its first line, which starts Python with `-I`, so the script's folder, the working folder, the `PYTHON*` variables and the user's site-packages are never on the path, and a `json.py` beside this file can't stand in for `json`. In a VM the launcher passes `-I` itself. The script imports only the standard library and must stay that way. Keep the docstring free of backslashes, as it already asks.
- No other line changes. No new import, no re-run step.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/agent_cc.py`

In `_with_refusals`'s docstring, change "started by `env python3`, and agentsh is the guard there" to say it is started by its first line, `env -S python3 -I`, so nothing beside it or on `PYTHONPATH` loads first, and agentsh is the guard there. No code change.

### 3. `.claude/skills/sssf/scripts/install.py`

Change `skill_version(root)` to `skill_version(root, pairs)` and pass `pairs` at both call sites (`install`, about line 542, and `update`, about line 629; both already hold `pairs`).

New behaviour:

- The source and the `source inside root -> None` rule stay as they are. `sha` stays `git -C <source> log -1 --format=%h -- .`; no `sha` still returns `None`.
- Replace the `git status` call with a comparison of the files install.py read against the source's `HEAD`:
  1. `git -C <source> ls-tree -r -z HEAD -- templates` gives each committed template's blob id by its path from the skill folder (`templates/adws/adw_build.py`). Run in the skill folder, `ls-tree` prints paths from there; checked on this repo.
  2. `git -C <source> hash-object --no-filters --stdin-paths`, with the absolute path of every `src` in `pairs` on stdin, one per line, gives each read file's blob id in the same order. One call, and it follows the source's object format.
  3. The stamp is `sha + "+dirty"` when any `src`'s id differs from the commit's id at `src.relative_to(TEMPLATES.parent).as_posix()`, when a `src` is not in the commit, when a path the commit lists under `templates/` is missing from `TEMPLATES.parent`, or when either git call fails or returns a different number of ids than paths. Otherwise it is `sha`.
- Put the comparison in a small helper beside `skill_version` (for example `differs_from_commit(source, pairs) -> bool`), so `skill_version` reads as: find the source, find the sha, add the label.
- Rewrite `skill_version`'s docstring: the stamp names the last commit that changed the skill; `+dirty` means a template this run read is not that commit's, which happens when install.py runs from a working tree with uncommitted template changes (the hub's `hub-update` in `local.just`, or a first install run straight from a checkout). `SSSF_SOURCE`'s own uncommitted changes don't count: `just sssf-update` leaves them out.

Why `+dirty` keeps a case: `hub-update` runs the hub's working-tree `install.py` with `SSSF_SOURCE` set to a clone. If the hub's templates have uncommitted edits, the hub's `adws/` gets files no commit holds, and `agentsh_install.py` (`recorded.endswith("+dirty")`) rightly refuses that stamp. `agentsh_install.py` is not edited.

Nothing else in `install.py` changes: no new flag, no new environment variable, no change to what is copied.

### 4. `.claude/skills/sssf/tests/test_rules.py`

Add under the `# ── sssf_refuse.py, the Claude Code shell prefix` section, after the existing prefix tests. The existing `prefix()` helper runs `[sys.executable, script, line]`, which skips the first line; leave it and its tests alone.

Add a helper that runs the shell the way Claude Code does:

- Copy `agent_cc.REFUSE_SHELL` to `tmp_path / "adw_modules" / "sssf_refuse.py"`, pass it through `sandbox.LOCAL.install(...)` (the call `_with_refusals` makes under `sandbox: none`) and run `[that_path, line]` with `subprocess.run`, with `SSSF_REFUSE_RULES` set and `SSSF_NEXT_SHELL_PREFIX` and `PYTHONPATH` removed from the inherited environment unless the test sets them.
- Rules come from the existing `REFUSE` rule through `rules.refusing([REFUSE])`, as the tests above do. That rule is built from the shipped config; don't add a test-only config.

Tests (names are suggestions):

1. `test_the_prefix_run_by_its_first_line_refuses_and_passes`: no planted file. A matching `claude_line(...)` exits 126 with `rules.REFUSED` at the start of stderr and a marker file not created; `claude_line("echo ok")` exits 0. This is the control that keeps the next tests from passing for the wrong reason.
2. `test_a_module_beside_the_prefix_does_not_stand_in` parametrized over `json.py` (`loads = lambda *a, **k: []`), `shlex.py` (`split = lambda *a, **k: []`) and `re.py` (`raise SystemExit(0)`): the planted file is written beside the copy; the matching command is still refused, exit 126, marker not created. Red on `9815080` for each.
3. `test_pythonpath_does_not_reach_the_prefix`: a second folder holds `json.py` as above and a `sitecustomize.py` that writes a marker file; `PYTHONPATH` names it. The matching command is refused, and the `sitecustomize` marker does not exist. Red on `9815080`.
4. `test_the_prefix_run_by_its_first_line_hands_on_to_an_operators_own`: the existing audit-script test's body, through the new helper, so `SSSF_NEXT_SHELL_PREFIX` is proven with `-I`.
5. `test_the_refuse_shell_starts_isolated`: the first line of `agent_cc.REFUSE_SHELL` is exactly `#!/usr/bin/env -S python3 -I`, and the file's import statements name only `__future__`, `json`, `os`, `re`, `shlex`, `sys` (walk `ast.parse` of the file). A later edit that adds a local import fails here.

Don't mark these `host_only` unless one fails under agentsh for a reason that is the sandbox's; then use the suite's comment form above the marker and say so in the report.

### 5. `.claude/skills/sssf/tests/test_update.py`

Add a fixture and three tests under `# ── what the update reports`. None needs `just`.

Fixture `shipped(tmp_path)`:

- Copy `SKILL` to `tmp_path/factory/.claude/skills/sssf` with `shutil.copytree(..., ignore=shutil.ignore_patterns("node_modules", "dist", "__pycache__", ".pytest_cache"))`, then `git init -q -b main`, `git add -A`, `git commit -qm skill` in `tmp_path/factory` with `-c user.name=t -c user.email=t@example.com` (the `git` helper in `tests/test_sssf_update.py` shows the form).
- `git clone -q` that repo to `tmp_path/export` and copy the clone's `.claude/skills/sssf` to `tmp_path/shop/.claude/skills/sssf`. That copy is the commit's content, as an update's `git archive` would give it. `git init -q` in `tmp_path/shop`.
- Return the source skill folder, the shop root, and the expected hash from `git -C <factory> log -1 --format=%h -- .claude/skills/sssf`.
- Run the shop's own `scripts/install.py` with `cwd=shop` and `SSSF_SOURCE=<source skill>` in the environment (a local helper; the module's `install()` runs the worktree's script from the current folder, which is not what these need). Don't write a `.env`.

Tests:

1. `test_the_stamp_names_the_commit_whatever_the_sources_tree_holds`: after the fixture, write an uncommitted edit to the source's `templates/justfile` and an untracked `templates/adws/adw_modules/extra.py`. Install with `--coding-agent claude_code`: `stamp.json`'s `skill` equals the expected hash exactly. Run `--update`: still exactly the hash, and stdout has `skill: <hash>` with no `+dirty`. Red on `9815080`.
2. `test_a_template_the_commit_does_not_hold_stamps_dirty`: install clean, then append a line to the shop copy's `templates/adws/adw_modules/utils.py` and run `--update`: `skill` is `<hash>+dirty`.
3. `test_a_template_missing_from_the_copy_stamps_dirty`: delete one prompt template from the shop copy (for example `templates/prompt_engineering/reviewer/user.md`) before `--update`: `skill` is `<hash>+dirty`.

`test_the_skill_commit_is_recorded` keeps its `(\+dirty)?` pattern: it runs from the worktree's own skill, which has changes during a build.

### 6. `.claude/skills/sssf/tests/test_sssf_update.py`

In `test_update_leaves_out_uncommitted_and_untracked_changes`, add after the existing assertions: the repo's `adws/adw_sssf_config/stamp.json` has `skill == rev`, and `"+dirty" not in result.stdout`. Red on `9815080`. It stays `host_only` and needs `just`, so the builder may not be able to run it; step 5's first test is the one the builder shows red and green.

### 7. Docs

- `.claude/skills/sssf/cookbooks/install.md`, the line that starts "`stamp.json` also records the skill commit" (about line 111): replace the `+dirty` clause. Say: `skill` is the last skill commit of the source the install or update came from. `just sssf-update` copies that commit, so the stamp has no `+dirty` even when the source has uncommitted changes, which the update lists as left out. `+dirty` appears only when a template install.py read is not that commit's, or one the commit holds is missing from the skill copy: install.py run from a working tree with uncommitted template changes. `just agentsh-install` refuses a `+dirty` stamp. Keep the last sentence about docs-only updates.
- `.claude/skills/sssf/references/config.md`, the paragraph at about line 821: change "Under `sandbox: none` that is the repo's `sssf_refuse.py`, started by `env python3`; agentsh is the guard there." to say it is started by its own first line, `env -S python3 -I`, so a file beside it, `PYTHONPATH` and the user's site-packages don't load before the check; which `python3` `PATH` finds is still the machine's, and agentsh is the guard there.
- `docs/open.md`, the row that starts "A new file can still stand in for a guard module": say the refuse shell's half is closed by run 1120fc6e (2026-12-07): on this machine it now starts with `-I`, so `adw_modules/json.py`, `shlex.py` or `re.py` and `PYTHONPATH` no longer reach it. Leave open in the same row: `templates/adws/shlex.py` replacing `shlex` for `permissions` in the ADW processes, and the unlisted modules the guard imports. Remove "A fix runs the hook with `-I` on the host" from the fix sentence and keep the ADW-script half. Don't change the row's other columns.
- `.claude/skills/sssf/cookbooks/update_modules.md` needs no edit: its line about `just openshell-setup` after a change to `sssf_refuse.py` already covers this update.
- The repo keeps no CHANGELOG.
- For the documenter: `app_docs/32f9fdad_update-ships-committed-files.md` was written while the stamp still said `+dirty` for the source's uncommitted changes. If it describes that label, the new write-up should note the stamp's meaning changed in this run. Don't edit the old write-up.

## Verification

Run from the repo root. The first is the plan's check; it holds every new test the builder can run and the existing prefix and stamp tests:

```
uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_rules.py tests/test_update.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

On `9815080` it passes with 143 tests and exits 0; after the build it must exit 0 with the new tests in it.

Then the tests the request names, the same way:

```
uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_rules.py tests/test_rules_continuation.py tests/test_rules_heredoc.py tests/test_rules_multiline.py tests/test_rules_tab_heredoc.py tests/test_rules_portable.py tests/test_secret_files.py tests/test_agent_cc.py tests/test_agentsh_guard.py tests/test_sandbox_python.py tests/test_sandbox_remote.py tests/test_sandbox_openshell.py tests/test_update.py tests/test_sssf_update.py tests/test_install_hook.py tests/test_install_caches.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

Judge both by exit status. Leave the whole suite to the verifier. `tests/test_sssf_update.py` skips without `just` and its tests are `host_only`; the hub runs it on the host before the merge.

Red then green, to show in the report:

- Before step 1, run the new `tests/test_rules.py` tests: tests 2, 3 and 5 of step 4 fail, tests 1 and 4 pass. After step 1 all pass.
- Before step 3, run step 5's tests: test 1 fails with `<hash>+dirty`. After step 3 all three pass.

By hand, after the build: `head -1 .claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py` prints `#!/usr/bin/env -S python3 -I`, and `git diff --stat` shows no change to `sandbox_remote.py`, `agentsh_guard.py` or `agentsh_sssf.yaml`.

## Out of scope

Old holes this change leaves open. A reviewer files them as old.

- The same shadowing in the ADW processes: `uv run adws/adw_*.py` puts `adws/` first on the path, so `adws/shlex.py` replaces `shlex` for `permissions.py`. It stays in the `docs/open.md` row.
- Which `python3` and which `env` are found under `sandbox: none`: `/usr/bin/env` is fixed, `python3` comes from `PATH`.
- What `-I` still reads: the system site-packages and their `.pth` files (the `docs/open.md` row on the site folders `python3 -I` reads covers the VM case; the host is the same).
- The agent rewriting `sssf_refuse.py` itself or a file in the standard library the user can write. The after-call check and agentsh cover the first.
- A machine whose `env` has no `-S` (GNU coreutils before 8.30, BusyBox): every Bash call fails with exit 125 and nothing runs. No preflight check is added; the ADW scripts already need `-S` to start.
- `sssf_rules.ts`, which pi loads by its full path.
- Edits to the unlisted modules the guard imports (`utils`, `sandbox`, `data_types`, `agents.py`).
- The stamp comparison reads raw bytes (`--no-filters`). A source repo with `.gitattributes` text or `export-subst` conversions on templates would get `+dirty` from an archive copy; the hub has none.
- The stamp compares templates only. A changed `scripts/install.py`, cookbook or app in the skill copy does not add `+dirty`.
- The existing prefix tests still run the script as `python <script>`, without `-I`. Only the new tests run it by its first line.

## For the engineer

Nothing in this plan waits on a protected path outside `.claude/skills/sssf/`. After the merge:

- **The hub's own copy.** `adws/adw_modules/sssf_refuse.py` in the hub is protected and keeps `#!/usr/bin/env python3` until `just hub-update` stamps the new one. Until then the hub's own runs are as exposed as at the baseline.
- **A live agentsh check.** The planner and builder can't start an agentsh session. After `hub-update`, the first Claude Code run under `local_guard: agentsh` with a refuse rule shows whether `env -S python3 -I` starts under it: a Bash call that returns normally is the proof, and "Exit code 125" or 126 on every call means it doesn't.
- **OpenShell and E2B projects.** The script's bytes change, so a project with `sandbox: openshell` runs `just openshell-setup` after its update, and an E2B template is rebuilt, as `cookbooks/update_modules.md` already says. The VM launcher itself is unchanged.
- **`docs/open.md`.** The builder edits the row. Check its wording against how the hub records a run there.
