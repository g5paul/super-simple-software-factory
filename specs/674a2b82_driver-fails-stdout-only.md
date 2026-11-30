# Make the subagents test driver fail stdout only, not stderr

## Summary

`driver.mjs` makes a stdout write fail by replacing `write` on the prototype `process.stdout` and `process.stderr` share when both are pipes. That breaks stderr's writes too. In a repo with a typeless `package.json` above the skill, node prints a warning to stderr while it loads `subagents.ts`, the warning hits the stub, and the driver dies. Two of the three `test_a_failed_stdout_write_kills_the_running_child` cases then fail for a reason that has nothing to do with `subagents.ts`.

The change is two files, both tests-side:

- `.claude/skills/sssf/tests/fixtures/subagents/driver.mjs`: the `throw` and `callback` stubs fail a write only when `this` is `process.stdout`, and pass any other stream's write to the original.
- `.claude/skills/sssf/tests/test_subagents_extension.py`: one new test, three cases, that runs the driver against a copy of `subagents.ts` below a typeless `package.json` in `tmp_path`.

Both paths are in the hub's `protected_files`, and `guard_builder`'s `writes` names both (`adws/adw_sssf_config/sssf.config.yaml`, lines 300 and 301). So both are builder steps. Nothing is left for the engineer.

No guard module changes. `subagents.ts` does not change.

## Baseline

`main` at `a04aa6f` ("Send the subagents test driver request through the guard chain"). Every finding below is judged against that commit. Planning ran on node v24.11.1 with pi 1.4.0 installed.

At the baseline, `tests/test_subagents_extension.py` has 28 tests and all 28 pass in the hub.

## What planning found

Everything here ran in a throwaway copy of the skill's `templates/`, `tests/fixtures/subagents/` and `tests/test_subagents_extension.py` under `/tmp/674a2b82-exp/proj/skill`, outside the repo. The repo tree was not changed.

| setup | result |
|---|---|
| baseline driver, nothing above the copy, whole file | 28 passed |
| baseline driver, `{}` in a `package.json` above the copy, whole file | 26 passed, 2 failed: `test_a_failed_stdout_write_kills_the_running_child[throw]` and `[callback]` |
| baseline driver, the new test | `[throw]` and `[callback]` fail, `[event]` passes |
| fixed driver, `{}` in a `package.json` above the copy, whole file plus the new test | all pass |
| fixed driver, nothing above the copy, whole file plus the new test | all pass |

How the two cases fail at the baseline:

- `[throw]`: node exits 1 on an unhandled `Error: stdout closed`.
- `[callback]`: node exits 1 on an unhandled `TypeError: cb is not a function`. The stub takes its second argument as the callback, and the write that carries the warning passes none.

**One correction to the request's bar.** It says the new case fails on `main` "with the `stdout closed` error". That is the `[throw]` case. The `[callback]` case fails with the `TypeError` above. Same cause, different message. The new test asserts the exit code, so both are red at the baseline either way.

**One correction to run e0875ba2's plan.** It says it read pi 1.5.0. The pi installed on this machine, the one `test_a_forwarded_line_reaches_fd_1_when_pi_has_taken_over_stdout` loads, is 1.4.0 (`@earendil-works/pi-coding-agent/package.json`). Its other claims were checked and hold: the reproduction, the fix, and what `output-guard.js` does.

### The tests still pin what they pinned

`subagents.ts` kills its children on a failed stdout write in three places, one per case:

| case | the kill it pins, in `subagents.ts` |
|---|---|
| `throw` | `catch { killAll(); }` around the write in `forward` |
| `callback` | `if (err) killAll();` in the write's callback |
| `event` | `process.stdout.on("error", () => killAll());` |

With the fixed driver, each kill was removed from the scratch copy of `subagents.ts` in turn, and then all three at once. The existing test and the new one were run each time:

| kill removed | existing test | new test |
|---|---|---|
| the `catch` one | `[throw]` red, other two green | `[throw]` red, other two green |
| the callback one | `[callback]` red, other two green | `[callback]` red, other two green |
| the `error` listener (replaced with an empty one) | `[event]` red, other two green | `[event]` red, other two green |
| all three | all three red | all three red |

