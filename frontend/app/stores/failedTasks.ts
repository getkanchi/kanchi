import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useApiService } from '../services/apiClient'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'
import type { TaskActionDetail, TaskEvent } from '../services/apiClient'

const DEFAULT_LOOKBACK_HOURS = 24
const MIN_LOOKBACK_HOURS = 1
const LOOKBACK_HOURS_FALLBACK = DEFAULT_LOOKBACK_HOURS
/**
 * The most failed tasks the panel holds. The fetch asks the server for this many
 * and live inserts keep the list at this size, so the count does not jump when
 * failures arrive live and snap back at the next poll. A full list means "at
 * least this many".
 */
export const FAILED_TASKS_LIMIT = 200

function parseTimestamp(timestamp?: string | null): number | null {
  if (!timestamp) {
    return null
  }
  const value = Date.parse(timestamp)
  return Number.isNaN(value) ? null : value
}

/** True when `event` is older than what is already known about its task. */
function isOlder(event: TaskEvent, known: TaskEvent): boolean {
  const a = parseTimestamp(event.timestamp)
  const b = parseTimestamp(known.timestamp)
  return a !== null && b !== null && a < b
}

export const useFailedTasksStore = defineStore('failedTasks', () => {
  const apiService = useApiService()

  const failedTasks = ref<TaskEvent[]>([])
  const isLoading = ref(false)
  const error = ref<string | null>(null)
  /** When the list last came from the backend; null until the first success. */
  const lastFetchedAt = ref<Date | null>(null)
  /** Why the last fetch failed; null after a successful fetch. */
  const fetchError = ref<RequestErrorInfo | null>(null)
  const lookbackHours = ref(DEFAULT_LOOKBACK_HOURS)
  const lookbackWindowMs = computed(() => lookbackHours.value * 60 * 60 * 1000)

  const totalFailedTasks = computed(() => failedTasks.value.length)
  /** The list is full, so there may be more failures than it holds. */
  const isTruncated = computed(() => failedTasks.value.length >= FAILED_TASKS_LIMIT)
  const latestFailedTask = computed(() => failedTasks.value[0] || null)

  function sortTasks(tasks: TaskEvent[]): TaskEvent[] {
    return [...tasks].sort((a, b) => {
      const aTime = parseTimestamp(a.timestamp) ?? 0
      const bTime = parseTimestamp(b.timestamp) ?? 0
      return bTime - aTime
    })
  }

  function setTasks(tasks: TaskEvent[]) {
    failedTasks.value = sortTasks(tasks).slice(0, FAILED_TASKS_LIMIT)
  }

  function pruneExpired(referenceTime = Date.now()) {
    const cutoff = referenceTime - lookbackWindowMs.value
    failedTasks.value = failedTasks.value.filter((task) => {
      const timestamp = parseTimestamp(task.timestamp)
      return timestamp !== null && timestamp >= cutoff
    })
  }

  function removeFailedTask(taskId?: string | null) {
    if (!taskId) {
      return
    }
    failedTasks.value = failedTasks.value.filter(task => task.task_id !== taskId)
  }

  function applyResolutionState(taskId: string, resolved: boolean, resolved_by?: string | null, resolved_at?: string | null) {
    const normalizedResolvedAt = resolved_at ? new Date(resolved_at).toISOString() : null
    failedTasks.value = failedTasks.value.map((task) => {
      if (task.task_id !== taskId) return task
      return {
        ...task,
        resolved,
        resolved_by: resolved_by ?? null,
        resolved_at: normalizedResolvedAt,
      } as TaskEvent & { resolved?: boolean, resolved_by?: string | null, resolved_at?: string | null }
    })
  }

  function shouldExclude(task: TaskEvent): boolean {
    if (task.has_retries) {
      return true
    }
    if (task.retried_by && Array.isArray(task.retried_by) && task.retried_by.length > 0) {
      return true
    }
    if (task.has_reruns) {
      return true
    }
    if (task.rerun_by && Array.isArray(task.rerun_by) && task.rerun_by.length > 0) {
      return true
    }
    return false
  }

  function setLookbackHours(hours: number | undefined) {
    if (typeof hours !== 'number' || Number.isNaN(hours)) {
      lookbackHours.value = LOOKBACK_HOURS_FALLBACK
      return
    }
    lookbackHours.value = Math.max(MIN_LOOKBACK_HOURS, hours)
  }

  async function fetchFailedTasks(options?: { hours?: number, limit?: number, includeRetried?: boolean }) {
    try {
      isLoading.value = true
      error.value = null

      const effectiveHours = options?.hours ?? lookbackHours.value
      setLookbackHours(effectiveHours)

      const response = await apiService.getRecentFailedTasks({
        hours: effectiveHours,
        limit: options?.limit ?? FAILED_TASKS_LIMIT,
        include_retried: options?.includeRetried ?? false,
      })

      const filtered = response.filter(task => !shouldExclude(task))
      setTasks(filtered)
      pruneExpired()
      lastFetchedAt.value = new Date()
      fetchError.value = null
    } catch (err) {
      fetchError.value = describeRequestError(err)
      error.value = err instanceof Error ? err.message : 'Failed to fetch failed tasks'
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function resolveTask(taskId: string, resolvedBy?: string | null) {
    try {
      error.value = null
      const response = await apiService.resolveTask(taskId, resolvedBy ?? undefined)
      applyResolutionState(
        taskId,
        true,
        response.resolved_by ?? resolvedBy ?? null,
        response.resolved_at ?? new Date().toISOString(),
      )
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to resolve task'
      throw err
    }
  }

  async function clearTaskResolution(taskId: string) {
    try {
      error.value = null
      await apiService.clearTaskResolution(taskId)
      applyResolutionState(taskId, false, null, null)
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to clear task resolution'
      throw err
    }
  }

  /**
   * Apply one batch of live task events (environment already filtered). Each
   * event is its task's latest state, and intermediate events may have been
   * coalesced away, so membership follows state, not event counts: a task is
   * listed while its latest event is a failure it was not retried or rerun
   * from, and leaves when a newer event shows it moved on.
   */
  function applyLiveEvents(batch: TaskEvent[]) {
    if (!batch.length) return
    const cutoff = Date.now() - lookbackWindowMs.value
    let list = failedTasks.value
    let changed = false
    for (const event of batch) {
      if (!event.task_id) continue
      const index = list.findIndex(task => task.task_id === event.task_id)
      if (event.event_type === 'task-failed' && !shouldExclude(event)) {
        const timestamp = parseTimestamp(event.timestamp)
        if (timestamp === null || timestamp < cutoff) continue
        list = index >= 0 ? list.map((task, i) => (i === index ? event : task)) : [...list, event]
        changed = true
      } else if (index >= 0 && !isOlder(event, list[index]!)) {
        list = list.filter((_, i) => i !== index)
        changed = true
      }
    }
    if (!changed) return
    failedTasks.value = sortTasks(list).slice(0, FAILED_TASKS_LIMIT)
    pruneExpired()
  }

  function updateFromLiveEvent(event: TaskEvent) {
    applyLiveEvents([event])
  }

  /** A rerun created from a failed task takes it off the list (the rerun is a new task). */
  function applyTaskActions(actions: TaskActionDetail[]) {
    const rerunOf = new Set<string>()
    for (const action of actions) {
      if (action.action_type !== 'rerun') continue
      for (const item of action.items) {
        if (item.outcome === 'created') rerunOf.add(item.original_task_id)
      }
    }
    if (!rerunOf.size) return
    const next = failedTasks.value.filter(task => !rerunOf.has(task.task_id))
    if (next.length !== failedTasks.value.length) failedTasks.value = next
  }

  function updateFromTaskAction(action: TaskActionDetail) {
    applyTaskActions([action])
  }

  return {
    failedTasks,
    isLoading,
    error,
    lastFetchedAt,
    fetchError,
    lookbackHours,

    totalFailedTasks,
    isTruncated,
    latestFailedTask,

    fetchFailedTasks,
    setLookbackHours,
    applyLiveEvents,
    updateFromLiveEvent,
    applyTaskActions,
    updateFromTaskAction,
    pruneExpired,
    removeFailedTask,
    applyResolutionState,
    resolveTask,
    clearTaskResolution,
  }
})
