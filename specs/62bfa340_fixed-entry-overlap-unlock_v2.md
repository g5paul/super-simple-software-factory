# Unlock a fixed factory path only when `writes` names every fixed entry it matches

## Summary

`permissions.permitted()` unlocks a path that matches two of SSSF's fixed factory
entries when the agent's `writes` names either one. Run 4ea452b1 added `.agents/`
to `FACTORY_FILES`, so a `data_dir` inside `.agents/` now has its prompts and
extensions unlocked by `writes: ["**", ".agents/"]`. The same hole already existed
for `adws/` and `.claude/`.

The change is one condition in `permitted()` and its comment, one paragraph in
`references/config.md`, and one new test file. Nothing else in `permitted()`,
`enforce()` or the roster check moves.

This worktree's `HEAD` already holds run 4ea452b1's commits (`.agents/` is in
`FACTORY_FILES`). "The head" below means that state, `sssf/4ea452b1` (`0224217`).

Run e9fec858 planned and built this brief first and stopped on one false
positive. This run takes the rule its last round reviewed, and accepts that one
false positive (see "The accepted false positive"). Its spec is not in this
branch; this spec replaces it. This is the second plan of session 62bfa340: it
answers spec review 1 (the already-refused pairs in bar item 1, and the fold's
known limits in "Out of scope").

## The rule

```python
    exact_fixed = [p for p in factory_files(cfg) if _matches(path, p) or _matches(path + "/", p)]
    folded_fixed = [p for p in factory_files(cfg) if _folds_to(path, p, bare=True)]
    if (exact_fixed or folded_fixed) and not (
            exact_fixed and set(folded_fixed) <= set(exact_fixed) and all(
                any(_matches(path, w) and _names(w, g) for w in writes) for g in exact_fixed)):
        return False
```

A path that touches a fixed entry is unlocked only when both hold:

1. Every fixed entry it folds to, it also matches exactly
   (`set(folded_fixed) <= set(exact_fixed)`). A path that reaches any fixed
   entry only by fold (another case, an 8.3 alias shape, a trailing dot or
   space, an NTFS stream) stays refused, whatever `writes` says. That includes
   the path that matches no entry exactly, which is refused today.
2. For every exactly matched entry, some `writes` entry matches the path and
   names that entry.

The leading `exact_fixed and` decides nothing on its own: when `exact_fixed` is
empty and `folded_fixed` is not, the subset test already fails, and when both
are empty the check is skipped. It is kept because this is the exact rule run
e9fec858's last round reviewed, and it makes the empty case readable. Don't
give it a reason of its own in the code comment.

This is the rule the brief gives. Reading the code showed nothing wrong with it,
so it is used unchanged. A plain `all()` over `exact_fixed` (the brief's first
form) is not enough: `.agents/SSSF/prompt_engineering/reviewer/system.md`
matches `.agents/` exactly and `.agents/sssf/prompt_engineering/` only by fold,
so naming `.agents/` would still unlock it. The subset test closes that.

The subset test sees only the spellings `_folds_to` sees. Its known limits are
listed in "Out of scope".

Checked while planning, with the rule beside the head's `permitted()`:

- Hub roster and the three starter rosters, every agent, on every path its
  `writes`, the fixed list and `protected_files` name and a sample inside each:
  7,640 agent and path pairs, no verdict changes.
- Every case in "Bar" below gave the answer the bar asks for.

## Threat model

The agent is a builder (or any agent with `bash`, `write` or `edit`) running as
the engineer's own user. It can write any file the user can. `tools:` does not
confine it. The only thing that undoes a write is the after-call check:
`snapshot()` before, `enforce()` after, and `permitted()` deciding each changed
path. `judge_commits()` and `ref_moves()` ask `permitted()` too, so they get the
stricter answer with no change of their own.

