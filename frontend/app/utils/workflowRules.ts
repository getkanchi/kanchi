/**
 * The workflow list's rules: how a workflow reads as a flow of chips, which of its latest runs are
 * red, and what the opening sentence says. Everything reads the workflow's own definition and its
 * latest runs (GET /api/workflows, `recent_runs`); nothing is estimated.
 */
import type { WorkflowRunMark } from '~/services/apiClient'
import type { ActionConfigDefinition, Condition, TriggerMetadata, WorkflowDefinition } from '~/types/workflow'
import { splitModule } from '~/utils/taskFormat'
import { runIsFinished } from '~/utils/workflowRuns'

// ==================== The flow: trigger → conditions → actions ====================

/** "Task Failed" → "Task failed", "Slack Notification" → "Slack notification". */
export function labelWords(label: string): string {
  const lower = label.toLowerCase()
  return lower.charAt(0).toUpperCase() + lower.slice(1)
}

/** "task.failed" → "Task failed": the catalog's label in sentence case, or the type spelled out. */
export function triggerWords(type: string, catalog: TriggerMetadata[] = []): string {
  return labelWords(catalog.find(t => t.type === type)?.label ?? type.replace(/[._]/g, ' '))
}

const FIELD_WORDS: Record<string, string> = {
  task_name: 'name',
  task_id: 'task ID',
  root_id: 'root ID',
  parent_id: 'parent ID',
  exception_type: 'exception type',
  exception: 'exception',
  queue: 'queue',
  routing_key: 'routing key',
  hostname: 'worker',
  worker_name: 'worker',
  retries: 'Celery retry',
  retry_count: 'Kanchi retries',
  runtime: 'runtime',
  state: 'state',
  event_type: 'event',
}

const OPERATOR_WORDS: Record<string, string> = {
  equals: 'is',
  not_equals: 'is not',
  contains: 'contains',
  starts_with: 'starts with',
  ends_with: 'ends with',
  matches: 'matches',
  in: 'is one of',
  not_in: 'is not one of',
  gt: '>',
  gte: '≥',
  lt: '<',
  lte: '≤',
}

/** A task name reads by its short name, as everywhere in Kanchi; the chip's title has it whole. */
function valueWords(field: string, value: unknown): string {
  const one = (v: unknown) => {
    const text = String(v ?? '')
    return field === 'task_name' ? splitModule(text).short : text
  }
  const text = Array.isArray(value) ? value.map(one).join(', ') : one(value)
  return text.length > 48 ? `${text.slice(0, 47)}…` : text
}

/** "name is charge_subscription", "runtime > 30". */
export function conditionWords(condition: Condition): string {
  const field = FIELD_WORDS[condition.field] ?? condition.field.replace(/_/g, ' ')
  const operator = OPERATOR_WORDS[condition.operator] ?? condition.operator.replace(/_/g, ' ')
  return `${field} ${operator} ${valueWords(condition.field, condition.value)}`
}

function seconds(value: number): string {
  if (value < 60) return `${value} s`
  if (value % 3600 === 0) return `${value / 3600} h`
  if (value % 60 === 0) return `${value / 60} min`
  return `${value} s`
}

/** "Slack #payments" (the stored webhook's name), "Retry after 30 s", "Retry now". */
export function actionWords(action: WorkflowDefinition['actions'][number], configs: ActionConfigDefinition[] = []): string {
  if (action.type === 'slack.notify') {
    const id = action.params?.config_id ?? action.config_id
    const name = configs.find(c => c.id === id)?.name
    return name ? `Slack ${name}` : 'Slack'
  }
  if (action.type === 'task.retry') {
    const delay = Number(action.params?.delay_seconds ?? 0)
    return delay > 0 ? `Retry after ${seconds(delay)}` : 'Retry now'
  }
  return action.type
}

export interface FlowChip {
  text: string
  /** The whole text, when the chip shortens it. */
  title?: string
  /** A condition (or "+N more"): narrow screens fold these into one "N conditions" chip. */
  condition?: boolean
}

