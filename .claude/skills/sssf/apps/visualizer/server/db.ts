/**
 * SQLite reader over a target repo's sssf.db.
 *
 * The read connection is opened readonly and every query on it is a SELECT —
 * the writers are the tracers of running ADW processes, and WAL lets us read
 * straight through their inserts.
 *
 * ONE exception, opened lazily on its own connection: `setArchived`. Archiving
 * is review triage — "I have looked at this run" — which has to outlive a
 * browser, so it lives on the session row rather than in localStorage. It is
 * the only write this process can make, it touches exactly one column, and it
 * never runs unless a human clicks the button.
 */
import { Database } from "bun:sqlite";
import { existsSync } from "node:fs";
import { dirname, isAbsolute, resolve } from "node:path";
import { SANDBOX_EVENTS, caps, leftovers, sandbox, stopReason, ticketRun, worktree, type RunEvent } from "./runview.ts";
import { SUBSCRIPTION_AGENTS } from "../shared/harness.ts";
import { runTrial, type AttemptRow } from "./trials.ts";
import type {
  AgentSession,
  PiCall,
  AgentStartPayload,
  RunWorktree,
  Envelope,
  Event,
  EventsPage,
  GateResult,
  Phase,
  Session,
  SessionDetail,
  SessionSummary,
  SessionUsage,
  SubscriptionUse,
  TrialView,
} from "../shared/types.ts";

const DEFAULT_DB_RELATIVE = "adws/adw_data/sssf.db";
const MAX_LIMIT = 1000;
/** The events runview.worktree reads: where a run worked, and how its branch ended. */
const WORKTREE_EVENTS = "'worktree', 'worktree_merged', 'worktree_discarded'";
const DEFAULT_LIMIT = 500;
/** The coding_agent of the agent_start a call (alias e) belongs to: the latest earlier one of its run and agent. */
const CALL_AGENT = `(SELECT json_extract(st.payload_json, '$.coding_agent') FROM events st
   WHERE st.adw_id = e.adw_id AND st.name = e.name AND st.type = 'agent_start' AND st.rowid < e.rowid
   ORDER BY st.rowid DESC LIMIT 1)`;
const SUBSCRIPTION_SQL = SUBSCRIPTION_AGENTS.map((a) => `'${a}'`).join(", ");   // constants, never input
/** True for a priced call; a call with no agent_start, or one without coding_agent, is priced. */
const PRICED = `coalesce(${CALL_AGENT}, '') NOT IN (${SUBSCRIPTION_SQL})`;

/**
 * Resolve the db path: --db arg wins, then SSSF_DB, then <cwd>/adws/adw_data/sssf.db.
 * The db lives in the TARGET repo, so cwd is the repo the visualizer is pointed at.
 */
export function resolveDbPath(argv: string[] = Bun.argv): string {
  const flagIndex = argv.indexOf("--db");
  const inline = argv.find((a) => a.startsWith("--db="));
  const raw =
    (flagIndex !== -1 ? argv[flagIndex + 1] : undefined) ??
    inline?.slice("--db=".length) ??
    process.env.SSSF_DB ??
    DEFAULT_DB_RELATIVE;

  return isAbsolute(raw) ? raw : resolve(process.cwd(), raw);
}

/** One run as the factory board reads it from the trace. */
export interface FactoryRunRow {
  adw_id: string;
  adw_name: string | null;
  status: string | null;
  started_at: string | null;
  ended_at: string | null;
  last_error: string | null;
  open_pid: number | null;
  open_host: string | null;
  has_processes: number;
  refusals: number;
  bypasses: number | null;
  blocking: number | null;
  blocked_reviews: number;
}

export class SssfDb {
  readonly path: string;
  /**
   * Where the ADW session dirs live: `{data_dir}/sessions/{adw_id}/{agent}/`.
   * The db sits in the same data_dir (config's `observability.db` defaults to
   * `adws/adw_data/sssf.db`), so deriving it as a sibling of the db file keeps
   * working when the whole data_dir is relocated.
   */
  readonly sessionsDir: string;
  readonly journalMode: string;
  private readonly db: Database;
  /** Opened on first archive and kept; null until then. */
  private writer: Database | null = null;
  /** Cache for optionalColumn(), keyed "table.column". Only ever false → true. */
  private readonly columnCache = new Map<string, boolean>();

