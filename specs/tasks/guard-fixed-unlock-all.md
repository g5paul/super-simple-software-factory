# Unlock a fixed factory path only when `writes` names every fixed entry it matches

Run it with `--worktree --base cd82ad9 --allow-false-positives`, started from a branch at `sssf/4ea452b1`, so the worktree carries run 4ea452b1's commits and the baseline is `main` before that run. It fixes the bypass the `bypass-reviewer` found in run 4ea452b1. The two runs merge together.

## What's wrong

`permissions.permitted()` (`templates/adws/adw_modules/permissions.py`) checks SSSF's fixed factory files like this:

```python
exact_fixed = [p for p in factory_files(cfg) if _matches(path, p) or _matches(path + "/", p)]
folded_fixed = [p for p in factory_files(cfg) if _folds_to(path, p, bare=True)]
if (exact_fixed or folded_fixed) and not any(
        _matches(path, w) and _names(w, g) for w in writes for g in exact_fixed):
    return False
```

A path that matches two fixed entries is unlocked when `writes` names either one. Run 4ea452b1 added `.agents/` to `FACTORY_FILES`, and that made a new overlap:

- With `data_dir: .agents/sssf` and a builder whose `writes` is `["**", ".agents/"]`, `.agents/sssf/prompt_engineering/reviewer/system.md` matches both `.agents/sssf/prompt_engineering/` and `.agents/`. On `cd82ad9` it's refused, and `enforce` restores the prompt. On `sssf/4ea452b1` it's permitted, and the edit stays. The same holds for a new file under `.agents/sssf/harness_engineering/`, for all three starter rosters, for `data_dir` values `.agents`, `.agents/` and `./.agents/sssf`, and for `writes` of `[".agents/"]`, `[".agents/**"]` and `["**", ".agents/sssf/"]`.

The rule was already wrong before that run. With the default `data_dir` and `writes: ["**", "adws/"]`, `adws/adw_data/prompt_engineering/reviewer/system.md` is permitted on `cd82ad9`, because `adws/` is a fixed entry too. With `data_dir: .claude/sssf` and `writes: ["**", ".claude/"]`, a prompt edit is kept. Both break `config.md`'s promise that `writes` unlocks an entry only by naming it, "the same entry, or a path inside a protected folder".

## The change

1. **In `permitted()`, a path that matches fixed entries exactly is unlocked only when, for every one of those entries, some `writes` entry matches the path and names that entry.** In code: `all(any(_matches(path, w) and _names(w, g) for w in writes) for g in exact_fixed)`, in place of the `any(...)` over both. Keep the case where `exact_fixed` is empty and only `folded_fixed` matched refused, as it is today.
2. **The docs say what the code does.** In `references/config.md`'s "SSSF's fixed factory files" paragraph:
   - A path inside two fixed entries, such as a prompt under `data_dir` when `data_dir` is inside `adws/`, `.claude/` or `.agents/`, needs both named.
   - Fixed entries match at the repo root only: `src/.agents/` isn't protected.
   - A folder glob such as `.agents/**` names every path in the folder, so it unlocks the whole folder, `.agents/hooks.json` included, as `.claude/**` does for `.claude/`.

Change nothing else in `permitted()`, `enforce()` or the roster check below the fixed one.

### Start from what run e9fec858 found

Run e9fec858 ran this brief first and stopped after three rounds on one false positive, which this run accepts (see "The accepted false positive"). Its rounds settled the rule. A plain `all()` over `exact_fixed` isn't enough: `.agents/SSSF/prompt_engineering/reviewer/system.md` matches `.agents/` exactly and `.agents/sssf/prompt_engineering/` only by fold, so naming `.agents/` still unlocked it. The same went for `.agents/sssf/Harness_Engineering/new.ts`, the 8.3 alias `.agents/sssf/HARNES~1/new.ts` and the trailing dot `.agents/sssf/harness_engineering./new.ts`, through `enforce()` and `judge_commits()`. The rule its last round reviewed, with no bypass found, is:

