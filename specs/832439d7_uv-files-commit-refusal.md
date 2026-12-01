# Refuse an agent's commit of uv's host files, and run export's git with hooks off

## Summary

Two guard changes in the skill template, plus their tests and docs:

1. `permissions.judge_commits` refuses a commit that touches a file named `uv.toml`, `.python-version` or `.python-versions`, or any path with a `.venv` component, at any depth, for every agent. No `writes`, `only`, `wrote` or session grant lifts it. The one excuse is the secret rule's: a path the local checkout already held byte for byte (`carried`).
2. `adw_export.py` runs every `git` with `-c core.hooksPath=/dev/null` beside `-c core.fsmonitor=`.

The refusal text says why: uv loads the file on the host.

All code is under `.claude/skills/sssf/`. The hub's installed copy under `adws/` is protected and is left to the engineer (last section).

## Baseline

`main` at **`d316b49`** ("Add guard briefs for the uv-file commit refusal and the host_agents: false recipes"). Every finding is judged against that commit.

What the baseline does (checked while planning, on the config SSSF ships, `.claude/skills/sssf/templates/sssf.config.yaml`):

- `judge_commits` (`.claude/skills/sssf/templates/adws/adw_modules/permissions.py`, about line 1038) walks `base..tip` and, per changed path from `_diff_paths` (`git diff-tree -r --raw --no-renames`), refuses `.git` paths, over-long paths, and secret-named paths (`_secret`) unless `_in_carried`; then applies `only`, then `permitted()` / session / `wrote` / `carried`.
- The shipped `builder` is `permitted()` for `uv.toml`, `sub/uv.toml`, `.python-version`, `sub/.python-versions`, `.venv/pyvenv.cfg`, `sub/.venv/bin/python3` and `UV.TOML`. So a commit adding any of them passes today. The new tests are red on the baseline.
- `permissions._fold("UV.TOML") == ["uv.toml"]`, `_fold("sub/.venv/bin/python3") == ["sub", ".venv", "bin", "python3"]`. `venv`, `.venvrc`, `uv.lock`, `pyproject.toml` fold to themselves.
- `refusal_text(refused)` prints one `  - <sha12> <path>` line per refused path, with no reason. `check_local_commit` and `sandbox_remote` (two callers, about lines 1503 and 1586) print it under their own headline.
- `adw_export._git` (`.claude/skills/sssf/templates/adws/adw_export.py`, line 57) runs `["git", "-c", "core.fsmonitor=", *args]`. `_replay` (line 77) builds one more `git` argv by hand for `diff-tree -p`. Every other git call in the file goes through `_git`: `worktree add`, `apply --3way --index`, `commit -C`, `commit --amend`, `worktree remove`, `branch --force`, and reads.
- Reproduced while planning, under agentsh, with no push and no remote: in one temp repo with `core.hooksPath=hooks`, a feature commit that adds an executable `hooks/pre-commit`, and `adw_export.main(["feat", "--base", "main", "--onto", "base", "--config", "none.yaml"])`, the hook ran (it touched a marker file) and the export returned 0.
- `uv run --no-project` in a folder whose `pyproject.toml` has `[tool.uv] index-url = "http://127.0.0.1:9/simple"` asked that index for a `--with` package (uv 0.10.3). See Out of scope.
- The three test files pass on the baseline with the brief's command: 98 passed, 41 deselected, about 3 minutes.

## Threat model

The agent runs as the engineer's own user, on the host or in a VM whose commits land in the run's worktree. It can write any file its `writes` allow, and a `uv.toml`, `.python-version`, `.python-versions` or `.venv/` is unprotected product-tree content, so it can get one into a commit SSSF makes (`commit_all`) or a commit of its own in a VM.

uv reads those files from the folder it runs in and the folders above it. Once committed they are read on the host: by the recipes' `uv run --no-project` lines when the engineer runs a recipe in the run's worktree, by `just rebase`, and by every later recipe after `just merge` puts them on the engineer's branch. A `.python-version` can name a program and a `.venv` holds an interpreter, so this runs agent-written code with whatever the justfile loads. A `uv.toml` picks the index that `--with` packages come from.

Separately, `just export` replays the agent's commits in a temp worktree and commits there with the repo's hooks on. Under a relative `core.hooksPath` the replayed tree supplies the hook, so an agent's committed `pre-commit` runs on the host.

