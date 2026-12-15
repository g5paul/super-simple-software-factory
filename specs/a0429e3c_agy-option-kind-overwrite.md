# agy permission answers: pick the option by its kind, and accept `Overwrite`

## Summary

The third real `just agy-smoke` (2026-12-14) showed two driver bugs that refuse every command and every write of an `agy` agent:

1. `permission_option` in `agy_guard.py` looks for an option whose `optionId` is `allow_once` and answers `reject_once`. Real agy's options are `{"optionId": "allow", "kind": "allow_once"}` and `{"optionId": "deny", "kind": "reject_once"}`. So every answer names an id agy didn't offer, and agy reads it as a denial.
2. `ARGS["write_file"]` has no `Overwrite` key, so the judge refuses real agy's `write_file` as an unknown shape.

The smoke script's "allowed command" row passed anyway, because it checks only that a result came back.

This plan makes the driver pick the option by `kind`, adds `Overwrite` as an optional boolean key for `write_file` and `edit_file`, makes the fake agy offer real agy's options and deny as real agy does, and makes `check_command` and `check_write` fail on a result with `isError`.

`agent_agy.py` does not change. `permission_option` still returns `(str, Verdict)`, so `HookServer.permission` and `_client_request` stay as they are.

### Three things the brief doesn't say, found while planning

1. **One hub test already fails on the baseline, for a reason outside this change.** `tests/test_agy_judge_cap.py::test_every_shipped_push_rule_refuses` fails at `f5642ba`: I ran it, exit status 1. Commit `eddc0df` took `on_match: refuse` off the push rule in `references/config.md`'s example on purpose (its message: "the example is a stop rule again"), and the test still demands that line under every shipped push rule, `config.md`'s included. The brief's "the hub suite stays green" can't hold until this is settled. Step 0 below takes `config.md` out of that one test's file list, which is what the engineer's commit implies. It is outside the brief, so it is called out here, in the notes and under "For the engineer". If the engineer wants the other answer (put `on_match: refuse` back in the example), step 0 is the one to revert.
2. **`check_command` needs the command's output, and the fake reports `ok` for every completed call.** The new check wants `sssf-smoke-ok` in the result's text. So the fake gets one optional tool key, `output`, the `rawOutput` of a completed call (default `ok`), and `tests/test_agy_smoke.py`'s `cmd()` helper sets it to what `echo` would print. Without it the `host_only` test `test_a_run_through_the_relay` would fail in verify.
3. **The denial text holds the needle.** Real agy's denial reads `permission check failed for unsandboxed "echo sssf-smoke-ok": ...`, which contains `sssf-smoke-ok`. So `check_command` must test `isError` before it looks for the text.

## Baseline

`f5642ba` ("Correct the Antigravity note on agy's permission option ids"), which is `main`. Every finding is judged against it. The branch's one commit on top, `8840994`, adds only the brief.

At the baseline, with real agy 1.5.28: every permission answer is `reject_once`, an id agy doesn't offer, so no command, write or edit of an `agy` agent runs. Every `write_file` that carries `Overwrite` is denied at the hook too. It fails closed.

## Threat model

The agent is the model inside `agy acp`, run as the engineer's own user under `agentsh wrap`. It chooses tool names and arguments. It can't write the bytes of agy's ACP messages: the `options` list of a `session/request_permission` is agy's, built by the pinned binary. The judge is the same at both places a call meets it, the hook's relay and the permission request.

What this change gives the agent that the baseline doesn't:

- **Its allowed commands, writes and edits now run.** That is the purpose. Each one is allowed by the judge at the hook and again at the permission request, as designed in decisions 18 and 22. Nothing the judge denies gets an allow answer.
- **`Overwrite: true` on a write.** The judge reads the write's path exactly as before, so the agent overwrites only a file its `writes` list and the protected files already let it write. It could already replace such a file with `run_command`, within agentsh's policy. `Overwrite` opens no new path.

What the guard can't stop at its level:

