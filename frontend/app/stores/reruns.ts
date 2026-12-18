import { defineStore } from 'pinia'
import { computed, reactive, ref, watch } from 'vue'
import type { TaskActionDetail, TaskEvent } from '~/services/apiClient'
import { describeRequestError } from '~/utils/requestError'
import { diffArgs, type ArgPair, type Change } from '~/utils/argTree'

/** What a rerun is doing, as the run panel's line says it. */
export type RerunState = 'running' | 'worked' | 'failed'

export interface RerunRecord {
  originalId: string
  rerunId: string | null
  /** When it was sent (ISO). */
  at: string
  kind: 'replay' | 'edited' | 'repaired'
  changes: Change[]
  state: RerunState | 'sending' | 'not-sent'
  /** Why Kanchi did not send it. */
  reason: string | null
}

/** Several runs rerun at once from the task list. */
export interface RerunBatch {
  kind: 'rerun' | 'resolve'
  state: 'sending' | 'running' | 'done' | 'not-sent'
  /** Runs resolved (kind resolve). */
  resolved: number
  rerunIds: string[]
  /** Selected runs Kanchi did not send, and why (the first reason). */
  skipped: number
  skipReason: string | null
  /** Selected runs left out before sending: their arguments need input. */
  leftOut: number
  reason: string | null
}

/** Celery's last word on a run, as the line says it. */
export function rerunStateOf(event: Pick<TaskEvent, 'event_type' | 'is_orphan'> | null | undefined): RerunState {
  if (!event) return 'running'
  if (event.event_type === 'task-succeeded') return 'worked'
  if (event.is_orphan || ['task-failed', 'task-rejected', 'task-revoked'].includes(event.event_type)) return 'failed'
  return 'running'
}

const RECENT = 500

/**
 * Reruns started in this tab, followed live: a run's panel says what its rerun is doing (running,
 * worked, failed again), and the task list follows several at once. The rerun API is main's
 * (task-actions); this store only sends and follows.
 */
