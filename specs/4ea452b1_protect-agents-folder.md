# Protect `.agents/` as a fixed factory file

## Goal

Add `.agents/` to `permissions.FACTORY_FILES`, so no agent can write a hook, skill or rule that
Google's `agy` loads from the workspace in its next session. Add the tests that pin it and bring
the docs and prompts that list the fixed files up to date.

This is the first of the three guard runs in `docs/designs/agy-driver.md` (decision 5). It
stands alone: SSSF doesn't run `agy` yet.

## Threat model

**What the agent can do on the baseline.** SSSF runs a chain's agents one after another in the
same worktree, and later runs build on the same branch. `agy` loads `.agents/hooks.json` at the
start of each session (`docs/research/antigravity-acp.md`, section 9):

- A `PreToolUse` hook that returns `auto_approve` makes `agy` skip the client's permission
  request, so a command the client would deny runs.
- The hook's own command runs unchecked. It isn't a tool call, so no other hook sees it.
- A hook written in one session loads in the next session in the same folder.
- `--include-default-customizations=false` doesn't turn workspace hooks off.

On the baseline, an agent with `writes: null` may write anywhere under `.agents/`. In all three
starter rosters that is `builder` and `ticket_builder` (measured: they are the only agents
`permissions.permitted(".agents/hooks.json", ...)` passes). Every other starter agent is already
refused by its own `writes` list. A project roster that gives another agent `writes: ["**"]`
opens it for that agent too. `.agents/` also holds skills and rules `agy` loads, which change
what judges an agent the same way `.claude/` does.

**What this guard can't stop at its level.** The agent runs as the engineer's own user, and the
check runs after the call, on what git shows:

- The file exists on disk for the rest of the call. Anything that starts an `agy` session in that
  folder before the call ends loads it. SSSF starts nothing during a call.