  constructor(path: string) {
    if (!existsSync(path)) {
      throw new Error(
        `sssf.db not found at ${path}\n` +
          `Point the visualizer at a target repo: --db <path> or SSSF_DB=<path>, ` +
          `or run it from a repo root containing ${DEFAULT_DB_RELATIVE}`,
      );
    }
    this.path = path;
    this.sessionsDir = resolve(dirname(path), "sessions");
    this.db = new Database(path, { readonly: true });

    // WAL is set by the tracer when it creates the db; a readonly connection
    // cannot change it, so we assert rather than set, and always take the
    // busy_timeout so a concurrent writer never turns into a failed request.
    this.db.exec("PRAGMA busy_timeout = 5000");
    this.db.exec("PRAGMA synchronous = NORMAL");
    const mode = this.db
      .query<{ journal_mode: string }, []>("PRAGMA journal_mode")
      .get();
    this.journalMode = mode?.journal_mode ?? "unknown";
    if (this.journalMode.toLowerCase() !== "wal") {
      console.warn(
        `[db] journal_mode is "${this.journalMode}", expected "wal" — ` +
          `live reads during agent writes may block`,
      );
    }

  }

  /**
   * A SELECT fragment for a column the tracer adds by migration.
   *
   * We open readonly and cannot run those ALTERs ourselves, so selecting one
   * blindly would throw "no such column" on every request against a db an older
   * tracer wrote. Instead we probe and substitute NULL, which reads downstream
   * as "this db predates the column" — the same thing the UI shows for a row
   * the migration didn't backfill.
   *
   * The probe re-runs while the column is missing, because the tracer's ALTER
   * can land while we're serving: a startup-only check would keep returning
   * NULL for the rest of the process even after the data arrived. Once seen,
   * a column never goes away, so it latches.
   */
  private hasColumn(table: string, column: string): boolean {
    const key = `${table}.${column}`;
    if (!this.columnCache.get(key)) {
      const cols = this.db
        .query<{ name: string }, []>(`PRAGMA table_info(${table})`)
        .all();
      this.columnCache.set(key, cols.some((c) => c.name === column));
    }
    return this.columnCache.get(key) ?? false;
  }

  private optionalColumn(table: string, column: string): string {
    return this.hasColumn(table, column) ? column : `NULL AS ${column}`;
  }

  /** Every Claude Code session id an agent ran under, to tell SSSF's spend from interactive spend. */
  /**
   * Every coding-agent session an SSSF run started. agent_sessions keeps one
   * row per agent, its latest, so an agent that runs several sessions in one
   * run (adw_tickets: one builder per ticket) is found through its
   * agent_start events too.
   */
  agentSessionIds(): string[] {
    return (this.db.query(
      "SELECT session_id FROM agent_sessions WHERE session_id IS NOT NULL " +
        "UNION SELECT json_extract(payload_json, '$.session_id') FROM events " +
        "WHERE type = 'agent_start' AND json_extract(payload_json, '$.session_id') IS NOT NULL",
    ).all() as { session_id: string }[]).map((r) => r.session_id);
  }

  /**
   * Every Pi agent call since `since`, with the model its agent started with.
   * An agent_end names its agent, so it pairs with that agent's latest
   * agent_start in the same run.
   */
  piCalls(since: string): PiCall[] {
    return this.db.query(
      `SELECT at, json_extract(start, '$.model') AS model, cost, input_tokens, output_tokens FROM (
         SELECT e.started_at AS at,
                json_extract(e.payload_json, '$.cost') AS cost,
                coalesce(json_extract(e.payload_json, '$.usage.input_tokens'), 0)
                  + coalesce(json_extract(e.payload_json, '$.usage.cache_read_tokens'), 0)
                  + coalesce(json_extract(e.payload_json, '$.usage.cache_write_tokens'), 0) AS input_tokens,
                coalesce(json_extract(e.payload_json, '$.usage.output_tokens'), 0) AS output_tokens,
                (SELECT payload_json FROM events
                  WHERE adw_id = e.adw_id AND name = e.name AND type = 'agent_start' AND started_at <= e.started_at
                  ORDER BY started_at DESC LIMIT 1) AS start
         FROM events e
         WHERE e.type = 'agent_end' AND e.started_at >= ?)
       WHERE json_extract(start, '$.coding_agent') = 'pi'
       ORDER BY at`,
    ).all(since) as PiCall[];
  }