Each red is the same assertion: `assert not run.marker.exists()`. The child ran its full sleep and wrote its marker. So each case still fails when its kill goes, and fails on the assertion that says the child was killed.

## Real runs: can a real pi run hit the same thing?

No. Checked by reading pi 1.4.0's shipped JavaScript.

- **`takeOverStdout` replaces `write` on the instance.** `dist/core/output-guard.js` does `process.stdout.write = (...) => rawStderrWrite(...)`. That sets an own property on the `process.stdout` object. The shared prototype's `write` is untouched. This is why `subagents.ts` line 180 can still reach the real one through `Object.getPrototypeOf(process.stdout)`.
- **stderr's `write` is never replaced.** The guard reads `process.stderr.write` once, bound, as `rawStderrWrite`, and assigns nothing on `process.stderr`. `restoreStdout` puts back the stdout instance property only.
- **Nothing else in pi patches either.** A search of pi's `dist/` and its `node_modules/` (`.js`, `.mjs`, `.cjs`) for an assignment to `process.stderr.write` or to `process.stderr`, to `Socket.prototype.write`, `WriteStream.prototype.write` or `Writable.prototype.write`, for `getPrototypeOf(process.std` and for `defineProperty(process.std` found nothing. `takeOverStdout` is called from `dist/main.js` and `dist/modes/rpc/rpc-mode.js` (and the bundled copy of the same code).
- **`subagents.ts` replaces nothing.** It calls the prototype's `write` with `process.stdout` as `this`. It assigns to neither stream and not to the prototype.

So in a real run stderr's `write` is the real one. Only the driver's stub broke it. No change to `subagents.ts` is needed and none is planned.

Limits of this check: it is a read of one pi version and a text search, not a real pi run. The request says nothing here starts a real pi. A later pi, or another extension loaded beside `subagents.ts`, could patch the prototype. Nothing SSSF ships does.

## Threat model

This change gives no agent a new ability and takes none away. It touches a test driver and a test file.

What matters here is what the tests are for. `test_a_failed_stdout_write_kills_the_running_child` pins a fail-closed rule in `subagents.ts`: when the parent pi can no longer forward a subagent's tool events to SSSF, the subagent is killed, so no child runs where SSSF's stream check can't see it. An agent runs as the engineer's own user. A child that kept running unseen could run any command that user can, with no `stop` rule watching.

The risk in changing the driver is a stub that no longer fails stdout's write. The three cases would then pass without testing the kill. The mutant runs above show that doesn't happen: with a kill removed, its case goes red.

What this can't stop at its level:

- The tests run `subagents.ts` in node with stubs for the pi packages, not in a real pi. A pi that changes how it loads extensions or guards stdout is not covered.
- An agent whose `writes` names these two paths (only `guard_builder`) can weaken the tests. The guard chain's reviewers are the check on that, not this change.

## Bar

Against `main` at `a04aa6f`:

- **Red at the baseline, green after.** The new test's `[throw]` and `[callback]` cases fail with the baseline `driver.mjs` and pass with the fixed one. `[event]` passes both ways, since it never stubs `write`.
- **The three existing cases** keep their names and assertions. They pass in the hub, and in a copy of the skill with a typeless `package.json` above it.
- **Every other test in `test_subagents_extension.py`** passes as at the baseline: 28 before, 31 after.
- **`subagents.ts`, `sssf_rules.ts` and every file under `.claude/skills/sssf/templates/` are byte-for-byte as at the baseline.**
- **Nothing an agent may do changes.** No guard module, agent prompt, rule or `protected_files` entry changes. So: no agent file is kept, no agent code is run and no engineer file is deleted or overwritten where the baseline does otherwise.
- **The tests still pin the kill.** Each of the three cases goes red when its kill is removed from a scratch copy of `subagents.ts`.
- **The new test writes only under `tmp_path`.** No `package.json` is written into the skill or the repo.

## Builder steps

Change exactly two files. Do not touch anything under `.claude/skills/sssf/templates/`.

### 1. `.claude/skills/sssf/tests/fixtures/subagents/driver.mjs`

In the header comment, replace the `DRIVER_FAIL` line:

```
// DRIVER_FAIL    throw | callback | event: make the stdout write fail
```

with:

```
// DRIVER_FAIL    throw | callback | event: make the stdout write fail (stderr's still works)
```

