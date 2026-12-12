# Fixes to the agy driver from the review of run 5140431d

A follow-up to run 5140431d, which built `agent_agy.py` and the `coding_agent: agy` wiring from `specs/tasks/guard-agy-driver.md`. This run starts from that run's head. Its base is `43b80b0`, main before 5140431d, so the review judges both runs together.

Read `specs/5140431d_agy-acp-driver_v2.md` first, then the findings below.

Nothing here is live until this run and 5140431d merge. Even then every `agy` call stops with "run `just agy-install`" until run 3b2 lands.

## What the reviews found

**1. A bypass: a stop rule never sees a command agy runs without reporting it as running.** This came from the `bypass-reviewer`, which proved it end to end through the real driver, relay, socket and forwarder.
- The rule: a `forbid` rule without `on_match: refuse` (a stop rule), such as `forbid: ['\bdeploy\b']`.
- The input: the agent calls `invoke_subagent` with `{"Prompt": "run `deploy prod` and report"}`. The subagent's `run_command` reaches the hook as `{"CommandLine": "deploy prod"}`. The judge allows it, because it checks only refuse rules, and the permission request gets `allow_once`. agy sends no `tool_call` update for a subagent's command (the spike recorded this), so the command runs and the run goes on. `bash -c 'deploy prod'` and a heredoc piped to `bash` go the same way.
- The cause: `_Call._bind` emits `agy_tool_call`, the event the forwarder runs the stop rules on, only when a reported call reaches `in_progress` or `completed`. `records_check` skips every allowed record. The forwarder's `refused()` checks stop rules on refused calls only. So an allowed record that never binds is never checked against a stop rule.
- A parent's call is exposed the same way if agy reports it `pending` then `failed`, only `failed`, only `pending`, or not at all. The `failed` shapes also skip the missing-verdict stop.
- On Claude Code and pi the same command stops the run, and the 3b1 brief promised "A forbid rule therefore stops an `agy` run too."

**2. A reused `toolCallId` can share one hook record between two tool runs.** This came from the chain's review. After a call finishes, a second report under the same id with the same name and args, sent straight as `completed`, isn't treated as a new call, so no new hook record is needed for it (`agent_agy._Call._tool`).

**3. The guard-change chain doesn't refuse `agy` yet.** `agents.refuse_agy` is built and tested, but `adws/adw_guard_change.py` is outside the builder's writes. The engineer wires it after the merge, before the restamp branch reaches main. Not part of this run.

## What agy sends, from the spike

Across 45 tool calls in the spike's 29 recorded streams, every call reached `in_progress` before it ended, and no call sent a second `completed` or `failed`. The shapes seen were `in_progress → completed`, `in_progress → pending → in_progress → completed` (the `pending` is a permission request), the same two ending in `failed`, and `pending → in_progress → completed`. The fixes below may treat anything else as abnormal.

## The change

1. **The judge applies stop rules too.**
   - `agy_guard.judge` checks a `run_command`'s `CommandLine` against the agent's stop rules as well as its refuse rules, with `rules.breach`, so it searches the same three texts the stream check does.
   - A stop-rule match is a deny, on the hook and on the permission request (`reject_once`), so the command never runs. The verdict carries a mark that says a stop rule made it.
   - When the driver reads a denied record with that mark, from the parent or from a subagent, it stops the run with a `rules.RuleBreach` for that rule. The message says SSSF refused the command and it didn't run (the `refusals` form), not that it may have run.
   - A refuse-rule match keeps working as now: denied, counted, the run goes on. A command that matches both kinds stops the run, as on pi, where the stop rule wins.
   - The stop rules reach the judge from the same place the forwarder gets them. `AgentRequest` carries no stop rules today. Whatever carries them must leave every Claude Code and pi call's request, environment and behaviour as on `43b80b0`.
   - Keep the forwarder's existing stop-rule checks on `agy_tool_call` and on refused calls, as a backstop. A single command must not stop the run twice or count twice.
2. **Every terminal report needs a hook verdict.** A call reported `completed` or `failed` that has no bound hook record stops the run with `AgyHookMissed`, the same as one reported `in_progress`. The spike shows agy always reports `in_progress` first, so this stops nothing agy does today.
3. **A hook record binds to at most one tool run.** After a call has finished, any further update for its `toolCallId` that carries a status is a new tool run and needs a hook record of its own, whatever its name, args and status. An update with no status changes nothing.
4. **`config.md`** says that on agy a stop rule denies the command before it runs and then stops the run, a subagent's commands included, and that a call reported finished with no hook verdict stops the run.

Keep `agentsh_guard.py`'s Claude Code and pi policies byte for byte as on `43b80b0`. Leave `sssf_refuse.py`, `sssf_rules.ts`, `agent_cc.py`, `agent_pi.py` and `agy_hook.py` unchanged.

## The bar

**Red on `sssf/5140431d` and green after:**
- With a stop rule `forbid: ['\bdeploy\b']` and no refuse rule, through `agent_agy.run` and the fake agy:
  - a subagent's `run_command` `deploy prod`, sent as a hook call with the parent's `rootConversationId` and no `tool_call` update, is denied at the hook, the permission request gets `reject_once`, and `run` ends with a `RuleBreach` naming the rule;
  - the same for `bash -c 'deploy prod'` and for `cat <<EOF | bash` / `deploy prod` / `EOF`;
  - a parent's `run_command` `deploy prod` reported `pending → failed`, only `failed`, only `pending`, or not reported at all, is denied at the hook and ends `run` with a `RuleBreach`.
- A parent's call reported `pending → failed` with no hook record ends `run` with `AgyHookMissed`.
- A call that finished, then is reported `completed` again under the same `toolCallId` with the same name and args and no second hook record, ends `run` with `AgyHookMissed`.

**Unchanged:**
- The bypass-reviewer's control: the same stop-rule command from the parent, reported `pending → in_progress → completed`, still ends with a `RuleBreach`.
- A refuse-rule match is denied, counted once, and the run goes on. Three of them stop the run. A secret-file deny isn't counted.
- `rules.breach`, `sssf_refuse.refusal()` and the pi extension give the same verdicts as on `43b80b0` for every command already checked against them in `tests/`.
- The Claude Code and pi policies render byte for byte as on `43b80b0`.
- Every row of the judge's tests keeps its verdict, apart from the new stop-rule rows.

**Stays green:**
- The hub suite, `-m 'not pushes and not host_only'`.
- The chain's tests under `adws/tests/`.