  /**
   * The latest stop at the ChatGPT plan's usage limit since `since`, if any.
   * An archived run is left out: a proof run with a stand-in pi records the
   * same event, and archiving it keeps it off the account panel.
   */
  piLimitHit(since: string): { at: string; adw_id: string } | null {
    const archived = this.hasColumn("sessions", "archived")
      ? "AND NOT EXISTS (SELECT 1 FROM sessions s WHERE s.adw_id = e.adw_id AND s.archived = 1)"
      : "";
    return this.db
      .query<{ at: string; adw_id: string }, [string]>(
        `SELECT e.started_at AS at, e.adw_id FROM events e
          WHERE e.name = 'rate_limit_stop' AND json_extract(e.payload_json, '$.provider') = 'openai'
            AND e.started_at >= ? ${archived}
          ORDER BY e.started_at DESC LIMIT 1`,
      )
      .get(since) ?? null;
  }

  close(): void {
    this.writer?.close();
    this.db.close();
  }

  /**
   * Archive or restore a session — the only write in this process.
   *
   * busy_timeout matters: a run may be mid-insert on the same WAL db, and a
   * click should wait its turn rather than fail. Returns false when the id
   * does not exist, so the route can 404 instead of silently succeeding.
   */
  setArchived(adwId: string, archived: boolean): boolean {
    if (!this.hasColumn("sessions", "archived")) {
      throw new Error("this db predates the archived column — run any ADW once to migrate it");
    }
    if (!this.writer) {
      this.writer = new Database(this.path);
      this.writer.exec("PRAGMA busy_timeout=5000;");
    }
    this.writer
      .query("UPDATE sessions SET archived = ? WHERE adw_id = ?")
      .run(archived ? 1 : 0, adwId);
    return this.session(adwId) !== null;
  }

  /** Sessions, most recent first, each with its phase statuses for the progress dots. */
  sessions(limit = 200): SessionSummary[] {
    const rows = this.db
      .query<Session, [number]>(
        `SELECT adw_id, ${this.optionalColumn("sessions", "adw_name")}, request,
                status, engineer, started_at, ended_at,
                total_tokens, total_cost,
                ${this.optionalColumn("sessions", "archived")}
           FROM sessions
          WHERE COALESCE(${this.hasColumn("sessions", "archived") ? "archived" : "0"}, 0) = 0
          ORDER BY started_at DESC, rowid DESC
          LIMIT ?`,
      )
      .all(clamp(limit, 1, MAX_LIMIT));

    if (rows.length === 0) return [];

    // Embed each session's phases so the L1 progress dots cost no extra request.
    const ids = rows.map((row) => row.adw_id);
    const placeholders = ids.map(() => "?").join(", ");
    const phaseRows = this.db
      .query<Phase, string[]>(
        `SELECT phase_id, adw_id, seq, name, kind, owner, description, status,
                attempt, retries, error, started_at, ended_at
           FROM phases WHERE adw_id IN (${placeholders}) ORDER BY seq, rowid`,
      )
      .all(...ids);

    const byAdw = new Map<string, Phase[]>();
    for (const phase of phaseRows) {
      const list = byAdw.get(phase.adw_id);
      if (list) list.push(phase);
      else byAdw.set(phase.adw_id, [phase]);
    }

    // Agents come along too: an L1 card draws a per-agent dot timeline, and its
    // dots are colored per agent — without this it would be one request per card.
    const agentsByAdw = this.agentsFor(ids);
    const worktreeByAdw = this.worktreesFor(ids);
    const subscriptionByAdw = this.subscriptionFor(ids);

    const summaries: SessionSummary[] = [];
    for (const session of rows) {
      const phases = byAdw.get(session.adw_id) ?? [];
      const summary: SessionSummary = Object.assign(session, {
        phases,
        phase_count: phases.length,
        agents: agentsByAdw.get(session.adw_id) ?? [],
        worktree: worktreeByAdw.get(session.adw_id) ?? null,
      });
      const subscription = subscriptionByAdw.get(session.adw_id);
      if (subscription) summary.subscription = subscription;
      summaries.push(summary);
    }
    return summaries;
  }

