import { afterEach, beforeEach, expect, test } from "bun:test";
import { Database } from "bun:sqlite";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { SssfDb } from "./db.ts";
import { daySpend } from "./day.ts";
import { liveSpend } from "./live.ts";

let dir: string;
let n = 0;
beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "sssf-subscription-"));
});
afterEach(() => rmSync(dir, { recursive: true, force: true }));

const HERE = "box";
const NOW = Date.parse("2026-11-01T12:00:00Z");
const SINCE = "2026-10-31T12:00:00.000+00:00";
const at = (hour: number, minute = 0) => `2026-11-01T${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}:00.000+00:00`;

// The payload shapes SSSF writes for each harness.
const AGY_USAGE = { input_tokens: 100000, output_tokens: 50000, cache_read_tokens: 120000, cache_write_tokens: 10000, reasoning_tokens: 30000, total_tokens: 310000 };
const agyStart = { coding_agent: "agy", model: "gemini-4-neon" };
const agyEnd = (cost = 0) => ({ cost, usage: AGY_USAGE });
const ccStart = { coding_agent: "claude_code", model: "claude-sonnet-5-5" };
const ccEnd = (cost = 1.24) => ({ cost, usage: { total_tokens: 1000, input_tokens: 600, output_tokens: 400 } });
const piStart = { coding_agent: "pi", model: "openai/gpt-6.1-sol" };

interface Seeded {
  path: string;
  db: Database;
  phase: (adw: string, name: string, owner: string) => string;
  event: (adw: string, phase: string | null, type: string, name: string, payload: object, when?: string) => void;
}

function create(opts: { name?: boolean } = {}): Seeded {
  const path = join(dir, `sssf-${(n += 1)}.db`);
  const db = new Database(path);
  db.exec(`CREATE TABLE sessions (adw_id TEXT PRIMARY KEY, adw_name TEXT, request TEXT, status TEXT, engineer TEXT,
           started_at TEXT, ended_at TEXT, total_tokens INTEGER, total_cost REAL, archived INTEGER DEFAULT 0)`);
  db.exec(`CREATE TABLE phases (phase_id TEXT, adw_id TEXT, seq INTEGER, name TEXT, kind TEXT, owner TEXT, description TEXT,
           status TEXT, attempt INTEGER, retries INTEGER, error TEXT, started_at TEXT, ended_at TEXT)`);
  db.exec(`CREATE TABLE agent_sessions (adw_id TEXT, agent TEXT, coding_agent TEXT, model TEXT, session_id TEXT,
           color TEXT, context_tokens INTEGER, context_window INTEGER, created_at TEXT, last_used_at TEXT)`);
  db.exec(`CREATE TABLE events (event_id TEXT, adw_id TEXT, phase_id TEXT, parent_id TEXT, type TEXT, ${opts.name === false ? "" : "name TEXT,"}
           payload_json TEXT, tokens INTEGER, started_at TEXT, ended_at TEXT)`);
  db.exec(`CREATE TABLE processes (id INTEGER PRIMARY KEY, adw_id TEXT, kind TEXT, name TEXT, pid INTEGER,
           command TEXT, started_at TEXT, ended_at TEXT, host TEXT)`);
  let seq = 0;
  const phase = (adw: string, name: string, owner: string) => {
    seq += 1;
    const id = `${adw}_${seq}_${name}`;
    db.query("INSERT INTO phases VALUES (?, ?, ?, ?, 'agent', ?, NULL, 'success', 0, 0, NULL, ?, ?)").run(id, adw, seq, name, owner, at(9), at(10));
    return id;
  };
  const event = (adw: string, phaseId: string | null, type: string, name: string, payload: object, when = at(10)) => {
    if (opts.name === false) {
      db.query("INSERT INTO events (adw_id, phase_id, type, payload_json, started_at) VALUES (?, ?, ?, ?, ?)")
        .run(adw, phaseId, type, JSON.stringify(payload), when);
    } else {
      db.query("INSERT INTO events (adw_id, phase_id, type, name, payload_json, started_at) VALUES (?, ?, ?, ?, ?, ?)")
        .run(adw, phaseId, type, name, JSON.stringify(payload), when);
    }
  };
  return { path, db, phase, event };
}