Replace these two lines:

```js
if (fail === "throw") proto.write = () => { throw new Error("stdout closed"); };
if (fail === "callback") proto.write = (_line, cb) => { cb(new Error("EPIPE")); return false; };
```

with:

```js
// A piped stdout and stderr share this prototype, so the stub fails stdout's writes only.
const realWrite = proto.write;
const failStdout = (failing) => function (...args) {
  return this === process.stdout ? failing(...args) : realWrite.apply(this, args);
};
if (fail === "throw") proto.write = failStdout(() => { throw new Error("stdout closed"); });
if (fail === "callback") proto.write = failStdout((_line, cb) => { cb(new Error("EPIPE")); return false; });
```

Leave the `const fail` and `const proto` lines above them, the `event` branch and the rest of the file as they are.

Why it has this shape. Keep all four when you write it:

- The wrapper is a `function`, not an arrow, so `this` is the stream the write was called on. `subagents.ts` calls `write.call(process.stdout, ...)`, so its writes still fail. `process.stderr.write(...)` arrives with `this === process.stderr` and goes to the real `write`.
- The stub stays on the prototype. `subagents.ts` reads `write` from the prototype, so a stub on the `process.stdout` instance would never be called and the cases would test nothing.
- `realWrite` is read before the stub is assigned.
- The error messages (`stdout closed`, `EPIPE`) are unchanged.

### 2. `.claude/skills/sssf/tests/test_subagents_extension.py`

Add this test straight after `test_a_failed_stdout_write_kills_the_running_child`, before the `# ── the child is bound to the call` comment. Leave the existing test, its three parameters and its assertions as they are. No new import is needed.

```python
@pytest.mark.parametrize("how", ["throw", "callback", "event"])
def test_a_failed_stdout_write_kills_the_child_below_a_typeless_package_json(run, how):
    # A package.json with no "type" above subagents.ts, as in an installed TypeScript repo: node
    # warns on stderr while it loads the file. A piped stdout and stderr share one prototype, so a
    # stub that failed every write there killed the driver on that warning.
    project = run.tmp / "project"
    (project / "harness").mkdir(parents=True)
    (project / "package.json").write_text("{}\n")
    copy = project / "harness" / "subagents.ts"
    shutil.copy(SUBAGENTS, copy)
    calls = [{"id": "x", "toolName": "bash", "input": {"command": "ls"}}]
    code, _, err = run.go(FAKE_PI_CALLS=json.dumps(calls), FAKE_PI_SLEEP="8000", DRIVER_FAIL=how,
                          DRIVER_TS=str(copy), NODE_NO_WARNINGS=None, NODE_OPTIONS=None)
    assert code == 0, err
    assert "MODULE_TYPELESS_PACKAGE_JSON" in err, err     # the warning fired and reached stderr
    assert not run.marker.exists()          # killed before its sleep ended
    assert "Subagent #1" in result_text(run)
```

Notes on the test:

- Only `subagents.ts` is copied. Its imports of the pi packages and `themeMap.ts` go to `stubs.mjs` through `hooks.mjs`, so the copy needs nothing beside it. The driver, `register.mjs` and the stand-in `pi` are used from the skill, as in every other test.
- Everything is written under `tmp_path` (`run.tmp`).
- `DRIVER_TS=str(copy)` overrides the default. `Run.env` applies the caller's values last.
- `NODE_NO_WARNINGS=None` and `NODE_OPTIONS=None` remove those variables from the driver's environment, so an operator who silences node's warnings still gets this one. Nothing in the skill's `templates/`, `tests/` or `scripts/` reads or sets `NODE_OPTIONS`.
- The `MODULE_TYPELESS_PACKAGE_JSON` assertion stays. Without it the test would go on passing while covering nothing if node stopped printing the warning. The cost: it fails on a node that drops or renames the warning. Then the failure shows stderr, and the fix is to find another way to make node write to stderr during the load. Checked on node v24.11.1 only.
- The test name is the one the second check below selects with `-k typeless_package_json`. Keep it.

### 3. Repeat the mutant check and report it

After steps 1 and 2 pass, show the bar's last line again with your own build. Work in a scratch folder outside the repo, such as a `mktemp -d` folder. Do not edit `subagents.ts` in the repo, even for a moment.

