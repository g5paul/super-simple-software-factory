// What the dashboard prints where a price would go. Pure, so `bun test` covers it.
// Subscription (agy) calls report tokens and no dollars; see shared/harness.ts.
import type { AgentEndPayload, SubscriptionUse } from './types'
import { harnessName, onSubscription } from '../../shared/harness'
import { fmtCost, fmtTokens } from './format'

export const SUBSCRIPTION = 'subscription'

export interface UsageRow {
  label: string
  tokens: number
  /** null: the coding agent reported only a total, so this share is unknown. */
  cost: number | null
  /** Total gets a rule above it; reasoning is indented under output. */
  kind?: 'total' | 'nested'
  title?: string
}

type Dollars = (n: number | null) => string
type EndLike = { tokens: number | null; payload_json: string | null }

export function subscriptionOnly(sub?: SubscriptionUse | null): boolean {
  return !!sub && sub.calls > 0 && sub.priced_calls === 0
}

/** A run's cost: dollars, dollars plus subscription tokens, or just "subscription". */
export function fmtRunCost(cost: number | null | undefined, sub?: SubscriptionUse | null): string {
  if (!sub || sub.calls === 0) return fmtCost(cost)
  if (subscriptionOnly(sub)) return SUBSCRIPTION
  return `${fmtCost(cost)} + ${fmtTokens(sub.tokens)} tokens on subscription`
}

export function runCostTitle(sub?: SubscriptionUse | null): string | null {
  if (!sub || sub.calls === 0) return null
  const calls = sub.calls === 1 ? '1 call ran' : `${sub.calls} calls ran`
  return `${calls} on a subscription (Antigravity): ${fmtTokens(sub.tokens)} tokens, no dollar price. They are not in the dollar total.`
}

function parse(end: EndLike): AgentEndPayload {
  try {
    return JSON.parse(end.payload_json ?? '{}') as AgentEndPayload
  } catch {
    // A malformed payload is a missing panel, never a broken detail view.
    return {}
  }
}

/** The cost table of one agent call, off its `agent_end` event. */
export function usageRows(
  end: EndLike,
  codingAgent: string | null | undefined,
): { rows: UsageRow[]; partial: boolean; subscription: boolean } {
  const subscription = onSubscription(codingAgent)
  const payload = parse(end)
  const u = payload.usage
  if (!u) {
    // Pre-breakdown run: the event's own token count and the lump cost still hold.
    return {
      partial: !subscription,
      subscription,
      rows: [{ label: 'total', tokens: end.tokens ?? 0, cost: subscription ? null : (payload.cost ?? 0), kind: 'total' }],
    }
  }
  // Claude Code reports one total cost and no breakdown. Its components arrive
  // as zero; showing $0 would claim those tokens were free.
  const unsplit =
    u.total_cost > 0 && !u.input_cost && !u.output_cost && !u.cache_read_cost && !u.cache_write_cost
  const part = (cost: number) => (unsplit ? null : cost)
  const rows: UsageRow[] = [
    { label: 'input', tokens: u.input_tokens, cost: part(u.input_cost) },
    { label: 'output', tokens: u.output_tokens, cost: part(u.output_cost) },
  ]
  if (u.reasoning_tokens) {
    // Thinking bills at the output rate, so its share of the output cost is
    // exact arithmetic — but it is already INSIDE the output row above.
    const share = u.output_tokens ? (u.output_cost * u.reasoning_tokens) / u.output_tokens : 0
    rows.push({
      label: 'thinking',
      tokens: u.reasoning_tokens,
      cost: part(share),
      kind: 'nested',
      title: 'Thinking tokens — part of output above, billed at the output rate. Not added to the total.',
    })
  }
  rows.push(
    { label: 'cache read', tokens: u.cache_read_tokens, cost: part(u.cache_read_cost) },
    { label: 'cache write', tokens: u.cache_write_tokens, cost: part(u.cache_write_cost) },
    { label: 'total', tokens: u.total_tokens, cost: u.total_cost, kind: 'total' },
  )
  if (subscription) for (const r of rows) r.cost = null
  return { rows, partial: false, subscription }
}

export function fmtUsageCost(row: UsageRow, subscription: boolean, money: Dollars): string {
  return subscription && row.kind === 'total' ? SUBSCRIPTION : money(row.cost)
}

/** The line under an agent's model in the run view; null for a priced agent. */
export function agentSpendLabel(codingAgent: string | null | undefined, ends: EndLike[]): string | null {
  if (!onSubscription(codingAgent)) return null
  const name = harnessName(codingAgent as string)
  if (!ends.length) return `${name} · ${SUBSCRIPTION}`
  const total = ends.reduce((sum, e) => sum + (parse(e).usage?.total_tokens ?? e.tokens ?? 0), 0)
  return `${name} · ${SUBSCRIPTION} · ${fmtTokens(total)} tokens`
}

export function fmtTicketCost(cost: number, subscriptionTokens?: number): string {
  if (!subscriptionTokens) return cost ? fmtCost(cost) : '–'
  if (!cost) return `${SUBSCRIPTION}, ${fmtTokens(subscriptionTokens)} tokens`
  return `${fmtCost(cost)} + ${fmtTokens(subscriptionTokens)} tokens on subscription`
}

export function fmtAttemptCost(cost: number | null, sub: SubscriptionUse | undefined, dollars: Dollars): string {
  if (!sub || sub.calls === 0) return dollars(cost)
  if (subscriptionOnly(sub)) return SUBSCRIPTION
  return `${dollars(cost)} + ${fmtTokens(sub.tokens)} tokens on subscription`
}

export function fmtRosterCost(median: number | null, subscriptionAttempts: number | undefined, dollars: Dollars): string {
  if (!subscriptionAttempts) return dollars(median)
  if (median === null) return SUBSCRIPTION
  return `${dollars(median)} + ${SUBSCRIPTION}`
}