/** Most conditions shown before "+N more": two keep a row on one line at 1440 px. */
const SHOWN_CONDITIONS = 2

/**
 * The workflow as the prototype draws it: its trigger, its conditions and its actions, each a
 * chip, read left to right. AND conditions are one chip each; OR conditions are one chip joined
 * by "or", because they are one test. Past two condition chips the rest is "+N more".
 */
export function flowChips(
  workflow: WorkflowDefinition,
  triggers: TriggerMetadata[] = [],
  configs: ActionConfigDefinition[] = [],
): FlowChip[] {
  const chips: FlowChip[] = [{ text: triggerWords(workflow.trigger.type, triggers) }]
  const group = workflow.conditions
  const conditions = group?.conditions ?? []
  if (conditions.length) {
    const words = conditions.map(conditionWords)
    const full = conditions.map(c => `${FIELD_WORDS[c.field] ?? c.field} ${OPERATOR_WORDS[c.operator] ?? c.operator} ${Array.isArray(c.value) ? c.value.join(', ') : String(c.value ?? '')}`)
    if (group?.operator === 'OR' && conditions.length > 1) {
      chips.push({ text: words.join(' or '), title: full.join(' or '), condition: true })
    } else {
      words.slice(0, SHOWN_CONDITIONS).forEach((text, i) => chips.push({ text, title: full[i], condition: true }))
      const rest = words.length - SHOWN_CONDITIONS
      if (rest > 0) chips.push({ text: `+${rest} more`, title: full.slice(SHOWN_CONDITIONS).join('\n'), condition: true })
    }
  }
  for (const action of workflow.actions) chips.push({ text: actionWords(action, configs) })
  return chips
}

// ==================== The latest runs ====================

export type RunMarkState = 'failed' | 'done' | 'limited' | 'open'

export interface RunMark {
  id: number
  state: RunMarkState
  /** Red: the run failed and the workflow is on (rule 7: red asks someone to act). */
  red: boolean
  title: string
}

const STATUS_WORDS: Record<WorkflowRunMark['status'], string> = {
  completed: 'ran',
  failed: 'failed',
  rate_limited: 'skipped: hourly limit',
  circuit_open: 'skipped: circuit breaker',
  pending: 'waiting',
  running: 'running',
}

/**
 * The marks, oldest first, so the newest is on the right as on every chart in Kanchi.
 * - A failed run is red while the workflow is on. Once it is off, someone has decided: grey.
 * - A run its own limit skipped (hourly limit, circuit breaker) did what the developer set: a
 *   low grey mark, never red.
 */
export function runMarks(workflow: WorkflowDefinition, time: (iso: string) => string): RunMark[] {
  return [...(workflow.recent_runs ?? [])].reverse().map(run => ({
    id: run.id,
    state: run.status === 'failed' ? 'failed' : run.status === 'completed' ? 'done' : run.status === 'rate_limited' || run.status === 'circuit_open' ? 'limited' : 'open',
    red: run.status === 'failed' && workflow.enabled,
    title: `${time(run.triggered_at)} ${STATUS_WORDS[run.status] ?? run.status}`,
  }))
}

/** When it last ran: its latest run, or the counter the workflow keeps. */
export function lastRunAt(workflow: WorkflowDefinition): string | null {
  return workflow.recent_runs?.[0]?.triggered_at ?? workflow.last_executed_at ?? null
}

/**
 * The runs that have an outcome, newest first. A run that is still going (live runs arrive as
 * they start) has none yet, so every verdict reads the latest finished run: a failing workflow
 * stays red while its next run is going, and turns calm only once that run went through.
 */
export function finishedRuns<T extends { status: string }>(runs: T[] | null | undefined): T[] {
  return (runs ?? []).filter(runIsFinished)
}

/** On, and its latest finished run failed: the red rows, and what the opening sentence names. */
export function failedLastRun(workflow: WorkflowDefinition): boolean {
  return workflow.enabled && finishedRuns(workflow.recent_runs)[0]?.status === 'failed'
}