function session(s: Seeded, id: string, cost: number, tokens: number, status = "success") {
  s.db.query("INSERT INTO sessions VALUES (?, 'adw_x', 'req', ?, 'e', ?, ?, ?, ?, 0)").run(id, status, at(9), at(10), tokens, cost);
}

function call(s: Seeded, adw: string, agent: string, start: object, end: object, when = at(10)) {
  const ph = s.phase(adw, agent, agent);
  s.event(adw, ph, "agent_start", agent, start, when);
  s.event(adw, ph, "agent_end", agent, end, when);
  return ph;
}

/** One run per harness mix: cc (Claude Code), mix (Claude Code and agy), agy (agy only), pi, swap (one name, two harnesses). */
function runs(): SssfDb {
  const s = create();
  session(s, "cc", 1.24, 1000);
  call(s, "cc", "builder", ccStart, ccEnd());
  session(s, "mix", 1.24, 311000);
  call(s, "mix", "builder", ccStart, ccEnd());
  call(s, "mix", "reviewer", agyStart, agyEnd());
  session(s, "agy", 0, 310000);
  call(s, "agy", "builder", agyStart, agyEnd());
  session(s, "pi", 0.3, 500);
  call(s, "pi", "builder", piStart, { cost: 0.3, usage: { total_tokens: 500 } });
  session(s, "swap", 1.24, 311000);
  const first = s.phase("swap", "builder_1", "builder");
  s.event("swap", first, "agent_start", "builder", ccStart);
  s.event("swap", first, "agent_end", "builder", ccEnd());
  const second = s.phase("swap", "builder_2", "builder");
  s.event("swap", second, "agent_start", "builder", agyStart);
  s.event("swap", second, "agent_end", "builder", agyEnd());
  s.db.close();
  return new SssfDb(s.path);
}

test("subscriptionFor counts a run's agy calls and tokens apart from its priced calls", () => {
  const db = runs();
  const sub = db.subscriptionFor(["cc", "mix", "agy", "pi", "swap"]);
  db.close();
  expect(sub.get("mix")).toEqual({ calls: 1, tokens: 310000, priced_calls: 1 });
  expect(sub.get("agy")).toEqual({ calls: 1, tokens: 310000, priced_calls: 0 });
  expect(sub.has("cc")).toBe(false);
  expect(sub.has("pi")).toBe(false);
});

test("an agent that ran Claude Code and later agy is counted call by call", () => {
  const db = runs();
  const sub = db.subscriptionFor(["swap"]);
  db.close();
  expect(sub.get("swap")).toEqual({ calls: 1, tokens: 310000, priced_calls: 1 });
});

test("subscriptionFor with no ids, or on a trace without event names, is empty", () => {
  const db = runs();
  expect(db.subscriptionFor([]).size).toBe(0);
  db.close();
  const s = create({ name: false });
  s.db.close();
  const old = new SssfDb(s.path);
  expect(old.subscriptionFor(["x"]).size).toBe(0);
  old.close();
});

test("sessions() and sessionDetail() carry subscription for agy runs and have no key for others", () => {
  const db = runs();
  const list = db.sessions();
  const by = (id: string) => list.find((r) => r.adw_id === id)!;
  expect(by("mix").subscription).toEqual({ calls: 1, tokens: 310000, priced_calls: 1 });
  expect(by("agy").subscription).toEqual({ calls: 1, tokens: 310000, priced_calls: 0 });
  expect("subscription" in by("cc")).toBe(false);
  expect("subscription" in by("pi")).toBe(false);
  expect(db.sessionDetail("mix")!.subscription).toEqual({ calls: 1, tokens: 310000, priced_calls: 1 });
  expect(db.sessionDetail("agy")!.subscription?.priced_calls).toBe(0);
  expect("subscription" in db.sessionDetail("cc")!).toBe(false);
  // The dollar total stays dollars only; the token total keeps the agy tokens.
  expect(by("agy").total_cost).toBe(0);
  expect(by("agy").total_tokens).toBe(310000);
  db.close();
});