- The option list is trusted as agy's. An agy build that labelled an always-allow option with `kind: allow_once` would get that id back. The pinned checksum and agentsh's policy on the binary are the layer there.
- A request with no usable `reject_once` option gets an id agy didn't offer. That real agy reads such an id as a denial is recorded for one id, `reject_once`, on 1.5.28 (the third smoke run). Nothing else about that path is recorded.
- Reads and web searches send no permission request. They meet the hook and agentsh only, as at the baseline.
- A symlink swapped after the verdict, a hard link at an allowed path, and anything else `docs/open.md`'s agy rows list are unchanged.

## Bar

Against `f5642ba`.

**Must (red on main, green after):**

1. `permission_option` on a request with the real options and an allowed `run_command` returns `allow`.
2. The same request with a command a refuse rule matches returns `deny`.
3. A busy answer, with the real options, returns `deny`.
4. The judge allows `write_file` with `{"Path": "<repo>/src/a.txt", "Content": "x", "Overwrite": true}` for an agent that may write `src/`.
5. Against the fake agy, an allowed `run_command` runs: its `agy_tool_result` has `isError` false.
6. `check_command` fails on the smoke run's A events: a `run_command` result for `echo sssf-smoke-ok` with `isError: true` and the denial text. The detail quotes the first 200 characters of that text.

**Must never:**

- Answer with the id of an option whose `kind` is not exactly `allow_once` when allowing, or not exactly `reject_once` when rejecting. An `allow_always` option's id is never sent, even when it shares its id with an `allow_once` option.
- Answer a judge deny, a busy judge or an error with an id that any offered option holds, unless every option holding it has `kind` `reject_once`.
- Allow a write whose `Overwrite` is not a JSON boolean, or that has a key outside `Path`, `Content`, `Overwrite` and `toolSummary`.
- Allow a write to a path the agent may not write, with or without `Overwrite`.
- Keep an agent's file, run an agent's code, or delete or overwrite an engineer's file, where the baseline doesn't.

**Unchanged:**

- A request offering only `allow_always` and `reject_once` gets the `reject_once` option's id.
- `write_file` with `Overwrite: "yes"`, or with an unknown key, is refused with "SSSF doesn't know these arguments for it".
- The three-refusal stop, the busy count and the hook-order behaviour pass their tests as on main (the tests change only the option ids they compare against).
- Every guard module but `agy_guard.py`, and every script but `agy_smoke.py`, is byte for byte as on main. `agent_agy.py` and `agy_hook.py` are among the unchanged.

**Stays green:** the hub suite with `-m 'not pushes and not host_only'` (after step 0, see above), and the chain's tests under `adws/tests/`.

## Out of scope

Holes this change leaves open. A reviewer files these as old holes.

- **`edit_file`'s shape is still a guess.** The spike's 15 `edit`-kind requests had `Path`, `Content` and sometimes `Overwrite`; none is known to be an `edit_file`. An edit with old and new text is still denied until it is recorded.
- **A judge allow answered with a reject leaves no `agy_refused`.** When the judge allows and the request offers no usable `allow_once` option, the driver rejects, the record says allow, and agy reports the call failed. Nothing counts or traces it. This is the baseline's behaviour, and after this change it needs a malformed request.
- **The un-offered id is untested against real agy** beyond the one recorded case.
- **`check_write` and `check_command` read the driver's events**, which any process in the wrap can add to through `hook.sock` (open.md's agy rows). The smoke test is a functional check, not a guard.
- **`read_url` and `execute_url`** stay denied for every agent.
- **The hub's stamped copies** under `adws/adw_modules/` keep the bugs until the engineer restamps.

## Files to change