// ==================== The opening sentence ====================

export type WorkflowHeadline
  = | { kind: 'failing', failing: WorkflowDefinition[] }
    | { kind: 'calm', on: number, total: number, last: WorkflowDefinition }
    | { kind: 'idle', on: number, total: number }
    | { kind: 'off', total: number }

/**
 * The first of:
 * 1. workflows that are on and whose latest run failed, the most recent failure first;
 * 2. every workflow off: nothing will run;
 * 3. none of those that are on has run yet;
 * 4. calm: no workflow that is on failed on its latest run, and the latest run proves the
 *    workflows still run (rule 9).
 * Null when there is no workflow; the page shows how to make one instead.
 */
export function workflowHeadline(workflows: WorkflowDefinition[]): WorkflowHeadline | null {
  if (!workflows.length) return null
  const failing = workflows
    .filter(failedLastRun)
    .sort((a, b) => (lastRunAt(b) ?? '').localeCompare(lastRunAt(a) ?? ''))
  if (failing.length) return { kind: 'failing', failing }
  const on = workflows.filter(w => w.enabled)
  if (!on.length) return { kind: 'off', total: workflows.length }
  const ran = on.filter(w => lastRunAt(w)).sort((a, b) => (lastRunAt(b) ?? '').localeCompare(lastRunAt(a) ?? ''))
  if (!ran.length) return { kind: 'idle', on: on.length, total: workflows.length }
  return { kind: 'calm', on: on.length, total: workflows.length, last: ran[0]! }
}

/** "Alert on failed charges", "A and B", "A, B and 3 more": two names at most, then a count (rule 20). */
export function namesWords(names: string[]): string {
  if (names.length === 1) return names[0]!
  if (names.length === 2) return `${names[0]} and ${names[1]}`
  return `${names[0]}, ${names[1]} and ${names.length - 2} more`
}

/** "All 4 workflows are on.", "The only workflow is on.", "3 of 5 workflows are on." */
export function onWords(on: number, total: number): string {
  if (total === 1) return on ? 'The only workflow is on.' : 'The only workflow is off.'
  if (on === total) return total === 2 ? 'Both workflows are on.' : `All ${total} workflows are on.`
  return `${on} of ${total} workflows are on.`
}

/** "It failed 11 of its last 11 runs." */
export function failedCountWords(workflow: WorkflowDefinition): string {
  const runs = finishedRuns(workflow.recent_runs)
  const failed = runs.filter(run => run.status === 'failed').length
  if (runs.length === 1) return 'It has run once.'
  return `It failed ${failed} of its last ${runs.length} runs.`
}

/** Where a failed run is dealt with: the workflow's page, with that run open. */
export function runLink(workflow: WorkflowDefinition): { path: string, query?: Record<string, string> } {
  const run = finishedRuns(workflow.recent_runs)[0]
  return { path: `/workflows/${workflow.id}`, query: run ? { run: String(run.id) } : undefined }
}

// ==================== One workflow's page ====================

/** A condition with its whole value, for the workflow's page: "name is billing.tasks.charge_subscription". */
export function conditionFullWords(condition: Condition): string {
  const field = FIELD_WORDS[condition.field] ?? condition.field.replace(/_/g, ' ')
  const operator = OPERATOR_WORDS[condition.operator] ?? condition.operator.replace(/_/g, ' ')
  const value = Array.isArray(condition.value) ? condition.value.join(', ') : String(condition.value ?? '')
  // While a condition is being written its value may still be empty.
  return `${field} ${operator} ${value.trim() === '' ? '…' : value}`
}

/** What an action does, and the detail a developer checks: the message it posts, the retry's bound. */
export function actionDetail(
  action: WorkflowDefinition['actions'][number],
  configs: ActionConfigDefinition[] = [],
): { title: string, detail: string | null, mono: boolean } {
  const title = actionWords(action, configs)
  if (action.type === 'slack.notify') return { title, detail: action.params?.template ? String(action.params.template) : null, mono: true }
  if (action.type === 'task.retry') {
    const most = action.params?.max_retries
    return { title, detail: most ? `At most ${most} ${Number(most) === 1 ? 'retry' : 'retries'} per task chain.` : null, mono: false }
  }
  return { title, detail: null, mono: false }
}

