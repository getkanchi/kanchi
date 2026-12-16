import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useApiService } from '../services/apiClient'
import type { TaskEvent } from '../services/apiClient'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'

export const useOrphanTasksStore = defineStore('orphanTasks', () => {
  const apiService = useApiService()

  const orphanedTasks = ref<TaskEvent[]>([])
  const isLoading = ref(false)
  const error = ref<string | null>(null)
  /** Why the last fetch failed; null after a successful fetch. */
  const fetchError = ref<RequestErrorInfo | null>(null)
  /** When the list last came from the backend; null until the first success. */
  const loadedAt = ref<Date | null>(null)

  const orphanedTasksCount = computed(() => orphanedTasks.value.length)

  const recentOrphanedTasks = computed(() => {
    const oneHourAgo = new Date(Date.now() - 60 * 60 * 1000)
    return orphanedTasks.value.filter((task) => {
      if (!task.orphaned_at) return false
      return new Date(task.orphaned_at) > oneHourAgo
    })
  })

  const recentOrphanedTasksCount = computed(() => recentOrphanedTasks.value.length)

  const orphanedTasksByHostname = computed(() => {
    const map = new Map<string, TaskEvent[]>()
    orphanedTasks.value.forEach((task) => {
      const hostname = task.hostname || 'unknown'
      if (!map.has(hostname)) {
        map.set(hostname, [])
      }
      map.get(hostname)!.push(task)
    })
    return map
  })

  async function fetchOrphanedTasks() {
    try {
      isLoading.value = true
      error.value = null
      orphanedTasks.value = await apiService.getOrphanedTasks()
      loadedAt.value = new Date()
      fetchError.value = null
    } catch (err) {
      fetchError.value = describeRequestError(err)
      error.value = err instanceof Error ? err.message : 'Failed to fetch orphaned tasks'
      throw err
    } finally {
      isLoading.value = false
    }
  }

  function updateOrphanedTasks(newTasks: TaskEvent[]) {
    orphanedTasks.value = newTasks
  }

  function addOrphanedTask(task: TaskEvent) {
    if (!orphanedTasks.value.find(t => t.task_id === task.task_id)) {
      orphanedTasks.value.push(task)
    }
  }

  function applyResolutionState(taskId: string, resolved: boolean, resolved_by?: string | null, resolved_at?: string | null) {
    const normalizedResolvedAt = resolved_at ? new Date(resolved_at).toISOString() : null
    orphanedTasks.value = orphanedTasks.value.map((task) => {
      if (task.task_id !== taskId) return task
      return {
        ...task,
        resolved,
        resolved_by: resolved_by ?? null,
        resolved_at: normalizedResolvedAt,
      } as TaskEvent & { resolved?: boolean, resolved_by?: string | null, resolved_at?: string | null }
    })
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
      error.value = err instanceof Error ? err.message : 'Failed to resolve orphaned task'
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

  function removeOrphanedTask(taskId: string) {
    orphanedTasks.value = orphanedTasks.value.filter(task => task.task_id !== taskId)
  }

  /**
   * Apply one batch of live task events (environment already filtered): a task
   * Kanchi marks orphaned joins the list, one that finished leaves it.
   */
  function applyLiveEvents(batch: TaskEvent[]) {
    let list = orphanedTasks.value
    let changed = false
    for (const event of batch) {
      if (!event.task_id) continue
      const index = list.findIndex(task => task.task_id === event.task_id)
      if (event.event_type === 'task-orphaned') {
        list = index >= 0 ? list.map((task, i) => (i === index ? event : task)) : [...list, event]
        changed = true
      } else if (index >= 0 && (event.event_type === 'task-succeeded' || event.event_type === 'task-failed')) {
        list = list.filter((_, i) => i !== index)
        changed = true
      }
    }
    if (changed) orphanedTasks.value = list
  }

  function updateFromLiveEvent(event: TaskEvent) {
    applyLiveEvents([event])
  }

  return {
    orphanedTasks,
    isLoading,
    error,
    fetchError,
    loadedAt,

    orphanedTasksCount,
    recentOrphanedTasks,
    recentOrphanedTasksCount,
    orphanedTasksByHostname,

    fetchOrphanedTasks,
    updateOrphanedTasks,
    addOrphanedTask,
    removeOrphanedTask,
    applyLiveEvents,
    updateFromLiveEvent,
    applyResolutionState,
    resolveTask,
    clearTaskResolution,
  }
})
