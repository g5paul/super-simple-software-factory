# Dashboard: agy calls show as subscription use, with their tokens

## What changed and why

SSSF can run Google's Antigravity CLI as `coding_agent: agy`. An agy call reports tokens and no dollars, because the engineer's Google plan pays for it and Google publishes no model prices. Before this change the visualizer (`.claude/skills/sssf/apps/visualizer`) read those calls as $0.00, which looks like a free call or a missing price, and let them pull down cost sums, the 24-hour spend, the live spend and the cost median.

After this change:

- An agy call shows its tokens and the word "subscription" where a price would go, in the run list, the run view, the phase detail and the trial and roster tables.
- Run and session dollar totals leave agy calls out. A run with agy calls says so beside its total, for example `$1.24 + 310.0k tokens on subscription`. A run made only of agy calls shows `subscription`.
- Anything that compares or limits cost counts dollars only: the 24-hour spend against `max_daily_cost`, the live spend against `max_live_cost`, the run cap line and the roster cost median. Agy tokens still count wherever the dashboard counts tokens.
- The harness reads "Antigravity" for `agy`.
- Claude Code and pi calls show as before, including a Claude Code subscription call's list price.

## Where it lives

The work is in two commits on this branch:

- `910b08e` adds the spec, `specs/cdc96b29_dashboard-agy-subscription.md`. It is the design: the trace shapes, the nine steps and the test plan.
- `0113281` implements it under `.claude/skills/sssf/apps/visualizer/`:
  - `shared/harness.ts` (new) is the only file that names `agy`. It exports `onSubscription` and `harnessName`.
  - `shared/types.ts` adds `SubscriptionUse` and the optional `subscription` and `subscription_tokens` fields.
  - `server/db.ts` adds `subscriptionFor(adwIds)`, which counts a run's agy `agent_end` calls and their tokens. It also filters `dayCalls` and the cost subquery in `liveQuery` (`liveRows`) to priced calls. A call's harness is its latest earlier `agent_start` with the same `adw_id` and `name`.
  - `server/live.ts`, `server/day.ts`, `server/runview.ts`, `server/trials.ts` and `server/index.ts` pass that through to the live spend, the day and machine gauges, the ticket costs, the trial attempts and the roster.
  - `src/lib/spend.ts` (new) holds every display string for subscription cost, in one pure, tested module. The phase usage rows moved here from `src/components/PhaseDetail.vue`.
  - Components: `StatChip.vue`, `SessionCard.vue`, `SessionTrace.vue`, `RunSummary.vue`, `PhaseDetail.vue`, `TrialView.vue`, `RosterBoard.vue`, `LiveGauge.vue`, `DayGauge.vue`, `MachineGauge.vue`.
  - Tests: `shared/harness.test.ts`, `server/subscription.test.ts` (new), and new tests added to `server/runview.test.ts`, `server/trials.test.ts` and `server/factory_runs.test.ts`. `src/lib/spend.test.ts` is new. The existing tests are unchanged.
- `docs/guide/watch.md` gets a paragraph in the dashboard section that describes the behaviour above.

Old traces keep working: the queries check for the `events.name` column first and fall back to the old SQL when it is missing.

## How to verify

From the repo root:

```
cd .claude/skills/sssf/apps/visualizer
bun test
bun run typecheck
```

`bun test` should pass, with the existing tests unedited. `bun run typecheck` runs `vue-tsc --noEmit`. `bun run lint` already fails on the tree before this change, so it is not a check.

To see it by hand, load a trace that has one agy call (an `agent_start` with `coding_agent: "agy"` and an `agent_end` with `cost: 0` and a `usage` block). In the run list and run view, that call should show its tokens and "subscription", never $0.00. The 24-hour and live spend should not change when the agy call is added.

Quick grep for the one place that names agy:

```
grep -rn "'agy'\|\"agy\"" .claude/skills/sssf/apps/visualizer/server .claude/skills/sssf/apps/visualizer/src .claude/skills/sssf/apps/visualizer/shared --include=*.ts --include=*.vue
```

It should list `shared/harness.ts` and the test files.

## Limits

- The cost-to-p90 amber flag comes from `adws/phase_times.py`, which this change does not touch. The dashboard's half is pinned by a test. A run made only of agy calls still enters the chain's cost sample as $0.00, so it can pull the p90 down. The spec's "For the engineer" section describes the suggested fix and the test to add in `adws/tests/test_phase_times.py`.
- The Account panel is unchanged. Its tables read Claude Code transcripts and pi calls, so agy calls do not appear in any per-model price ranking there.
