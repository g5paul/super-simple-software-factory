# Make the subagents test driver fail stdout only, not stderr

Run it with `--worktree --sandbox openshell`, on the hub's own config. The change is in the skill's tests, not guard code: `.claude/skills/sssf/tests/fixtures/subagents/driver.mjs` and `.claude/skills/sssf/tests/test_subagents_extension.py`. The extension it tests, `.claude/skills/sssf/templates/harness_engineering/subagents.ts`, doesn't change.

## What's wrong

`test_a_failed_stdout_write_kills_the_running_child[throw]` and `[callback]` fail every time when a `package.json` with no `"type"` field sits in a folder above the skill. That's every installed TypeScript repo. A project session found it on 2026-11-30 after updating to 1abaff2. In the hub, and in a repo with no `package.json` above the skill, all three cases pass.

The cause, found in the hub with two throwaway copies of the skill:

1. `driver.mjs` makes the stdout write fail by replacing `write` on `Object.getPrototypeOf(process.stdout)`. It does that because `subagents.ts` (line 180) calls the prototype's `write` directly, to get past pi's output guard.
2. When stdout and stderr are both pipes, they share that prototype. So the stub breaks stderr's `write` too.
3. With a typeless `package.json` above it, node prints a `MODULE_TYPELESS_PACKAGE_JSON` warning ("Module type of ... subagents.ts is not specified ... Reparsing as ES module") while loading `subagents.ts`. The loader thread that `--import register.mjs` starts writes it to stderr, hits the stub, and node exits 1 on an unhandled `Error: stdout closed`.
4. The `event` case passes because it fails stdout by emitting `error`, not by stubbing `write`.

Either `NODE_NO_WARNINGS=1` or `"type": "module"` in the stand-in `package.json` made all three cases pass. Neither is the fix: the test should hold whatever sits above the skill.

## The change

1. **The stub fails stdout only.** In `driver.mjs`, the `throw` and `callback` stubs fail a write whose `this` is `process.stdout`, and pass any other stream's write to the original `write`. The three cases keep their names and what they assert.
2. **A test that would have caught it.** A case, or a parameter on the existing test, that runs the driver against a copy of `subagents.ts` placed under a folder with a typeless `package.json`, so the warning fires. Copy what the run needs into `tmp_path`; don't write a `package.json` into the skill or the repo.
3. **Real runs.** Say in the spec whether a real pi run can hit the same thing: whether pi's `output-guard.js` (`takeOverStdout`, which `test_a_forwarded_line_reaches_fd_1_when_pi_has_taken_over_stdout` loads) replaces `write` on the instance or on the shared prototype, and whether anything in a real run stubs or breaks stderr's `write`. If it can, the spec says so and stops there: a change to `subagents.ts` is a separate request.

## The bar

- **Red on `main`, green after:** the new case fails on `main` with the `stdout closed` error and passes with the fix.
- **The three existing cases** pass in the hub as before, and in a copy of the skill with a typeless `package.json` above it.
- **Every other test in `test_subagents_extension.py`** passes as on `main`.
- **`subagents.ts`, `sssf_rules.ts` and every file under `templates/` are as on `main`.**

## Running the tests

Run only `tests/test_subagents_extension.py`, from `.claude/skills/sssf`, with `-m 'not pushes and not host_only'`, and leave the whole suite to verify. The tests need `node`. Nothing here starts a real pi or `claude -p`.

## Out of scope

- The `MODULE_TYPELESS_PACKAGE_JSON` warning itself, and whether `subagents.ts` should have its own `"type"`.
- How `sssf-update` lists changed test modules for a project to rerun.