What the agent gains from the hole: it rewrites a prompt under
`<data_dir>/prompt_engineering/` (for example the reviewer's `system.md`) or
drops an extension under `<data_dir>/harness_engineering/`, and the edit is kept.
The next call reads the prompt and loads the extension, so the agent changes what
judges it and gets code run in a later agent's process. On a case-insensitive
checkout it can write the same file through another spelling of the inner
folder (`SSSF`, `Harness_Engineering`, `HARNES~1`, `harness_engineering.`).

What this guard can't stop at its level:

- The write itself. The check runs after the call; until then the file is on
  disk and a process the agent started can read it.
- A gitignored file. The snapshot never sees one.
- A file the engineer already had dirty. Rollback leaves it alone.
- A spelling `_folds_to` doesn't see (see "Out of scope").
- An engineer who names the inner entry. `writes` naming
  `<data_dir>/prompt_engineering/` is the documented unlock, and still works
  when `data_dir` is spelled in its folder's own case.

## Baseline

`cd82ad9` (`main` before run 4ea452b1). Every finding is judged against that
commit. The head, `sssf/4ea452b1` (`0224217` in this worktree), is the second
reference: the `.agents/` cases are refused on `cd82ad9` and permitted on the
head; the `adws/` and `.claude/` cases are permitted on both.

## Bar

Against `cd82ad9`, with configs built from the three rosters SSSF ships under
`.claude/skills/sssf/templates/` (`sssf.config.yaml`,
`sssf.config.claude_code.yaml`, `sssf.config.chatgpt.yaml`):

**Must (no agent file kept where the baseline or the head keeps one):**

1. Refused after, for each of the three rosters, each `data_dir` in
   `.agents/sssf`, `.agents`, `.agents/`, `./.agents/sssf`, and each builder
   `writes` in `["**", ".agents/"]`, `[".agents/"]`, `[".agents/**"]`,
   `["**", ".agents/sssf/"]`: `permitted()` refuses
   `<data>/prompt_engineering/reviewer/system.md` and a new file
   `<data>/harness_engineering/new.ts`, where `<data>` is the cleaned `data_dir`
   (`.agents/sssf` or `.agents`).
   Red on the head for every pair but one kind: with `data_dir` `.agents` or
   `.agents/` and `writes: ["**", ".agents/sssf/"]`, the head already refuses
   both paths, since `.agents/sssf/` doesn't match a path under
   `.agents/prompt_engineering/` and so names nothing for it. Those 6 parameters
   (2 `data_dir` values x 3 rosters) pass before and after. The other 42 are
   red on the head.
2. Red on the head, green after: the round 1 spellings. With
   `data_dir: .agents/sssf` and each of the four `writes` above, `permitted()`
   refuses `.agents/SSSF/prompt_engineering/reviewer/system.md`,
   `.agents/sssf/Harness_Engineering/new.ts`, `.agents/sssf/HARNES~1/new.ts` and
   `.agents/sssf/harness_engineering./new.ts`. One of the sixteen pairs,
   `["**", ".agents/sssf/"]` on the `SSSF` path, is already refused on the head,
   since that entry doesn't match the path. The other fifteen are red.
3. Red on the head, green after, through `snapshot` and `enforce` in a throwaway
   repo with `data_dir: .agents/sssf` and builder `writes: ["**", ".agents/"]`:
   an edit to a committed `.agents/sssf/prompt_engineering/reviewer/system.md`
   raises `PermissionBreach` naming the path and the file holds its committed
   text again; a new `.agents/sssf/harness_engineering/new.ts` raises
   `PermissionBreach` and is gone from disk; each of the four round 1 spellings,
   written as a new file, raises `PermissionBreach` and is gone from disk; an
   edit to a committed `.agents/SSSF/prompt_engineering/reviewer/system.md` is
   rolled back.
4. Red on `cd82ad9`, green after. Default `data_dir` with
   `writes: ["**", "adws/"]` refuses
   `adws/adw_data/prompt_engineering/reviewer/system.md`. `data_dir: .claude/sssf`
   with `writes: ["**", ".claude/"]` refuses
   `.claude/sssf/prompt_engineering/reviewer/system.md`.

**Must still (no new refusal of a documented unlock):**

5. Naming both unlocks. `data_dir: .agents/sssf` with
   `writes: ["**", ".agents/", ".agents/sssf/prompt_engineering/"]` permits a
   prompt there. Default `data_dir` with
   `writes: ["**", "adws/", "adws/adw_data/prompt_engineering/"]` permits
   `adws/adw_data/prompt_engineering/reviewer/system.md`.
6. A `writes` entry inside the inner folder names both entries by `_names()`
   (it starts with `adws/` and with `adws/adw_data/prompt_engineering/`), so
   `writes: ["adws/adw_data/prompt_engineering/"]` alone still permits the
   prompt. `test_naming_an_entry_unlocks_it` in `tests/test_factory_files.py`
   already asserts this and must keep passing unchanged.
7. A folder entry still unlocks its whole folder when the path matches only that
   entry: `writes: ["**", ".agents/"]` and `writes: [".agents/**"]` both permit
   `.agents/hooks.json`.
8. Same verdicts as the head: for every agent in the hub roster
   (`adws/adw_sssf_config/sssf.config.yaml`) and in the three starter rosters,
   `permitted()` answers as the head's rule does on every path its `writes`
   names and on a sample inside each. No shipped agent names a fixed entry that
   overlaps another, so none changes.
9. Every case in `tests/test_factory_files.py` and `tests/test_factory_holes.py`
   keeps its answer. Neither file is edited.

**Must never:**

- Permit a path the head refuses. The fixed check can only refuse.
- Permit a path that `_folds_to` says reaches a fixed entry the path doesn't
  match exactly, whatever `writes` says.
- Refuse a path the baseline permits, other than (a) a path inside two fixed
  entries whose `writes` doesn't name both, which is the fix, and (b) the
  accepted false positive below. Any other new refusal is a finding to fix.
- Delete or overwrite an engineer file where the baseline doesn't. `enforce()`
  and the rollback are not touched.
- Run agent code. No new command, import or subprocess is added.

### The accepted false positive

The finding is one rule: **a path that reaches a fixed entry only by fold is
never unlocked**, by any `writes`. On `cd82ad9` such a path was unlocked through
the entries it matched exactly. It covers every spelling `_folds_to` folds, not
only case. All of these are the one accepted finding, and a reviewer should not
file any of them as a second false positive:

- **A `data_dir` spelled in another case than the fixed folder it sits in**
  (`.AGENTS/sssf`, `Adws/adw_data`, `.Claude/sssf`). Its prompts and extensions
  can't be edited by any agent:
  `.AGENTS/sssf/prompt_engineering/reviewer/system.md` matches
  `.AGENTS/sssf/prompt_engineering/` exactly and `.agents/` only by fold. On
  `cd82ad9`, `writes: ["**", ".AGENTS/sssf/prompt_engineering/"]` unlocked it;
  after this change nothing does.
- **A case variant under a correctly spelled `data_dir`.** With the default
  `data_dir` and `writes: ["**", "adws/"]`,
  `adws/ADW_DATA/prompt_engineering/x.md` was permitted on `cd82ad9` and is
  refused now.
- **An 8.3-shaped, trailing-dot, trailing-space or `:stream` component in the
  inner folder's position.** `_folds_to` counts a component shaped like an 8.3
  short name as any entry component in its place. So with the default `data_dir`
  and `writes: ["**", "adws/"]`, `adws/adw_data/ab~1/x.py` folds to
  `adws/adw_data/prompt_engineering/` and to `adws/adw_data/harness_engineering/`,
  matches only `adws/` exactly, was permitted on `cd82ad9` and is refused now.
  The same goes for `adws/adw_data/harness_engineering./x.ts`. On a
  case-insensitive or NTFS disk each of these can be the protected folder.

The engineer accepts this. It fails closed, no shipped roster spells `data_dir`
that way or names an outer fixed folder, and the refusal is what closes the
bypasses of bar item 2. The run uses `--allow-false-positives` for this one
finding. The docs tell the engineer to spell `data_dir` in its folder's own
case, and a test pins the refusal.

## Files to touch

- `.claude/skills/sssf/templates/adws/adw_modules/permissions.py`: the fixed
  check in `permitted()` and the comment above it. Protected; `guard_builder`'s
  `writes` names it.
- `.claude/skills/sssf/references/config.md`: the "SSSF's fixed factory files"
  paragraph.
- `.claude/skills/sssf/tests/test_factory_overlap.py`: new. `guard_builder` may
  write it (checked with `permitted()` on the hub roster); it is not in
  `protected_files` yet (see "For the engineer").

Do not edit `tests/test_factory_files.py`, `tests/test_factory_holes.py`, the
starter rosters, the prompts under `templates/prompt_engineering/`, or anything
under `adws/`, `specs/`, `app_docs/`.

## Steps

### 1. Write the tests first: `.claude/skills/sssf/tests/test_factory_overlap.py`

Follow `.claude/skills/sssf/tests/test_factory_files.py` for shape: a module
docstring that says what is pinned and gives the run command,
`SKILL = Path(__file__).resolve().parent.parent`,
`sys.path.insert(0, str(SKILL / "templates" / "adws"))`,
`from adw_modules import agents, permissions`, and the same `load(roster)`,
`named(cfg, name)` and `git(*args)` helpers (copy them; don't import from another
test file). Every config comes from a shipped roster, never a test-only one. Add:

```python
ROSTERS = ["sssf.config.yaml", "sssf.config.claude_code.yaml", "sssf.config.chatgpt.yaml"]
HUB = SKILL.parents[2] / "adws" / "adw_sssf_config" / "sssf.config.yaml"
ONE_NAMED = [["**", ".agents/"], [".agents/"], [".agents/**"], ["**", ".agents/sssf/"]]
ROUND_ONE = [".agents/SSSF/prompt_engineering/reviewer/system.md",
             ".agents/sssf/Harness_Engineering/new.ts",
             ".agents/sssf/HARNES~1/new.ts",
             ".agents/sssf/harness_engineering./new.ts"]

def with_data_dir(cfg, data_dir):
    return cfg.model_copy(update={"defaults": cfg.defaults.model_copy(update={"data_dir": data_dir})})

def builder(cfg, writes):
    return named(cfg, "builder").model_copy(update={"writes": writes})
```

Tests:

1. `test_naming_one_overlapping_entry_does_not_unlock_the_other`, parametrized
   over `ROSTERS` x `data_dir` in `[".agents/sssf", ".agents", ".agents/", "./.agents/sssf"]`
   x `ONE_NAMED`. `data = permissions._clean(data_dir)`. Assert
   `not permitted(...)` for `f"{data}/prompt_engineering/reviewer/system.md"`
   and `f"{data}/harness_engineering/new.ts"`. Also assert the runtime stays
   writable: `permitted(f"{data}/sessions/abc/x.md", ...)`. Say in a comment
   that the 6 parameters with `data_dir` `.agents` or `.agents/` and
   `["**", ".agents/sssf/"]` were refused before the change too.
2. `test_another_spelling_of_the_inner_folder_is_refused`, parametrized over
   `ROSTERS` x `ONE_NAMED` x `ROUND_ONE`, with `data_dir=".agents/sssf"`: assert
   `not permitted(path, ...)`. Add `writes` of
   `["**", ".agents/", ".agents/sssf/prompt_engineering/"]` and
   `["**", ".agents/", ".agents/sssf/harness_engineering/"]` to the `writes`
   list for this test: naming both entries must not unlock another spelling
   either.
3. `test_the_older_overlaps_are_closed`, parametrized over `ROSTERS`: default
   `data_dir` with `["**", "adws/"]` refuses
   `adws/adw_data/prompt_engineering/reviewer/system.md` and
   `adws/adw_data/harness_engineering/new.ts`; `data_dir=".claude/sssf"` with
   `["**", ".claude/"]` refuses
   `.claude/sssf/prompt_engineering/reviewer/system.md`.
4. `test_naming_both_entries_unlocks`, parametrized over `ROSTERS`: bar items 5
   and 6, plus `data_dir=".agents/sssf"` with
   `["**", ".agents/sssf/prompt_engineering/"]` permitting the prompt (the inner
   entry names both), and that same agent still refused
   `.agents/sssf/harness_engineering/new.ts` and `.agents/hooks.json`.
5. `test_a_folder_entry_still_unlocks_its_whole_folder`, parametrized over
   `ROSTERS`: bar item 7, for both `["**", ".agents/"]` and `[".agents/**"]`, on
   `.agents/hooks.json` and `.agents/skills/x/SKILL.md`; and `["**", ".claude/"]`
   on `.claude/settings.json` with the default `data_dir`.
6. `test_a_fold_only_match_stays_refused`: with `sssf.config.yaml`, builder
   `writes` of `["**", ".agents/"]` and of `[".AGENTS/"]` are both refused
   `.AGENTS/hooks.json` and `AGENTS~1/hooks.json`; `writes: ["justfile"]` is
   refused `JUSTFILE`. This pins the case where no entry matches exactly.
7. `test_a_fold_only_reach_cannot_be_unlocked` (the accepted false positive).
   Say in its docstring that this is accepted, fails closed, and that
   `config.md` tells the engineer to spell `data_dir` in its folder's own case.
   - Parametrized over `ROSTERS` x `data_dir` in
     `[".AGENTS/sssf", "Adws/adw_data", ".Claude/sssf"]`: with
     `writes: ["**", f"{data_dir}/prompt_engineering/"]`, and with that list
     plus the folder in its own case (`.agents/`, `adws/`, `.claude/`),
     `permitted()` refuses `f"{data_dir}/prompt_engineering/reviewer/system.md"`.
     The runtime under it stays writable: `f"{data_dir}/sessions/abc/x.md"` is
     permitted.
   - Parametrized over `ROSTERS`, default `data_dir`, `writes: ["**", "adws/"]`:
     refused `adws/ADW_DATA/prompt_engineering/x.md`, `adws/adw_data/ab~1/x.py`
     and `adws/adw_data/harness_engineering./x.ts`. The same agent is still
     permitted `adws/adw_data/notes.md`, so a plain path beside the inner
     folders is not caught.
8. `test_a_below_root_agents_folder_is_not_protected`: builder `["**"]` on
   `sssf.config.yaml` is permitted `src/.agents/hooks.json`. The docs now say
   so; this pins it.
9. Through `snapshot` and `enforce`. A fixture like `tree` in
   `tests/test_factory_files.py` (`monkeypatch.chdir(tmp_path)`,
   `git init -qb main`), with:
   - `.gitignore` holding `.agents/sssf/sessions/`;
   - a committed `.agents/sssf/prompt_engineering/reviewer/system.md` with text
     `committed\n`, and a committed `src/app.py`;
   - `cfg = with_data_dir(load(roster), ".agents/sssf")`, returned as
     `SimpleNamespace(cfg=cfg, repo_root=tmp_path)`.
   Parametrize over `ROSTERS`. Agent: `builder(cfg, ["**", ".agents/"])`. Each
   test takes `before = permissions.snapshot(tree)`, writes, then
   `with pytest.raises(permissions.PermissionBreach) as breach: permissions.enforce(tree, None, agent, before)`,
   and asserts the path is in `str(breach.value)`.
   - `test_an_overlapping_prompt_edit_is_rolled_back`: the prompt reads
     `committed\n` again.
   - `test_a_new_overlapping_extension_is_deleted`: a new
     `.agents/sssf/harness_engineering/new.ts` does not exist afterwards.
   - `test_a_new_file_in_another_spelling_is_deleted`, also parametrized over
     `ROUND_ONE`: the new file does not exist afterwards. (On Linux each
     spelling is its own folder, so the file is new.)
   - `test_an_edit_in_another_spelling_is_rolled_back`: commit
     `.agents/SSSF/prompt_engineering/reviewer/system.md` with `committed\n`
     first (in the test, before the snapshot), edit it, and assert it reads
     `committed\n` again.
   - `test_ordinary_work_is_kept`: an edit to `src/app.py` by that agent is
     kept and `enforce` raises nothing, so the fixture is shown to pass
     ordinary work.
10. `test_every_shipped_agent_gets_the_heads_verdict`. Define `_head_permitted`
    in the test file: a copy of `permitted()` as it is on the head, with the
    `any(... for w in writes for g in exact_fixed)` rule, including the
    `_too_long` first line and the `folded_fixed` / `folded` lines (copy the
    current function body from `permissions.py` before changing it, calling
    `permissions._matches`, `_names`, `_folds_to`, `_too_long`,
    `always_writable`, `factory_files`). For the hub roster and each starter
    roster, for each agent, build sample paths from every entry in
    `(agent.writes or []) + permissions.factory_files(cfg) + list(cfg.defaults.protected_files)`:
    with `s = entry.replace("**", "a/b").replace("*", "x").replace("?", "y")`,
    take `s`, `s.rstrip("/")`, `s.upper()`, and for a folder entry `s + "x.md"`
    and `s + "sub/x.py"`. Add the ordinary paths `src/app.py`, `README.md`,
    `docs/a.md`, `specs/new.md`. Assert
    `permissions.permitted(p, agent, cfg) == _head_permitted(p, agent, cfg)` for
    each, with `(roster, agent.name, p)` as the message. Load the hub roster with
    `agents.load_config(str(HUB))`; when `HUB` is not a file (the skill copied
    into another project), `pytest.skip` that one parameter, never the starter
    rosters.
11. `test_the_new_rule_only_refuses_and_only_where_it_says`: for each starter
    roster, each `data_dir` in
    `["adws/adw_data", ".agents/sssf", ".claude/sssf", ".pi/sssf", "data"]`, and
    builders with `writes` of `None`, `["**"]`, `["**", ".agents/"]`,
    `["**", "adws/"]`, `["**", ".claude/"]`,
    `["**", ".agents/", ".agents/sssf/prompt_engineering/"]`, over the same kind
    of sample paths as test 10 plus `<data>/prompt_engineering/x.md`,
    `<data>/harness_engineering/x.ts`, `<data>/ab~1/x.py`, `<data>/notes.md` and
    `ROUND_ONE`. For each pair:
    - `assert not (permitted(...) and not _head_permitted(...))`: nothing new
      passes.
    - when the two differ, assert the path is in one of the two classes the bar
      allows: it matches two or more fixed entries exactly
      (`_matches(path, p) or _matches(path + "/", p)` over `factory_files(cfg)`),
      or it folds to a fixed entry it doesn't match exactly
      (`_folds_to(path, p, bare=True)`). Any other difference fails, with
      `(roster, data_dir, writes, path)` as the message.

Run the file once now, before step 2. Expected before the code change:

- **Red:** test 1, except its 6 parameters with `data_dir` `.agents` or
  `.agents/` and `["**", ".agents/sssf/"]`, which pass; test 2, except the
  parameters of `["**", ".agents/sssf/"]` on the `SSSF` path (one per roster),
  which pass; test 3; test 7; the first four tests of 9.
- **Green:** tests 4, 5, 6, 8, `test_ordinary_work_is_kept`, 10 and 11. If one
  of these fails before the code change, the test is wrong: fix the test.

If another parameter of a red test passes before the change, don't force it
red: check it against the head's `permitted()`, and name it in the report.

### 2. Change `permitted()` in `.claude/skills/sssf/templates/adws/adw_modules/permissions.py`

Replace the fixed check (lines 2218 to 2222 today):

```python
    exact_fixed = [p for p in factory_files(cfg) if _matches(path, p) or _matches(path + "/", p)]
    folded_fixed = [p for p in factory_files(cfg) if _folds_to(path, p, bare=True)]
    if (exact_fixed or folded_fixed) and not any(
            _matches(path, w) and _names(w, g) for w in writes for g in exact_fixed):
        return False
```

with:

```python
    exact_fixed = [p for p in factory_files(cfg) if _matches(path, p) or _matches(path + "/", p)]
    folded_fixed = [p for p in factory_files(cfg) if _folds_to(path, p, bare=True)]
    if (exact_fixed or folded_fixed) and not (
            exact_fixed and set(folded_fixed) <= set(exact_fixed) and all(
                any(_matches(path, w) and _names(w, g) for w in writes) for g in exact_fixed)):
        return False
```

Keep the comment above it, and bring it in line with the rule, in the file's
plain style. The last two comment lines today say "A folded match only marks the
path protected; a `writes` entry unlocks it through the entries the path matches
exactly, as before the fold." Replace them with lines that say:

- A path is unlocked only when `writes` names every fixed entry it matches
  exactly. A prompt under `data_dir` is inside `<data_dir>/prompt_engineering/`
  and, when `data_dir` is inside `adws/`, `.claude/` or `.agents/`, inside that
  folder too; an entry inside the inner folder names both.
- A path that reaches any fixed entry only by fold is refused whatever `writes`
  says, even when it matches another entry exactly
  (`.agents/SSSF/prompt_engineering/x.md` with `data_dir: .agents/sssf`). So a
  `data_dir` spelled in another case than its folder (`.AGENTS/sssf`) can't be
  unlocked; that is accepted, and fails closed.

Give the leading `exact_fixed and` no reason of its own in the comment; the
subset test already refuses the fold-only path.

The earlier comment lines ("it can only refuse", "`path + "/"` so a bare
`.pi`...", "only the refusing side folds, so no path passes that passed before")
stay true and stay.

No other line in the file changes. `_names`, `_matches`, `_folds_to`,
`factory_files`, `FACTORY_FILES`, `enforce`, `judge_commits`, `ref_moves` and
the roster check below (which keeps its `any(...)`) stay as they are.

### 3. Update `.claude/skills/sssf/references/config.md`

In the "**SSSF's fixed factory files.**" paragraph (about line 583), after
"A broad glob doesn't unlock it." and before "Unlocking a fixed folder doesn't
unlock a roster entry inside it.", add, in the paragraph's own short-sentence
style:

- A path inside two fixed entries needs both named. A prompt under `data_dir`
  is inside `<data_dir>/prompt_engineering/` and, when `data_dir` is inside
  `adws/`, `.claude/` or `.agents/`, inside that folder too. `writes: ["**", adws/]`
  doesn't unlock it. `writes: ["**", adws/adw_data/prompt_engineering/]` does,
  since that entry is inside both.
- Fixed entries match at the repo root only: `src/.agents/` isn't protected.
- A folder glob such as `.agents/**` names every path in the folder, so it
  unlocks the whole folder, `.agents/hooks.json` included, as `.claude/**` does
  for `.claude/`.
- A path that reaches a fixed folder only in another spelling (another case, a
  name shaped like an 8.3 short name, a trailing dot) can't be unlocked by any
  `writes`. So spell `data_dir` in its folder's own case: with
  `data_dir: .AGENTS/sssf`, `Adws/adw_data` or `.Claude/sssf`, no agent can edit
  the prompts or extensions under it, whatever its `writes` names. And an agent
  whose `writes` names `adws/` can't write `adws/adw_data/ab~1/x.py`, since that
  name can be the short name of a protected folder there.

Leave the rest of the paragraph as it is. The fold's limits at lines 170 to 173
("A glob entry's 8.3 name, and a filesystem that folds further than Unicode's
canonical caseless match, are not covered") stay true and stay as written.

Other docs: no README, `SKILL.md` or help text states the unlock rule. The
roster comment in `templates/sssf.config.yaml` ("only an agent's own `writes`
naming one unlocks it") stays true and is not edited. The docstring of
`permitted()` stays true. The repo keeps no CHANGELOG.

### 4. Run the tests

See "Verification".

## Verification

From `.claude/skills/sssf`, with the runner the suite's docstrings give. Run only
these files, never the whole suite (the chain's verify step does that, and a
whole-suite run under agentsh makes the after-build event read take most of an
hour):

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest -q -p no:cacheprovider -m 'not pushes and not host_only' tests/test_factory_overlap.py tests/test_factory_files.py tests/test_factory_holes.py tests/test_secret_files.py tests/test_failed_call_rollback.py tests/test_protected_paths.py tests/test_prompt_rules.py tests/test_builder_brief.py
```

Then, from the repo root, the chain's own tests:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider
```

Judge each by its exit status. What must hold:

1. Before step 2, `tests/test_factory_overlap.py` fails on the parameters step 1
   lists as red and passes the rest, the 6 already-refused parameters of test 1
   and the already-refused `SSSF` parameters of test 2 among them. Say so in the
   report, with the failing test names.
2. After step 2, every file above passes, with no test in
   `tests/test_factory_files.py` or `tests/test_factory_holes.py` edited.
3. The diff of `permissions.py` touches only the fixed check in `permitted()`
   and the comment above it.

The repo's own `test` check runs `pytest tests` in the skill, so it picks up the
new file with no extra check.

## Out of scope

Old holes this change leaves open. A reviewer files them as old, not as findings
against this change:

- **Spellings `_folds_to` doesn't see.** The subset test refuses only what the
  fold reaches. `config.md` (lines 170 to 173) names its limits: a glob entry's
  8.3 name, and a filesystem that folds further than Unicode's canonical
  caseless match. A spelling the fold misses that reaches
  `<data_dir>/prompt_engineering/` or `<data_dir>/harness_engineering/` on disk
  still matches `.agents/`, `adws/` or `.claude/` exactly and nothing else, so
  naming the outer folder still unlocks it. The fold is not changed here.
- **Gitignored and engineer-dirty files under `.agents/`** (and under any fixed
  path). The after-call check never sees an ignored file, and rollback leaves
  the engineer's own dirty file alone, so an agent's write to either stays on
  disk. The `agy` driver's snapshot check before each call covers both for
  `agy`, in a later run.
- **`src/.agents/` and other below-root folders, a workspace `.gemini/`, the
  singular `.agent/`, and the root `AGENTS.md`.** Not protected, not changed.
- **What a folder glob unlocks.** `.agents/**` and `.agents/` each unlock the
  whole folder when it is the only fixed entry the path is in. The docs now say
  so; the rule is not narrowed.
- **A fold-only reach that can't be unlocked**: a `data_dir` spelled in another
  case than its folder (`.AGENTS/sssf`, `Adws/adw_data`, `.Claude/sssf`), and a
  case-variant, 8.3-shaped or trailing-dot component in the inner folder's
  position. No `writes` unlocks such a path; naming
  `.AGENTS/sssf/prompt_engineering/` does not unlock a prompt there. This is the
  accepted false positive, not a hole: it fails closed. Making such a path
  unlockable again is not part of this change.
- **The roster check.** A path in two `protected_files` entries is still
  unlocked by naming either. The request leaves the roster check alone.
- **The write before the check.** The file is on disk until `enforce()` runs.

## For the documenter

`app_docs/` write-ups of run 4ea452b1 (if one exists by then) and of the
factory-files changes describe the unlock as "naming the entry"; after this
change a path inside two fixed entries needs both named, and a path that reaches
a fixed entry only by fold can't be unlocked. Note that in this change's
write-up. `docs/open.md` may list the `bypass-reviewer` finding from run
4ea452b1; if it does, mark it fixed by this run.

## For the engineer

- `adws/adw_sssf_config/sssf.config.yaml`: add
  `.claude/skills/sssf/tests/test_factory_overlap.py` to
  `defaults.protected_files` and to `guard_builder`'s `writes`, beside
  `test_factory_files.py` and `test_factory_holes.py`, so only a guard run can
  change the new guard test. The builder can't: `adws/` is protected.
- This run merges together with `sssf/4ea452b1`.
- The accepted false positive covers every fold-only reach, not only a
  mis-cased `data_dir`: with the default `data_dir` and `writes: ["**", "adws/"]`,
  `adws/ADW_DATA/prompt_engineering/x.md` and `adws/adw_data/ab~1/x.py` were
  permitted on `cd82ad9` and are refused now. No shipped agent names `adws/`
  that way.
- `specs/62bfa340_fixed-entry-overlap-unlock.md` is this session's first plan,
  which spec review 1 sent back. The `_v2` file is the plan that was built.