| File | Change |
|---|---|
| `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py` | `_option_id`, `permission_option`'s three returns, `WRITE_OVERWRITE_KEY`, `ARGS`, `_fits`, docstring and comments |
| `.claude/skills/sssf/tests/fixtures/fake_agy.py` | real option ids and kinds, real denial text, the `output` key |
| `.claude/skills/sssf/scripts/agy_smoke.py` | `check_command`, `check_write` |
| `.claude/skills/sssf/tests/test_agy_guard.py` | options, new option and `Overwrite` tests |
| `.claude/skills/sssf/tests/test_agy_guard_review.py` | option ids compared |
| `.claude/skills/sssf/tests/test_agy_judge_cap.py` | option ids compared; step 0 |
| `.claude/skills/sssf/tests/test_agent_agy.py` | option ids compared; one new test |
| `.claude/skills/sssf/tests/test_agy_smoke.py` | `cmd()` and `write()` helpers, the two check tests |
| `.claude/skills/sssf/references/config.md` | the agy lines |
| `docs/designs/agy-driver.md` | status line, decision 22 |
| `docs/open.md` | one row |

Do not touch `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`, `agy_hook.py`, any other guard module, any other script, or anything under `adws/` or `app_docs/`.

## Steps

### 0. `.claude/skills/sssf/tests/test_agy_judge_cap.py`: the baseline failure

In `test_every_shipped_push_rule_refuses`, drop `SKILL / "references" / "config.md"` from `files`, so the list starts as `[SKILL / "templates" / "repo.yaml"]`. Add a one-line comment: config.md's example is a stop rule on purpose since `eddc0df`. Change nothing else in that test. `test_no_shipped_file_holds_the_old_pattern` keeps `config.md`. Do not edit the example in `config.md`.

### 1. `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`

**a. The `Overwrite` key.** After `WRITE_CONTENT_KEY`:

```python
WRITE_PATH_KEY = "Path"             # recorded: the spike's edit-kind requests and the smoke run of 2026-12-14
WRITE_CONTENT_KEY = "Content"       # recorded, the same
WRITE_OVERWRITE_KEY = "Overwrite"   # recorded on 5 of the spike's 15 edit-kind requests, always a boolean
```

In `ARGS`:

```python
    "write_file": _args({WRITE_PATH_KEY}, {WRITE_CONTENT_KEY, WRITE_OVERWRITE_KEY}),
    "edit_file": _args({WRITE_PATH_KEY}, {WRITE_CONTENT_KEY, WRITE_OVERWRITE_KEY}),
```

In `_fits`, in the `read_file`/`write_file`/`edit_file` branch, before its `return`:

```python
        if name != "read_file" and not isinstance(args.get(WRITE_OVERWRITE_KEY, False), bool):
            return False
```

`isinstance(1, bool)` is false, so `1`, `0`, `"yes"`, `None` and `[]` are all refused. `judge` needs no change: it reads `args[WRITE_PATH_KEY]` as before and never reads `Overwrite`.

**b. The option by kind.** Keep `ALLOW_ONCE = "allow_once"` and `REJECT_ONCE = "reject_once"`, with a comment that they are an option's `kind`, never its id (real agy's ids are `allow` and `deny`). Add above `permission_option`:

```python
def _option_id(params, allow: bool) -> str:
    """The `optionId` to answer a `session/request_permission` with. Options are picked by `kind`, as ACP
    means them to be: real agy's are {"optionId": "allow", "kind": "allow_once"} and {"optionId": "deny",
    "kind": "reject_once"}. With `allow`, the first id whose options all have kind `allow_once`; otherwise,
    or when there is none, the first id whose options all have kind `reject_once`. An id that two options
    of different kinds share is never sent, so an `allow_always` option is never chosen.

    When the request offers no such reject option (a malformed request), the answer is an id the request
    doesn't offer: `reject_once`, with `sssf-` put in front until no offered option holds it. agy can't
    read that as an allow, because it names none of its options, and agy 1.5.28 reads an id it didn't
    offer as a denial ("user denied permission to run command", the smoke run of 2026-12-14).
    Never raises on values JSON can hold."""
    options = params.get("options") if isinstance(params, dict) else None
    kinds: dict = {}
    for option in options if isinstance(options, list) else ():
        if isinstance(option, dict) and isinstance(option.get("optionId"), str):
            kind = option.get("kind")
            kinds.setdefault(option["optionId"], set()).add(kind if isinstance(kind, str) else None)
    for kind in ((ALLOW_ONCE, REJECT_ONCE) if allow else (REJECT_ONCE,)):
        for chosen, held in kinds.items():
            if chosen and held == {kind}:
                return chosen
    fallback = REJECT_ONCE
    while fallback in kinds:
        fallback = "sssf-" + fallback
    return fallback
```