export const useRerunsStore = defineStore('reruns', () => {
  const taskActions = useTaskActionsStore()
  const records = reactive<Record<string, RerunRecord>>({})
  const batch = ref<RerunBatch | null>(null)
  /**
   * A run whose Rerun was pressed somewhere else (the dashboard, a task type): its panel opens
   * and reruns it as its own Rerun button does, so cut-off arguments ask to be filled in first.
   */
  const requested = ref<{ taskId: string, at: number } | null>(null)
  /** The latest state of recent runs, also of reruns whose events arrive before their action. */
  const latest = reactive(new Map<string, RerunState>())

  function applyTaskEvents(events: TaskEvent[]) {
    for (const event of events) {
      if (!event.task_id) continue
      latest.delete(event.task_id)
      latest.set(event.task_id, rerunStateOf(event))
    }
    while (latest.size > RECENT) latest.delete(latest.keys().next().value!)
    for (const record of Object.values(records)) {
      if (record.rerunId && latest.has(record.rerunId) && record.state !== 'not-sent') record.state = latest.get(record.rerunId)!
    }
  }

  function stateOf(rerunId: string, known?: TaskEvent | null): RerunState {
    return latest.get(rerunId) ?? (known ? rerunStateOf(known) : 'running')
  }

  function settle(record: RerunRecord, detail: TaskActionDetail) {
    const item = detail.items.find(i => i.original_task_id === record.originalId) ?? detail.items[0]
    if (item?.outcome === 'created' && item.rerun_task_id) {
      record.rerunId = item.rerun_task_id
      record.state = stateOf(item.rerun_task_id, item.rerun_task)
      return
    }
    record.state = 'not-sent'
    record.reason = item?.reason || 'Kanchi did not send the rerun.'
  }

  function begin(originalId: string, kind: RerunRecord['kind'], changes: Change[] = []): RerunRecord {
    records[originalId] = { originalId, rerunId: null, at: new Date().toISOString(), kind, changes, state: 'sending', reason: null }
    return records[originalId]!
  }

  /** Rerun with the arguments the run had; the backend reads them, so nothing is rounded. */
  async function rerun(task: Pick<TaskEvent, 'task_id'>) {
    const record = begin(task.task_id, 'replay')
    try {
      settle(record, await taskActions.createAction('rerun', [task.task_id]))
    } catch (err) {
      record.state = 'not-sent'
      record.reason = await reasonFor(task.task_id, err)
    }
  }

  /** Why a rerun was refused: the check's reason when there is one, else the request's error. */
  async function reasonFor(taskId: string, err: unknown): Promise<string> {
    const info = describeRequestError(err)
    if (info.status && info.status < 500) {
      const check = await taskActions.preflightRerun([taskId]).catch(() => null)
      const item = check?.items.find(i => i.task_id === taskId)
      if (item?.reason) return item.reason
    }
    return info.summary
  }

  /**
   * Rerun with arguments someone edited or filled in. Throws the request's error, so the editor
   * stays open with what was typed.
   */
  async function rerunWith(task: TaskEvent, review: { fingerprint: string, base: ArgPair }, value: ArgPair, kind: 'edited' | 'repaired') {
    const detail = await taskActions.submitRerunReview([{
      task_id: task.task_id,
      decision: 'submit',
      fingerprint: review.fingerprint,
      args: value[0],
      kwargs: value[1],
    }])
    const record = begin(task.task_id, kind, kind === 'edited' ? diffArgs(review.base, value) : [])
    settle(record, detail)
  }

  /** Rerun several runs as they were. `leftOut`: selected runs whose arguments need input. */
  async function rerunMany(taskIds: string[], leftOut: number) {
    batch.value = { kind: 'rerun', state: 'sending', resolved: 0, rerunIds: [], skipped: 0, skipReason: null, leftOut, reason: null }
    try {
      const detail = await taskActions.createAction('rerun', taskIds)
      const created = detail.items.filter(i => i.outcome === 'created' && i.rerun_task_id)
      const skipped = detail.items.filter(i => i.outcome !== 'created')
      for (const item of created) {
        if (item.rerun_task && !latest.has(item.rerun_task_id!)) latest.set(item.rerun_task_id!, rerunStateOf(item.rerun_task))
      }
      batch.value = {
        ...batch.value,
        state: created.length ? 'running' : 'not-sent',
        rerunIds: created.map(i => i.rerun_task_id!),
        skipped: skipped.length,
        skipReason: skipped.find(i => i.reason)?.reason ?? null,
      }
    } catch (err) {
      batch.value = { ...batch.value, state: 'not-sent', reason: describeRequestError(err).summary }
    }
  }

  /** Resolve several failures at once: nothing runs. */
  async function resolveMany(taskIds: string[]) {
    batch.value = { kind: 'resolve', state: 'sending', resolved: 0, rerunIds: [], skipped: 0, skipReason: null, leftOut: 0, reason: null }
    try {
      const detail = await taskActions.createAction('resolve', taskIds)
      batch.value = { ...batch.value, state: 'done', resolved: detail.items.filter(i => i.outcome === 'changed' || i.outcome === 'noop').length }
    } catch (err) {
      batch.value = { ...batch.value, state: 'not-sent', reason: describeRequestError(err).summary }
    }
  }

  const batchProgress = computed(() => {
    const b = batch.value
    if (!b) return null
    const states = b.rerunIds.map(id => latest.get(id) ?? 'running')
    const worked = states.filter(s => s === 'worked').length
    const failed = states.filter(s => s === 'failed').length
    return { of: b.rerunIds.length, finished: worked + failed, worked, failed }
  })
  // Several reruns are done when each has finished.
  watch(batchProgress, (p) => {
    if (p && batch.value?.state === 'running' && p.finished >= p.of) batch.value = { ...batch.value, state: 'done' }
  })

  function dismissBatch() {
    batch.value = null
  }

  function request(taskId: string) {
    requested.value = { taskId, at: Date.now() }
  }

  /**
   * True once for the run that was asked for, for the panel that shows it; a request nobody took
   * within half a minute (the run never opened) is forgotten, so it cannot rerun the run later.
   */
  function take(taskId: string): boolean {
    const r = requested.value
    if (!r || r.taskId !== taskId) return false
    requested.value = null
    return Date.now() - r.at < 30_000
  }

  return { records, batch, batchProgress, requested, applyTaskEvents, rerun, rerunWith, rerunMany, resolveMany, dismissBatch, stateOf, request, take }
})