test("a running agy agent is known as agy before its agent_sessions row exists", () => {
  const s = create();
  session(s, "live", 0, 0, "running");
  const ph = s.phase("live", "builder", "builder");
  s.event("live", ph, "agent_start", "builder", agyStart);
  s.db.close();
  const db = new SssfDb(s.path);
  const [agent] = db.agentSessions("live");
  db.close();
  expect(agent!.coding_agent).toBe("agy");
  expect(agent!.model).toBe("gemini-4-neon");
});

/** A trace of priced calls, optionally with agy calls added, and the 24-hour spend read from it. */
function day(withAgy: boolean, agyCost: number, cap: number): ReturnType<typeof daySpend> {
  const s = create();
  session(s, "r1", 0, 0);
  call(s, "r1", "builder", ccStart, ccEnd(1.5), at(8));
  call(s, "r1", "tester", piStart, { cost: 0.5 }, at(9));
  call(s, "r1", "fixer", ccStart, ccEnd(2), at(11));
  if (withAgy) {
    call(s, "r1", "scout", agyStart, agyEnd(agyCost), at(8, 30));
    call(s, "r1", "judge", agyStart, agyEnd(agyCost), at(10));
  }
  s.db.close();
  const db = new SssfDb(s.path);
  const spend = daySpend(db.dayCalls(SINCE), cap, NOW);
  db.close();
  return spend;
}

test("the 24-hour spend is the same with or without agy calls in the trace", () => {
  expect(day(true, 0, 100)).toEqual(day(false, 0, 100));
  expect(day(true, 5, 100)).toEqual(day(false, 0, 100));   // a made-up cost on an agy call is still left out
  const over = day(false, 0, 3);
  expect(over.clears_at).not.toBeNull();
  expect(day(true, 0, 3)).toEqual(over);
  expect(day(true, 5, 3)).toEqual(over);
});

function live(withAgy: boolean) {
  const s = create();
  session(s, "alive", 0, 0, "running");
  session(s, "quiet", 0, 0, "running");
  s.db.query("INSERT INTO processes (adw_id, kind, pid, started_at, ended_at, host) VALUES (?, 'adw', ?, ?, NULL, ?)").run("alive", 101, at(9), HERE);
  s.db.query("INSERT INTO processes (adw_id, kind, pid, started_at, ended_at, host) VALUES (?, 'adw', ?, ?, NULL, ?)").run("quiet", 102, at(9), HERE);
  call(s, "alive", "builder", ccStart, ccEnd(0.25), at(10));
  call(s, "quiet", "builder", ccStart, ccEnd(0.5), at(10));
  if (withAgy) call(s, "alive", "reviewer", agyStart, agyEnd(5), at(10, 30));
  s.db.close();
  const db = new SssfDb(s.path);
  const spend = liveSpend(db.liveRows(), 1, () => true, HERE);
  db.close();
  return spend;
}

test("live spend is the same with agy calls, and marks only the run that has one", () => {
  const without = live(false);
  const withAgy = live(true);
  expect(withAgy.spent).toBe(without.spent);
  expect(withAgy.runs.find((r) => r.adw_id === "alive")).toEqual({ adw_id: "alive", cost: 0.25, subscription: true });
  expect("subscription" in withAgy.runs.find((r) => r.adw_id === "quiet")!).toBe(false);
  expect(without.runs.every((r) => !("subscription" in r))).toBe(true);
});

test("dayCalls and liveRows still read a trace whose events have no name column", () => {
  const s = create({ name: false });
  session(s, "old", 0, 0, "running");
  s.db.query("INSERT INTO processes (adw_id, kind, pid, started_at, ended_at, host) VALUES ('old', 'adw', 101, ?, NULL, ?)").run(at(9), HERE);
  s.event("old", null, "agent_end", "", { cost: 0.75 }, at(10));
  s.db.close();
  const db = new SssfDb(s.path);
  expect(db.dayCalls(SINCE)).toEqual([{ at: at(10), cost: 0.75 }]);
  const [row] = db.liveRows();
  db.close();
  expect(row!.cost).toBe(0.75);
  expect("subscription_calls" in row!).toBe(false);
});
