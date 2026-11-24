import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { useApiService } from '../services/apiClient'
import type {
  RerunPreflightResponse,
  RerunSubmitItem,
  TaskActionDetail,
  TaskActionListResponse,
  TaskActionSummary,
  TaskActionType,
  TaskEvent,
} from '../services/apiClient'

const DISMISSED_KEY = 'kanchi.taskActions.dismissed'

function loadDismissed(): string[] {
  if (!import.meta.client) return []
  try {
    const raw = window.localStorage.getItem(DISMISSED_KEY)
    const parsed = raw ? JSON.parse(raw) : []
    return Array.isArray(parsed) ? parsed.filter(Boolean) : []
  } catch {
    return []
  }
}

function saveDismissed(ids: string[]) {
  if (!import.meta.client) return
  window.localStorage.setItem(DISMISSED_KEY, JSON.stringify(ids.slice(0, 200)))
}

export const useTaskActionsStore = defineStore('taskActions', () => {
  const apiService = useApiService()

  const actions = ref<TaskActionSummary[]>([])
  const focusedActionId = ref<string | null>(null)
  const focusedAction = ref<TaskActionDetail | null>(null)
  const isDrawerOpen = ref(false)
  const isLoading = ref(false)
  const isCreating = ref(false)
  const isPreflighting = ref(false)
  const error = ref<string | null>(null)
  const maxSelectionSize = ref(100)
  const dismissedActionIds = ref<string[]>(loadDismissed())

  const activeActions = computed(() =>
    actions.value.filter(action => !dismissedActionIds.value.includes(action.id)),
  )

  const runningActions = computed(() =>
    activeActions.value.filter(action => action.status === 'running'),
  )

  const latestAction = computed(() => activeActions.value[0] || null)

  function upsertSummary(summary: TaskActionSummary) {
    const index = actions.value.findIndex(action => action.id === summary.id)
    const next = index >= 0
      ? actions.value.map((action, idx) => (idx === index ? { ...action, ...summary } : action))
      : [summary, ...actions.value]
    actions.value = next.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))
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

  async function fetchAction(actionId: string): Promise<TaskActionDetail> {
    try {
      isLoading.value = true
      error.value = null
      const detail = await apiService.getTaskAction(actionId)
      upsertSummary(detail)
      if (focusedActionId.value === actionId) {
        focusedAction.value = detail
      }
      return detail
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to fetch task action'
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function preflightRerun(taskIds: string[]): Promise<RerunPreflightResponse> {
    try {
      isPreflighting.value = true
      error.value = null
      const response = await apiService.preflightTaskActionRerun(taskIds)
      maxSelectionSize.value = response.max_selection_size || maxSelectionSize.value
      return response
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to check rerun availability'
      throw err
    } finally {
      isPreflighting.value = false
    }
  }

  async function createAction(actionType: TaskActionType, taskIds: string[]): Promise<TaskActionDetail> {
    try {
      isCreating.value = true
      error.value = null
      const detail = await apiService.createTaskAction(actionType, taskIds)
      upsertSummary(detail)
      focusAction(detail.id, { detail, autoOpen: true })
      return detail
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to create task action'
      throw err
    } finally {
      isCreating.value = false
    }
  }

  async function submitRerunReview(items: RerunSubmitItem[]): Promise<TaskActionDetail> {
    try {
      isCreating.value = true
      error.value = null
      const detail = await apiService.submitRerunReview(items)
      upsertSummary(detail)
      focusAction(detail.id, { detail, autoOpen: true })
      return detail
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to submit rerun review'
      throw err
    } finally {
      isCreating.value = false
    }
  }

  function focusAction(
    actionId: string,
    options: { detail?: TaskActionDetail, autoOpen?: boolean } = {},
  ) {
    focusedActionId.value = actionId
    if (options.detail) {
      focusedAction.value = options.detail
    } else {
      fetchAction(actionId).catch(() => {
        // Recorded in this store's error; the drawer shows the action once it loads.
      })
    }
    if (options.autoOpen) {
      isDrawerOpen.value = true
    }
  }

  function openDrawer(actionId?: string) {
    if (actionId) {
      focusAction(actionId, { autoOpen: true })
      return
    }
    if (!focusedActionId.value && latestAction.value) {
      focusAction(latestAction.value.id)
    }
    isDrawerOpen.value = true
  }

  function closeDrawer() {
    isDrawerOpen.value = false
  }

  function dismissAction(actionId: string) {
    if (!dismissedActionIds.value.includes(actionId)) {
      dismissedActionIds.value = [actionId, ...dismissedActionIds.value]
      saveDismissed(dismissedActionIds.value)
    }
  }

  /**
   * Apply live task-action messages, one update of the list per batch. Each
   * message is the action's full current state (earlier ones may have been
   * coalesced away). The server marks, per recipient, the actions this
   * client's session started; those open the drawer.
   */
  function applyLiveEvents(batch: TaskActionDetail[]) {
    if (!batch.length) return
    const latest = new Map<string, TaskActionDetail>()
    for (const event of batch) latest.set(event.id, event)

    const known = new Set(actions.value.map(action => action.id))
    const merged = actions.value.map(action => (latest.has(action.id) ? { ...action, ...latest.get(action.id)! } : action))
    for (const event of latest.values()) {
      if (!known.has(event.id)) merged.push(event)
    }
    actions.value = merged.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))

    for (const event of latest.values()) {
      if (event.initiated_by_current_session) {
        focusAction(event.id, { detail: event, autoOpen: true })
      } else if (focusedActionId.value === event.id) {
        focusedAction.value = event
      }
    }
  }

  function handleLiveEvent(event: TaskActionDetail) {
    applyLiveEvents([event])
  }

  /**
   * Live events of rerun tasks update the focused action's items. The
   * lifecycle counts are recomputed from each item's latest event, so a
   * coalesced intermediate event changes nothing.
   */
  function applyTaskLifecycleEvents(batch: TaskEvent[]) {
    const action = focusedAction.value
    if (!action || !batch.length) return
    const byTask = new Map<string, TaskEvent>()
    for (const event of batch) {
      if (event.task_id) byTask.set(event.task_id, event)
    }
    let changed = false
    const items = action.items.map((item) => {
      const event = item.rerun_task_id ? byTask.get(item.rerun_task_id) : undefined
      if (!event) return item
      changed = true
      return { ...item, rerun_task: event }
    })
    if (!changed) return
    const counts: Record<string, number> = {}
    for (const item of items) {
      const eventType = item.rerun_task?.event_type
      if (eventType) counts[eventType] = (counts[eventType] || 0) + 1
    }
    focusedAction.value = { ...action, items, rerun_lifecycle_counts: counts }
  }

  function handleTaskLifecycleEvent(event: TaskEvent) {
    applyTaskLifecycleEvents([event])
  }

  return {
    actions,
    activeActions,
    runningActions,
    latestAction,
    focusedActionId,
    focusedAction,
    isDrawerOpen,
    isLoading,
    isCreating,
    isPreflighting,
    error,
    maxSelectionSize,
    dismissedActionIds,

    fetchConfig,
    fetchActions,
    fetchAction,
    preflightRerun,
    createAction,
    submitRerunReview,
    focusAction,
    openDrawer,
    closeDrawer,
    dismissAction,
    applyLiveEvents,
    handleLiveEvent,
    applyTaskLifecycleEvents,
    handleTaskLifecycleEvent,
  }
})
