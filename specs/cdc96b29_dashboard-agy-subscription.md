# Show agy calls on the dashboard as subscription use, with their tokens

## Goal

The dashboard (`.claude/skills/sssf/apps/visualizer`) treats an Antigravity (`coding_agent: agy`) call as a $0.00 call. After this change:

- an agy call, agent or run shows its tokens and the word "subscription" where a price would go;
- dollar totals, limits and cost rankings leave agy calls out;
- the harness reads "Antigravity";
- Claude Code and pi calls show exactly as before.

All paths below are from the repo root. Everything the builder touches is under `.claude/skills/sssf/apps/visualizer/` (the builder's `writes` unlocks `.claude/skills/sssf/`) plus one docs file.

## What the trace holds (build test rows from these shapes)

- `agent_start` event: `name` is the agent's name, payload `{ "coding_agent": "agy", "model": "gemini-4-neon", ... }`.
- `agent_end` event: same `adw_id`, `name` and `phase_id`, payload `{ "cost": 0, "usage": { "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens", "total_tokens" } }`. An agy `usage` has no `*_cost` keys.
- `sessions.total_cost` is the sum of every call's `cost`, so it is already dollars only. `sessions.total_tokens` includes agy tokens and stays as it is.
- Trial tags and scorecards already carry the display name: `adws/adw_modules/trial.py` writes `coding_agent: "Antigravity"` for an agy roster. Nothing to change there.

## Design rules (apply to every step)

1. **One definition of "on subscription".** A new module `.claude/skills/sssf/apps/visualizer/shared/harness.ts` is the only place that names `agy`. Server and UI both import it. No other file compares against the string `"agy"`.
2. **A call's harness is its latest earlier `agent_start`.** Pair an `agent_end` with the `agent_start` that has the same `adw_id` and `name` and the highest `rowid` below the end's `rowid`. (`piCalls` in `server/db.ts` pairs the same way by `started_at`; leave `piCalls` untouched.)
3. **New fields are optional and omitted when nothing is on subscription.** Existing tests assert with `toEqual`, and they must pass unchanged. Never add a key with `0`, `false` or `null` to an object an existing test compares.
4. **Old traces and thin test seeds keep working.** Existing test seeds create `events` without `name` (`server/live.test.ts`) or without `started_at`. Any query that pairs calls must check `this.hasColumn("events", "name")` first and run the old, unfiltered SQL when it is missing. `subscriptionFor` (below) wraps its query in `try`/`catch` and returns an empty map on error.
5. **Token figures use the existing `fmtTokens`** from `src/lib/format.ts`, so 310,000 reads `310.0k`, the same figure the tokens chip beside it shows. Do not add a second token formatter.
6. Do not change `fmtCost`, `fmtTokens`, `rosterLabel`, `piCalls`, `usage()` or any Account panel code. Do not edit any existing test file's existing tests; add new tests (new `test(...)` blocks in the existing file, or a new file where the plan says so).

## Steps

### 1. `shared/harness.ts` (new) and `shared/types.ts`

Create `.claude/skills/sssf/apps/visualizer/shared/harness.ts`:

```ts
/** Coding agents whose calls a subscription pays for: tokens, no dollar price. */
export const SUBSCRIPTION_AGENTS: readonly string[] = ["agy"];

export function onSubscription(codingAgent: string | null | undefined): boolean {
  return !!codingAgent && SUBSCRIPTION_AGENTS.includes(codingAgent);
}

/** "Antigravity" for agy. Every other value comes back unchanged, so Claude Code and pi read as before. */
export function harnessName(codingAgent: string): string {
  return codingAgent === "agy" ? "Antigravity" : codingAgent;
}
```

(`harnessName` may read its names from a small map, as long as `claude_code` and `pi` come back unchanged.)

In `.claude/skills/sssf/apps/visualizer/shared/types.ts` add:

```ts
/** A run's calls on a subscription harness (agy): they report tokens and no dollars. */
export interface SubscriptionUse {
  /** agent_end events whose agent ran on a subscription harness. */
  calls: number;
  /** The sum of those calls' usage.total_tokens. */
  tokens: number;
  /** agent_end events on a priced harness. 0 means the run is subscription only. */
  priced_calls: number;
}
```

and these optional fields (each absent when the run, ticket, attempt or roster has no subscription calls):

- `SessionSummary.subscription?: SubscriptionUse`
- `SessionDetail.subscription?: SubscriptionUse`
- `TicketRow.subscription_tokens?: number`
- `TrialAttemptCard.subscription?: SubscriptionUse`
- `RosterRow.subscription_attempts?: number` (passed attempts made only of subscription calls)
- `LiveSpend.runs[]` items: `subscription?: true`

Update the doc comments on `Session.total_cost`, `TicketRow.cost`, `TrialAttemptCard.cost`, `RosterRow.median_cost`, `DaySpend`/`LiveSpend`/`MachineDay` `spent` to say "dollars; subscription (agy) calls are left out". Re-export `SubscriptionUse` from `.claude/skills/sssf/apps/visualizer/src/lib/types.ts`.

### 2. `server/db.ts`

All in `.claude/skills/sssf/apps/visualizer/server/db.ts`. Import `SUBSCRIPTION_AGENTS` from `../shared/harness.ts`.

a. Add a module-level SQL fragment for rule 2, written against an outer alias `e`:

```ts
/** The coding_agent of the agent_start a call (alias e) belongs to. */
const CALL_AGENT = `(SELECT json_extract(st.payload_json, '$.coding_agent') FROM events st
   WHERE st.adw_id = e.adw_id AND st.name = e.name AND st.type = 'agent_start' AND st.rowid < e.rowid
   ORDER BY st.rowid DESC LIMIT 1)`;
const SUBSCRIPTION_SQL = SUBSCRIPTION_AGENTS.map((a) => `'${a}'`).join(", ");   // constants, never input
/** True for a priced call; a call with no agent_start, or one without coding_agent, is priced. */
const PRICED = `coalesce(${CALL_AGENT}, '') NOT IN (${SUBSCRIPTION_SQL})`;
```

b. New public method `subscriptionFor(adwIds: string[]): Map<string, SubscriptionUse>`:

- Empty input returns an empty map.
- One query over `events e` where `e.adw_id IN (...)` and `e.type = 'agent_end'`, grouped by `adw_id`, giving `calls` (rows that are not `PRICED`), `tokens` (sum of `coalesce(json_extract(e.payload_json, '$.usage.total_tokens'), 0)` over those rows) and `priced_calls`.
- Only runs with `calls > 0` get an entry.
- Wrapped in `try`/`catch` returning an empty map (rule 4).

c. `sessions()`: call `subscriptionFor(ids)` once and set `subscription` on a summary only when the map has the run. `sessionDetail()`: the same for its one run (build the object, then add the key only when present).

d. `agentsFor()`: in the `started` fallback, set `coding_agent: payload.coding_agent ?? null` (it is hard-coded to `null` today), so a running agy agent is known before its `agent_sessions` row exists.

e. `dayCalls(since)`: alias the table as `e`, and when `this.hasColumn("events", "name")` add `AND ${PRICED}` to the `WHERE`. Without the column, run today's SQL. This also covers the machine gauge, which reads `dayCalls`.

f. `liveQuery()`: when `events` has `name`, add `AND ${PRICED}` inside the cost subquery (its alias is already `e`), and add a second subquery column `subscription_calls`: the count of that run's `agent_end` rows since `p.started_at` that are not `PRICED`. Without the column, run today's SQL unchanged (no `subscription_calls` column). Add `subscription_calls?: number` to the row type here and to `LiveRow` in `.claude/skills/sssf/apps/visualizer/server/live.ts`.

g. `runEvents()`: add `'agent_start'` to the `type IN (...)` list, so `ticketRun` can tell each phase's harness.

h. `trialAttempts()`: no SQL change.

### 3. `server/live.ts`

In `.claude/skills/sssf/apps/visualizer/server/live.ts`, `liveSpend` keeps, per live run, whether any of its rows has `subscription_calls > 0`, and adds `subscription: true` to that run's entry in `runs` (key omitted otherwise, rule 3). `spent` is unchanged: dollars only.

### 4. `server/runview.ts`

In `.claude/skills/sssf/apps/visualizer/server/runview.ts`, `ticketRun`:

- Build the set of `phase_id`s whose `agent_start` payload has a `coding_agent` that `onSubscription`.
- For an `agent_end` in such a phase, add `usage.total_tokens` to a `tokensByPhase` map and do **not** add its cost to `costByPhase`. Other calls go to `costByPhase` as today.
- Each `TicketRow` gets `subscription_tokens` (the sum over its phases) only when it is above 0.

### 5. `server/trials.ts` and `server/index.ts`

In `.claude/skills/sssf/apps/visualizer/server/trials.ts`:

- `trialView(trial, rows, card, merged, subscription = new Map<string, SubscriptionUse>())`: in both branches, set `subscription` on an attempt when the map has its `adw_id`.
- `leaderboard(cards, winners, current, subscription = new Map<string, SubscriptionUse>())`: for a passed attempt whose entry has `calls > 0 && priced_calls === 0`, do not push its cost to `costs`; count it in `subscription_attempts` on the row (key set only when above 0). Every other attempt is handled as today: a mixed attempt's dollars are its priced calls, with the agy calls left out. `median_seconds` is unchanged for all attempts.

In `.claude/skills/sssf/apps/visualizer/server/index.ts`:

- The trial route passes `db.subscriptionFor(rows.map((r) => r.adw_id))`.
- The leaderboard route passes `db.subscriptionFor(...)` for every attempt `adw_id` in the scorecards it read (read the scorecards once into a variable).

`server/day.ts`, `server/machine.ts`, `server/factory_runs.ts` and `server/account.ts` need no code change: they work from rows that step 2 has already filtered, from `phase_times.py`'s output (see "For the engineer"), or from pi and Claude Code data only.

### 6. `src/lib/spend.ts` (new): every display string in one tested place

Create `.claude/skills/sssf/apps/visualizer/src/lib/spend.ts`. Pure functions, no Vue imports, so `bun test` covers them the way `src/lib/board.test.ts` covers `board.ts`. It imports `fmtCost` and `fmtTokens` from `./format`, and `onSubscription` and `harnessName` from `@shared/harness` (use a relative path if `bun test` cannot resolve the alias).

- `SUBSCRIPTION = 'subscription'`.
- `subscriptionOnly(sub?: SubscriptionUse | null): boolean`: `!!sub && sub.calls > 0 && sub.priced_calls === 0`.
- `fmtRunCost(cost: number | null | undefined, sub?: SubscriptionUse | null): string`
  - no `sub`, or `sub.calls === 0`: `fmtCost(cost)`, exactly as today;
  - `subscriptionOnly(sub)`: `'subscription'`;
  - otherwise: `` `${fmtCost(cost)} + ${fmtTokens(sub.tokens)} tokens on subscription` ``, for example `$1.24 + 310.0k tokens on subscription`.
- `runCostTitle(sub?: SubscriptionUse | null): string | null`: null without subscription calls; otherwise a sentence such as `3 calls ran on a subscription (Antigravity): 310.0k tokens, no dollar price. They are not in the dollar total.`
- `usageRows(end: { tokens: number | null; payload_json: string | null }, codingAgent: string | null | undefined): { rows: UsageRow[]; partial: boolean; subscription: boolean }`. Move `UsageRow` and the row-building body of `phaseUsage` out of `src/components/PhaseDetail.vue` into this function **without changing what it returns for a priced call** (the pre-breakdown lump row, the `unsplit` rule, the nested thinking row, the row order). For a subscription call:
  - with `usage`: the same rows and token counts, every `cost` set to `null`, `subscription: true`, `partial: false`;
  - without `usage`: the one `total` row with `tokens: end.tokens ?? 0`, `cost: null`, `subscription: true`, and `partial: false`.
- `fmtUsageCost(row: UsageRow, subscription: boolean, money: (n: number | null) => string): string`: `'subscription'` for the `total` row of a subscription call, `money(row.cost)` for everything else (so the part rows of an agy call read `—`, never `$0`).
- `agentSpendLabel(codingAgent: string | null | undefined, ends: { tokens: number | null; payload_json: string | null }[]): string | null`: null unless `onSubscription(codingAgent)`; otherwise `` `${harnessName(codingAgent)} · subscription · ${fmtTokens(total)} tokens` `` where `total` sums each end's `usage.total_tokens`, falling back to the event's `tokens`. With no ends yet: `Antigravity · subscription`.
- `fmtTicketCost(cost: number, subscriptionTokens?: number): string`
  - no subscription tokens: `cost ? fmtCost(cost) : '–'`, as today;
  - tokens and no cost: `` `subscription, ${fmtTokens(tokens)} tokens` ``;
  - both: `` `${fmtCost(cost)} + ${fmtTokens(tokens)} tokens on subscription` ``.
- `fmtAttemptCost(cost: number | null, sub: SubscriptionUse | undefined, dollars: (n: number | null) => string): string`: `dollars(cost)` without subscription calls; `'subscription'` when `subscriptionOnly`; otherwise `` `${dollars(cost)} + ${fmtTokens(sub.tokens)} tokens on subscription` ``.
- `fmtRosterCost(median: number | null, subscriptionAttempts: number | undefined, dollars: (n: number | null) => string): string`: `dollars(median)` when there are no subscription attempts; `'subscription'` when `median === null` and there are some; otherwise `` `${dollars(median)} + subscription` ``.

### 7. UI components

Each component keeps its markup and classes. Only the text it prints changes, through step 6's functions.

a. `.claude/skills/sssf/apps/visualizer/src/components/StatChip.vue`: add an optional prop `subscription?: SubscriptionUse | null`. For `kind === 'cost'`, the text is `fmtRunCost(props.value, props.subscription)` and the `title` is the existing cost title plus `runCostTitle(props.subscription)` when it is not null. Every other kind, and a cost chip without the prop, is unchanged.

b. `.claude/skills/sssf/apps/visualizer/src/components/SessionCard.vue` (run list): pass `:subscription="session.subscription"` to the cost chip. In the per-agent timeline rows, when the row's agent (from `session.agents`) has a `coding_agent` that `onSubscription`, append ` · Antigravity, on subscription` (via `harnessName`) to the row's existing `title`. Other rows' titles are unchanged.

c. `.claude/skills/sssf/apps/visualizer/src/components/SessionTrace.vue` (run view):
- Keep `detail.subscription` in a ref beside `usage` and pass it to the header's cost chip and to `RunSummary` as a new `subscription` prop.
- Agent lanes: add `spend: string | null` to a lane. For an agent lane it is `agentSpendLabel(info?.coding_agent ?? start?.coding_agent, ends)`, where `ends` are the loaded `agent_end` events whose `phase_id` belongs to one of the lane's phases. Render it as one more `lane-meta` span under the model, only when not null. The code lane and priced agents get `null`, so their lanes are unchanged.

d. `.claude/skills/sssf/apps/visualizer/src/components/RunSummary.vue`:
- New optional prop `subscription?: SubscriptionUse | null`.
- The run-cap line: when `subscriptionOnly(subscription)`, print `subscription calls don't count toward the ${fmtCost(cap)} run cap` in place of `$0.0000 of …`, with the bar at 0. Otherwise unchanged (the dollars are already the priced calls only).
- The tickets table's cost cell: `fmtTicketCost(t.cost, t.subscription_tokens)`, dimmed only when it prints `–`.

e. `.claude/skills/sssf/apps/visualizer/src/components/PhaseDetail.vue`:
- `phaseUsage` becomes a thin computed that finds the phase's `agent_end` and returns `usageRows(end, agentConfig.value?.coding_agent)`; the non-agent and no-`agent_end` cases still return `null`.
- The cost cell prints `fmtUsageCost(r, phaseUsage.subscription, money)`. `money` stays in the component, unchanged.
- Under the table, when `phaseUsage.subscription`, add a note in the style of the existing `u-note`: `this call ran on a subscription: tokens are counted, and there is no dollar price`.
- The agent config chip prints `harnessName(agentConfig.coding_agent)`.

f. `.claude/skills/sssf/apps/visualizer/src/components/TrialView.vue`: the attempt's cost cell prints `fmtAttemptCost(a.cost, a.subscription, dollars)`. On the total line, when any attempt has subscription calls, append `, plus N tokens on subscription` (the sum of the attempts' `subscription.tokens`, through `fmtTokens`).