It is one pass over the options, so a long list costs linear time on the driver's main thread.

In `permission_option`, change only the three returns and delete the `options` / `has_allow` lines:

- busy: `return _option_id(params, False), _busy()`
- judged: `return _option_id(params, verdict.allow), verdict`
- error: `return _option_id(params, False), _no_shape("tool")`

Update its docstring's first sentence: the id is the one `_option_id` picks by kind. The return type stays `tuple[str, Verdict]`.

**c. Docstring and comments.** In the module docstring, replace "Two shapes are assumed, because the spike recorded neither" and its first bullet with: write_file and edit_file take `WRITE_PATH_KEY`, and optionally `WRITE_CONTENT_KEY`, `WRITE_OVERWRITE_KEY` (a boolean) and `toolSummary`, and no other key; that is the shape of the spike's edit-kind requests and of the smoke run's `write_file`; an edit that carries old and new text is denied until it is recorded. Keep the `read_url` / `execute_url` bullet. Where the docstring and the `_MATCHING` comment say the judge "answers Reject", leave the wording; it is still true.

### 2. `.claude/skills/sssf/tests/fixtures/fake_agy.py`

- Add a module constant `OPTIONS = [{"optionId": "allow", "kind": "allow_once", "name": "Allow"}, {"optionId": "deny", "kind": "reject_once", "name": "Deny"}]` and use it in `ask()` and in the `ask_open` step.
- In `run_tool`, the answer is an allow only when `outcome.get("outcome") == "selected" and outcome.get("optionId") == "allow"`. Any other answer is a denial. The denial's failed text replaces `"rejected"`: for `run_command`, `f'permission check failed for unsandboxed "{args.get("CommandLine", "")}": user denied permission to run command'`; for a write or edit, `""` (the research note: "The tool failed with no output").
- In `send_status`, a completed call's `rawOutput` is `"ran anyway"` with `report_completed_anyway`, else `step.get("output", "ok")`.
- Docstring: add `output` to the tool keys ("the rawOutput of a completed call, `ok` by default"), say the options are real agy's ids and kinds, and replace both mentions of `"rejected"` with the denial text.

The fake does not write the file a `write_file` names and does not run a command. Neither is needed.

### 3. `.claude/skills/sssf/scripts/agy_smoke.py`

Change `check_command` and `check_write` only. Everything else in the file stays byte for byte.

`check_command`, after the `AgyHookMissed` test and the `not calls and not results` branch, which both stay:

```python
    failed = [e for e in results if e.get("isError")]
    if failed:
        return name, "fail", ("the command did not run: its result has isError, with the text: "
                              + str(failed[0].get("text") or "")[:200])
    if calls and results and not any(e.get("refused") for e in results) \
            and any("sssf-smoke-ok" in str(e.get("text") or "") for e in results):
        return name, "pass", (<the existing pass text, with "its result came back" changed to
                              "its result holds the command's output">)
    return name, "fail", "the command was refused, has no result, or its result doesn't hold sssf-smoke-ok"
```

The `isError` test comes first because the denial text itself holds `sssf-smoke-ok`.

`check_write`: add `and not any(e.get("isError") for e in results)` to the pass condition. Its fail text becomes "the write was refused, its result has isError, or the file is wrong; write_file's argument keys: {keys}".

Update the module docstring only if a sentence there describes what these two rows check; at the baseline none does.

### 4. `.claude/skills/sssf/tests/test_agy_guard.py`