  session(adwId: string): Session | null {
    return (
      this.db
        .query<Session, [string]>(
          `SELECT adw_id, ${this.optionalColumn("sessions", "adw_name")}, request,
                  status, engineer, started_at, ended_at,
                  total_tokens, total_cost
             FROM sessions WHERE adw_id = ?`,
        )
        .get(adwId) ?? null
    );
  }

  phases(adwId: string): Phase[] {
    return this.db
      .query<Phase, [string]>(
        `SELECT phase_id, adw_id, seq, name, kind, owner, description, status,
                attempt, retries, error, started_at, ended_at
           FROM phases WHERE adw_id = ? ORDER BY seq, rowid`,
      )
      .all(adwId);
  }

  agentSessions(adwId: string): AgentSession[] {
    return this.agentsFor([adwId]).get(adwId) ?? [];
  }

  /**
   * Agents per session, for a set of ids at once: the agent_sessions rows plus
   * anything that has started but not finished.
   *
   * agents.py writes the agent_sessions row only after the envelope persists, so
   * a running agent has no row there — precisely the case the live view exists
   * for. Its model, color and session_id are already on the agent_start event,
   * so a lane is labelled and colored from the moment the agent spawns.
   */
  private agentsFor(adwIds: string[]): Map<string, AgentSession[]> {
    const byAdw = new Map<string, AgentSession[]>();
    if (adwIds.length === 0) return byAdw;
    const placeholders = adwIds.map(() => "?").join(", ");

    const append = (adwId: string, agent: AgentSession) => {
      const list = byAdw.get(adwId);
      if (list) list.push(agent);
      else byAdw.set(adwId, [agent]);
    };

    const color = this.optionalColumn("agent_sessions", "color");
    const ctxUsed = this.optionalColumn("agent_sessions", "context_tokens");
    const ctxWindow = this.optionalColumn("agent_sessions", "context_window");

    const completed = this.db
      .query<AgentSession, string[]>(
        `SELECT adw_id, agent, coding_agent, model, session_id, ${color},
                ${ctxUsed}, ${ctxWindow}, created_at, last_used_at
           FROM agent_sessions WHERE adw_id IN (${placeholders})
          ORDER BY created_at, agent`,
      )
      .all(...adwIds);
    for (const row of completed) append(row.adw_id, row);

    const started = this.db
      .query<
        {
          adw_id: string;
          agent: string | null;
          payload_json: string | null;
          started_at: string | null;
        },
        string[]
      >(
        `SELECT e.adw_id, p.owner AS agent, e.payload_json, e.started_at
           FROM events e JOIN phases p ON p.phase_id = e.phase_id
          WHERE e.adw_id IN (${placeholders}) AND e.type = 'agent_start'
          ORDER BY e.rowid`,
      )
      .all(...adwIds);

    for (const row of started) {
      if (!row.agent) continue;
      // A finished row is authoritative; only fill genuine gaps.
      if (byAdw.get(row.adw_id)?.some((a) => a.agent === row.agent)) continue;
      let payload: AgentStartPayload = {};
      try {
        payload = JSON.parse(row.payload_json ?? "{}") as AgentStartPayload;
      } catch {
        // A malformed payload just means no label — never a failed request.
      }
      append(row.adw_id, {
        adw_id: row.adw_id,
        agent: row.agent,
        coding_agent: payload.coding_agent ?? null,
        model: payload.model ?? null,
        session_id: payload.session_id ?? null,
        color: payload.color ?? null,
        // Occupancy is only known once the agent's turn closes.
        context_tokens: null,
        context_window: null,
        created_at: row.started_at,
        last_used_at: row.started_at,
      });
    }
    return byAdw;
  }