g. `.claude/skills/sssf/apps/visualizer/src/components/RosterBoard.vue`: the cost cell prints `fmtRosterCost(r.median_cost, r.subscription_attempts, dollars)`. Extend `TIP` with: `An attempt made only of subscription calls has no dollar cost and stays out of the cost median.`

h. `.claude/skills/sssf/apps/visualizer/src/components/LiveGauge.vue`: a run's figure prints `subscription` when `r.subscription && r.cost === 0`, and `dollars(r.cost)` otherwise.

i. `.claude/skills/sssf/apps/visualizer/src/components/DayGauge.vue` and `.claude/skills/sssf/apps/visualizer/src/components/MachineGauge.vue`: extend the existing tooltip text with `Subscription (Antigravity) calls have no dollar price and are left out.` No other change.

`rosterLabel` already prints "Antigravity" for an agy roster, because the trial tag carries the display name.

### 8. Tests

Bun's runner, the existing style: temp sqlite files seeded with `bun:sqlite` for db tests, plain objects for pure functions. Build every row from the payload shapes at the top of this plan. Use one fixture pair throughout where it helps: a Claude Code call (`coding_agent: "claude_code"`, `cost: 1.24`) and an agy call (`coding_agent: "agy"`, `model: "gemini-4-neon"`, `cost: 0`, `usage.total_tokens: 310000` with the five part counts).

