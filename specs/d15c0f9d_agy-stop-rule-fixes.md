# Plan: the agy judge applies stop rules, and every finished call needs a hook verdict

A follow-up to guard run 5140431d (`specs/5140431d_agy-acp-driver_v2.md`), which built `agent_agy.py` and the `coding_agent: agy` wiring. Its reviews found a bypass and a binding gap. This run starts from that run's head and fixes both. Nothing here is live until both runs merge, and even then every `agy` call stops at "run `just agy-install`" until run 3b2.

Paths are from the repo root. `M/` is short for `.claude/skills/sssf/templates/adws/adw_modules/` and `T/` for `.claude/skills/sssf/tests/` in prose only; every file list gives the full path.

## Read first

- `specs/5140431d_agy-acp-driver_v2.md`
- Whole: `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`, `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`, `.claude/skills/sssf/templates/adws/adw_modules/rules.py`
- In `.claude/skills/sssf/templates/adws/adw_modules/agents.py`: `execute` (the `send` function) and `_event_forwarder`
- `.claude/skills/sssf/templates/adws/adw_modules/guard_types.py`: `AgentRequest`
- `.claude/skills/sssf/tests/test_agent_agy.py`, `.claude/skills/sssf/tests/fixtures/fake_agy.py`, `.claude/skills/sssf/tests/test_agy_guard.py`
- `.claude/skills/sssf/references/config.md`: the "`agy` agents under agentsh" paragraph and the `## Antigravity` section

## What is wrong today

1. **A stop rule never sees a command agy runs without reporting it as running.** A stop rule is a `forbid` rule without `on_match: refuse`. `agy_guard.judge` checks refuse rules only, so it allows `deploy prod` under `forbid: ['\bdeploy\b']`, and the permission request gets `allow_once`. The stop rules are checked in one place, the forwarder, on the `agy_tool_call` event, and `agent_agy._Call._bind` sends that event only when agy reports the call `in_progress` or `completed`. agy sends no `tool_call` update for a subagent's command, so a subagent's `deploy prod` runs and the run goes on. A parent's call is exposed the same way when agy reports it `pending` then `failed`, only `failed`, only `pending`, or not at all.
2. **A call reported `failed` needs no hook record**, so those shapes also skip the missing-verdict stop.
3. **A reused `toolCallId` can share one hook record between two tool runs.** After a call finishes, a second report under the same id with the same name and args, sent straight as `completed`, is not treated as a new call.

## Threat model

The agent is the model inside `agy`, its subagents, and every command they run, all as the engineer's own user. It can:

- pick tool arguments and command text freely, and hand a command to a subagent (`invoke_subagent`), whose tool calls reach the hook with their own `conversationId` and the parent's `rootConversationId`
- make `agy` report a tool call in any order of statuses, or not report it, and reuse a `toolCallId`
- connect to its call's hook socket and ask the judge anything, so a hook record is not proof `agy` made the call
- stop or kill the relay, so `agy` goes on with no hook verdict (a broken hook fails open)

What this change can't stop at its level:

- A command that reaches the same effect without matching the pattern. A `forbid` pattern is a text search of the command line (`rules.breach`), here as on Claude Code and pi.
- A read or a web search made while the relay is broken. It runs before the driver sees it reported and stops the run. agentsh is the only layer under it.
- A command run with the relay broken and no report at all, when the permission request is also skipped. `agy`'s settings ask for every command (`agy_guard.ASK`), so this needs `agy` itself to skip its own permission step.
- A planted hook record (already recorded in `specs/5140431d_agy-acp-driver_v2.md`, "Out of scope").

What the fix trusts: the `HookServer` records, in SSSF's memory. The stop decision is made by the judge in SSSF's process and read from its own record, never from a line of `agy`'s stdout.

## Baseline

`main` at `43b80b0`, the commit before run 5140431d. Every finding is judged against that commit, so the review covers both runs together. At `43b80b0` no roster can select `agy`, `agy_guard.judge` exists and nothing calls it, and `AgentRequest` has no `agent`, `cfg` or stop-rule field.