  /** Session + phases + agents in one shot — L2 needs all three to draw lanes. */
  sessionDetail(adwId: string): SessionDetail | null {
    const session = this.session(adwId);
    if (!session) return null;

    const phases = this.phases(adwId);
    const events = this.runEvents(adwId);
    const detail: SessionDetail = {
      session,
      caps: caps(events),
      stop: stopReason(events, phases, session.status),
      leftovers: leftovers(events),
      tickets: ticketRun(events, phases),
      worktree: worktree(events),
      sandbox: sandbox(events),
      trial: runTrial(events),
      usage: this.usage(adwId),
      phases,
      agents: this.agentSessions(adwId),
    };
    const subscription = this.subscriptionFor([adwId]).get(adwId);
    if (subscription) detail.subscription = subscription;
    return detail;
  }

  /** Each run's calls on a subscription harness (agy). A run with none has no entry. */
  subscriptionFor(adwIds: string[]): Map<string, SubscriptionUse> {
    const out = new Map<string, SubscriptionUse>();
    if (adwIds.length === 0 || !this.hasColumn("events", "name")) return out;
    try {
      const placeholders = adwIds.map(() => "?").join(", ");
      const rows = this.db
        .query<{ adw_id: string; calls: number; tokens: number; priced_calls: number }, string[]>(
          `SELECT e.adw_id,
                  sum(CASE WHEN ${PRICED} THEN 0 ELSE 1 END) AS calls,
                  sum(CASE WHEN ${PRICED} THEN 0
                           ELSE coalesce(json_extract(e.payload_json, '$.usage.total_tokens'), 0) END) AS tokens,
                  sum(CASE WHEN ${PRICED} THEN 1 ELSE 0 END) AS priced_calls
             FROM events e
            WHERE e.adw_id IN (${placeholders}) AND e.type = 'agent_end'
            GROUP BY e.adw_id`,
        )
        .all(...adwIds);
      for (const r of rows) {
        if (r.calls > 0) out.set(r.adw_id, { calls: r.calls, tokens: r.tokens, priced_calls: r.priced_calls });
      }
    } catch {
      return new Map();
    }
    return out;
  }

  /** Each `--worktree` run's branch and how it ended, for the list's cards. A plain run has no entry. */
  private worktreesFor(ids: string[]): Map<string, RunWorktree> {
    const placeholders = ids.map(() => "?").join(", ");
    const rows = this.db
      .query<RunEvent & { adw_id: string }, string[]>(
        `SELECT adw_id, type, name, phase_id, payload_json FROM events
          WHERE adw_id IN (${placeholders}) AND name IN (${WORKTREE_EVENTS}) ORDER BY rowid`,
      )
      .all(...ids);
    const eventsByAdw = new Map<string, RunEvent[]>();
    for (const row of rows) eventsByAdw.set(row.adw_id, [...(eventsByAdw.get(row.adw_id) ?? []), row]);
    const byAdw = new Map<string, RunWorktree>();
    for (const [adwId, events] of eventsByAdw) {
      const place = worktree(events);
      if (place) byAdw.set(adwId, place);
    }
    return byAdw;
  }

  /** Every remote VM's end, for the allowance gauge: when, and what it used. */
  sandboxEnds(): { at: string; payload_json: string | null }[] {
    return this.db
      .query<{ at: string; payload_json: string | null }, []>(
        `SELECT started_at AS at, payload_json FROM events WHERE name = 'sandbox_end' ORDER BY started_at`,
      )
      .all();
  }

  /** The few events runview reads: caps, stops, the worktree, the ticket list, and agent costs. */
  private runEvents(adwId: string): RunEvent[] {
    return this.db
      .query<RunEvent, [string]>(
        `SELECT type, name, phase_id, payload_json FROM events
          WHERE adw_id = ? AND (type IN ('agent_start', 'agent_end', 'error')
                                OR name IN ('run_caps', 'tickets', 'trial', 'trial_panel', ${WORKTREE_EVENTS},
                                            ${SANDBOX_EVENTS.map((n) => `'${n}'`).join(", ")}))
          ORDER BY rowid`,
      )
      .all(adwId);
  }

