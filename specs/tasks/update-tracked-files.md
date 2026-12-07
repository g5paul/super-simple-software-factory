# An update ships only the skill's committed files

Run it with `just simple-sdlc specs/tasks/update-tracked-files.md --worktree --sandbox openshell`, on the hub's own config. The baseline is `main` at the commit that adds this brief. It's the first route in the `docs/open.md` row that starts "A new file can still stand in for a guard module". The code is the `sssf-update` recipe in `.claude/skills/sssf/templates/justfile`, with its tests in `tests/test_sssf_update.py`. None of it is guard code. If the change seems to need a guard file that `CLAUDE.md` lists, `scripts/install.py` included, stop and say why.

## What's wrong

`just sssf-update` copies the skill into a project with `rsync -a --delete "$src/" "$dest/"`, where `$src` is `SSSF_SOURCE`, the hub's working tree. rsync copies every file on disk, including files git ignores and files nobody committed. An agent in a hub run can leave an ignored file in the skill, such as `templates/adws/adw_modules/rules/__init__.pyc` (the hub ignores `*.pyc` and `*.so`), or a new folder whose own `.gitignore` holds `*`. The after-call check reads git, so it never sees that file. The next update copies it to every project, where Python imports `rules/` in place of the guard module `rules.py`. Neither repo's `git status` shows it. The recipe's "+uncommitted" label marks only files git can see.

The recipe's check that the source is on `main` also reads only `HEAD`, so uncommitted edits in the source ship without passing it.

## The change

1. **The recipe ships the source's last commit, `HEAD`, and nothing else.** It takes the skill folder's tree from `HEAD` (for example `git -C "$src" archive "HEAD:<prefix>"` into a temporary folder, where `<prefix>` is `git -C "$src" rev-parse --show-prefix`) and syncs that into `$dest` with the same `--delete` and the same two `apps/visualizer` excludes. Ignored files, untracked files and uncommitted edits in the source don't ship. Links and executable bits arrive as git holds them. The temporary folder is deleted on every exit, success or failure.
2. **The checks stay as they are.** A source off `main` is still refused unless `SSSF_ALLOW_UNMERGED` is set, and now the code it checks is the code that ships.
3. **A source that isn't a git checkout is refused,** with a message that says `SSSF_SOURCE` must be one. Today it ships with the label `unknown`.
4. **The message says what was left out.** When the source's skill folder has uncommitted or untracked changes, the recipe says it shipped commit `<rev>` without them, instead of labelling the update `<rev>+uncommitted`. Ignored files go unmentioned; they are the normal case (`node_modules`, `__pycache__`).
5. **The docs.** `cookbooks/install.md` (the by-hand update, about line 68) and `cookbooks/onboard.md` (the first copy, about line 36) show the same rsync from the working tree. Change both to copy the committed tree the same way, so every path into a project ships only committed files. Say in one line why. If `SKILL.md`'s update row or `references/` describe what an update copies, bring them in line. Leave `docs/open.md` to the engineer.

## The bar

- **Red on `main`, green after:** a file the source ignores (for example `templates/adws/adw_modules/rules/__init__.pyc` under a `.gitignore` holding `*.pyc`) is in neither the project's `.claude/skills/sssf/` nor its `adws/` after `just sssf-update`.
- **Red on `main`, green after:** a new folder in the source whose own `.gitignore` holds `*` doesn't reach the project.
- **Red on `main`, green after:** an uncommitted edit to a tracked file, and a new untracked file, don't ship. The output names the commit it shipped and says the changes were left out.
- **Red on `main`, green after:** a source that isn't a git checkout is refused, and the project is unchanged.
- **Stays green:** a committed change ships, a committed deletion is deleted in the project, an executable script stays executable, and the project's `apps/visualizer/node_modules` and `dist` survive the update.
- **Stays green:** every refusal the recipe has today (no source, source is the project's own copy, dirty project, a running chain, a source off `main`).
- **Every existing test passes.**

## Running the tests

From `.claude/skills/sssf`, run `tests/test_sssf_update.py` and the update tests in `tests/test_launch_modes.py`, with `-m 'not pushes and not host_only'`. Leave the whole suite to verify.

## Out of scope

- `scripts/install.py`, which copies `templates/` from the project's skill copy on disk. After this change that copy holds only committed files. Making install.py skip ignored files itself is a guard change.
- The hub's own copies: the root `justfile` and `adws/`, which `just hub-update` changes later.
- The second route in the same row (a file named like a standard module), which is a separate guard change.