1. Copy `.claude/skills/sssf/templates/`, `.claude/skills/sssf/tests/fixtures/subagents/` and `.claude/skills/sssf/tests/test_subagents_extension.py` into `<scratch>/skill/`, keeping the same layout.
2. In the scratch `templates/harness_engineering/subagents.ts`, remove all three kills: change `catch { killAll(); }` in `forward` to an empty `catch {}`, delete `if (err) killAll();`, and change `process.stdout.on("error", () => killAll());` to `process.stdout.on("error", () => {});`.
3. From `<scratch>/skill`, run `uv run --no-project --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_subagents_extension.py -q -p no:cacheprovider -m 'not pushes and not host_only' -k failed_stdout`.
4. Expected: all six cases fail on `assert not run.marker.exists()`. It takes about a minute, since each child runs its full 8 seconds.

Say in your report what the run printed. If any case passes, stop and report it: the stub no longer fails stdout's write.

## Docs

Nothing outside the two files goes out of date.

- No README, `SKILL.md`, reference or cookbook page names `driver.mjs` or `DRIVER_FAIL`. The repo keeps no CHANGELOG.
- The `DRIVER_FAIL` line in `driver.mjs`'s header comment is updated in step 1.
- The module docstring of `test_subagents_extension.py` still describes the file.
- `adws/tests/test_guard_paths.py` names `driver.mjs` only as a protected path. It doesn't change.

For the documenter: no write-up under `app_docs/` names the driver or its stub, so none describes old behaviour.

## Verification

Run both from the repo root. The first is the repo's own skill test command, narrowed to the one file as the request asks. They need `node`. Without it the whole file is skipped.

```
uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_subagents_extension.py -q -p no:cacheprovider -m 'not pushes and not host_only'
```

Expected: 31 passed. At the baseline it prints 28 passed.

```
uv run --directory .claude/skills/sssf --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_subagents_extension.py -q -p no:cacheprovider -m 'not pushes and not host_only' -k typeless_package_json
```

Expected: 3 passed. At the baseline it exits 5, since no test has that name yet. So this one is red until the new test exists and green only when it passes.

Both commands were run from the repo root during planning and start. Both are declared as this plan's `checks`.

How each line of the bar is met:

1. **Red at the baseline, green after.** Shown in planning, in the table under "What planning found". To see it again, add the new test before editing `driver.mjs` and run the second command: `[throw]` and `[callback]` fail.
2. **The three existing cases pass in the hub.** The first command.
3. **The three existing cases pass under a typeless `package.json`.** Shown in planning with the fixed driver. To see it again, make the scratch copy from step 3 without the mutation, write `{}` to a `package.json` in the folder above `skill/`, and run step 3's command there. Never write a `package.json` in the repo.
4. **Every other test passes as at the baseline.** The first command: 31 passed.
5. **Everything under `templates/` is as at the baseline.** For the reviewer, by hand: `git diff --stat a04aa6f -- .claude/skills/sssf/templates` prints nothing. It is not a build check, because SSSF rejects checks that compare the tree with git.
6. **Nothing an agent may do changes.** The run's diff holds the two files in the builder steps, and this spec.
7. **The tests still pin the kill.** Builder step 3, and the table under "The tests still pin what they pinned".

The whole skill suite runs in the chain's own verify step and is not part of these checks.

## Out of scope

Old holes and open questions this change leaves as they are:

- The `MODULE_TYPELESS_PACKAGE_JSON` warning itself, and whether `subagents.ts` should have its own `"type"`.
- How `sssf-update` lists changed test modules for a project to rerun.
- Any change to `subagents.ts`. The real-run check found no need for one.
- A later pi, or a third-party extension, that patches `write` on the shared prototype. Nothing SSSF ships does, and no test here would catch it.
- The driver stays a node stand-in for pi. That a real pi kills the child on a failed stdout write is not tested here.
- The `event` case never stubbed `write` and is unchanged.
- The new test depends on node printing the warning. Planning checked node v24.11.1 only.

## For the engineer

Nothing. Both changed paths are in `guard_builder`'s `writes`.

Planning left throwaway files in `/tmp/674a2b82-exp/`, outside the repo. They can be deleted.