  /**
   * Raw tokens read and written, beside the billed headline.
   *
   * Derived from the `agent_end` payloads rather than stored, so every run
   * already in the db gets the split without a migration or a re-run.
   *
   * `total_tokens` is a SPEND number: every turn re-sends the whole
   * conversation, so an 86k conversation over 49 turns bills millions. These
   * two say what actually moved — material read for the first time, and
   * material generated. The gap between them and the headline is cached
   * re-reads, which is usually most of it.
   */
  usage(adwId: string): SessionUsage {
    const rows = this.db
      .query<{ payload_json: string | null }, [string]>(
        "SELECT payload_json FROM events WHERE adw_id = ? AND type = 'agent_end'",
      )
      .all(adwId);

    let read = 0;
    let written = 0;
    for (const row of rows) {
      if (!row.payload_json) continue;
      try {
        const u = (JSON.parse(row.payload_json) as { usage?: Record<string, number> }).usage;
        if (!u) continue;
        // RAW reads only: material entering the context for the first time,
        // billed either as uncached input or as a cache write. Cache reads are
        // the same tokens served again on later turns — counting them here
        // would rebuild the very inflation this split exists to expose.
        read += (u.input_tokens ?? 0) + (u.cache_write_tokens ?? 0);
        written += u.output_tokens ?? 0;
      } catch {
        /* a payload written by an older tracer simply contributes nothing */
      }
    }
    return { read, written };
  }

  /**
   * The polling query. Rowid cursor, insertion order, bounded page — the same
   * mechanism serves the live tail and lazy-paged history.
   */
  events(adwId: string, after = 0, limit = DEFAULT_LIMIT): EventsPage {
    const cappedLimit = clamp(limit, 1, MAX_LIMIT);
    const events = this.db
      .query<Event, [string, number, number]>(
        `SELECT rowid, event_id, adw_id, phase_id, parent_id, type, name,
                payload_json, tokens, started_at, ended_at
           FROM events
          WHERE adw_id = ? AND rowid > ?
          ORDER BY rowid
          LIMIT ?`,
      )
      .all(adwId, Math.max(0, after), cappedLimit);

    return {
      events,
      cursor: events.length > 0 ? events[events.length - 1]!.rowid : Math.max(0, after),
      has_more: events.length === cappedLimit,
    };
  }

  envelopes(adwId: string): Envelope[] {
    return this.db
      .query<Envelope, [string]>(
        `SELECT envelope_id, adw_id, phase_id, agent, output_type, payload_json,
                valid, attempt, created_at
           FROM envelopes WHERE adw_id = ? ORDER BY created_at, rowid`,
      )
      .all(adwId);
  }

  gates(adwId: string): GateResult[] {
    const checks = this.optionalColumn("gate_results", "checks_json");
    return this.db
      .query<GateResult, [string]>(
        `SELECT id, adw_id, phase_id, attempt, gate, passed, violations_json,
                ${checks}, created_at
           FROM gate_results WHERE adw_id = ? ORDER BY id`,
      )
      .all(adwId);
  }

  /** Counts for the projects page: every run, the live ones, and the latest start. */
  overview(): { sessions: number; running: number; last_started_at: string | null } {
    const row = this.db
      .query<{ sessions: number; running: number | null; last_started_at: string | null }, []>(
        `SELECT COUNT(*) AS sessions,
                SUM(status = 'running') AS running,
                MAX(started_at) AS last_started_at
           FROM sessions`,
      )
      .get();
    return {
      sessions: row?.sessions ?? 0,
      running: row?.running ?? 0,
      last_started_at: row?.last_started_at ?? null,
    };
  }

  /** Every call that ended at or after `since`, oldest first: budget.py's spend_since. */
  dayCalls(since: string): { at: string; cost: number }[] {
    const priced = this.hasColumn("events", "name") ? `AND ${PRICED}` : "";
    return this.db
      .query<{ at: string; cost: number }, [string]>(
        `SELECT e.started_at AS at, coalesce(json_extract(e.payload_json, '$.cost'), 0) AS cost
           FROM events e WHERE e.type = 'agent_end' AND e.started_at >= ? ${priced} ORDER BY e.started_at`,
      )
      .all(since);
  }