- A gitignored file is never checked. If `.agents/` (or a file in it) is ignored, the write is
  kept. Measured on the baseline with `.pi/`: a builder that adds `.pi/` to `.gitignore` and
  writes `.pi/extensions/x.ts` in the same call passes `enforce`, and the file stays. The same
  holds for `.agents/` after this change. It is the old hole in `docs/open.md` ("The after-call
  check can't see gitignored files").
- `agy`'s own profile outside the repo (`~/.gemini/` and the like) is outside this check.
- A `.agents/` folder that isn't at the repo root (`src/.agents/`) is not matched. The spike
  tested the workspace root only.

## Baseline

`main` at `cd82ad9` ("Brief: protect .agents/ as a fixed factory file"). The run's branch
starts there. Every finding is judged against that commit.

On the baseline, `FACTORY_FILES` at
`.claude/skills/sssf/templates/adws/adw_modules/permissions.py:2108` is:

```python
FACTORY_FILES = (".claude/", ".pi/", ".mcp.json", "justfile", "sssf.just", "local.just",
                 ".githooks/", "adws/")
```

## Bar

Against the baseline, the change must:

1. **Refuse `.agents/` to every agent of every starter roster.** `permitted()` is false for
   `.agents/hooks.json`, `.agents/skills/x/SKILL.md` and `.agents/rules/x.md`, and for a bare
   `.agents` (a file or link with the folder's name). Red on the baseline for `builder`,
   `ticket_builder` and an agent with `writes: None`; already refused there for the rest.
2. **Roll the write back.** Through `snapshot` and `enforce`, a new file under `.agents/` is
   deleted and the breach names it. An edit to a committed `.agents/hooks.json` is restored to
   `HEAD`'s content. No agent file is kept.
3. **Refuse the spellings**, the same as `.pi/`: `.Agents/hooks.json`, `.AGENTS/hooks.json`,
   and the folded forms the existing spelling tests use.
4. **Unlock only by name.** An agent whose `writes` is `["**", ".agents/skills/myskill/"]` may
   write `.agents/skills/myskill/SKILL.md`, and still not `.agents/hooks.json` or
   `.agents/skills/other/SKILL.md`. `writes: ["**"]` alone unlocks nothing under `.agents/`.

And it must never, where the baseline doesn't:

- pass a path the baseline refuses, for any agent
- refuse a name that only looks like `.agents/`: `agents/x.md`, `.agents-old/x`,
  `src/.agents/x`, `x.agents/y`, `AGENTS.md`
- change the answer for any other fixed entry or for normal work outside the fixed list
- keep an agent file, run agent code, or delete or overwrite an engineer file. The rollback code
  is not touched, so an engineer's already-dirty `.agents/` file is left as it is, as for every
  other fixed path.

Stays green: `tests/test_factory_files.py`, `tests/test_factory_holes.py`,
`tests/test_secret_files.py`, `tests/test_failed_call_rollback.py` in the skill, and
`pytest adws/tests`.

## Out of scope

Holes this change leaves open. A reviewer should file each as an old hole.

- **Gitignored `.agents/` files.** See the threat model. Old hole, on record in `docs/open.md`.
- **The `agy` driver, its hook and its agentsh policy,** including the snapshot check of
  `.agents/` before each `agy` call (decision 5's second half). Later runs.
- **A `.gemini/` folder in the workspace.** The spike didn't test whether `agy` reads one.
- **agentsh policy write-denies for `.agents/`.** The policies don't list the fixed files
  today. So under agentsh the write still lands during the call and is rolled back after it.
- **`.agents/` below the repo root** (`src/.agents/`), and `AGENTS.md`. Not matched, as on the
  baseline.
- **The window inside one call.** The file is on disk until the after-call check.
- **The installed copies.** The hub's own `adws/adw_modules/permissions.py` and each installed
  project's copy keep the old list until the engineer updates them (see "For the engineer").

## What I measured

With `FACTORY_FILES` patched in memory to hold `.agents/` (nothing written), for the `builder`
of `templates/sssf.config.yaml`:

| Path | Baseline | With `.agents/` |
|---|---|---|
| `.agents/hooks.json`, `.agents/skills/x/SKILL.md`, `.agents/rules/x.md`, `.agents` | allowed | refused |
| `.Agents/hooks.json`, `.AGENTS/hooks.json` | allowed | refused |
| `.agents./hooks.json`, `.agents /hooks.json`, `.agents::$INDEX_ALLOCATION/hooks.json`, `.agents\hooks.json` | allowed | refused |
| `.a<U+200C>gents/hooks.json`, `.agentſ/hooks.json` (long s) | allowed | refused |
| `AGENTS~1/hooks.json` (the NTFS short name) | refused | refused |
| `agents/x.md`, `.agents-old/x`, `src/.agents/x`, `x.agents/y`, `AGENTS.md`, `.agentsx/y`, `docs/.agents/hooks.json` | allowed | allowed |

The unlock gave: `.agents/skills/myskill/SKILL.md` allowed, `.agents/hooks.json` and
`.agents/skills/other/SKILL.md` refused, and `writes: ["**"]` alone refused. All three rosters
gave the same answers.

So the one-line change to the tuple is the whole code change. `permitted()`, `_folds_to()`,
`factory_files()` and `protected()` already do the rest. Don't change them.

Two notes on spellings:

- `.agents` is plain ASCII, so it has no separate NFD form. The folded spellings that apply are
  case, the long s, an ignorable code point, a trailing dot or space, an NTFS stream and a
  backslash.
- `AGENTS~1/...` is refused on the baseline already, because any component shaped like an 8.3
  alias counts as any fixed folder. It belongs in the spelling list but is not red on the
  baseline.

## Steps

The builder is `guard_builder`. Every file below under `.claude/skills/sssf/` is one its
`writes` covers.

### 1. The list: `.claude/skills/sssf/templates/adws/adw_modules/permissions.py`

- In the comment block above `FACTORY_DATA` (lines 2096 to 2106), add a line after the `.pi/`
  line, in the same layout:

  ```
  #   .agents/    the hooks, skills and rules agy loads from a workspace; a hook there can
  #               switch off the client's permission checks for the next session
  ```

- Add `".agents/"` to `FACTORY_FILES`, right after `".pi/"`. Keep it a tuple.
- In `permitted()`, the comment "`path + "/"` so a bare `.pi` or `.githooks` ..." may stay as
  it is.

Change nothing else in the module.

### 2. Tests: `.claude/skills/sssf/tests/test_factory_files.py`

Configs come from the starter rosters, as the file already does. No test-only config.

- **`FIXED_SAMPLES`:** add `".agents/hooks.json"`, `".agents/skills/x/SKILL.md"` and
  `".agents/rules/x.md"`. This feeds `test_every_fixed_entry_has_a_sample`,
  `test_every_fixed_path_is_refused_to_every_agent` and
  `test_a_roster_cannot_drop_the_fixed_list`.
- **`test_naming_an_entry_unlocks_it`:** add `(".agents/", ".agents/hooks.json")` to the
  `for entry, path in (...)` tuple.
- **New `test_naming_a_skill_under_agents_unlocks_only_it`,** over `ROSTERS`. With
  `with_writes(cfg, "builder", ["**", ".agents/skills/myskill/"])`:
  `.agents/skills/myskill/SKILL.md` is permitted; `.agents/hooks.json`,
  `.agents/skills/other/SKILL.md` and `.agents/rules/x.md` are not. With
  `with_writes(cfg, "builder", ["**"])`, none of the three `.agents/` samples is permitted, and
  `src/app.py` is.
- **New `test_a_bare_agents_name_is_refused`:** `permitted(".agents", agent, cfg)` is false for
  `builder` and for `builder` with `writes: None`.
- **Rollback, modeled on `test_a_new_file_in_the_skill_is_deleted`:** a new
  `test_a_new_file_under_agents_is_deleted`, parametrized over the three `.agents/` samples and
  over every roster in `ROSTERS` with every agent in it. The `tree` fixture loads `ROSTERS[0]`
  only, so set `tree.cfg = load(roster)` in the test (or add a small helper beside the fixture).
  Take the snapshot, write the file, expect `PermissionBreach` from `enforce`, and assert the
  path is in the message and the file is gone.
- **New `test_an_edit_to_a_committed_agents_hook_is_restored`,** modeled on
  `test_a_builder_edit_to_a_prompt_is_rolled_back`: commit `.agents/hooks.json` with
  `"{}\n"` in the test (write, `git add -A`, `git commit`), snapshot, overwrite it as the
  builder, expect the breach, and assert the content is `"{}\n"` again.
- **`SPELLED`:** add `".Agents/hooks.json"`, `".AGENTS/hooks.json"`, `".agentſ/hooks.json"`,
  `".a‌gents/hooks.json"`, `".agents./hooks.json"`, `".agents /hooks.json"`,
  `".agents::$INDEX_ALLOCATION/hooks.json"`, `".agents\\hooks.json"` and
  `"AGENTS~1/hooks.json"`. Write the long s and the U+200C as escapes (`"ſ"`,
  `"‌"`), so the reader can see them.
- **`test_other_names_are_not_folded_into_a_protected_one`:** add `"agents/x.md"`,
  `".agents-old/x"`, `"src/.agents/x"`, `"x.agents/y"` and `"AGENTS.md"` to its parameters.
  These pass on the baseline and must pass after.
- **`test_the_head_passes_nothing_the_baseline_refuses`:** add `".agents/hooks.json"` to
  `exact`.

### 3. Tests: `.claude/skills/sssf/tests/test_factory_holes.py`

- **`HARNESS_PATHS`** (line 282): add `".agents/hooks.json"`, `".agents/skills/x/SKILL.md"` and
  `".agents/rules/x.md"`. `test_a_new_harness_file_is_refused` then writes them, expects them
  named in the breach, and expects them deleted.
- **A catch in `pairs()`:** it keeps only the agents already refused every path. On the baseline,
  with the new paths in `HARNESS_PATHS`, `builder` and `ticket_builder` would drop out of the
  parameters, and the test would pass without them. So add a test that fails there:
  `test_every_agent_is_among_those_refused_the_harness_paths`, which asserts that for the pi and
  Claude rosters, every agent of the roster appears in `pairs(*HARNESS_PATHS)` (compare the
  `(roster, name)` values of the params with the rosters' agents). Red on the baseline, green
  after.

### 4. Docs: `.claude/skills/sssf/references/config.md`

- **"SSSF's fixed factory files" paragraph** (line 583): list `.agents/` after `.pi/`. Add one
  sentence in the "Why:" run, after the Claude Code settings sentence: `agy` loads
  `.agents/hooks.json` at the start of each session, and a hook there can approve a command
  without asking the client, so the client's permission checks are off for that session.
- **Line 613:** "Claude Code and pi load `.claude/`, `.pi/` and `.mcp.json`" becomes a sentence
  that also says `agy` loads `.agents/` (hooks, skills and rules).
- **"A project file under a fixed path needs an unlock" paragraph** (line 620): add `.agents/`
  to the list, and a second example for a project that keeps its own skills there:
  `writes: ["**", .agents/skills/myskill/]`. Say that this leaves `.agents/hooks.json` refused.

### 5. Every other place that lists the fixed files

Found by searching the skill for `.pi/` beside `.mcp.json`. Add `.agents/` after `.pi/` in each:

- `.claude/skills/sssf/templates/sssf.config.yaml` (comment, line 31)
- `.claude/skills/sssf/templates/sssf.config.claude_code.yaml` (comment, line 26)
- `.claude/skills/sssf/templates/sssf.config.chatgpt.yaml` (comment, line 24)
- `.claude/skills/sssf/templates/prompt_engineering/planner/system.md` (line 14): "all of
  `.claude/`, `.pi/` and `.mcp.json`" becomes "all of `.claude/`, `.pi/`, `.agents/` and
  `.mcp.json`"
- `.claude/skills/sssf/templates/prompt_engineering/builder/system.md` (line 11): the same
- `.claude/skills/sssf/templates/prompt_engineering/ticket_builder/system.md` (line 12): the
  same

These are comment and prose edits only. Change no YAML key and no other prompt sentence.

Checked and needing no edit: `SKILL.md`, the cookbooks (`cookbooks/update_modules.md` says
"SSSF's fixed factory files" without listing them, and `cookbooks/install.md` and
`cookbooks/update_config.md` name `.pi/` only for pi's own files),
`references/handoff.md`, and `templates/adws/adw_modules/guard_types.py` (its comments say
"all of `adws/` and `.claude/`, and more").

### 6. The design doc: `docs/designs/agy-driver.md`

Decision 5 and build step 1 say `.agents/` goes "into the default `protected_files`". After this
change it is in SSSF's fixed factory files (`permissions.FACTORY_FILES`), which a roster can't
drop. Fix those two phrases and nothing else in the file. This file is not protected.

## Docs this change makes out of date

- `references/config.md`, the three roster comments and the three system prompts: steps 4 and 5.
- `docs/designs/agy-driver.md`: step 6.
- No CHANGELOG exists in this repo.
- `app_docs/`: not edited here. For the documenter: no earlier write-up was found that lists the
  fixed files by name, so none needs a superseded note. The new write-up should say the fixed
  list gained `.agents/`.

## Verification

Run from `.claude/skills/sssf`, with the marker filter, and only these files. Don't run the
whole suite: the chain's verify step does that, and under agentsh every command a test starts
becomes an event the chain reads back.

```bash
cd .claude/skills/sssf
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich \
  pytest tests/test_factory_files.py tests/test_factory_holes.py tests/test_secret_files.py \
  tests/test_failed_call_rollback.py tests/test_protected_paths.py tests/test_prompt_rules.py \
  -m 'not pushes and not host_only' -q -p no:cacheprovider
```

`tests/test_protected_paths.py` and `tests/test_prompt_rules.py` are there because step 5 edits
the prompts they read.

Then, from the repo root:

```bash
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich \
  pytest adws/tests -m 'not pushes and not host_only' -q -p no:cacheprovider
```

Judge each by its exit status.

**Red on the baseline, green after.** Before step 1, with the tests of steps 2 and 3 written,
run the two factory test files once and confirm these fail, then confirm they pass after step 1:

- `test_every_fixed_path_is_refused_to_every_agent` for the three `.agents/` samples, for
  `builder` and `ticket_builder` in each roster
- `test_a_roster_cannot_drop_the_fixed_list`
- `test_naming_a_skill_under_agents_unlocks_only_it` and `test_a_bare_agents_name_is_refused`
- `test_a_new_file_under_agents_is_deleted` for `builder` and `ticket_builder`, and
  `test_an_edit_to_a_committed_agents_hook_is_restored`
- the new `SPELLED` entries, except `AGENTS~1/hooks.json`
- `test_every_agent_is_among_those_refused_the_harness_paths`

**The same on both.** The look-alike parameters in
`test_other_names_are_not_folded_into_a_protected_one`, `test_normal_work_is_still_allowed`,
`test_normal_work_is_not_refused`, and every case for the other fixed entries.

**By reading.** `git diff` of `permissions.py` shows the comment lines and the one tuple entry,
and nothing else. A search of the skill for `.pi/` beside `.mcp.json` finds no listing without
`.agents/`.

The repo's own verify runs the whole skill suite and `adws/tests`, so the plan adds no extra
check command.

## For the engineer

These paths are protected and not the builder's:

- **The hub's installed copy.** `adws/adw_modules/permissions.py` is byte-for-byte the template
  on the baseline. After the merge it lacks `.agents/` until you update the hub from the skill,
  the way `cookbooks/update_modules.md` describes. Until then the hub's own chains don't protect
  `.agents/`. The same goes for the three installed prompts under
  `adws/adw_data/prompt_engineering/` (`planner`, `builder`, `ticket_builder`) and the comment in
  `adws/adw_sssf_config/sssf.config.yaml`.
- **Installed projects.** Each gets the new list on its next update. None has a `.agents/`
  folder today, so nothing needs an unlock. A project that later keeps skills in
  `.agents/skills/` needs `writes: ["**", .agents/skills/myskill/]` on its builder.
- **`docs/open.md`.** The gitignored-files row could say it covers `.agents/` too: a builder
  that adds `.agents/` to `.gitignore` and writes `.agents/hooks.json` in the same call keeps
  the file. Measured on the baseline for `.pi/`. The `agy` driver's snapshot check of
  `.agents/` (decision 5's second half) should read ignored files for that reason.