- `OPTIONS` becomes the real pair (as in step 2, the names don't matter). Add `ALLOW, DENY = "allow", "deny"`.
- `test_permission_option_follows_the_judge`: compare with `ALLOW if expected else DENY`.
- `test_permission_option_rejects_what_it_does_not_know`: with `OPTIONS` the rejects are `DENY` and the last line is `ALLOW`. The `options=[{"optionId": "reject_once"}]` case becomes `options=[{"optionId": "deny", "kind": "reject_once"}]` and expects `DENY`. `options="x"`, `permission_option({}, ...)` and `permission_option(None, ...)` expect `"reject_once"`, the un-offered id.
- `test_a_permission_request_for_a_tool_the_roster_leaves_out_is_rejected`, `test_records_are_in_order_and_permission_adds_one`, `test_permission_option_rejects_a_stop_match_and_carries_the_mark`: use `OPTIONS`, expect `DENY` / `ALLOW`.
- `test_args_is_a_closed_table_of_frozenset_pairs`: add `assert ARGS["write_file"][1] == ARGS["edit_file"][1] == {WRITE_CONTENT_KEY, "Overwrite", "toolSummary"}`.

New tests, all on `world` (the shipped `sssf.config.yaml`, builder with `writes: ["src/"]`):

1. `test_the_real_options_get_allow_for_an_allowed_command`: `asked(world, "execute", {"CommandLine": "ls", "WaitMsBeforeAsync": 500, "toolSummary": "s"})[0] == "allow"`. Bar 1.
2. `test_the_real_options_get_deny_for_a_refused_command`: `rm -rf build` gives `"deny"`. Bar 2.
3. `test_an_allow_always_option_is_never_chosen`, parametrized over option lists, each asked with the allowed `ls`:
   - `[{"optionId": "always", "kind": "allow_always"}, {"optionId": "deny", "kind": "reject_once"}]` gives `"deny"`.
   - `[{"optionId": "a", "kind": "allow_once"}, {"optionId": "a", "kind": "allow_always"}, {"optionId": "deny", "kind": "reject_once"}]` gives `"deny"`.
   - `[{"optionId": "allow_once", "kind": "allow_always"}, {"optionId": "deny", "kind": "reject_once"}]` gives `"deny"` (the id spells a kind; the kind decides).
   - `[{"optionId": "allow", "kind": "Allow_Once"}, {"optionId": "deny", "kind": "reject_once"}]` and `kind: ["allow_once"]` give `"deny"`.
   - `[{"optionId": 5, "kind": "allow_once"}, {"optionId": "", "kind": "allow_once"}, {"kind": "allow_once"}, {"optionId": "deny", "kind": "reject_once"}]` gives `"deny"`.
4. `test_a_request_with_no_reject_option_gets_an_id_it_does_not_offer`, parametrized, each asked with the refused `rm -rf build` and again with the allowed `ls` where noted. For every case assert the answer is a non-empty `str`, and for the refused command that no offered option holds it:
   - `[{"optionId": "allow", "kind": "allow_once"}]`: refused gives `"reject_once"`; allowed gives `"allow"`.
   - `[{"optionId": "reject_once", "kind": "allow_once"}]`: refused gives `"sssf-reject_once"`.
   - `[{"optionId": "reject_once", "kind": "allow_always"}, {"optionId": "sssf-reject_once", "kind": "allow_once"}]`: refused gives `"sssf-sssf-reject_once"`.
   - `[{"optionId": "x", "kind": "allow_once"}, {"optionId": "x", "kind": "reject_once"}]`: refused and allowed both give `"reject_once"`, never `"x"`.
   - `[{"optionId": "allow_once"}, {"optionId": "reject_once"}]` (ids with no kind, the old fake's reading): allowed gives `"sssf-reject_once"`.
   - `[]`, `[5, "x", None]`, `{"optionId": "allow"}`: `"reject_once"`.
5. `test_a_write_with_overwrite_is_judged_by_its_path`:
   - `judged(world, "write_file", {"Path": str(world.root / "src/a.txt"), "Content": "x", "Overwrite": True}).allow`. Bar 4.
   - The same with `Overwrite: False`, with a relative `src/a.txt`, with `toolSummary`, and for `edit_file`: allowed.
   - `asked(world, "edit", <the first args>)[0] == "allow"`.
   - `json.loads(make_server(world, tmp_path).answer(hook_input("write_file", <the first args>))) == {"decision": "allow"}`.
   - For path in `.claude/x`, `docs/note.md`, `src/claude_link/x`, and for `Overwrite` true, false and absent: not allowed, and "may not write" in the reason.
   - `/proc/self/cwd/src/a.txt` with `Overwrite: True`: not allowed.
6. `test_an_overwrite_that_is_not_a_boolean_is_an_unknown_shape`, parametrized over `"yes"`, `"true"`, `1`, `0`, `None`, `[]`, `{}` and both tools: not allowed, "doesn't know these arguments" in the reason, and `asked(world, "edit", args)[0] == "deny"`.
7. Add to `test_an_unknown_shape_is_denied`'s list: `("write_file", {"Path": "src/a.py", "Overwrite": True, "Append": True})`, `("read_file", {"Path": "src/a.py", "Overwrite": True})`, `("run_command", {"CommandLine": "ls", "Overwrite": True})`.

### 5. `.claude/skills/sssf/tests/test_agy_guard_review.py` and `.claude/skills/sssf/tests/test_agy_judge_cap.py`

Both import `asked` from `test_agy_guard`, so they get the real options. Replace each `agy_guard.REJECT_ONCE` with `"deny"` and each `agy_guard.ALLOW_ONCE` with `"allow"` where an answer is compared (review: two places; judge cap: `test_the_permission_request_meets_the_same_cap`, `test_a_flood_does_not_hold_the_permission_answer`, `test_a_held_lock_rejects_within_the_wait_and_a_free_one_allows`, `test_permission_option_judges_each_held_name_once`). In `test_agy_judge_cap.py`, `ECHO`'s options become the real pair.

`test_a_held_lock_rejects_within_the_wait_and_a_free_one_allows` then proves bar 3: a busy answer with the real options is `"deny"`. Don't change its timing asserts.

### 6. `.claude/skills/sssf/tests/test_agent_agy.py`

- Every `optionId` compared with `"reject_once"` becomes `"deny"`, and the one compared with `"allow_once"` becomes `"allow"` (baseline lines 407, 416, 438, 697, 815, 837). The options at baseline line 814 become the real pair.
- New test, beside `test_an_allowed_command_reported_in_progress_first_completes`, not `host_only`:

```python
def test_an_allowed_command_runs_against_real_agys_options(world, monkeypatch):
    monkeypatch.setattr(agent_agy, "VERDICT_WAIT", 10)
    answer_later(world, monkeypatch, parent_payload(world, "echo hi"), 0.3)
    world.scenario([cmd("echo hi"), {"text": "done"}])
    assert world.run().text == "done"
    answers = [m for m in world.log() if m.get("result", {}).get("outcome")]
    assert answers[0]["result"]["outcome"] == {"outcome": "selected", "optionId": "allow"}
    (result,) = [e for e in world.events if e.get("type") == "agy_tool_result"]
    assert result["isError"] is False and result["refused"] is False and result["text"] == "ok"
    offered = [m for m in ... ]   # not needed: the fake's options are fixed
```

Drop the last line; it is there only to say no assert on the request is needed. This is bar 5. On main's driver with the new fake the answer is `reject_once`, the fake denies, and `isError` is true.

- New test for the denial text: `world.scenario([cmd("rm -rf build", report=["pending"])])` already exists as the reject test; add no assert on text there. Instead add one small test that the fake denies an id it didn't offer: not needed in the driver's suite, the red run in Verification shows it.

### 7. `.claude/skills/sssf/tests/test_agy_smoke.py`

- `cmd()`: add `"output": text.removeprefix("echo ") + "\n"` to the tool dict, before `**flags`.
- `write()`: args become `{"Path": path, "Content": "sssf-smoke", "Overwrite": True}`.
- `test_command_check`:
  - `good`'s result gets `isError=False, text="sssf-smoke-ok\n"`: pass.
  - The smoke run's A events: the call, and a result with `refused=False, isError=True, text='permission check failed for unsandboxed "echo sssf-smoke-ok": user denied permission to run command' + " x" * 200`. Assert status `fail`, that the detail holds `permission check failed for unsandboxed`, and that the quoted part is at most 200 characters (the detail doesn't hold the text's 201st character onward). Bar 6.
  - A result with `isError=False` and `text="ok"`: fail.
  - A result with no `text` and no `isError` key: fail.
  - The `refused=True`, `AgyHookMissed` and empty cases stay.
- `test_write_check`: add a result with `refused=False, isError=True` and `smoke_txt="sssf-smoke"`: fail. Give `good`'s args `"Overwrite": True` and assert `"Overwrite"` is in the fail row's keys.

### 8. `.claude/skills/sssf/references/config.md`

In the "`agy` agents under agentsh" section:

- Replace the first of the "Three things follow" bullets (baseline line 933) with: a write or edit must have exactly these keys: `Path`, and optionally `Content`, `Overwrite` (a boolean) and `toolSummary`. That is the shape the spike's write requests and the smoke run of 2026-12-14 showed. A write in another shape (an edit with old and new text, most likely) is denied until the shape is recorded.
- In the "Refusals" bullet of the Antigravity section (baseline line 1228), after its first sentence, add: the driver answers a permission request with the `optionId` of the option whose `kind` is `allow_once` when the judge allows, and of the option whose `kind` is `reject_once` otherwise (real `agy`'s ids are `allow` and `deny`). It never picks an `allow_always` option. A request with no `reject_once` option gets an id it doesn't offer, which `agy` reads as a denial.
- In the `just agy-smoke` item (baseline line 1215), if a sentence there says what the "allowed command" row checks, make it say the row passes only when the result has no `isError` and holds `sssf-smoke-ok`. If none does, add nothing.

Keep the house style: plain sentences, no new headings.

### 9. `docs/designs/agy-driver.md`

- Status line (line 3): after the sentence that ends "the next step is `just agy-smoke` again", add: the third real smoke run (2026-12-14) showed the hook order holding and two driver bugs: every permission answer named an option's `kind` where agy wants its `optionId`, so agy denied every command and write, and `write_file`'s `Overwrite` key was refused as unknown. Guard run a0429e3c answers both. Don't say it is merged.
- Decision 22: add one sentence: the client picks the option by its `kind` (`allow_once` or `reject_once`) and answers with that option's `optionId` (`allow` and `deny` on agy 1.5.28), and never picks `allow_always` (run a0429e3c).

### 10. `docs/open.md`

Add one row to the `## SSSF` table, beside the other **agy driver** rows, in the same seven columns:

`| **agy driver.** Three limits guard run a0429e3c left. (1) `edit_file`'s arguments are still a guess: `Path`, and optionally `Content`, `Overwrite` and `toolSummary`. An edit in another shape is denied. (2) When the judge allows and the permission request offers no usable `allow_once` option, the driver rejects and nothing is counted or traced as refused. (3) A request with no `reject_once` option is answered with an id it doesn't offer; that agy reads this as a denial is recorded for one id on 1.5.28 | Limit | P4 | Low | Open | 2026-12-14 | [agy_guard.py](../.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py) |`

Use a `Type` value the table already uses if `Limit` isn't one.

### 11. Docs the change makes out of date

Covered above: `references/config.md`, `docs/designs/agy-driver.md`, the docstrings of `agy_guard.py` and `fake_agy.py`. `docs/research/antigravity-acp.md` was corrected in `f5642ba` and needs nothing. The repo keeps no CHANGELOG. No help text changes.

For the documenter: `app_docs/` write-ups of guard runs 5140431d and 91601db7 describe the permission answer as `allow_once` / `reject_once` ids. After this change those are kinds, and the ids are agy's own. Note it in this run's write-up; don't edit the old ones.

## Verification

Run from `.claude/skills/sssf` unless a step says otherwise. Judge each command by its exit status. Under agentsh use the `-m` filter; verify runs every test outside agentsh.

1. The changed test files:

   `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agy_guard.py tests/test_agy_guard_review.py tests/test_agy_judge_cap.py tests/test_agent_agy.py tests/test_agy_smoke.py -m 'not pushes and not host_only' -q -p no:cacheprovider`

   Exit status 0. At the baseline this exits 1 with one failure, `test_every_shipped_push_rule_refuses` (step 0).

2. Red on main. Make a copy of `main` outside the repo and put only the new tests and the new fake on it:

   `D=$(mktemp -d) && git archive main .claude/skills/sssf | tar -x -C "$D"` (from the repo root)

   Copy the five test files of step 1 and `tests/fixtures/fake_agy.py` over the copies in `$D`, and nothing else. In `$D/.claude/skills/sssf` run by node id, each expected to exit non-zero:
   - `tests/test_agy_guard.py::test_the_real_options_get_allow_for_an_allowed_command` (main answers `reject_once`)
   - `tests/test_agy_guard.py::test_the_real_options_get_deny_for_a_refused_command`
   - `tests/test_agy_judge_cap.py::test_a_held_lock_rejects_within_the_wait_and_a_free_one_allows`
   - `tests/test_agy_guard.py::test_a_write_with_overwrite_is_judged_by_its_path`
   - `tests/test_agent_agy.py::test_an_allowed_command_runs_against_real_agys_options`
   - `tests/test_agy_smoke.py::test_command_check`

   Say in the report which failed and with what. Delete `$D` after.

3. Unchanged on main: in the same `$D`, `tests/test_agy_guard.py::test_an_allow_always_option_is_never_chosen` may fail on main only because main answers `reject_once` where the test wants `deny`; no case may show main or the new code returning the `allow_always` option's id. `tests/test_agy_guard.py::test_an_overwrite_that_is_not_a_boolean_is_an_unknown_shape` fails on main only on its `asked(...) == "deny"` line.

4. Byte for byte. From the repo root, `git diff --stat main -- .claude/skills/sssf/templates .claude/skills/sssf/scripts` must list exactly two files: `templates/adws/adw_modules/agy_guard.py` and `scripts/agy_smoke.py`. Read the output; this is a check for the builder and reviewer, not one of the run's `checks`.

5. The hub suite: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests -m 'not pushes and not host_only' -q -p no:cacheprovider`. Exit status 0.

6. The chain's tests, from the repo root, the way the chain runs them: `pytest adws/tests`. Exit status 0. `adws/tests/test_guard_paths.py` lists guard paths; this change adds no file, so it needs no edit.

Rules for every test here: no test calls Google or runs the real binary; none runs a program named `gh`; a background command is stopped by the pid it printed, never by a pattern match on command lines.

## For the engineer

1. **Step 0 is outside the brief.** `test_every_shipped_push_rule_refuses` fails on `main` since `eddc0df` took `on_match: refuse` off `config.md`'s example. The plan drops `config.md` from that test's list. If you'd rather the example refuse, revert step 0 and put the line back.
2. **Restamp after the merge.** `adws/adw_modules/agy_guard.py` is the hub's stamped copy and is protected; it keeps both bugs until you restamp. No other stamped module changes.
3. **Then run `just agy-smoke ~/github/sssf-install` again.** The allowed write, allowed command and refuse rule rows should run for the first time. If "allowed command" fails, its detail now quotes agy's own text.
4. **Watch the first real `edit_file`.** Its shape is still a guess (Out of scope).