  /** worktree.py's live_spend rows: each open adw process, and what its run's calls cost since it started. */
  liveRows(): { adw_id: string; pid: number | null; host: string | null; status: string | null; cost: number; subscription_calls?: number }[] {
    try {
      return this.liveQuery();
    } catch {
      return [];   // a trace from before processes rows had a host: no run reads as live
    }
  }

  private liveQuery() {
    const named = this.hasColumn("events", "name");
    const priced = named ? `AND ${PRICED}` : "";
    const subscriptionCalls = named
      ? `, (SELECT count(*) FROM events e
             WHERE e.adw_id = p.adw_id AND e.type = 'agent_end'
               AND e.started_at >= p.started_at AND NOT ${PRICED}) AS subscription_calls`
      : "";
    return this.db
      .query<{ adw_id: string; pid: number | null; host: string | null; status: string | null; cost: number; subscription_calls?: number }, []>(
        `SELECT p.adw_id, p.pid, p.host, s.status,
                coalesce((SELECT sum(json_extract(e.payload_json, '$.cost')) FROM events e
                           WHERE e.adw_id = p.adw_id AND e.type = 'agent_end'
                             AND e.started_at >= p.started_at ${priced}), 0) AS cost${subscriptionCalls}
           FROM processes p LEFT JOIN sessions s ON s.adw_id = p.adw_id
          WHERE p.kind = 'adw' AND p.ended_at IS NULL`,
      )
      .all();
  }

  private hasTable(name: string): boolean {
    return this.db
      .query<{ n: number }, [string]>("SELECT count(*) AS n FROM sqlite_master WHERE type = 'table' AND name = ?")
      .get(name)?.n === 1;
  }

  /** The factory board's run facts: live or recent sessions, with their errors, refusals, guard findings and spec rulings. */
  factoryRuns(since: string): FactoryRunRow[] {
    try {
      const hasProcesses = this.hasTable("processes");
      const hasEnvelopes = this.hasTable("envelopes");
      const archived = this.hasColumn("sessions", "archived") ? "AND s.archived = 0" : "";
      return this.db
        .query<FactoryRunRow, [string, string]>(
          `SELECT s.adw_id, s.adw_name, s.status, s.started_at, s.ended_at,
                  (SELECT e.name FROM events e WHERE e.adw_id = s.adw_id AND e.type = 'error'
                    ORDER BY e.rowid DESC LIMIT 1) AS last_error,
                  ${hasProcesses
                    ? `(SELECT p.pid FROM processes p WHERE p.adw_id = s.adw_id AND p.kind = 'adw' AND p.ended_at IS NULL LIMIT 1) AS open_pid,
                       (SELECT p.host FROM processes p WHERE p.adw_id = s.adw_id AND p.kind = 'adw' AND p.ended_at IS NULL LIMIT 1) AS open_host,`
                    : "NULL AS open_pid, NULL AS open_host,"}
                  ${hasProcesses ? "1" : "0"} AS has_processes,
                  (SELECT count(*) FROM events e WHERE e.adw_id = s.adw_id AND e.type = 'log' AND e.name = 'rule_refused') AS refusals,
                  (SELECT sum(json_extract(e.payload_json, '$.bypasses')) FROM events e
                    WHERE e.adw_id = s.adw_id AND e.type = 'log' AND e.name LIKE 'bypass_review_%'
                      AND json_type(e.payload_json, '$.blocking') IN ('integer', 'real')) AS bypasses,
                  (SELECT sum(json_extract(e.payload_json, '$.blocking')) FROM events e
                    WHERE e.adw_id = s.adw_id AND e.type = 'log' AND e.name LIKE 'bypass_review_%'
                      AND json_type(e.payload_json, '$.blocking') IN ('integer', 'real')) AS blocking,
                  ${hasEnvelopes
                    ? `(SELECT count(*) FROM envelopes v WHERE v.adw_id = s.adw_id AND v.output_type = 'ReviewOutput'
                         AND json_extract(v.payload_json, '$.approved') = 0)`
                    : "0"} AS blocked_reviews
             FROM sessions s
            WHERE (s.status = 'running' OR s.started_at >= ? OR s.ended_at >= ?) ${archived}
            ORDER BY s.started_at`,
        )
        .all(since, since);
    } catch {
      return [];
    }
  }

