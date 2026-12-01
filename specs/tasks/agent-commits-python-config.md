# Refuse an agent's commit of uv.toml, .python-version or a .venv, and run export's git with hooks off

Run it with `--worktree --base main`, on the hub's own config. The baseline is `main` at the commit that adds this brief. The commit check is in `.claude/skills/sssf/templates/adws/adw_modules/permissions.py` (`judge_commits`), a guard module. Its tests are `.claude/skills/sssf/tests/test_secret_commits.py` and `test_agent_commits.py`, both protected. The export step is `.claude/skills/sssf/templates/adws/adw_export.py`, tested in `tests/test_export.py`.

The engineer decided this on 2026-11-30, from the P2 row in `docs/open.md` that starts "An agent can commit `uv.toml`".

## What's wrong

An agent can commit `uv.toml`, `.python-version`, `.python-versions` or a `.venv` (`pyvenv.cfg` plus `bin/python3`). uv reads them, from the folder it runs in and the folders above it. Since spec 3281df2e, SSSF's own Python lookup, SDK fetch and git calls in a worktree no longer read them. They still load on the host:

- when the engineer runs a recipe inside the run's worktree, because the recipes' `uv run --no-project` lines read them and run the interpreter a committed `.python-version` or `.venv` names (shown with uv 0.10.3, spec 544eab96);
- on `just rebase`, which runs in the worktree;
- after `just merge`, when the files reach the engineer's branch and every later recipe reads them.

A `.python-version` can name a program, so this runs agent-written code on the host with whatever the justfile loads.

`just export` is one of the steps that reads them, and it also commits with the repo's hooks on. `adw_export._git` passes `core.fsmonitor=` but not `core.hooksPath=/dev/null`, so under a relative `core.hooksPath` an agent's committed `pre-commit` runs on the host. The bypass-reviewer reproduced it on the merge of 3281df2e.

## The change

1. **The commit check refuses these files.** `judge_commits` refuses a commit that touches any of these paths, at any depth, for every agent, whatever its `writes` say:
   - a file named `uv.toml`, `.python-version` or `.python-versions`;
   - any path with a `.venv` component.

   "Touches" means what the secret-file rule covers: added, changed, renamed to, or with its type or mode changed. Decide whether deleting a tracked one is refused, as it is for a secret file, and say why in the spec. Name matching follows `_secret`'s: exact names, plus the case-insensitive spellings `permitted` already folds, since uv on a case-insensitive disk reads `UV.TOML`. One exception carries over from the secret rule: a path the local checkout already held byte for byte (`carried`) passes.
2. **The refusal says why.** It names the file and says uv loads it on the host. It reads like the secret-file refusal.
3. **Export's git runs with hooks off.** `adw_export._git` passes `-c core.hooksPath=/dev/null` beside `core.fsmonitor=`. Check every other `git` call in `adw_export.py` that can run a hook (commit, checkout, merge, rebase, am, cherry-pick) and route it through `_git` or give it the same overrides.
4. **Docs.** Where `references/` lists what an agent's commit can't hold, add these names.

## The bar

- **Red on `main`, green after:** for each name, a test that an agent's commit adding it is refused, at the repo root and in a subfolder. The same for a `.venv/pyvenv.cfg` and a `.venv/bin/python3`.
- **A changed tracked `.python-version` is refused.** Whatever the spec decides for a deletion, a test pins it.
- **A carried file passes:** a `.python-version` the local checkout already held, byte for byte.
- **No grant lifts it.** An agent whose `writes` is `**`, or names the path, is still refused.
- **Nothing else is newly refused.** `pyproject.toml`, `requirements.txt`, `setup.cfg`, `uv.lock` and a file named `venv` or `.venvrc` pass as on `main`.
- **Export:** red on `main`, green after: in a temp repo with `core.hooksPath` set to a relative folder that holds an executable `pre-commit`, `just export`'s commit doesn't run it.
- **Nothing an agent could do before is newly allowed.** Every existing test passes.

## Running the tests

Run only `tests/test_secret_commits.py`, `tests/test_agent_commits.py` and `tests/test_export.py`, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- `pyproject.toml`'s `[tool.uv]` table. It is product code that agents change all the time. If the planner finds that it reaches the host the same way (an index, a Python), the spec says so for an `open.md` row and stops there.
- Making the recipes pass `--no-config`, or changing the justfile template.
- `just rebase` and `just quality` in a run's worktree. A separate guard brief covers them.
