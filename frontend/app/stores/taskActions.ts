import { defineStore } from 'pinia'
import { ref } from 'vue'
import { useApiService } from '../services/apiClient'
import type {
  RerunPreflightResponse,
  RerunSubmitItem,
  TaskActionDetail,
  TaskActionListResponse,
  TaskActionSummary,
  TaskActionType,
} from '../services/apiClient'

/**
 * The task-actions API (rerun, resolve) and the recent actions, newest first. A run's panel reads
 * them to say who reran it and when; `stores/reruns.ts` sends reruns and follows them.
 */
export const useTaskActionsStore = defineStore('taskActions', () => {
  const apiService = useApiService()

  const actions = ref<TaskActionSummary[]>([])
  const isLoading = ref(false)
  const error = ref<string | null>(null)
  const maxSelectionSize = ref(100)

  function merge(summaries: TaskActionSummary[]) {
    const latest = new Map(summaries.map(s => [s.id, s]))
    const merged = actions.value.map(action => (latest.has(action.id) ? { ...action, ...latest.get(action.id)! } : action))
    const known = new Set(actions.value.map(action => action.id))
    for (const summary of latest.values()) {
      if (!known.has(summary.id)) merged.push(summary)
    }
    actions.value = merged.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
  }

  async function fetchConfig() {
    const response = await apiService.getTaskActionConfig()
    maxSelectionSize.value = response.max_selection_size || 100
  }

  async function fetchActions(limit = 20): Promise<TaskActionListResponse> {
    try {
      isLoading.value = true
      error.value = null
      const response = await apiService.listTaskActions({ limit })
      actions.value = response.data
      maxSelectionSize.value = response.max_selection_size || maxSelectionSize.value
      return response
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to fetch task actions'
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function preflightRerun(taskIds: string[]): Promise<RerunPreflightResponse> {
    const response = await apiService.preflightTaskActionRerun(taskIds)
    maxSelectionSize.value = response.max_selection_size || maxSelectionSize.value
    return response
  }

  async function createAction(actionType: TaskActionType, taskIds: string[]): Promise<TaskActionDetail> {
    const detail = await apiService.createTaskAction(actionType, taskIds)
    merge([detail])
    return detail
  }

  async function submitRerunReview(items: RerunSubmitItem[]): Promise<TaskActionDetail> {
    const detail = await apiService.submitRerunReview(items)
    merge([detail])
    return detail
  }

  /**
   * Live task-action messages, one update of the list per batch. Each message is the action's
   * full current state (earlier ones may have been coalesced away).
   */
  function applyLiveEvents(batch: TaskActionDetail[]) {
    if (batch.length) merge(batch)
  }

  return {
    actions,
    isLoading,
    error,
    maxSelectionSize,
    fetchConfig,
    fetchActions,
    preflightRerun,
    createAction,
    submitRerunReview,
    applyLiveEvents,
  }
})
