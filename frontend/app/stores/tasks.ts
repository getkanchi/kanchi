import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useApiService } from '../services/apiClient'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'
import type {
  TaskEvent,
  TaskListPagination,
  TaskProgressSnapshot,
  TaskProgressEvent,
} from '../services/apiClient'
import type { TaskStepsEvent } from '~/types/live'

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

export type PaginationInfo = TaskListPagination

/**
 * How long after a live event for a task the table does not show the store
 * waits before asking the backend for the total. The WebSocket may coalesce a
 * task's events into its latest one, so whether a task is new cannot be told
 * from the events; the count always comes from the API, at most this often.
 */
export const COUNT_REFRESH_DELAY_MS = 1_500

/** The last event of each task, in the order those last events arrived. */
export function latestPerTask(events: TaskEvent[]): TaskEvent[] {
  const latest = new Map<string, TaskEvent>()
  for (const event of events) {
    latest.delete(event.task_id)
    latest.set(event.task_id, event)
  }
  return [...latest.values()]
}

/** Rows per page when the address names none: enough to fill a screen, as the design's list does. */
export const DEFAULT_PAGE_SIZE = 50

export const useTasksStore = defineStore('tasks', () => {
  const apiService = useApiService()

  const events = ref<TaskEvent[]>([])
  const progressSnapshots = ref<Record<string, TaskProgressSnapshot>>({})
  const pagination = ref<PaginationInfo>({
    page: 0,
    limit: DEFAULT_PAGE_SIZE,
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

  /** The total of the last full fetch, and the newest total the backend reported since. */
  const loadedTotal = ref(0)
  const latestTotal = ref(0)
  /**
   * Tasks added since the table was loaded that it does not show, because it
   * is on a later page, sorted by something other than newest first, or
   * paused. The table offers "N new, refresh" for them.
   */
  const pendingNewCount = computed(() => (showsLiveInserts() ? 0 : Math.max(0, latestTotal.value - loadedTotal.value)))

  const filters = ref<TaskFilters>({})
  const paginationParams = ref<PaginationParams>({
    page: 0,
    limit: DEFAULT_PAGE_SIZE,
    sort_order: 'desc',
  })

  const hasNextPage = computed(() => pagination.value.has_next)
  const hasPrevPage = computed(() => pagination.value.has_prev)
  const totalPages = computed(() => pagination.value.total_pages)
  const currentPage = computed(() => pagination.value.page)

  const paginatedEvents = computed(() => events.value)

  let recentEventsRequest = 0
  let countRequest = 0
  let countTimer: ReturnType<typeof setTimeout> | null = null

  function cancelCountRefresh() {
    countRequest++
    if (countTimer !== null) {
      clearTimeout(countTimer)
      countTimer = null
    }
  }

  async function fetchRecentEvents(silent = false) {
    const request = ++recentEventsRequest
    cancelCountRefresh()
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

      events.value = response.data
      pagination.value = response.pagination
      loadedTotal.value = response.pagination.total
      latestTotal.value = response.pagination.total

      lastRefreshTime.value = new Date()
      loadedAt.value = lastRefreshTime.value
      listError.value = null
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

  async function getTaskEvents(taskId: string): Promise<TaskEvent[]> {
    try {
      error.value = null
      return await apiService.getTaskEvents(taskId)
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to fetch task events'
      throw err
    }
  }

  async function getTaskProgress(taskId: string): Promise<TaskProgressSnapshot> {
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

  function getProgressSnapshot(taskId: string): TaskProgressSnapshot | undefined {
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

  /** The table follows live events at the top: page 0, newest first, not paused. */
  function showsLiveInserts() {
    return isLiveMode.value && paginationParams.value.page === 0 && showsNewestFirst()
  }

  /**
   * Ask the backend how many tasks match the table now. On a live table the
   * total follows it; otherwise the difference to the loaded total is the
   * "N new" count.
   */
  async function refreshCount() {
    const request = ++countRequest
    countTimer = null
    try {
      const response = await apiService.getRecentEvents({
        ...filters.value,
        sort_by: paginationParams.value.sort_by,
        sort_order: paginationParams.value.sort_order,
        page: 0,
        limit: 1,
        aggregate: true,
      })
      if (request !== countRequest) return
      const total = response.pagination.total
      latestTotal.value = total
      if (showsLiveInserts()) {
        const limit = paginationParams.value.limit
        pagination.value = {
          ...pagination.value,
          total,
          total_pages: Math.ceil(total / limit),
          has_next: total > limit,
        }
      }
    } catch {
      // Only the count is stale; the next event or fetch tries again.
    }
  }

  function scheduleCountRefresh() {
    if (countTimer !== null) return
    countTimer = setTimeout(() => {
      void refreshCount()
    }, COUNT_REFRESH_DELAY_MS)
  }

  /**
   * Apply one batch of live task events (environment already filtered): rows
   * on the page show their task's latest state; on a live table a task not on
   * the page becomes the top row. One update of the list per batch.
   */
  function applyLiveEvents(batch: TaskEvent[]) {
    if (!batch.length) return

    const { matchesFilters } = useEventMatcher()
    const { queryStringToFilters } = useFilterParser()
    const parsedFilters = filters.value.filters ? queryStringToFilters(filters.value.filters) : []
    const search = filters.value.search || undefined
    const range = { start: filters.value.start_time, end: filters.value.end_time }

    const insert = showsLiveInserts()
    const limit = paginationParams.value.limit
    let rows = events.value
    let changed = false
    let notShown = false

    for (const event of latestPerTask(batch)) {
      if (!matchesFilters(event, parsedFilters, search, range)) continue
      const index = rows.findIndex(row => row.task_id === event.task_id)
      if (isLiveMode.value && index !== -1) {
        // The task is on this page: show its latest state in place.
        rows = rows.map((row, i) => (i === index ? event : row))
        changed = true
      } else if (insert) {
        // Newest first on page 0: the task's latest event makes it the top row.
        rows = [event, ...rows.filter(row => row.task_id !== event.task_id)].slice(0, limit)
        changed = true
        notShown = true
      } else if (index === -1) {
        notShown = true
      }
    }

    if (changed) {
      events.value = rows
      lastRefreshTime.value = new Date()
    }
    // A task the table did not show before may be new; the backend knows.
    if (notShown) scheduleCountRefresh()
  }

  function handleLiveEvent(event: TaskEvent) {
    applyLiveEvents([event])
  }

  /** Apply live progress and steps messages; one update of the snapshots per batch. */
  function applyProgressEvents(batch: Array<TaskProgressEvent | TaskStepsEvent>) {
    if (!batch.length) return
    const snapshots = { ...progressSnapshots.value }
    for (const event of batch) {
      const taskId = event.task_id
      if (!taskId) continue
      const existing: TaskProgressSnapshot = snapshots[taskId] ?? { task_id: taskId, steps: [], history: [], latest: null }
      if (event.event_type === 'kanchi-task-steps') {
        snapshots[taskId] = { ...existing, steps: event.steps ?? [] }
        continue
      }
      const latestTs = existing.latest ? new Date(existing.latest.timestamp).getTime() : -1
      const incomingTs = new Date(event.timestamp).getTime()
      snapshots[taskId] = {
        ...existing,
        latest: incomingTs >= latestTs ? event : existing.latest,
        // Updates may be coalesced to the newest, so this is a sample, not every step.
        history: [event, ...(existing.history ?? [])].slice(0, 50),
      }
    }
    progressSnapshots.value = snapshots
  }

  function handleProgressLiveEvent(event: TaskProgressEvent | TaskStepsEvent) {
    applyProgressEvents([event])
  }

  return {
    events,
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
    applyLiveEvents,
    handleLiveEvent,
    refreshCount,
    applyProgressEvents,
    handleProgressLiveEvent,
  }
})
