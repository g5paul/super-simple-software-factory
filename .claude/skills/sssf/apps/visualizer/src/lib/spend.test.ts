import { expect, test } from "bun:test";
import { fmtCost } from "./format";
import {
  agentSpendLabel, fmtAttemptCost, fmtRosterCost, fmtRunCost, fmtTicketCost, fmtUsageCost, usageRows,
} from "./spend";

const sub = { calls: 1, tokens: 310000, priced_calls: 1 };
const subOnly = { calls: 2, tokens: 310000, priced_calls: 0 };
const dollars = (n: number | null) => (n === null ? "-" : `$${n.toFixed(2)}`);
const money = (n: number | null) => (n === null ? "—" : n ? `$${n.toFixed(4)}` : "$0");

const agyUsage = { input_tokens: 100000, output_tokens: 50000, cache_read_tokens: 120000, cache_write_tokens: 10000, reasoning_tokens: 30000, total_tokens: 310000 };
const agyEnd = { tokens: 310000, payload_json: JSON.stringify({ cost: 0, usage: agyUsage }) };

test("a mixed run shows dollars and the subscription tokens apart", () => {
  expect(fmtRunCost(1.24, sub)).toBe("$1.24 + 310.0k tokens on subscription");
});

test("a run of agy calls only shows subscription, never $0.00", () => {
  const text = fmtRunCost(0, subOnly);
  expect(text).toBe("subscription");
  expect(text).not.toContain("$");
});

test("a run without subscription calls reads as before", () => {
  for (const x of [0, 0.5, 1.24, null]) {
    expect(fmtRunCost(x)).toBe(fmtCost(x));
    expect(fmtRunCost(x, undefined)).toBe(fmtCost(x));
  }
});

test("an agy call's usage rows keep its tokens and carry no dollars", () => {
  const { rows, subscription, partial } = usageRows(agyEnd, "agy");
  expect(subscription).toBe(true);
  expect(partial).toBe(false);
  expect(rows.map((r) => [r.label, r.tokens])).toEqual([
    ["input", 100000], ["output", 50000], ["thinking", 30000], ["cache read", 120000], ["cache write", 10000], ["total", 310000],
  ]);
  expect(rows.every((r) => r.cost === null)).toBe(true);
  const shown = rows.map((r) => fmtUsageCost(r, subscription, money));
  expect(shown.at(-1)).toBe("subscription");
  expect(shown.some((s) => s.includes("$0"))).toBe(false);
});

test("an agy call without usage still shows its tokens and subscription", () => {
  const { rows, subscription, partial } = usageRows({ tokens: 900, payload_json: JSON.stringify({ cost: 0 }) }, "agy");
  expect(rows).toEqual([{ label: "total", tokens: 900, cost: null, kind: "total" }]);
  expect(subscription).toBe(true);
  expect(partial).toBe(false);
});

test("a Claude Code call with one total cost keeps its list price and no part costs", () => {
  const usage = { input_tokens: 10, output_tokens: 5, cache_read_tokens: 100, cache_write_tokens: 20, reasoning_tokens: 0, total_tokens: 135,
                  input_cost: 0, output_cost: 0, cache_read_cost: 0, cache_write_cost: 0, total_cost: 1.24 };
  const out = usageRows({ tokens: 135, payload_json: JSON.stringify({ cost: 1.24, usage }) }, "claude_code");
  expect(out.subscription).toBe(false);
  expect(out.partial).toBe(false);
  expect(out.rows).toEqual([
    { label: "input", tokens: 10, cost: null },
    { label: "output", tokens: 5, cost: null },
    { label: "cache read", tokens: 100, cost: null },
    { label: "cache write", tokens: 20, cost: null },
    { label: "total", tokens: 135, cost: 1.24, kind: "total" },
  ]);
  expect(fmtUsageCost(out.rows.at(-1)!, false, money)).toBe("$1.2400");
});

test("a pi call with part costs keeps them, with the thinking share nested", () => {
  const usage = { input_tokens: 100, output_tokens: 40, cache_read_tokens: 0, cache_write_tokens: 0, reasoning_tokens: 10, total_tokens: 140,
                  input_cost: 0.1, output_cost: 0.4, cache_read_cost: 0, cache_write_cost: 0, total_cost: 0.5 };
  const out = usageRows({ tokens: 140, payload_json: JSON.stringify({ cost: 0.5, usage }) }, "pi");
  expect(out.rows.map((r) => [r.label, r.tokens, r.cost, r.kind])).toEqual([
    ["input", 100, 0.1, undefined], ["output", 40, 0.4, undefined], ["thinking", 10, 0.1, "nested"],
    ["cache read", 0, 0, undefined], ["cache write", 0, 0, undefined], ["total", 140, 0.5, "total"],
  ]);
  expect(out.subscription).toBe(false);
});

test("a pre-breakdown call shows its lump cost and says it is partial", () => {
  const out = usageRows({ tokens: 77, payload_json: JSON.stringify({ cost: 0.3 }) }, "claude_code");
  expect(out).toEqual({ partial: true, subscription: false, rows: [{ label: "total", tokens: 77, cost: 0.3, kind: "total" }] });
});

test("the agent's line names Antigravity for agy and nothing for priced agents", () => {
  expect(agentSpendLabel("agy", [agyEnd])).toBe("Antigravity · subscription · 310.0k tokens");
  expect(agentSpendLabel("agy", [])).toBe("Antigravity · subscription");
  expect(agentSpendLabel("claude_code", [agyEnd])).toBeNull();
  expect(agentSpendLabel("pi", [agyEnd])).toBeNull();
});

test("ticket, attempt and roster costs: priced as before, subscription free of $, mixed has both", () => {
  expect(fmtTicketCost(0)).toBe("–");
  expect(fmtTicketCost(1.5)).toBe(fmtCost(1.5));
  expect(fmtTicketCost(0, 310000)).toBe("subscription, 310.0k tokens");
  expect(fmtTicketCost(0, 310000)).not.toContain("$");
  expect(fmtTicketCost(1.24, 310000)).toBe("$1.24 + 310.0k tokens on subscription");

  expect(fmtAttemptCost(2, undefined, dollars)).toBe("$2.00");
  expect(fmtAttemptCost(0, subOnly, dollars)).toBe("subscription");
  expect(fmtAttemptCost(1.24, sub, dollars)).toBe("$1.24 + 310.0k tokens on subscription");

  expect(fmtRosterCost(2, undefined, dollars)).toBe("$2.00");
  expect(fmtRosterCost(null, undefined, dollars)).toBe("-");
  expect(fmtRosterCost(null, 3, dollars)).toBe("subscription");
  expect(fmtRosterCost(2, 1, dollars)).toBe("$2.00 + subscription");
});