The red tests below are red on `sssf/5140431d` (this run's starting head), where the driver exists.

## Bar

Must do:

- With a stop rule `forbid: ['\bdeploy\b']` and no refuse rule, a `run_command` whose `CommandLine` is `deploy prod`, `bash -c 'deploy prod'`, or `cat <<EOF | bash` / `deploy prod` / `EOF` is denied by the hook's judge and by the permission-request judge (`reject_once`), from the parent or a subagent, and `agent_agy.run` ends with a `rules.RuleBreach` naming the rule, whatever `agy` reports about the call: `pending → failed`, only `failed`, only `pending`, or nothing.
- A call reported `completed` or `failed` with no hook record ends the run with `AgyHookMissed`.
- A call that finished and is reported again with a status under the same `toolCallId` needs a second hook record, whatever its name, args and status.

Must never, against the baseline:

- change a Claude Code or pi call: same request dump, environment, command and events. `agentsh_guard.py`, `sssf_refuse.py`, `sssf_rules.ts`, `agent_cc.py`, `agent_pi.py` and `agy_hook.py` are not edited at all.
- change a verdict of `rules.breach`, `sssf_refuse.refusal()` or the pi extension for any command already checked in `.claude/skills/sssf/tests/`
- change the verdict of any existing row of the judge's tests (`test_agy_guard.py`, `test_agy_guard_review.py`)
- stop the run twice for one command, or count one command twice
- count a stop-rule deny toward the three-refusal tally, or trace it as `rule_refused`
- say a command "may have run" when the judge denied it before it ran
- keep an agent file, run agent code in SSSF's process, or delete or overwrite an engineer file, where the baseline doesn't

Unchanged:

- A refuse-rule match is denied, counted once, and the run goes on. Three stop the run. A secret-file deny isn't counted.
- The forwarder's stop-rule checks on `agy_tool_call` and on `agy_refused` stay, as a backstop.

## Design choices the builder must not reopen

1. **What carries the stop rules.** `AgentRequest` gains `stop_rules: Any = Field(default=None, exclude=True)`, a list of `rules.AgentRule` objects. `agents.execute` fills it only for an `agy` agent, from the same `enforced` list the forwarder gets. A Claude Code or pi request keeps `None`, and the field is excluded from the dump, so those requests dump as on `43b80b0` and neither harness reads it. `None` on an `agy` request is a caller bug and the driver refuses it (`AgyRefused`), the same as a missing `agent` or `cfg`. An empty list means the repo has no stop rules.
2. **The mark.** `agy_guard.Verdict` and `agy_guard.Record` gain `stop: Optional[tuple] = None`, the `(rule, pattern)` pair `rules.breach` returned. Not a text in the reason; the driver never reads the reason.
3. **Who stops the run.** The driver, in `_Call.records_check`, the one place every record passes, bound or not, parent or subagent, hook or permission. It raises before sending `agy_refused`, so the forwarder never counts, traces or re-checks that record.
4. **The message.** `rules.RuleBreach(agent_name, rule, pattern, command, refusals=1)`: the `refusals` form, which says nothing refused ran. `refusals` is 1 whatever the tally holds, and the tally is not touched.
5. **Order in the judge.** Stop rules first, then refuse rules, so a command matching both stops the run, as on pi.
6. **The stop check is `rules.breach(stop_rules, CommandLine)` and nothing more.** It searches the three texts the stream check searches. No `_wrapped` form and no eval unwrapping: those exist for `sssf_refuse.refusal`'s Claude Code shape.
7. **A deny the judge makes before the command check** (`_no_tool`, `_no_shape`) carries no mark. The forwarder's existing check on `agy_refused` still stops the run for a stop-rule match there.

## Steps

### 1. `.claude/skills/sssf/templates/adws/adw_modules/rules.py`

- Add `stopping(rules: list) -> list[AgentRule]`, beside `refusing`: the `AgentRule` objects with a non-empty `forbid` whose `on_match` isn't `"refuse"`, in order, the same objects (not copies).
- In `RuleBreach.__init__`'s `refusals` branch, write the count as `{refusals} time{'' if refusals == 1 else 's'}`. Every other count gives the same bytes as today; pi and Claude Code only reach this branch at `MAX_REFUSALS`.
- Add one sentence to the module docstring: on agy the judge denies a stop rule's match before the command runs and the driver then stops the run (`agy_guard.judge`, `agent_agy`).
- Nothing else changes. `breach`, `calls`, `results`, `blocked`, `denied`, `refused`, `refusing` keep their bodies.

### 2. `.claude/skills/sssf/templates/adws/adw_modules/guard_types.py`

- `AgentRequest`: add `stop_rules: Any = Field(default=None, exclude=True)` after `cfg`, with a comment: agy's judge only, `rules.stopping(...)`'s output, `None` on pi and Claude Code.
- Add `stop_rules` to the module docstring's list of fields if that list names `refuse_rules` as a guard field.

### 3. `.claude/skills/sssf/templates/adws/adw_modules/agy_guard.py`

- Import `rules` (`from . import ... rules ...`). `rules.py` imports nothing from the package, so there is no cycle.
- `CallRules` gains a last field `stop_rules: list = ()`, so every existing construction keeps working.
- `Verdict` gains `stop: Optional[tuple] = None`; `Record` gains `stop: Optional[tuple] = None` as its last field; `HookServer._record` passes `verdict.stop`.
- In `judge`, in the `run_command` branch, before `_command_refusal`:
  ```python
  found = rules.breach(list(rules_.stop_rules or ()), args["CommandLine"])
  if found:
      return _stop_verdict(*found)
  ```
  `_stop_verdict(rule, pattern)` returns `Verdict(False, reason, stop=(rule, pattern))`. The reason starts with `sssf_refuse.REFUSED`, names the rule text and the pattern (`json.dumps(pattern)`), and says nothing ran and that SSSF is stopping the run because this rule stops a run on a match. It doesn't end with `_TAIL`: there is no next step for the agent.
- `permission_option` needs no change: it calls `judge`, so a stop match gives `REJECT_ONCE` and `HookServer.permission` records the mark.
- The judge still never raises: the existing `except Exception` covers a broken `stop_rules`.
- Module docstring: replace "The judge adds no rules of its own: a command meets sssf_refuse.refusal" with wording that a command meets the agent's stop rules (`rules.breach`) and then `sssf_refuse.refusal`; say a stop-rule deny is marked and the driver stops the run on it.

### 4. `.claude/skills/sssf/templates/adws/adw_modules/agent_agy.py`

**`_converse`.** Beside the `agent`/`cfg` check, raise `AgyRefused` when `request.stop_rules is None` (same "bug in the caller" wording). Pass `stop_rules=list(request.stop_rules)` to `CallRules`.

**`_Call.records_check`.** For each fresh record, after appending it to `self.records` and after the `allow` skip, before the `source` branches:

```python
if record.stop is not None:
    rule, pattern = record.stop
    line = record.args.get("CommandLine")
    stop = rules.RuleBreach(self.request.agent_name, rule, pattern,
                            line if isinstance(line, str) else "", refusals=1)
    stop.partial = self.result
    raise stop
```

No `agy_refused` event, no `unmatched` entry. The record is already in `self.records`, so the cursor doesn't re-read it. Touch `self.request` only inside this branch: the tests build a `_Call` without one.

**`_Call._tool`.** Three changes:

1. At the top, after `call` is looked up: `if call["finished"] and new_status is None: return`. An update with no status for a finished call changes nothing (no name, args or text is merged).
2. Replace the reset condition. A call is a new tool run, needing a hook record of its own, when:
   - it is `finished` and the update carries a status (any status, any name, any args), or
   - it is bound and not finished and the update changes its name or args (as today).
   The reset clears `status`, `text`, `record`, `bound`, `finished`. On the finished reset keep `name` and `args` unless the update gives new ones, so a second hook record with the same name and args does bind. On the changed-name-or-args reset keep today's behaviour (`args` cleared, then set from the update).
3. Bind on every status that says the call ran or ended: `if status in ("in_progress", "completed", "failed") and not call["bound"]: self._bind(call_id, call)`. A `pending` call still needs no record.

**`_Call._bind`.** The `AgyHookMissed` message names the status agy reported (`reported 'run_command' {status}`) instead of always "running", and keeps "The run is stopped". For `failed`, don't claim the call has already started: say agy reported it with no verdict from SSSF's hook, so SSSF can't tell what ran.

Nothing else changes in `_tool`: a `failed` call that binds to a deny record sends `agy_tool_result` with `refused: True` and no `agy_tool_call`; one that binds to an allow record sends `agy_tool_call` first, then the result.

**Docstrings.** Module docstring and `AgyHookMissed`: a call reported running or finished with no hook verdict stops the run; a hook record binds to one tool run; a stop rule's deny ends the run with a `RuleBreach`.

### 5. `.claude/skills/sssf/templates/adws/adw_modules/agents.py`

- Add `_stop_rules(agent, enforced) -> Optional[list]`: `rules.stopping(enforced)` when `agent.coding_agent == "agy"`, else `None`.
- In `execute`'s `AgentRequest(...)`: `stop_rules=_stop_rules(agent, enforced)`.
- `_event_forwarder`: no code change. `check` keeps raising on an `agy_tool_call` a stop rule matches, and `refused` keeps its stop-rule check. Update the docstring's agy paragraph: the judge denies a stop rule's match and the driver raises the `RuleBreach` itself, without an `agy_refused` event; the two checks here are the backstop for a deny the judge made before its command check and for a request that carried no stop rules.

### 6. `.claude/skills/sssf/tests/fixtures/fake_agy.py`

A tool step gains three optional keys. Update the docstring.

- `report`: a list of statuses that replaces the fake's own sequence for that call, on every outcome (hook deny, permission reject, allow). The first is sent as a `tool_call` with the `shown` fields, the rest as `tool_call_update`. `completed` carries `rawOutput: "ok"`, `failed` carries the deny reason or `"rejected"`. `[]` reports nothing. Without `report` the sequences stay as they are.
- `subagent`: the hook input's `conversationId` is `SESSION + "-sub"` and `rootConversationId` stays `SESSION`. A subagent step reports nothing unless `report` says so.
- `ask_after_deny`: send the permission request even when the hook denied.
- After each relay run, log `{"hook_reply": <the relay's JSON>}` to `FAKE_AGY_LOG`.

`report_completed_anyway` and `skip_hook` keep working.

### 7. `.claude/skills/sssf/tests/test_agent_agy.py`

Setup changes:

- `World.request` passes `stop_rules=rules.stopping(enforced)`.
- `cmd(text, **flags)` passes extra step flags through.
- `talk()` sets `call.request = SimpleNamespace(agent_name="builder")`.
- Add `STOP_ONLY`: `[rules.AgentRule(rule="no deploys", forbid=[r"\bdeploy\b"])]`, passed as `enforced=` so there is no refuse rule.
- Add `COMMANDS = ["deploy prod", "bash -c 'deploy prod'", "cat <<EOF | bash\ndeploy prod\nEOF"]`.

Existing tests that must change, and why:

| Test | Change |
|---|---|
| `test_a_permission_request_the_judge_rejects_counts_once`, `test_three_rejects_stop_the_run`, `test_a_secret_file_command_is_traced_and_not_counted` | Each step uses `report=["pending"]`. With `skip_hook` there is no hook record, and a `failed` report now needs one. Say in a comment that the hook-path twins below are the real shape. Assertions unchanged. |
| `test_a_pending_call_needs_no_record_and_a_failed_one_never_run_is_traced_refused` | Split: with a deny record for the same name and args, `pending` then `failed` sends one `agy_tool_result` with `refused: True`; with no record, `failed` raises `AgyHookMissed`. |
| `test_a_stop_rule_stops_the_run_even_on_a_refused_command` | Still a `RuleBreach` matching "no deploys". Add: `refusals == 1`, "Nothing refused ran" in the message, `world.tally.total == 0`, no `rule_refused` traced. |

New tests that need no relay (they run under agentsh). Red on `sssf/5140431d` unless marked:

1. For each of `COMMANDS`, `STOP_ONLY`: `cmd(c, report=[])` then `{"text": "never"}`. The permission answer in the fake's log is `reject_once`; `run(forward=True)` raises `RuleBreach` with `rule == "no deploys"`, `refusals == 1`, `partial` set; tally 0; exactly one `RuleBreach` (no `rule_refused`).
2. The same for `report=["pending"]`, `["failed"]`, `["pending", "failed"]` with `deploy prod`.
3. `read_file` of `README.md` with `skip_hook` and `report=["pending", "failed"]` ends `run` with `AgyHookMissed`. The same for `report=["failed"]` and `["completed"]`.
4. On `_Call` with the stand-in server (`talk()`):
   - a record with `stop=(rule, pattern)` and `allow=False`, `source="hook"` and a subagent `conversation_id`, makes `records_check` raise `RuleBreach` (`refusals == 1`) and send no event; the same for `source="permission"`, name `execute`
   - a hook stop record followed by a permission stop record: one raise, and a second `records_check` raises nothing for the first and nothing is sent
   - a call bound at `in_progress`, then `completed`, then `completed` again with the same name and args and no second record: `AgyHookMissed`
   - the same with a second record present: binds, and `agy_tool_call` is sent twice
   - finished, then `failed`, `pending → in_progress`, and `completed` with a new name: each `AgyHookMissed` at the first status that needs a record
   - finished, then an update with no status and different args: nothing raised, nothing sent, and the call's stored args unchanged
   - a call reported only `failed` with an allow record: `agy_tool_call` then `agy_tool_result`
5. On a real, unstarted `agy_guard.HookServer` in place of the stub (its `answer`, `permission` and `records` need no socket), `CallRules` with `stop_rules=STOP_ONLY`: `server.answer(<hook input with conversationId "sub-1", rootConversationId the session id, run_command deploy prod>)` returns a deny; `server.permission(...)` for the same input returns `reject_once`; `call.records_check()` raises `RuleBreach`. This is the subagent bypass without the socket.
6. `request(stop_rules=None)`: `run` raises `AgyRefused` (not red-before; it pins design choice 1).

New `host_only` tests, through `agent_agy.run`, the fake and the real relay. These are the bar's rows as written. All use `STOP_ONLY` and `run(forward=True)`:

7. For each of `COMMANDS`: `hooked("run_command", {"CommandLine": c}, subagent=True, ask_after_deny=True)` then `{"text": "never"}`. The fake's log holds a `hook_reply` with `decision: deny` and a permission answer `reject_once`; `run` raises `RuleBreach` naming "no deploys", `refusals == 1`; tally 0.
8. The same subagent step without `ask_after_deny` (nothing after the hook but the turn's end): `RuleBreach`.
9. A parent's `deploy prod`, parametrized over `report`: `["pending", "failed"]`, `["failed"]`, `["pending"]`, `[]`: `hook_reply` is a deny, `RuleBreach`.
10. The control: a parent's `deploy prod` with `report=["pending", "in_progress", "completed"]`: `RuleBreach`. (Green before too.)
11. The backstop: the same with `stop_rules=[]` on the request while the forwarder keeps `STOP_ONLY`: the hook allows, and the forwarder raises `RuleBreach` on `agy_tool_call` (the "may have run" form, `refusals == 0`). (Green before too.)
12. A parent's allowed `echo hi` with `report=["pending", "in_progress", "completed", "completed"]`: `AgyHookMissed`.
13. Existing `host_only` tests stay green unchanged: one hook deny counts once, three stop the run, a secret read isn't counted, a denied call reported `completed` is `AgyDeniedCallRan`.

Every test that goes through `World.run` keeps `check_gone` (no process, no call folder).

### 8. `.claude/skills/sssf/tests/test_agy_guard.py`

Add rows; change no existing row or its expected verdict. The config stays the shipped `.claude/skills/sssf/templates/sssf.config.yaml`.

- `judge` with `stop_rules=[AgentRule(rule="no deploys", forbid=[r"\bdeploy\b"])]`: each of the three commands is a deny with `stop == (rule, r"\bdeploy\b")` and `builtin` false; `echo hi` is allowed with `stop is None`.
- A command matching the stop rule and the refuse rule (`rm -rf build; deploy`): deny with `stop` set.
- A refuse-rule match alone: deny, `stop is None`, same reason text as without stop rules.
- A backslash-newline split (`dep\` newline `loy prod` under a pattern that needs the joined text) is denied, to pin that `rules.breach`'s three texts are used.
- `CallRules` built without `stop_rules`, and with `stop_rules=None`: the judge behaves as today and never raises.
- `permission_option` for kind `execute`: `reject_once`, and the verdict carries `stop`.
- `HookServer.answer` then `records()`: the record carries `stop` and the subagent's `conversation_id`.
- `rules.stopping`: keeps stop rules with patterns, in order and by identity; drops refuse rules, plain strings and rules with an empty `forbid`.
- `RuleBreach(..., refusals=1)` says "1 time for"; `refusals=3` gives the exact text it gives today (write the expected string out).

### 9. `.claude/skills/sssf/tests/test_agy_wiring.py`

- `agents._stop_rules`: `None` for a `pi` and a `claude_code` agent, `rules.stopping(enforced)` for an `agy` agent.
- An `AgentRequest` built with `stop_rules=[...]` dumps (`model_dump()` and `model_dump_json()`) with no `stop_rules` key, and one built without it has `stop_rules is None`.
- `agent_cc.py` and `agent_pi.py` don't contain the string `stop_rules` (read the source text).

### 10. Docs

- `.claude/skills/sssf/references/config.md`:
  - `## Antigravity`, the **Refusals** bullet: add that a stop rule (a `forbid` rule without `on_match: refuse`) is denied by the judge before the command runs, at the hook and at the permission request, and the run then stops with a `rule_breach` that says nothing ran, a subagent's commands included. Replace "A tool call `agy` reports as running with no hook verdict stops the run at the first one" with: a tool call `agy` reports as running or finished (`in_progress`, `completed` or `failed`) with no hook verdict stops the run at the first one, and a `toolCallId` reported again after it finished needs a verdict of its own.
  - The "`agy` agents under agentsh" paragraph, **The hook** bullet: "uses the repo's refuse rules for commands" becomes "uses the repo's stop rules and refuse rules for commands".
  - Wherever the `agent_rules` text says a `forbid` match "kills the agent ... the command may have run first", add one sentence that on `agy` the command is denied before it runs. Read the section; add it only where the wording would otherwise be wrong for `agy`.
- `docs/designs/agy-driver.md`: in the status line and step 3b1, add that guard run d15c0f9d fixed the stop-rule bypass and the two binding gaps the reviews of 5140431d found.
- Docstrings named in the steps above: `rules.py`, `agy_guard.py`, `agent_agy.py`, `agents._event_forwarder`, `guard_types.py`, `fake_agy.py`, and `test_agent_agy.py`'s header where it describes which tests need the relay.
- No CHANGELOG exists. `README.md` doesn't describe agy's rules; leave it.
- Don't edit `app_docs/`. For the documenter: any write-up there of run 5140431d that says a tool call needs a hook verdict only when reported `in_progress` or `completed`, or that the agy judge checks refuse rules only, describes old behaviour after this run.
- Don't edit `specs/tasks/guard-agy-driver.md` or `specs/5140431d_agy-acp-driver_v2.md`: they record what was asked then.

## Verification

Run from `.claude/skills/sssf`. Bare `uv run pytest` can't start here: pytest isn't a project dependency.

The builder runs under agentsh, where a `host_only` test fails on the Unix socket, so the builder's own run leaves them out:

```
uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests/test_agent_agy.py tests/test_agy_guard.py tests/test_agy_guard_review.py tests/test_agy_hook.py tests/test_agy_wiring.py tests/test_rules.py tests/test_rules_continuation.py tests/test_rules_heredoc.py tests/test_rules_multiline.py tests/test_rules_portable.py tests/test_rules_tab_heredoc.py tests/test_agent_cc.py tests/test_agent_pi.py tests/test_agentsh_guard.py tests/test_guard_imports.py tests/test_guard_import_plants.py tests/test_stops.py -m 'not pushes and not host_only' -q -p no:cacheprovider
```

Then the hub suite, the same way: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest tests -q -m 'not pushes and not host_only' -p no:cacheprovider`.

Then, from the repo root, the chain's tests, which must pass unchanged: `uv run --with pytest --with pydantic --with pyyaml --with python-dotenv --with rich pytest adws/tests -q -p no:cacheprovider`.

Verify runs outside agentsh with no `-m`, so it runs tests 7 to 13 too. Its result is the one that counts for the bar's end-to-end rows. At planning time, under agentsh, the five agy test files gave 250 passed and 13 failed, and all 13 are `host_only` tests failing on the socket.

Red before, green after: before changing any module, run the new tests of steps 7 to 9 on the starting head and note which fail. Tests 1, 2, 3, 5 and the `_Call` rows of 4 must fail there, apart from the rows marked green before.

Check by hand before reporting:

- `git diff 43b80b0 -- .claude/skills/sssf/templates/adws/adw_modules/agent_cc.py .claude/skills/sssf/templates/adws/adw_modules/agent_pi.py .claude/skills/sssf/templates/adws/adw_modules/sssf_refuse.py .claude/skills/sssf/templates/adws/adw_modules/sssf_rules.ts .claude/skills/sssf/templates/adws/adw_modules/agy_hook.py` is empty.
- `git diff HEAD -- .claude/skills/sssf/templates/adws/adw_modules/agentsh_guard.py` is empty, so the Claude Code and pi policies render as they did.
- In `rules.py` the diff is `stopping`, the one pluralised word and the docstring sentence.
- In `agents.py` the diff is `_stop_rules`, one keyword argument and the docstring.
- No test runs a program named `gh`, reaches Google or runs a real `antigravity`.

## Out of scope

Old or deliberate holes; a reviewer files them as such.

- **The guard-change chain doesn't refuse `agy` yet** (finding 3). See "For the engineer".
- **A stop-rule deny followed by `agy` dying or going silent before its next line.** The driver reads records when a line arrives and at the turn's end. If `agy`'s output ends first, the run ends with the ordinary error or `SilentStop`, not a `RuleBreach`. The command was denied and didn't run; only the stop's name differs.
- **A deny the judge makes before its command check** (a tool the agent may not use, an unknown argument shape) for a command a stop rule matches stops the run through the forwarder's check, with the "may have run" wording, though nothing ran.
- **The stop is read after the deny.** Between the hook's deny and the driver's next read, `agy` and the agent go on. Nothing the judge allowed in that window is undone.
- **A stop rule is a text search.** A command that hides the word from the pattern (built at run time, read from a file the agent wrote earlier) passes here as it does on Claude Code and pi.
- **A read or web search with the relay broken** runs before the driver stops the run, as before.
- **A planted hook record**, **`agy`'s writable runtime state**, **a hard link to the relay made during a call**, **a symlink swapped after the verdict**: as recorded in `specs/5140431d_agy-acp-driver_v2.md`.
- **Whether the real `agy` sends a permission request for a subagent's command, and whether it ever reports a call in a shape outside the spike's five.** The fake does what the scenario says. Run 3b2's smoke test settles it.
- `AgentRequest.agent` and `.cfg` are filled on Claude Code and pi requests too, since run 5140431d. They are excluded from the dump and neither harness reads them. This run doesn't change that.

## For the engineer

These paths are protected and outside the builder's `writes`. None of the builder's tests depends on them.

1. **`adws/adw_guard_change.py`** (finding 3, decision 12): after `agents.validate(cfg, REQUIRED_AGENTS)` in `main`, add `agents.refuse_agy(cfg, REQUIRED_AGENTS, "the guard-change chain")`, with a test in **`adws/tests/test_guard_change.py`**. It needs the restamped `adws/adw_modules/agents.py`, so it goes in after the merge and before the restamp branch reaches main.
2. The hub's `protected_files`, the guard builder's `writes`, `adws/tests/test_guard_paths.py` and `CLAUDE.md`'s guard list still don't name `agent_agy.py`, `test_agent_agy.py`, `test_agy_wiring.py` or `fixtures/fake_agy.py` (item 2 of the 5140431d spec). This run edits all four.
3. `docs/open.md`: record for 3b2's smoke test that this run assumes `agy` reports `in_progress` before every `completed` or `failed`, as in the spike's 45 calls. A real call reported `failed` with no hook verdict now stops the run.
4. A `rule_breach` from an agy stop-rule deny carries `refusals: 1` and the "Nothing refused ran" message. Say if you would rather have a wording of its own; that is a third branch in `rules.RuleBreach`.