a. `.claude/skills/sssf/apps/visualizer/shared/harness.test.ts` (new): `harnessName("agy")` is `Antigravity`; `claude_code` and `pi` come back unchanged; `onSubscription` is true for `agy` only, false for `null` and `undefined`.

b. `.claude/skills/sssf/apps/visualizer/server/subscription.test.ts` (new), against `SssfDb` on a seeded db with the full `sessions`, `phases`, `events`, `agent_sessions` (and `processes` for the live test) columns the methods select:
- `subscriptionFor`: a mixed run gives `{ calls: 1, tokens: 310000, priced_calls: 1 }`; an agy-only run gives `priced_calls: 0`; a Claude Code only run has no entry; a pi run has no entry.
- An agent that ran Claude Code and later agy under the same name in one run: each `agent_end` is counted by its own latest earlier `agent_start`.
- `sessions()` and `sessionDetail()` carry `subscription` for the mixed and agy-only runs, and have **no** `subscription` key for the Claude Code run.
- `agentSessions()` gives a running agy agent (an `agent_start` and no `agent_sessions` row) `coding_agent: "agy"`.
- 24-hour spend: `daySpend(db.dayCalls(since), cap, now)` on a trace with Claude Code calls equals, with `toEqual`, the same on that trace plus agy calls. Include a variant where the agy `agent_end` carries a made-up `cost: 5`, to prove the call is left out and not just zero. Do it once under the cap and once over it (so `clears_at` is compared too).
- Live spend: `liveSpend(db.liveRows(), cap, alive, here).spent` is the same with and without agy calls; a live run with an agy call has `subscription: true`; a live run without one has no `subscription` key.
- `dayCalls` and `liveRows` on an `events` table without a `name` column still return the unfiltered rows (rule 4).