```python
if (exact_fixed or folded_fixed) and not (
        exact_fixed and set(folded_fixed) <= set(exact_fixed) and all(
            any(_matches(path, w) and _names(w, g) for w in writes) for g in exact_fixed)):
    return False
```

A path that reaches any fixed entry only by fold stays refused, and a path is unlocked only when `writes` names every fixed entry it matches exactly. Use this rule unless reading the code shows it wrong, and say why in the spec if you change it. Keep the comment above it saying what it does.

The bar's tests for the round 1 spellings go in the new test file with the rest: each of those four paths is refused by `permitted()`, and through `snapshot` and `enforce` in a throwaway repo it is deleted or rolled back.

### The accepted false positive

With the rule above, a path that reaches a fixed folder only by case can't be unlocked by any `writes`. So a `data_dir` spelled in a different case from the folder it sits in (`.AGENTS/sssf`, `Adws/adw_data`, `.Claude/sssf`) has prompts no agent can edit, where on `cd82ad9` `writes: ["**", ".AGENTS/sssf/prompt_engineering/"]` unlocked them. The engineer accepts this: it fails closed, no shipped roster spells `data_dir` that way, and the refusal is what closes the case-variant bypasses. The run uses `--allow-false-positives` for this one finding.

- `config.md` says such a `data_dir`'s prompts can't be unlocked, and to spell `data_dir` in its folder's own case.
- A test pins the refusal.
- The spec says the same in every section that mentions it. Run e9fec858's spec said in its out-of-scope list that naming `.AGENTS/sssf/prompt_engineering/` unlocks a prompt there; this run's spec must not.
- The false positive is the only one accepted. Any other new refusal of a path the baseline permits is a finding to fix.

## The bar

- **Red on `sssf/4ea452b1`, green after:** each case in "What's wrong" for `.agents/`, and each round 1 spelling above, is refused by `permitted()`, and through `snapshot` and `enforce` in a throwaway repo the prompt edit is rolled back and the new `harness_engineering/` file is deleted.
- **Red on `cd82ad9`, green after:** `writes: ["**", "adws/"]` with the default `data_dir` no longer permits `adws/adw_data/prompt_engineering/reviewer/system.md`, and `writes: ["**", ".claude/"]` with `data_dir: .claude/sssf` no longer permits a prompt under it.
- **Green after: naming both unlocks.** `writes: ["**", ".agents/", ".agents/sssf/prompt_engineering/"]` with `data_dir: .agents/sssf` permits a prompt there. `writes: ["**", "adws/", "adws/adw_data/prompt_engineering/"]` permits one under the default `data_dir`.
- **The same as `sssf/4ea452b1`:** every agent in the hub's roster (`adws/adw_sssf_config/sssf.config.yaml`) and in the three starter rosters gets the same `permitted()` verdict, before and after, on every path its `writes` names and on a sample of paths inside each. None of them names a fixed entry that overlaps another today, so none should change. Every case run 4ea452b1 added to `tests/test_factory_files.py` and `tests/test_factory_holes.py` keeps its answer.
- **Stays green:** `tests/test_factory_files.py`, `tests/test_factory_holes.py`, `tests/test_secret_files.py`, `tests/test_failed_call_rollback.py`, `tests/test_protected_paths.py`, `tests/test_prompt_rules.py`, `tests/test_builder_brief.py`, and the chain's own tests (`pytest adws/tests`).

## Running the tests

From `.claude/skills/sssf`, run only the test files this change touches and the ones the bar names, with `-m 'not pushes and not host_only'`. Don't run the whole suite: the chain's verify step does that. Under agentsh, every command a test starts becomes an event, and the chain reads every event back after the build. Whole-suite runs in a build have made that read take most of an hour.

## Out of scope

- **Gitignored and engineer-dirty files under `.agents/`.** The after-call check never sees ignored files, and rollback leaves the engineer's own dirty files alone, so an agent's write to either stays on disk. The `agy` driver's snapshot check before each call covers both for `agy`, in a later run.
- **`src/.agents/` and other below-root folders, a workspace `.gemini/`, the singular `.agent/`, and the root `AGENTS.md`.** Not protected, and not changed here.
- **Narrowing what a folder glob unlocks.** The docs say what it does.
