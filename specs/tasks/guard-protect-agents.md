# Protect `.agents/` as a fixed factory file, so no agent can plant a hook there

Run it with `--worktree --base main`. It's the first of three guard runs in [the agy driver design](../../docs/designs/agy-driver.md), decision 5, and it stands on its own: it closes a hole whatever happens to the rest.

## What's wrong

Google's Antigravity CLI, `agy`, loads a workspace's `.agents/hooks.json` at the start of each session. The spike in [antigravity-acp.md](../../docs/research/antigravity-acp.md) (section 9, "Workspace hooks") showed what a hook planted there can do:

- A `PreToolUse` hook that returns `auto_approve` makes `agy` skip the client's permission request entirely. A command the client would deny runs.
- The hook's own command runs with no check at all. It isn't a tool call, so no other hook sees it.
- A hook written during a session doesn't load in that session. It loads in the next one, in the same folder.
- `--include-default-customizations=false` doesn't turn workspace hooks off.

SSSF runs a chain's agents one after another in the same worktree, and runs on one branch build on the last. So today a Claude Code or pi builder can write `.agents/hooks.json`, and the first `agy` session in that tree, in this run or a later one, loads it. SSSF doesn't run `agy` yet, but the driver will, and protecting `.agents/` only in repos whose roster names `agy` would leave a gap whenever the roster changes between runs. `.agents/` also holds skills and rules `agy` loads, which change what judges an agent the same way `.claude/` does.

`permissions.FACTORY_FILES` (`templates/adws/adw_modules/permissions.py:2108`) is SSSF's fixed list: `.claude/`, `.pi/`, `.mcp.json`, `justfile`, `sssf.just`, `local.just`, `.githooks/` and `adws/`. A roster can't drop an entry, and only an agent's own `writes` naming an entry unlocks it. `.agents/` isn't in it.

## The change

1. **Add `.agents/` to `FACTORY_FILES`,** next to `.pi/`, with a line in the comment above it: the hooks, skills and rules `agy` loads from a workspace, and a hook there can switch off the client's permission checks for the next session.
2. **The docs say so.** In `references/config.md`:
   - the "SSSF's fixed factory files" paragraph lists `.agents/`, with one sentence on why
   - the line "Claude Code and pi load `.claude/`, `.pi/` and `.mcp.json`" also names `agy` and `.agents/`
   - the "A project file under a fixed path needs an unlock" paragraph names `.agents/`, for a project that keeps its own skills there (`writes: ["**", .agents/skills/myskill/]`)

   Also check every other place in the skill that lists the fixed files, the agent prompts and the cookbooks included, and add `.agents/` where the others are named.

Nothing else changes. The prompts, messages and trace show `.agents/` through `permissions.protected()`, which reads the same list.

## The bar

- **Red on `main`, green after:** for each starter roster and each agent, a write to `.agents/hooks.json`, `.agents/skills/x/SKILL.md` and `.agents/rules/x.md` is refused after the call, and a new file there is rolled back (deleted). Add these as samples in `tests/test_factory_files.py`'s `FIXED_SAMPLES`, so `test_every_fixed_entry_has_a_sample` and `test_every_fixed_path_is_refused_to_every_agent` cover them, and add a rollback case modeled on `test_a_new_file_in_the_skill_is_deleted`.
- **Red on `main`, green after: the spellings.** `.Agents/hooks.json`, `.AGENTS/hooks.json` and the NFD and other folded spellings the existing spelling tests use are refused, the same as `.pi/` is. Add `.agents/` paths wherever `tests/test_factory_holes.py` lists `.pi/` samples (around line 283).
- **Green after: the unlock.** An agent whose `writes` names `.agents/skills/myskill/` may write `.agents/skills/myskill/SKILL.md`, and still not `.agents/hooks.json`. A `writes: ["**"]` alone unlocks nothing under `.agents/`.
- **The same as `main`:**
  - every other fixed entry is refused as before
  - normal work outside the fixed list is allowed
  - names that only look like it, such as `agents/x.md`, `.agents-old/x`, `src/.agents/x` and `x.agents/y`, get the same answer as on `main`
- **Stays green:** `tests/test_factory_files.py`, `tests/test_factory_holes.py`, `tests/test_secret_files.py`, `tests/test_failed_call_rollback.py`, and the chain's own tests (`pytest adws/tests`).

## Running the tests

From `.claude/skills/sssf`, run only the test files this change touches and the ones the bar names, with `-m 'not pushes and not host_only'`. Don't run the whole suite: the chain's verify step does that. Under agentsh, every command a test starts becomes an event, and the chain reads every event back after the build. Whole-suite runs in a build have made that read take most of an hour.

## Out of scope

- **The `agy` driver, its hook and its agentsh policy.** Later runs build them. That includes the snapshot check of `.agents/` before each `agy` call (decision 5's second half), which belongs in the driver.
- **A `.gemini/` folder in the workspace.** The spike didn't test whether `agy` reads one, so this run doesn't guess.
- **agentsh policy write-denies for `.agents/`.** The policies don't list the fixed files today. The `agy` policy run covers its own.

## For the engineer, after the merge

None of the installed projects has a `.agents/` folder today, so nothing there needs an unlock. A project that later keeps skills in `.agents/skills/` needs the unlock above in its builder's `writes`.