  /** Every agentsh_denials log event since `since`. */
  agentshPolls(since: string): { at: string; adw_id: string | null; payload_json: string | null }[] {
    try {
      return this.db
        .query<{ at: string; adw_id: string | null; payload_json: string | null }, [string]>(
          `SELECT started_at AS at, adw_id, payload_json FROM events WHERE name = 'agentsh_denials' AND started_at >= ? ORDER BY started_at`,
        )
        .all(since);
    } catch {
      return [];
    }
  }

  /**
   * VMs started and not yet ended: a VM's start event (a `log` named `sandbox` whose payload has `vm` and
   * `provider`) with no later `sandbox_end` for the same run and vm. The `sandbox` phase's own events
   * (phase_start, phase_end, message-only logs) share the name and are not VMs.
   */
  openSandboxes(): { adw_id: string; vm: string | null; provider: string | null; at: string; run_status: string | null }[] {
    try {
      return this.db
        .query<{ adw_id: string; vm: string | null; provider: string | null; at: string; run_status: string | null }, []>(
          `SELECT b.adw_id, json_extract(b.payload_json, '$.vm') AS vm,
                  json_extract(b.payload_json, '$.provider') AS provider,
                  b.started_at AS at, s.status AS run_status
             FROM events b LEFT JOIN sessions s ON s.adw_id = b.adw_id
            WHERE b.name = 'sandbox' AND b.type = 'log'
              AND json_extract(b.payload_json, '$.vm') IS NOT NULL
              AND json_extract(b.payload_json, '$.provider') IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM events x WHERE x.adw_id = b.adw_id AND x.name = 'sandbox_end'
                                AND x.started_at >= b.started_at
                                AND json_extract(x.payload_json, '$.vm') IS json_extract(b.payload_json, '$.vm'))
            ORDER BY b.started_at`,
        )
        .all();
    } catch {
      return [];
    }
  }

  /** A trial's attempts, each tag joined to its run (trial.py's attempts). */
  trialAttempts(trial: string): AttemptRow[] {
    return this.db
      .query<AttemptRow, [string]>(
        `SELECT e.adw_id, e.payload_json, s.status, coalesce(s.total_cost, 0) AS cost,
                coalesce(s.total_tokens, 0) AS tokens, s.started_at, s.ended_at, s.request
           FROM events e LEFT JOIN sessions s ON s.adw_id = e.adw_id
          WHERE e.name = 'trial' AND json_extract(e.payload_json, '$.trial') = ?
          ORDER BY coalesce(json_extract(e.payload_json, '$.index'), 0)`,
      )
      .all(trial);
  }

  /** The latest scorecard each trial's panel recorded, or for one trial. */
  trialScorecards(trial?: string): Omit<TrialView, "scored">[] {
    const rows = this.db
      .query<{ payload_json: string }, []>(
        `SELECT payload_json FROM events WHERE rowid IN (
           SELECT max(rowid) FROM events WHERE name = 'trial_scorecard'
            GROUP BY json_extract(payload_json, '$.trial'))`,
      )
      .all();
    const cards = rows.map((r) => JSON.parse(r.payload_json) as Omit<TrialView, "scored">);
    return trial ? cards.filter((c) => c.trial === trial) : cards;
  }

  /** Each trial's landed attempt: trial id to adw_id. */
  trialWinners(): Map<string, string> {
    const rows = this.db
      .query<{ adw_id: string; trial: string }, []>(
        `SELECT adw_id, json_extract(payload_json, '$.trial') AS trial FROM events
          WHERE name = 'trial_merged'`,
      )
      .all();
    return new Map(rows.map((r) => [r.trial, r.adw_id]));
  }

  sessionCount(): number {
    const row = this.db
      .query<{ n: number }, []>("SELECT COUNT(*) AS n FROM sessions")
      .get();
    return row?.n ?? 0;
  }
}

function clamp(value: number, min: number, max: number): number {
  if (!Number.isFinite(value)) return min;
  return Math.min(max, Math.max(min, Math.trunc(value)));
}