/** What the circuit breaker counts runs for, in words. */
export const BREAKER_WORDS: Record<string, string> = {
  root_id: 'task chain',
  task_id: 'task',
  task_name: 'task name',
  hostname: 'worker',
  worker_name: 'worker',
  queue: 'queue',
  routing_key: 'routing key',
}

/**
 * The field the circuit breaker counts by. Unset, the backend uses the task chain (root_id) for
 * task events and the worker (hostname) for worker events (WorkflowService._circuit_candidate_fields).
 */
export function breakerField(contextField: string | null | undefined, triggerType: string | undefined): string {
  if (contextField) return contextField
  return triggerType?.startsWith('worker.') ? 'hostname' : 'root_id'
}

/** The parts of a workflow its limits are read from: a saved one or one being written. */
export type LimitsLike = Pick<WorkflowDefinition, 'max_executions_per_hour' | 'circuit_breaker'>
  & { cooldown_seconds?: number, priority?: number, trigger?: { type: string } }

/** The limits a developer set, in words; none set says so. The default priority (100) is not a limit. */
export function limitsWords(workflow: LimitsLike): string[] {
  const words: string[] = []
  if (workflow.max_executions_per_hour) words.push(`At most ${workflow.max_executions_per_hour} ${workflow.max_executions_per_hour === 1 ? 'run' : 'runs'} an hour.`)
  if (workflow.cooldown_seconds) words.push(`Waits ${seconds(workflow.cooldown_seconds)} after a run before it runs again.`)
  const breaker = workflow.circuit_breaker
  if (breaker?.enabled) {
    const field = breakerField(breaker.context_field, workflow.trigger?.type)
    const per = BREAKER_WORDS[field] ?? field.replace(/_/g, ' ')
    words.push(`At most ${breaker.max_executions} ${breaker.max_executions === 1 ? 'run' : 'runs'} per ${seconds(breaker.window_seconds)} for each ${per}.`)
  }
  if (workflow.priority !== undefined && workflow.priority !== 100) words.push(`Priority ${workflow.priority}: workflows with a higher priority run first.`)
  return words
}

/** A workflow being written: what the editor holds before it is saved. */
export interface WorkflowDraft {
  name: string
  description?: string
  enabled: boolean
  trigger: { type: string, config?: Record<string, unknown> }
  conditions?: WorkflowDefinition['conditions']
  actions: WorkflowDefinition['actions']
  priority?: number
  max_executions_per_hour?: number
  cooldown_seconds?: number
  circuit_breaker?: WorkflowDefinition['circuit_breaker']
}

export function workflowDraft(w: WorkflowDefinition): WorkflowDraft {
  return {
    name: w.name,
    description: w.description ?? '',
    enabled: w.enabled,
    trigger: w.trigger,
    conditions: w.conditions ?? null,
    actions: w.actions,
    priority: w.priority,
    max_executions_per_hour: w.max_executions_per_hour ?? undefined,
    cooldown_seconds: w.cooldown_seconds,
    circuit_breaker: w.circuit_breaker ?? undefined,
  }
}

/**
 * What a draft still needs before Kanchi can save it, in words, in the order of the form. A
 * condition without a value is listed too: "name is (nothing)" never matches, so the workflow
 * would never run.
 */
export function missingWords(draft: WorkflowDraft): string[] {
  const missing: string[] = []
  if (!draft.name.trim()) missing.push('A name')
  if (!draft.trigger.type) missing.push('The event that sets it off')
  const empty = (draft.conditions?.conditions ?? []).filter((c) => {
    const value = Array.isArray(c.value) ? c.value.join('') : String(c.value ?? '')
    return value.trim() === ''
  }).length
  if (empty) missing.push(empty === 1 ? 'A value for its condition' : `Values for ${empty} conditions`)
  if (!draft.actions.length) missing.push('An action')
  return missing
}