c. `.claude/skills/sssf/apps/visualizer/server/runview.test.ts`, new tests only: `ticketRun` with a ticket built by an agy agent gives `cost: 0` and `subscription_tokens: 310000`; a ticket built by Claude Code has its cost and no `subscription_tokens` key.

d. `.claude/skills/sssf/apps/visualizer/server/trials.test.ts`, new tests only:
- `leaderboard` with a roster whose passed attempts are all subscription only: `median_cost` is `null` and `subscription_attempts` is the count.
- A roster with one priced passed attempt ($2) and one subscription-only passed attempt: `median_cost` is `2`, not `1`.
- `leaderboard` without the fourth argument returns what it returns today (no `subscription_attempts` key).
- `trialView` sets `subscription` on the attempt whose run is in the map, in both the scored and the unscored branch.

e. `.claude/skills/sssf/apps/visualizer/server/factory_runs.test.ts`, one new test: the amber cost flag. Seed a run, compute `runRows` from a fixed `PhaseTimesJson` with a `cost` item at or above `COST_AMBER`; then add agy `agent_start`/`agent_end` rows to that run's trace, compute again from `db.factoryRuns(...)` and the same JSON, and expect the rows to be `toEqual`. (This pins the dashboard's half. The p90 itself comes from `adws/phase_times.py`; see "For the engineer".)