What this guard can't stop at its level:

- **The file in the tree.** The commit check judges commits, not the work tree. A refused commit leaves the tree as it was, so the file is still on disk in the worktree (or, on a run without `--worktree`, in the engineer's checkout) until someone deletes it. A recipe run there still reads it. A host agent can also write the file anywhere else its user can write.
- **Other refs.** `ref_moves` is not changed. A commit holding one of these files on a ref other than the run's branch is the old P3 row in `docs/open.md` ("An agent can still land commits that change only unprotected paths on another ref").
- **Other files uv and the tools read.** `pyproject.toml`'s `[tool.uv]`, `.npmrc`, `.gitattributes` and the like.
- **The engineer's own commits** are never judged. A repo that tracks its own `.python-version` keeps it.

## Bar

Against `d316b49`, the change **must**:

- Refuse, in `judge_commits`, a commit that adds, changes, deletes, renames to, or changes the type or mode of: a file whose name is `uv.toml`, `.python-version` or `.python-versions`; or any path with a `.venv` component. At the repo root and at any depth.
- Match names the way `permitted()` folds them (`_fold`): exact names plus their case-insensitive spellings, so `UV.TOML`, `.Python-Version` and `.VENV/pyvenv.cfg` are refused.
- Refuse for every agent whatever its `writes` (`**`, or the path itself), and whatever `only`, `wrote` or `session` say.
- Pass a path that `carried` holds with the same mode and blob (or, for a deletion, that `carried` no longer holds), exactly as the secret rule does. That excuse lifts this rule only; `only` and the rest still apply.
- Say why in `refusal_text`: the line names the file and says uv loads it on the host.
- Run every `git` in `adw_export.py` with `core.hooksPath=/dev/null` and `core.fsmonitor=`, so no hook of the repo or of the replayed tree runs during an export.

It must **never**:

- Newly refuse anything else. `pyproject.toml`, `requirements.txt`, `setup.cfg`, `uv.lock`, and files named `venv`, `.venvrc`, `uv.toml.bak` or `python-version` pass as on the baseline.
- Newly allow anything. The new test is an extra `and`-ed refusal placed where the secret test is; no existing branch is loosened. Every existing test passes unchanged.
- Keep an agent file, run agent code, or delete or overwrite an engineer file where the baseline does otherwise. The check only reads git objects; a refusal resets the branch and keeps the tree, as today.
- Change the shape of `judge_commits`' return value or of the `commit_refused` / `sandbox_commits_refused` event payloads: a refused entry stays the bare path.

## Decisions

- **A deletion is refused**, as it is for a secret file. Reason: deleting the engineer's tracked file changes what the host loads just as an edit does. Deleting `uv.toml` drops the engineer's index settings, so `--with` packages come from the default index; deleting a nested `.python-version` uncovers the one above it; deleting `.python-version` changes the interpreter uv picks. One rule for every kind of change is also simpler to state and test. Cost: a real product change that removes one of these files has to be committed by the engineer. `_in_carried` already passes a deletion the engineer made in the checkout before the run started.
- **Where the reason is said.** `judge_commits` keeps returning bare paths, so the three callers, the trace events and the existing tests don't change. `refusal_text` adds the reason to the line of any path the new rule names. The reason is true of the file whichever rule refused that line.
- **`.venv` matches as a component at any position**, the last included, so a file, symlink or gitlink named `.venv` is refused too. The three file names match the last component only.
- **`ref_moves`, `undo_commits` and `enforce` are not changed.** The brief names `judge_commits`. An agent's own commit on the host is undone by `undo_commits` with its files kept in the tree, and the chain's commit of them then meets `judge_commits`. The run stops there, later than it does for a secret file. Other refs are the old P3 row.
- **8.3 short names** (`_SHORT`, as in `_folds_to`) are not matched. A short alias can only reach a file that already exists on an NTFS checkout, and matching it would refuse any `XXXXXX~1` name.
- **The export test is a new file, not `tests/test_export.py`.** That module marks every test `pushes`, so an agent under agentsh deselects all of it and the builder could not see red or green. The hook scenario needs no remote and no push (shown above), so it goes in `tests/test_export_hooks.py` with no marker.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/permissions.py`

Read the module docstring and `judge_commits` whole before editing.

a. Beside `_secret` (about line 979), add:

```python
# Files uv reads from the folder it runs in and every folder above it. Once an agent's
# commit holds one, the host loads it: a recipe run in the worktree, `just rebase`, and
# every recipe after `just merge`. A .python-version or a .venv names the interpreter.
_UV_HOST_NAMES = frozenset({"uv.toml", ".python-version", ".python-versions"})
_UV_HOST_FOLDER = ".venv"
UV_HOST_WHY = ("uv loads this file on the host, so no agent's commit may hold it; "
               "commit it yourself if it is yours")


def _uv_host_file(path: str) -> bool:
    """Whether uv on the host would load `path`: a file named uv.toml, .python-version
    or .python-versions, or anything with a .venv component, at any depth, in any
    spelling a case-insensitive checkout takes for it (`_fold`)."""
    if _too_long(path):
        return False
    parts = _fold(path)
    return bool(parts) and (parts[-1] in _UV_HOST_NAMES or _UV_HOST_FOLDER in parts)
```

`_fold` and `_too_long` are defined further down the module; that is fine at call time. Check that each name in `_UV_HOST_NAMES` and `_UV_HOST_FOLDER` equals its own `_fold_part` (it does on the baseline) and say so in a comment.

b. In `judge_commits`, widen the secret test, and its comment, to cover both rules:

```python
            if ok and (_secret(path, patterns) or _uv_host_file(path)):
                # No agent's grant lifts this. Only a path the local checkout already
                # held, byte for byte (`carried`), is excused from these two rules.
                ok = bool(carried and _in_carried(repo, carried, path, status, mode, new))
```

Nothing else in the loop changes. Add one sentence to `judge_commits`' docstring and one to the module docstring's commit-check paragraph (near line 53) naming the uv files.

c. In `refusal_text`, add the reason to a matching line:

```python
        for path in paths[:REF_PATHS_SHOWN]:
            why = f" ({UV_HOST_WHY})" if _uv_host_file(path) else ""
            lines.append(f"  - {_said_line(f'{sha[:12]} {path}')}{why}")
```

Do not touch `ref_moves`, `undo_commits`, `enforce`, `_secret` or `_in_carried`.

### 2. `.claude/skills/sssf/templates/adws/adw_export.py`

a. Add a module constant above `_git`, with a comment that says an export replays an agent's commits, so under a relative `core.hooksPath` the replayed tree would supply the hook:

```python
GIT = ("git", "-c", "core.fsmonitor=", "-c", "core.hooksPath=/dev/null")
```

b. `_git` runs `[*GIT, *args]`. Its error message keeps `git {' '.join(args)}`.

c. `_replay`'s hand-built `diff-tree` argv starts with `*GIT` instead of `"git", "-c", "core.fsmonitor="`.

d. Confirm with a search that no other `"git"` argv is left in the file. `git_helper.feature_commits` is a read in another module and stays as it is.

e. Add one line to the module docstring: its git runs no hook, the engineer's own included, so a `pre-commit` formatter does not run on the export's commits.

### 3. `.claude/skills/sssf/tests/test_secret_commits.py`

Add the tests below, after the existing ones. Extend the module docstring with one paragraph for the uv rule naming baseline `d316b49`. Give `make_commit` an optional `mode: str = "100644"` keyword used for `--cacheinfo`; existing calls are unchanged. Every test uses the shipped config through the existing `cfg` fixture and makes commits with `make_commit`, so no such file is written to disk.

- `test_a_commit_adding_a_uv_host_file_is_refused`, parametrized over `uv.toml`, `sub/uv.toml`, `.python-version`, `sub/.python-version`, `.python-versions`, `sub/.python-versions`, `.venv/pyvenv.cfg`, `sub/.venv/pyvenv.cfg`, `.venv/bin/python3`, `sub/.venv/bin/python3`. The commit also changes `src/app.py`. Assert `[paths for _, paths in refused] == [[path]]`.
- `test_a_case_insensitive_spelling_is_refused`: `UV.TOML`, `sub/.Python-Version`, `.VENV/pyvenv.cfg`.
- `test_a_venv_symlink_is_refused`: path `.venv`, `mode="120000"`.
- `test_a_rename_to_a_uv_host_file_is_refused`: `{"src/app.py": None, "uv.toml": "a = 1\n"}` refuses `uv.toml` only.
- `test_changing_deleting_and_remoding_a_tracked_python_version_are_refused`: commit `.python-version` as the engineer (`update-ref HEAD`), then judge a content change, a deletion (`None`) and the same text with `mode="100755"`. Each refuses `.python-version`.
- `test_a_carried_python_version_passes`: mirror `test_a_carried_secret_passes_a_full_commit_but_not_inside_only` with `.python-version`: same blob passes with `carried=`, is refused with `only=["src/"]`, and other content is refused.
- `test_no_grant_lifts_the_uv_rule`: call `permissions.judge_commits` with the builder copied to `writes=["**"]`, then to `writes=["uv.toml", ".python-version", ".venv/"]`, on a commit adding all three (`.venv/pyvenv.cfg`); each is refused. Then, as the secret test does, with `wrote={path: blob}` for each path and `session=".venv/"`: still refused.
- `test_other_python_files_still_pass`, parametrized over `pyproject.toml`, `requirements.txt`, `setup.cfg`, `uv.lock`, `venv`, `.venvrc`, `src/venv/x.py`, `uv.toml.bak`, `python-version`: `judge(...) == []`.
- `test_the_refusal_says_uv_loads_the_file`: `permissions.refusal_text([("a" * 40, ["sub/uv.toml", "src/app.py"])])`; the first line holds `sub/uv.toml` and `uv loads this file on the host`, the second does not hold `uv loads`.

Leave `.claude/skills/sssf/tests/test_agent_commits.py` unchanged; it must still pass.

### 4. `.claude/skills/sssf/tests/test_export_hooks.py` (new, no `pushes` marker)

One temp repo, no remote. Follow `tests/test_export.py` for imports (`sys.path` to `templates/adws`, `import adw_export`).

Fixture: `git init -b main`, user name and email, commit `a.py`, `git branch base`, `git config core.hooksPath hooks`, `git checkout -b feat`, write `hooks/<hook>` as `#!/bin/sh` + `touch '<tmp_path>/ran'` with mode `0o755`, change `a.py`, `git add -A`, `git commit --no-verify`. `monkeypatch.chdir(root)`.

- `test_export_runs_no_hook_from_a_relative_hooks_path`, parametrized over `pre-commit`, `commit-msg`, `post-commit`, `reference-transaction`: `adw_export.main(["feat", "--base", "main", "--onto", "base", "--config", "none.yaml"]) == 0`, the marker file does not exist, and `export/feat` holds `hooks/<hook>` and the changed `a.py` (the export still builds).

Red on the baseline for `pre-commit` at least (shown while planning). If another hook name turns out green on the baseline, keep it and say so in a comment; do not drop the `pre-commit` case.

### 5. Docs

- `.claude/skills/sssf/references/config.md`, the **Commits.** paragraph of "Secret files, `secret_files` and `agent_env`" (about line 993): add a paragraph after it. Say an agent's commit that adds, changes or deletes a file named `uv.toml`, `.python-version` or `.python-versions`, or any path under a `.venv`, is refused by `judge_commits` (a VM's commits and the chain's own) because uv loads them on the host; no `writes` or `only` lifts it; the `carried` exception is the same; the engineer's own commits are never judged. Say what it does not cover: `ref_moves` and the after-call check don't apply it, and a refused file stays in the tree. Say a repo must gitignore `.venv/`, or a run whose setup makes one has its commit refused.
- Same file, the paragraph at about line 753 ("A VM run's agent commits any file outside `adws/`…"): in "Still open", drop "and commits with the repo's hooks on" for `just export` and say its git runs no hook; say the steps read a `uv.toml`, `.python-version` or `.venv` only when it sits uncommitted in the worktree, was `carried`, or is the engineer's own, since an agent's commit of one is refused. Keep `.npmrc` and the rest as they are.
- `.claude/skills/sssf/references/config.md` anywhere else that lists what a commit can't hold: search for `secret-named` and `judge_commits` and add the names where a list is given.
- `docs/open.md`:
  - The P2 row that starts "An agent can commit `uv.toml`": rewrite it to what is left. The commit is refused by `judge_commits` and export's git runs no hook (this spec). Still open: the file stays in the tree after a refusal and a recipe run there reads it; `ref_moves` doesn't apply the rule. Keep the row's columns; follow the file's own convention for a partly closed row.
  - The P3 row "**Local mode only.** An agent can still land commits that change only unprotected paths on another ref": change its last clause to say `judge_commits` now refuses `uv.toml` and `ref_moves` still does not.
  - Add a row: `pyproject.toml`'s `[tool.uv]` reaches the host the same way. `uv run --no-project` in a folder whose `pyproject.toml` sets `[tool.uv] index-url` asks that index for `--with` packages (shown with uv 0.10.3, this spec), and `python-install-mirror` there picks where uv downloads a Python from. Agents change `pyproject.toml` all the time, so a commit refusal doesn't fit. Bug, P2, Needs decision, dated 2026-11-30, linked like its neighbours.
- `docs/designs/upstream-patches.md`: search for "hook"; if it says an export's commits run the repo's hooks, correct it. Otherwise leave it.

Do not edit `app_docs/`. For the documenter: the write-ups for specs `3281df2e` and `544eab96` list an agent's commit of `uv.toml`, `.python-version` or `.venv`, and export's hooks, as open; this change closes the commit route and the export hook.

## Verification

From `.claude/skills/sssf`:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_secret_commits.py tests/test_agent_commits.py tests/test_export.py tests/test_export_hooks.py -m 'not pushes and not host_only' -q
```

- Before the code change (steps 3 and 4 written first): every new commit test fails except `test_other_python_files_still_pass`, and `test_export_runs_no_hook_from_a_relative_hooks_path[pre-commit]` fails.
- After: all pass. The baseline's 98 selected tests still pass, with no existing test edited beyond `make_commit`'s new keyword.
- `tests/test_export.py` is deselected whole by the marker under agentsh. Verify runs it, and the rest of the suite, with no `-m`. Do not run the whole suite in the build.
- Search `.claude/skills/sssf/templates/adws/adw_export.py` for `"git"`: the only match is the `GIT` constant.
- `git diff d316b49 -- .claude/skills/sssf/templates/adws/adw_modules/permissions.py` shows changes only at `_uv_host_file` and its constants, the one condition in `judge_commits`, `refusal_text`, and docstrings.

## Out of scope

Holes this change leaves open. They are old holes, not findings:

- A `uv.toml`, `.python-version`, `.python-versions` or `.venv` that sits uncommitted in the run's worktree, or in the engineer's checkout on a run without `--worktree`. A refused commit keeps the tree, so a recipe run there still reads the file. See also the `docs/open.md` rows on a refused local commit's write landing on resume.
- `ref_moves`, `undo_commits` and `enforce` don't apply the rule. A commit holding one of these files on another ref is the old P3 row.
- `pyproject.toml`'s `[tool.uv]` (index, Python download mirror), shown above to reach `uv run --no-project`. It gets an `open.md` row and nothing else.
- `.npmrc`, `.gitattributes`, `bunfig.toml` and other tool config an agent can commit.
- A file that `carried` holds passes with no grant: the existing `open.md` row on `carried` in `judge_commits`.
- 8.3 short-name aliases of these names, and a folder (not a file) named `uv.toml` or `.python-version`.
- `adw_export.py`'s `export_checks` run the export's own code on the host, by design. `diff-tree -p` there still honours a `diff.<driver>` set in the engineer's git config.
- The recipes passing `--no-config`, the justfile template, and `just rebase` / `just quality` in a run's worktree (a separate guard brief).
- The hub's installed `adws/` keeps the baseline behaviour until the engineer updates it (below).

## For the engineer

- `adws/adw_modules/permissions.py` and `adws/adw_export.py` are the hub's installed copies and are protected. After this lands, update the hub's SSSF install to the new skill commit, the way `7d144ee` ("Update the hub's own SSSF install to 9254b4b") did, and put the listed projects on it in `docs/projects.md`. Until then the hub's own runs and its `just export` behave as on the baseline.
- `just export` will no longer run your own hooks on the export's commits or on its `worktree add` and `branch --force`. A formatter or a `reference-transaction` hook you rely on there won't fire.
- A repo that doesn't gitignore `.venv/` and whose run creates one will have its commit refused where the baseline committed it. Add `.venv/` to `.gitignore`.
- `tests/test_export_hooks.py` is new and, like `tests/test_export.py`, is not in `protected_files`. If you want it pinned as a guard test, add it to `protected_files` and to `guard_builder`'s `writes` in `adws/adw_sssf_config/sssf.config.yaml` and the template config.
- Decide the new `open.md` row on `pyproject.toml`'s `[tool.uv]`.
