import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useApiService } from '../services/apiClient'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'
import type {
  TaskEventResponse,
  TaskProgressSnapshotResponse,
  TaskProgressEventResponse,
  TaskStepsEventResponse,
} from '../services/apiClient'

export interface TaskFilters {
  search?: string | null
  filters?: string | null
  start_time?: string | null
  end_time?: string | null
  filter_state?: string | null
  filter_worker?: string | null
  filter_task?: string | null
  filter_queue?: string | null
}

export interface PaginationParams {
  page: number
  limit: number
  sort_by?: string | null
  sort_order: string
}

export interface PaginationInfo {
  page: number
  limit: number
  total: number
  total_pages: number
  has_next: boolean
  has_prev: boolean
}

/** The first event Celery sends for a task; any later event is for a task already counted. */
const NEW_TASK_EVENTS = new Set(['task-sent', 'task-received'])

export const useTasksStore = defineStore('tasks', () => {
  const apiService = useApiService()

  const events = ref<TaskEventResponse[]>([])
  const activeTasks = ref<TaskEventResponse[]>([])
  const progressSnapshots = ref<Record<string, TaskProgressSnapshotResponse>>({})
  const pagination = ref<PaginationInfo>({
    page: 0,
    limit: 10,
    total: 0,
    total_pages: 0,
    has_next: false,
    has_prev: false,
  })

  const isLoading = ref(false)
  const error = ref<string | null>(null)
  /** Why the last fetch of the table failed; null after a successful fetch. */
  const listError = ref<RequestErrorInfo | null>(null)
  /** When the table data last came from the backend; null until the first success. */
  const loadedAt = ref<Date | null>(null)
  const isLiveMode = ref(false)

  const lastRefreshTime = ref<Date | null>(null)

  /**
   * New tasks that arrived live but are not shown, because the table is on a
   * later page, sorted by something other than newest first, or paused.
   * The table offers "N new, refresh" for them.
   */
  const pendingTaskIds = ref<Set<string>>(new Set())
  const pendingNewCount = computed(() => pendingTaskIds.value.size)

  const filters = ref<TaskFilters>({})
  const paginationParams = ref<PaginationParams>({
    page: 0,
    limit: 10,
    sort_order: 'desc',
  })

  const hasNextPage = computed(() => pagination.value.has_next)
  const hasPrevPage = computed(() => pagination.value.has_prev)
  const totalPages = computed(() => pagination.value.total_pages)
  const currentPage = computed(() => pagination.value.page)

  const paginatedEvents = computed(() => events.value)

  let recentEventsRequest = 0

  async function fetchRecentEvents(silent = false) {
    const request = ++recentEventsRequest
    try {
      isLoading.value = !silent
      error.value = null

      const params = {
        ...paginationParams.value,
        ...filters.value,
        aggregate: true,
      }

      const response = await apiService.getRecentEvents(params)
      if (request !== recentEventsRequest) return

      const data = response as any
      if (data.data && Array.isArray(data.data)) {
        events.value = data.data
      }
      if (data.pagination) {
        pagination.value = data.pagination
      }

      lastRefreshTime.value = new Date()
      loadedAt.value = lastRefreshTime.value
      listError.value = null
      pendingTaskIds.value = new Set()
    } catch (err) {
      if (request !== recentEventsRequest) return
      listError.value = describeRequestError(err)
      error.value = err instanceof Error ? err.message : 'Failed to fetch recent events'
      if (!silent) throw err
    } finally {
      if (request === recentEventsRequest) {
        isLoading.value = false
      }
    }
  }

  async function fetchActiveTasks() {
    try {
      isLoading.value = true
      error.value = null
      activeTasks.value = await apiService.getActiveTasks()
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to fetch active tasks'
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function rerunTask(taskId: string) {
    try {
      error.value = null
      const result = await apiService.rerunTask(taskId)
      await fetchRecentEvents()
      return result
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to rerun task'
      throw err
    }
  }

  async function retryTask(taskId: string) {
    return rerunTask(taskId)
  }

  async function getTaskEvents(taskId: string): Promise<TaskEventResponse[]> {
    try {
      error.value = null
      return await apiService.getTaskEvents(taskId)
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to fetch task events'
      throw err
    }
  }

  async function getTaskProgress(taskId: string): Promise<TaskProgressSnapshotResponse> {
    try {
      error.value = null
      const snapshot = await apiService.getTaskProgress(taskId)
      progressSnapshots.value = {
        ...progressSnapshots.value,
        [taskId]: snapshot,
      }
      return snapshot
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to fetch task progress'
      throw err
    }
  }

  function getProgressSnapshot(taskId: string): TaskProgressSnapshotResponse | undefined {
    return progressSnapshots.value[taskId]
  }

  function setPage(page: number) {
    const maxPage = Math.max(0, (pagination.value.total_pages || 1) - 1)
    const validPage = Math.max(0, Math.min(page, maxPage))

    paginationParams.value.page = validPage
    fetchRecentEvents()
  }

  function setPageSize(limit: number) {
    paginationParams.value.limit = limit
    paginationParams.value.page = 0
    fetchRecentEvents()
  }

  function nextPage() {
    if (hasNextPage.value) {
      setPage(paginationParams.value.page + 1)
    }
  }

  function prevPage() {
    if (hasPrevPage.value) {
      setPage(paginationParams.value.page - 1)
    }
  }

  function setFilters(newFilters: TaskFilters) {
    filters.value = { ...filters.value, ...newFilters }
    paginationParams.value.page = 0
    fetchRecentEvents()
  }

  function restoreView(newFilters: TaskFilters, newPagination: PaginationParams) {
    filters.value = { ...newFilters }
    paginationParams.value = { ...newPagination }
    return fetchRecentEvents()
  }

  function setSorting(sortBy: string | null, sortOrder: 'asc' | 'desc' = 'desc') {
    paginationParams.value.sort_by = sortBy
    paginationParams.value.sort_order = sortOrder
    paginationParams.value.page = 0
    fetchRecentEvents()
  }

  function setSearchQuery(search: string) {
    filters.value.search = search || null
    paginationParams.value.page = 0
    fetchRecentEvents()
  }

  function setTimeRange(startTime: string | null, endTime: string | null) {
    filters.value.start_time = startTime
    filters.value.end_time = endTime
    paginationParams.value.page = 0
    fetchRecentEvents()
  }

  function setLiveMode(enabled: boolean) {
    isLiveMode.value = enabled

    if (enabled) {
      if (paginationParams.value.page !== 0) {
        paginationParams.value.page = 0
        fetchRecentEvents()
      }
    }
  }

  /** True when the table shows newest first, so a live row belongs at the top. */
  function showsNewestFirst() {
    const { sort_by, sort_order } = paginationParams.value
    return (!sort_by || sort_by === 'timestamp') && sort_order === 'desc'
  }

  /** Pause the table, or make it follow live events again from the newest page. */
  function toggleLiveMode() {
    const following = !isLiveMode.value
    setLiveMode(following)
    if (following) {
      setPage(0)
    } else {
      fetchRecentEvents().catch(() => {
        // Recorded in listError and shown on the table.
      })
    }
  }

  function handleLiveEvent(event: TaskEventResponse) {
    const environmentStore = useEnvironmentStore()
    const { matchesEnvironment } = useEnvironmentMatcher()

    if (!matchesEnvironment(event, environmentStore.activeEnvironment)) {
      return
    }

    const { matchesFilters } = useEventMatcher()
    const { queryStringToFilters } = useFilterParser()

    const parsedFilters = filters.value.filters
      ? queryStringToFilters(filters.value.filters)
      : []

    if (!matchesFilters(
      event,
      parsedFilters,
      filters.value.search || undefined,
      { start: filters.value.start_time, end: filters.value.end_time },
    )) {
      return
    }

    const isNewTask = NEW_TASK_EVENTS.has(event.event_type)
    const existingTaskIndex = events.value.findIndex(e => e.task_id === event.task_id)
    const canInsert = isLiveMode.value && paginationParams.value.page === 0 && showsNewestFirst()

    if (isLiveMode.value && existingTaskIndex !== -1) {
      // The task is on this page: show its latest state in place.
      const newEvents = [...events.value]
      newEvents[existingTaskIndex] = event
      events.value = newEvents
    } else if (canInsert) {
      // Newest first on page 0: the task's latest event makes it the top row.
      events.value = [event, ...events.value.slice(0, paginationParams.value.limit - 1)]
      if (isNewTask) {
        const total = (pagination.value.total || 0) + 1
        pagination.value = {
          ...pagination.value,
          total,
          total_pages: Math.ceil(total / paginationParams.value.limit),
          has_next: total > paginationParams.value.limit,
        }
      }
    } else if (isNewTask && existingTaskIndex === -1 && !pendingTaskIds.value.has(event.task_id)) {
      // Not shown here (later page, other sort order, or paused): count it.
      pendingTaskIds.value = new Set(pendingTaskIds.value).add(event.task_id)
      return
    } else {
      return
    }

    lastRefreshTime.value = new Date()
  }

  function handleProgressLiveEvent(event: TaskProgressEventResponse | TaskStepsEventResponse) {
    const taskId = (event as any)?.task_id
    if (!taskId) return

    const existing = progressSnapshots.value[taskId] || {
      task_id: taskId,
      steps: [],
      history: [],
      latest: null,
    }

    if ((event as TaskProgressEventResponse).event_type === 'kanchi-task-progress') {
      const progressEvent = event as TaskProgressEventResponse
      const latestTs = existing.latest ? new Date(existing.latest.timestamp).getTime() : -1
      const incomingTs = new Date(progressEvent.timestamp).getTime()
      const history = [progressEvent, ...(existing.history || [])].slice(0, 50)

      const updated = {
        ...existing,
        latest: incomingTs >= latestTs ? progressEvent : existing.latest,
        history,
      }

      progressSnapshots.value = {
        ...progressSnapshots.value,
        [taskId]: updated,
      }
    }

    if ((event as TaskStepsEventResponse).event_type === 'kanchi-task-steps') {
      const stepsEvent = event as TaskStepsEventResponse
      const updated = {
        ...existing,
        steps: stepsEvent.steps || [],
      }
      progressSnapshots.value = {
        ...progressSnapshots.value,
        [taskId]: updated,
      }
    }
  }

  return {
    events,
    activeTasks,
    progressSnapshots,
    pagination,
    isLoading,
    error,
    listError,
    loadedAt,
    filters,
    paginationParams,
    isLiveMode,
    lastRefreshTime,
    pendingNewCount,

    hasNextPage,
    hasPrevPage,
    totalPages,
    currentPage,
    paginatedEvents,

    fetchRecentEvents,
    fetchActiveTasks,
    rerunTask,
    retryTask,
    getTaskEvents,
    getTaskProgress,
    getProgressSnapshot,
    setPage,
    setPageSize,
    nextPage,
    prevPage,
    setFilters,
    restoreView,
    setSorting,
    setSearchQuery,
    setTimeRange,
    setLiveMode,
    toggleLiveMode,
    handleLiveEvent,
    handleProgressLiveEvent,
  }
})