f. `.claude/skills/sssf/apps/visualizer/src/lib/spend.test.ts` (new):
- `fmtRunCost(1.24, { calls: 1, tokens: 310000, priced_calls: 1 })` is `$1.24 + 310.0k tokens on subscription`.
- `fmtRunCost(0, { calls: 2, tokens: 310000, priced_calls: 0 })` is `subscription`, and contains no `$`.
- `fmtRunCost(x)` and `fmtRunCost(x, undefined)` equal `fmtCost(x)` for `0`, `0.5`, `1.24` and `null`.
- `usageRows` for the agy call: the token counts match the payload, every row's `cost` is `null`, `subscription` is true; `fmtUsageCost` prints `subscription` on the total row and never a string containing `$0`.
- `usageRows` for a Claude Code call with one total cost and no parts (the `unsplit` case), for a pi call with part costs, and for a pre-breakdown payload with only `cost`: assert the exact rows today's `phaseUsage` builds, with `subscription: false`. A Claude Code call with `usage.total_cost > 0` keeps its dollar total; that is the "Claude Code subscription call still shows its list price" case.
- `agentSpendLabel("agy", [end])` is `Antigravity · subscription · 310.0k tokens`; `agentSpendLabel("claude_code", [end])` and `agentSpendLabel("pi", [end])` are `null`.
- `fmtTicketCost`, `fmtAttemptCost` and `fmtRosterCost`: the priced case equals today's output; the subscription-only case is free of `$`; the mixed case has both parts.