const EVENT_WORDS: Record<string, string> = {
  'task.sent': 'was sent',
  'task.received': 'was received',
  'task.started': 'started',
  'task.succeeded': 'succeeded',
  'task.failed': 'failed',
  'task.retried': 'was retried',
  'task.revoked': 'was revoked',
  'task.orphaned': 'was orphaned',
  'worker.online': 'came online',
  'worker.offline': 'went offline',
  'worker.heartbeat': 'missed its heartbeat',
}

/** What set a run off: "charge_subscription failed", "sync-worker-… went offline". */
export function triggeredWords(triggerType: string, event: Record<string, unknown> | null | undefined): string {
  const verb = EVENT_WORDS[triggerType] ?? triggerType
  const taskName = typeof event?.task_name === 'string' ? event.task_name : ''
  if (triggerType.startsWith('task.') && taskName) return `${splitModule(taskName).short} ${verb}`
  const host = typeof event?.hostname === 'string' ? event.hostname : ''
  return host ? `${host} ${verb}` : `${triggerWords(triggerType)}`
}

export interface ActionOutcome {
  title: string
  ok: boolean | null
  /** "sent", "HTTP 500", the error Kanchi gave, or the message it posted. */
  words: string
  message: string | null
}

/**
 * Each action a run took, named as in the workflow (the snapshot the run kept, else the workflow
 * now), with what happened: "sent" and the message it posted, or the error.
 */
/** An entry of a run's `actions_executed`, as the backend stores it. */
export interface ExecutedAction {
  action_type?: string
  status?: string
  error_message?: string | null
  result?: { message?: unknown } | null
}

export function actionOutcomes(
  actions: ExecutedAction[] | null | undefined,
  defined: WorkflowDefinition['actions'],
  configs: ActionConfigDefinition[] = [],
): ActionOutcome[] {
  return (actions ?? []).map((action, i) => {
    const definition = defined[i]?.type === action.action_type ? defined[i] : undefined
    const title = definition ? actionWords(definition, configs) : String(action.action_type)
    const ok = action.status === 'success' ? true : action.status === 'failed' ? false : null
    const message = typeof action.result?.message === 'string' ? action.result.message : null
    const words = ok === false
      ? String(action.error_message || 'failed').replace(/^Slack returned /, '')
      : ok === null ? 'skipped' : action.action_type === 'slack.notify' ? 'sent' : 'done'
    return { title, ok, words, message }
  })
}

/** A run as the workflow page reads it: the list's marks and the full history both have these. */
export type RunLike = Pick<WorkflowRunMark, 'id' | 'status' | 'triggered_at'> & { error_message?: string | null }

export type WorkflowState
  = | { kind: 'failed', run: RunLike, failed: number, of: number }
    | { kind: 'ok', at: string, count: number }
    | { kind: 'never' }
    | { kind: 'off' }

/**
 * The workflow page's opening sentence, from its latest finished run: off (someone decided;
 * nothing runs), its latest run failed (red, with the error and how many of its latest runs
 * failed), it never ran, or its latest run went through, with when (rule 9: calm says what
 * proves it).
 */
export function workflowState(
  workflow: WorkflowDefinition,
  runs: RunLike[],
): WorkflowState {
  if (!workflow.enabled) return { kind: 'off' }
  const finished = finishedRuns(runs)
  const latest = finished[0]
  if (!latest) return workflow.last_executed_at ? { kind: 'ok', at: workflow.last_executed_at, count: workflow.execution_count } : { kind: 'never' }
  if (latest.status === 'failed') {
    const recent = finished.slice(0, 16)
    return { kind: 'failed', run: latest, failed: recent.filter(r => r.status === 'failed').length, of: recent.length }
  }
  return { kind: 'ok', at: latest.triggered_at, count: workflow.execution_count }
}
