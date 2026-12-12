<script setup lang="ts">
/**
 * Under the run strip: the branch a `--worktree` run worked on, the VM a
 * `--sandbox` run's work went to, spend against
 * the run's cap, why a failed run stopped, and for an adw_tickets run one row
 * per ticket. Each part draws only when the
 * run recorded what it needs, so an old run shows nothing here. An agent whose
 * leftovers the watchdog stopped gets a line too: its answer stands, but a
 * command it started never finished.
 */
import { computed } from 'vue'
import type { RunCaps, RunLeftover, RunSandbox, RunTrial, RunWorktree, StopReason, SubscriptionUse, TicketRun, TicketStatus } from '../lib/types'
import { trialHref } from '../lib/router'
import { fmtCost, rosterLabel } from '../lib/format'
import { fmtTicketCost, subscriptionOnly } from '../lib/spend'

const props = defineProps<{
  cost: number | null
  /** The run's subscription (agy) calls; they don't count toward the dollar cap. */
  subscription?: SubscriptionUse | null
  caps: RunCaps | null
  stop: StopReason | null
  leftovers?: RunLeftover[]
  tickets: TicketRun | null
  worktree: RunWorktree | null
  sandbox?: RunSandbox | null
  trial?: RunTrial | null
}>()
const emit = defineEmits<{ select: [phaseId: string] }>()

// The latest `just rebase`, in words. Its checks ran as their own adw_quality run.
const rebase = computed(() => {
  const r = props.worktree?.rebased
  if (!r) return ''
  if (r.conflict) return `rebase onto ${r.onto} hit a conflict and was aborted; the branch is still at ${r.old}`
  if (r.setup === false) return `rebased onto ${r.onto}, but worktree_setup failed, so the branch is back at ${r.old}`
  if (!r.kept) return `rebased onto ${r.onto}, but the checks failed (run ${r.checks}), so the branch is back at ${r.old}`
  return `rebased onto ${r.onto}, ${r.old} to ${r.new}, checks passed (run ${r.checks})`
})

// The VM's use, in the units its provider's allowance counts (remote-sandboxes decision 15).
// The hover title: the Python the VM was given, then each tool the check read.
const vmTitle = computed(() => {
  const box = props.sandbox
  if (!box) return ''
  const parts = box.python ? [`UV_PYTHON ${box.python}`] : []
  for (const [name, line] of Object.entries(box.tools ?? {})) parts.push(`${name}: ${line}`)
  return parts.join('\n')
})

const vmUse = computed(() => {
  const end = props.sandbox?.end
  if (!end) return []
  const parts = [`${fmtSeconds(end.vm_seconds)} VM`]
  if (end.cpu_seconds !== undefined) parts.push(end.cpu_seconds === null ? 'CPU unknown' : `${end.cpu_seconds.toFixed(1)} s CPU`)
  if (end.memory_gb_hours !== undefined) parts.push(`${end.memory_gb_hours.toFixed(3)} GB-h`)
  if (end.vm_cost_usd !== undefined) parts.push(`~$${end.vm_cost_usd.toFixed(4)} VM`)
  if (end.vcpus) parts.push(`${end.vcpus} vCPU, ${end.memory_gib ?? '?'} GiB`)
  return parts
})