### 9. Docs

- `docs/guide/watch.md`: in the dashboard section (the run view around line 49 and the spend list around line 55), add a short paragraph: Antigravity calls show their tokens and "subscription" in place of a price; a run's total shows dollars plus "N tokens on subscription", or "subscription" when every call was on Antigravity; the 24-hour and live spend, the run cap and the roster cost median count dollars only, so those calls are left out.
- `.claude/skills/sssf/apps/visualizer/shared/types.ts` doc comments (step 1) and the header comment of `server/day.ts` and `server/live.ts`: one line each saying subscription calls are left out.
- The repo keeps no CHANGELOG, and the visualizer has no README. Nothing else names the dashboard's cost display.
- `app_docs/`: do not edit. For the documenter: any older write-up there that says the dashboard shows every call's cost in dollars now describes old behaviour for agy calls.

## Out of scope

- No new Account panel section for Antigravity. Its tables read Claude Code transcripts and pi calls only, and `piCalls` already selects `coding_agent = 'pi'`, so agy calls are in no per-model price ranking there.
- `sessions.total_tokens` and the read/written chips (`usage()`) keep counting agy tokens. Do not filter them.
- No change to how SSSF records a call (`adws/`).

## Verification

Run from the repo root:

1. `cd .claude/skills/sssf/apps/visualizer && bun test` — every existing test passes with its file's existing tests unedited, and the new tests in step 8 pass.
2. `cd .claude/skills/sssf/apps/visualizer && bun run typecheck` — `vue-tsc --noEmit` exits 0. (It passes today. `bun run lint` exits 1 today on the unchanged tree, so it is not a check; do not add new warnings in the files you touch.)
3. `git diff --stat -- .claude/skills/sssf/apps/visualizer/server/*.test.ts .claude/skills/sssf/apps/visualizer/src/lib/board.test.ts` shows additions only in existing test files (a review step, not an automated check).
4. `grep -rn '"agy"\|'"'"'agy'"'"'' .claude/skills/sssf/apps/visualizer/server .claude/skills/sssf/apps/visualizer/src .claude/skills/sssf/apps/visualizer/shared --include=*.ts --include=*.vue` lists only `shared/harness.ts` and test files.

Map to "done when":

- One agy call shows tokens and "subscription", never $0.00: `spend.test.ts` (`fmtRunCost`, `usageRows`, `agentSpendLabel`) and `subscription.test.ts` (`sessions()`, `sessionDetail()`).
- Mixed and agy-only runs: `fmtRunCost` tests and `subscriptionFor` tests.
- 24-hour spend and amber flag unchanged by agy calls: the `dayCalls`/`daySpend` test in `subscription.test.ts` and the new `factory_runs.test.ts` test.
- "Antigravity" for an agy agent: `harness.test.ts` and the `agentSpendLabel` test.

## For the engineer

`adws/phase_times.py` is protected, and it computes the cost-to-p90 flag the factory board shows. The builder does not touch it, and no test in this plan depends on it.

- Today it reads `sessions.total_cost` for every run. Agy calls add $0 to that, so adding agy calls to a run does not change that run's cost, its ratio or its flag. That part already holds, and step 8e pins the dashboard's side.
- What it does not handle: a successful run made **only** of agy calls enters its chain's `<cost>` sample as $0.00. Enough of them pull the chain's cost p90 down, and a priced run in the same chain can then be flagged amber at a ratio it would not otherwise reach.
- Suggested change, in `read()` and `norms()`: mark a run whose `agent_end` events all belong to `agent_start`s with `coding_agent = 'agy'`, keep such runs out of the `<cost>` sample, and never emit a `cost` item for one. Add a case to `adws/tests/test_phase_times.py` (also protected) with an agy-only run in a chain and the same slow list with and without it.
- `budget.py`'s own daily and live checks sum `cost` and so already count agy calls as $0; no change is needed there for the dashboard's gauges to agree with them.