function fmtSeconds(s: number): string {
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`
}

const cap = computed(() => props.caps?.max_run_cost ?? null)
const spentPct = computed(() => (cap.value ? Math.min(100, ((props.cost ?? 0) / cap.value) * 100) : 0))
const barLevel = computed(() => (spentPct.value >= 90 ? 'high' : spentPct.value >= 60 ? 'mid' : 'low'))

const STOP_LABELS: Record<StopReason['kind'], string> = {
  call_budget_stop: 'an agent call hit its max_call_cost',
  budget_stop: 'the run hit its max_run_cost',
  live_budget_stop: 'the live runs together hit max_live_cost',
  daily_budget_stop: 'the repo hit max_daily_cost for the last 24 hours',
  machine_budget_stop: 'every repo on this machine hit max_daily_cost for the last 24 hours',
  rate_limit_stop: 'the account neared its usage limit',
  rule_breach: 'an agent ran a command this repo forbids',
  agent_silent: 'an agent went quiet for max_silence_minutes',
  agent_stream_lost: "an agent's output stream from its sandbox VM went dead",
  not_accepted: 'the result was not accepted',
  phase_failed: 'a phase failed',
}

// Claude's stop comes before the limit; a ChatGPT plan's only at it (pi-usage-stop.md).
const stopLabel = computed(() =>
  props.stop?.kind === 'rate_limit_stop' && props.stop.provider === 'openai'
    ? 'the ChatGPT plan hit its usage limit'
    : props.stop ? STOP_LABELS[props.stop.kind] : '',
)

const STATUS_LABELS: Record<TicketStatus, string> = {
  done_before: 'done earlier',
  queued: 'queued',
  running: 'running',
  done: 'done',
  fail: 'failed',
  stopped: 'stopped',
}

function open(phaseId: string | null) {
  if (phaseId) emit('select', phaseId)
}
</script>

<template>
  <div v-if="worktree || sandbox || cap || stop || leftovers?.length || tickets || trial" class="run-summary">
    <div v-if="trial" class="branch">
      <span v-if="trial.role === 'attempt'">attempt with roster <code>{{ rosterLabel(trial.roster, trial.coding_agent) }}</code> in</span>
      <span v-else>the panel of</span>
      <a :href="trialHref(trial.trial)">trial {{ trial.trial }}</a>
    </div>
    <div v-if="worktree" class="branch" :title="worktree.worktree">
      <span>on <code>{{ worktree.branch }}</code></span>
      <span class="dim">from {{ worktree.launch_branch }} at <code>{{ worktree.base }}</code></span>
      <span v-if="worktree.launch_dirty" class="dim">· uncommitted changes in the checkout were left out</span>
      <span v-if="worktree.landed?.state === 'merged'" class="landed merged">
        · merged into {{ worktree.landed.into }} ({{ worktree.landed.how }}) at <code>{{ worktree.landed.head }}</code>
      </span>
      <span v-else-if="worktree.landed?.state === 'discarded'" class="landed discarded">· discarded</span>
      <span v-if="rebase" class="rebase" :class="{ put_back: !worktree.rebased?.kept }">· {{ rebase }}</span>
    </div>

    <div v-if="sandbox" class="branch vm" :title="vmTitle">
      <span>in {{ sandbox.provider }} VM <code>{{ sandbox.vm }}</code></span>
      <span v-if="!sandbox.end" class="dim">· up now</span>
      <span v-for="part in vmUse" :key="part" class="dim">· {{ part }}</span>
      <span class="dim">· {{ sandbox.commits }} {{ sandbox.commits === 1 ? 'commit' : 'commits' }} back</span>
      <span v-for="note in sandbox.tool_notes ?? []" :key="note" class="rebase put_back">· {{ note }}</span>
      <span v-if="sandbox.refreshes" class="dim">· {{ sandbox.refreshes }} {{ sandbox.refreshes === 1 ? 'refresh' : 'refreshes' }}</span>
      <span v-if="sandbox.end && !sandbox.end.deleted" class="landed discarded">· not deleted: {{ sandbox.error ?? 'see the trace' }}</span>
      <span v-if="sandbox.end?.uncommitted_patch" class="rebase put_back" :title="sandbox.end.uncommitted_patch">· uncommitted work saved as a patch, not applied</span>
    </div>

    <div v-if="cap" class="budget" :title="`max_run_cost ${fmtCost(cap)}`">
      <div class="bar"><div class="fill" :class="barLevel" :style="{ width: `${spentPct}%` }" /></div>
      <span v-if="subscriptionOnly(subscription)" class="dim">subscription calls don't count toward the {{ fmtCost(cap) }} run cap</span>
      <span v-else class="dim">{{ fmtCost(cost) }} of {{ fmtCost(cap) }} run cap</span>
    </div>

    <div v-for="(left, i) in leftovers ?? []" :key="i" class="leftover" :class="{ link: left.phase_id }"
         @click="open(left.phase_id)">
      {{ left.agent }} had answered but left something running. The watchdog stopped it and kept the answer.
    </div>
    <div v-if="stop" class="stop" :class="{ link: stop.phase_id }" @click="open(stop.phase_id)">
      <span class="stop-head">Stopped: {{ stopLabel }}</span>
      <pre class="stop-message">{{ stop.message }}</pre>
    </div>

    <table v-if="tickets" class="tickets">
      <caption>
        {{ tickets.feature }} <span class="dim">{{ tickets.folder }}</span>
      </caption>
      <thead>
        <tr><th>#</th><th>ticket</th><th>status</th><th class="num">fixes</th><th class="num">cost</th></tr>
      </thead>
      <tbody>
        <tr
          v-for="t in tickets.tickets"
          :key="t.number"
          :class="{ link: t.phase_id }"
          @click="open(t.phase_id)"
        >
          <td class="dim">{{ t.number }}</td>
          <td>{{ t.title }}</td>
          <td><span class="status" :class="t.status">{{ STATUS_LABELS[t.status] }}</span></td>
          <td class="num" :class="{ dim: !t.retries }">{{ t.retries }}</td>
          <td class="num" :class="{ dim: fmtTicketCost(t.cost, t.subscription_tokens) === '–' }">{{ fmtTicketCost(t.cost, t.subscription_tokens) }}</td>
        </tr>
      </tbody>
    </table>
  </div>
</template>

<style scoped>
.run-summary {
  display: flex;
  flex-direction: column;
  gap: 12px;
  padding: 12px 24px 14px;
  border-bottom: 1px solid var(--border-soft);
}

.dim {
  color: var(--dim);
}

.branch {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 8px;
  font-size: 15px;
}

.landed.merged {
  color: var(--green);
}
.landed.discarded {
  color: var(--dim);
}
.rebase.put_back {
  color: var(--dim);
}

.branch a {
  color: inherit;
  text-decoration: underline;
}

.branch code {
  font-family: var(--mono);
  font-size: 14px;
}

.budget {
  display: flex;
  align-items: center;
  gap: 12px;
  font-size: 15px;
}

.bar {
  width: 240px;
  max-width: 50%;
  height: 8px;
  border-radius: 999px;
  background: var(--panel-2);
  border: 1px solid var(--border);
  overflow: hidden;
}

.fill {
  height: 100%;
}
.fill.low {
  background: var(--green);
}
.fill.mid {
  background: var(--amber);
}
.fill.high {
  background: var(--red);
}

.leftover {
  color: var(--faint);
  font-size: 0.92em;
}

.leftover.link {
  cursor: pointer;
}

.stop {
  border: 1px solid rgba(255, 111, 103, 0.45);
  background: rgba(255, 111, 103, 0.07);
  border-radius: 8px;
  padding: 10px 14px;
}

.stop-head {
  color: var(--red);
  font-size: 15px;
}

.stop-message {
  margin: 6px 0 0;
  font-family: var(--mono);
  font-size: 13px;
  color: var(--text);
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.link {
  cursor: pointer;
}

.tickets {
  border-collapse: collapse;
  font-size: 15px;
  max-width: 820px;
}

.tickets caption {
  text-align: left;
  padding-bottom: 6px;
  color: var(--text);
}

.tickets th {
  text-align: left;
  font-weight: normal;
  color: var(--faint);
  padding: 4px 14px 4px 0;
  border-bottom: 1px solid var(--border-soft);
}

.tickets td {
  padding: 5px 14px 5px 0;
  border-bottom: 1px solid var(--border-soft);
}

.tickets tr.link:hover td {
  background: var(--panel-2);
}

.tickets .num {
  text-align: right;
  font-variant-numeric: tabular-nums;
}

.status {
  color: var(--dim);
}
.status.done,
.status.done_before {
  color: var(--green);
}
.status.done_before {
  opacity: 0.6;
}
.status.running {
  color: var(--blue);
}
.status.fail,
.status.stopped {
  color: var(--red);
}
</style>
