<template>
  <div>
    <DataFreshnessBanner
      :errors="[tasksStore.listError, failedTasksStore.fetchError, workersStore.fetchError]"
      :loaded-at="tasksStore.loadedAt"
      @retry="refreshAll"
    />

    <!-- Workers Overview -->
    <div class="mb-6 workers-section">
      <WorkerStatusSummary
        :workers="workersStore.workers"
        :loaded-at="workersStore.loadedAt"
        :fetch-error="workersStore.fetchError"
      />
    </div>

    <!-- A new install: what has to be true before anything shows, instead of a green zero. -->
    <FirstRunChecklist
      v-if="isFirstRun"
      class="mb-6"
    />

    <!-- Failure & Orphaned Tasks Overview -->
    <div
      v-else
      class="mb-6 flex flex-col gap-4 failure-insights-section"
    >
      <TaskIssueSummary
        data-testid="failed-tasks-panel"
        :tasks="failedTasksStore.failedTasks"
        :count-is-lower-bound="failedTasksStore.isTruncated"
        :loaded-at="failedTasksStore.lastFetchedAt"
        :fetch-error="failedTasksStore.fetchError"
        :is-loading="failedTasksStore.isLoading"
        :status="failedCardStatus"
        :summary-variant="failedSummaryVariant"
        :hide-when-empty="false"
        :title="failedTasksTitle"
        :show-lookback-selector="true"
        :lookback-hours="failedTasksStore.lookbackHours"
        primary-label="unresolved"
        secondary-label="last hour"
        recent-field="timestamp"
        :recent-window-minutes="60"
        latest-label="Last failure"
        time-field="timestamp"
        badge-label="Failed"
        :badge-variant="failedTasksStore.failedTasks.length > 0 ? 'destructive': 'success'"
        :show-retry-badge="true"
        :show-exception="true"
        :empty-state-title="failedTasksEmptyTitle"
        empty-state-description="New failures will appear here instantly."
        :item-action-loading-ids="retryLoadingIds"
        @item-action="handleFailedRetryAction"
        @lookback-change="handleLookbackChange"
      >
        <template #actions="{ task }">
          <div class="flex items-center gap-2">
            <NuxtLink :to="`/tasks/${task.task_id}`">
              <Button
                variant="outline"
                size="sm"
                class="gap-1.5"
              >
                <ChevronRight class="h-3.5 w-3.5" />
                Open
              </Button>
            </NuxtLink>
            <Button
              variant="outline"
              size="xs"
              class="gap-1"
              :disabled="resolutionLoadingIds.includes(task.task_id)"
              @click.stop="handleResolveAction(task, 'failed')"
            >
              <Loader2
                v-if="resolutionLoadingIds.includes(task.task_id)"
                class="h-3.5 w-3.5 animate-spin"
              />
              <Check
                v-else
                class="h-3.5 w-3.5"
                :class="isTaskResolved(task) ? 'text-status-success' : ''"
              />
              <span>{{ isTaskResolved(task) ? 'Unresolve' : 'Resolve' }}</span>
            </Button>
            <Button
              variant="outline"
              size="xs"
              class="gap-1"
              :disabled="retryLoadingIds.includes(task.task_id)"
              @click.stop="handleFailedRetryAction(task)"
            >
              <RefreshCw
                v-if="retryLoadingIds.includes(task.task_id)"
                class="h-3.5 w-3.5 animate-spin"
              />
              <RefreshCw
                v-else
                class="h-3.5 w-3.5"
              />
              Rerun
            </Button>
          </div>
        </template>
      </TaskIssueSummary>

      <TaskIssueSummary
        :tasks="uniqueOrphanedTasks"
        :loaded-at="orphanTasksStore.loadedAt"
        :fetch-error="orphanTasksStore.fetchError"
        :is-loading="orphanTasksStore.isLoading"
        :status="orphanCardStatus"
        :summary-variant="orphanSummaryVariant"
        :hide-when-empty="true"
        title="Orphaned tasks"
        primary-label="detected"
        secondary-label="recent"
        recent-field="orphaned_at"
        :recent-window-minutes="60"
        latest-label="Last orphan detected"
        time-field="orphaned_at"
        badge-label="Orphaned"
        badge-variant="orphaned"
        :ignore-resolved="true"
        empty-state-title="No orphaned tasks detected"
        empty-state-description="Tasks are marked as orphaned when their workers go offline."
        :item-action-loading-ids="retryLoadingIds"
        @item-action="handleOrphanRetryAction"
      >
        <template #actions="{ task }">
          <Button
            variant="ghost"
            size="xs"
            class="gap-1 border border-border/70 text-text-secondary hover:border-border-highlight hover:text-text-primary"
            :disabled="retryLoadingIds.includes(task.task_id)"
            @click.stop="handleOrphanRetryAction(task)"
          >
            <RefreshCw
              v-if="retryLoadingIds.includes(task.task_id)"
              class="h-3.5 w-3.5 animate-spin"
            />
            <RefreshCw
              v-else
              class="h-3.5 w-3.5"
            />
            Rerun
          </Button>
          <Button
            variant="ghost"
            size="xs"
            class="gap-1"
            :disabled="resolutionLoadingIds.includes(task.task_id)"
            @click.stop="handleResolveAction(task, 'orphan')"
          >
            <Loader2
              v-if="resolutionLoadingIds.includes(task.task_id)"
              class="h-3.5 w-3.5 animate-spin"
            />
            <Check
              v-else
              class="h-3.5 w-3.5"
              :class="isTaskResolved(task) ? 'text-status-success' : ''"
            />
            <span>{{ isTaskResolved(task) ? 'Unresolve' : 'Resolve' }}</span>
          </Button>
        </template>
        <template #details="{ task }">
          <div class="mt-3 flex flex-wrap items-center gap-2 text-xs text-text-secondary">
            <Badge
              variant="outline"
              class="gap-2 border-border-subtle text-text-secondary"
            >
              <span class="uppercase tracking-wide text-[9px] text-text-muted">Detected</span>
              <TimeDisplay
                :timestamp="task.orphaned_at || task.timestamp"
                layout="inline"
                :auto-refresh="true"
                :refresh-interval="60000"
              />
            </Badge>
            <span class="text-text-muted">
              Waiting for worker "{{ task.hostname || 'unknown' }}" to acknowledge this task.
            </span>
          </div>
        </template>
      </TaskIssueSummary>
    </div>

    <div class="mb-6">
      <DataTable
        :columns="columns"
        :data="tasksStore.paginatedEvents"
        :is-live-mode="tasksStore.isLiveMode"
        :seconds-since-update="secondsSinceUpdate"
        :page-index="tasksStore.currentPage"
        :page-size="tasksStore.paginationParams.limit"
        :pagination="tasksStore.pagination"
        :is-loading="tasksStore.isLoading"
        :sorting="currentSorting"
        :search-query="tasksStore.filters.search || ''"
        :filters="currentFilters"
        :time-range="timeRange"
        class="relative backdrop-blur-sm bg-background-surface border-border-subtle glow-border"
        @toggle-live-mode="handleToggleLiveMode"
        @set-page-index="tasksStore.setPage"
        @set-page-size="tasksStore.setPageSize"
        @set-sorting="handleSetSorting"
        @set-search-query="tasksStore.setSearchQuery"
        @set-filters="handleSetFilters"
        @set-time-range="handleSetTimeRange"
      />
    </div>

    <RerunReviewDrawer
      v-model:open="rerunDialogOpen"
      :task-ids="retryDialogTask ? [retryDialogTask.task_id] : []"
      :tasks="retryDialogTask ? [retryDialogTask] : []"
      :preflight="rerunPreflight"
      :is-loading="isRetryingTask"
      :is-preflighting="taskActionsStore.isPreflighting"
      @preflight="preflightRetry"
      @submitted="handleRerunSubmitted"
      @cancel="cancelRetry"
    />

    <TaskActionActivityDrawer />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import { getTaskColumns } from '~/config/tableColumns'
import DataTable from '~/components/data-table.vue'
import WorkerStatusSummary from '~/components/WorkerStatusSummary.vue'
import DataFreshnessBanner from '~/components/DataFreshnessBanner.vue'
import FirstRunChecklist from '~/components/FirstRunChecklist.vue'
import TaskIssueSummary from '~/components/TaskIssueSummary.vue'
import TaskActionActivityDrawer from '~/components/tasks/TaskActionActivityDrawer.vue'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import { Button } from '~/components/ui/button'
import { Badge } from '~/components/ui/badge'
import TimeDisplay from '~/components/TimeDisplay.vue'
import { useFilterParser } from '~/composables/useFilterParser'
import type { ParsedFilter } from '~/composables/useFilterParser'
import type { TimeRange } from '~/components/TimeRangeFilter.vue'
import { useUrlQuerySync } from '~/composables/useUrlQuerySync'
import type { UrlQueryState } from '~/composables/useUrlQuerySync'
import type { RerunPreflightResponse, TaskEvent } from '~/services/apiClient'
import { ChevronRight, RefreshCw, Check, Loader2 } from 'lucide-vue-next'
import { describeRequestError } from '~/utils/requestError'

const tasksStore = useTasksStore()
const notifications = useNotificationsStore()

function notifyFailure(title: string, error: unknown) {
  const info = describeRequestError(error)
  notifications.notify({ kind: 'error', title, message: info.summary })
}
const workersStore = useWorkersStore()
const orphanTasksStore = useOrphanTasksStore()
const failedTasksStore = useFailedTasksStore()
const configStore = useConfigStore()
const wsStore = useWebSocketStore()
const environmentStore = useEnvironmentStore()
const taskActionsStore = useTaskActionsStore()

const timeRange = computed<TimeRange>(() => ({
  start: tasksStore.filters.start_time ? new Date(tasksStore.filters.start_time) : null,
  end: tasksStore.filters.end_time ? new Date(tasksStore.filters.end_time) : null,
}))
const LOOKBACK_OPTIONS = [12, 24, 48, 72] as const

const normalizeLookback = (hours?: number | null) => {
  const candidate = Number.isFinite(hours) ? Math.round(Number(hours)) : NaN
  if (!Number.isFinite(candidate)) {
    return LOOKBACK_OPTIONS[1] // default 24h
  }
  const options = Array.from(LOOKBACK_OPTIONS)
  if (options.includes(candidate as typeof LOOKBACK_OPTIONS[number])) {
    return candidate as (typeof LOOKBACK_OPTIONS)[number]
  }
  return options.reduce((closest, option) => {
    const currentDiff = Math.abs(option - candidate)
    const bestDiff = Math.abs(closest - candidate)
    return currentDiff < bestDiff ? option : closest
  }, options[0]!)
}

const { queryStringToFilters, filtersToQueryString } = useFilterParser()

// URL query sync
const urlQuerySync = useUrlQuerySync()
const route = useRoute()
const dashboardPath = route.path

// Track if we're initializing from URL to avoid duplicate fetches
const isInitializing = ref(true)

const secondsSinceUpdate = computed(() => {
  if (!tasksStore.lastRefreshTime) return 0
  return Math.floor((Date.now() - tasksStore.lastRefreshTime.getTime()) / 1000)
})

const uniqueOrphanedTasks = computed<TaskEvent[]>(() => {
  const taskMap = new Map<string, TaskEvent>()

  const parseTime = (value?: string | null) => {
    if (!value) return 0
    const parsed = Date.parse(value)
    return Number.isNaN(parsed) ? 0 : parsed
  }

  const sorted = [...orphanTasksStore.orphanedTasks].sort((a, b) => {
    const aTime = parseTime(a.orphaned_at || a.timestamp)
    const bTime = parseTime(b.orphaned_at || b.timestamp)
    return bTime - aTime
  })

  sorted.forEach((task) => {
    if (!task.task_id) return
    if (taskMap.has(task.task_id)) return
    const hasRetries = task.retried_by && task.retried_by.length > 0
    if (task.is_orphan && !hasRetries) {
      taskMap.set(task.task_id, task)
    }
  })

  return Array.from(taskMap.values())
})

/**
 * No task has ever been recorded: the table loaded with nothing in it and no
 * filter narrowing it, and no failure is known either.
 */
const isFirstRun = computed(() => {
  const f = tasksStore.filters
  const narrowed = Boolean(f.search || f.filters || f.start_time || f.end_time)
  return Boolean(tasksStore.loadedAt) && !tasksStore.listError && !narrowed
    && (tasksStore.pagination.total ?? 0) === 0 && tasksStore.events.length === 0
    && Boolean(failedTasksStore.lastFetchedAt) && failedTasksStore.failedTasks.length === 0
    && uniqueOrphanedTasks.value.length === 0
})

const failedCardStatus = computed(() => failedTasksStore.failedTasks.length > 0 ? 'error' : 'success')
const failedSummaryVariant = computed(() => failedTasksStore.failedTasks.length > 0 ? 'error' : 'success')
const orphanCardStatus = computed(() => uniqueOrphanedTasks.value.length > 0 ? 'warning' : 'success')
const orphanSummaryVariant = computed(() => uniqueOrphanedTasks.value.length > 0 ? 'warning' : 'success')
const failedTasksLookbackHours = computed(() => failedTasksStore.lookbackHours)
const formatLookbackLabel = (hours: number) => {
  if (!Number.isFinite(hours)) return `${LOOKBACK_OPTIONS[1]}h`
  if (hours % 24 === 0 && hours >= 24) {
    return `${hours / 24}d`
  }
  return `${hours}h`
}
const failedTasksTitle = computed(() => `Failed tasks (${formatLookbackLabel(failedTasksLookbackHours.value)})`)
const failedTasksEmptyTitle = computed(() => `No failed tasks detected in the last ${formatLookbackLabel(failedTasksLookbackHours.value)}`)

const retryDialogState = ref<{ task: TaskEvent, type: 'failed' | 'orphan' } | null>(null)
const isRetryingTask = computed(() => taskActionsStore.isCreating && Boolean(retryDialogState.value))
const rerunDialogOpen = ref(false)
const rerunPreflight = ref<RerunPreflightResponse | null>(null)

const retryDialogTask = computed(() => retryDialogState.value?.task ?? null)

const retryLoadingIds = computed(() => {
  if (!retryDialogState.value || !isRetryingTask.value) {
    return []
  }
  return [retryDialogState.value.task.task_id]
})

const resolutionLoadingIds = ref<string[]>([])

const isTaskResolved = (task: TaskEvent) => {
  return Boolean((task as TaskEvent & { resolved?: boolean }).resolved)
}

function setResolutionLoading(taskId: string, isLoading: boolean) {
  if (isLoading) {
    if (!resolutionLoadingIds.value.includes(taskId)) {
      resolutionLoadingIds.value.push(taskId)
    }
  } else {
    resolutionLoadingIds.value = resolutionLoadingIds.value.filter(id => id !== taskId)
  }
}

const currentSorting = computed(() => {
  const { sort_by, sort_order } = tasksStore.paginationParams
  if (!sort_by) return []
  return [{ id: sort_by, desc: sort_order === 'desc' }]
})

const currentFilters = computed((): ParsedFilter[] => {
  const filters = tasksStore.filters

  if (filters.filters) {
    return queryStringToFilters(filters.filters)
  }

  // Otherwise return empty array (legacy filters handled by backend)
  return []
})

// Table columns
const columns = getTaskColumns()

function handleToggleLiveMode() {
  // Only the table stops following live events; the socket stays live so worker
  // status and the failed and orphaned panels keep updating.
  tasksStore.toggleLiveMode()
}

function handleLookbackChange(hours: number) {
  const normalized = normalizeLookback(hours)
  failedTasksStore.setLookbackHours(normalized)
  failedTasksStore.fetchFailedTasks({ hours: normalized }).catch(() => {
    // Recorded in failedTasksStore.fetchError and shown on the panel.
  })
}

function handleSetSorting(sorting: { id: string, desc: boolean }[]) {
  if (sorting.length > 0) {
    const sort = sorting[0]
    if (sort) {
      tasksStore.setSorting(sort.id, sort.desc ? 'desc' : 'asc')
    }
  } else {
    tasksStore.setSorting(null)
  }
}

function handleSetFilters(filters: ParsedFilter[]) {
  // Convert ParsedFilter[] to query string format
  const filterQueryString = filtersToQueryString(filters)

  tasksStore.setFilters({
    filters: filterQueryString || null,
  })
}

function handleSetTimeRange(range: TimeRange) {
  const startTime = range.start ? range.start.toISOString() : null
  const endTime = range.end ? range.end.toISOString() : null
  tasksStore.setTimeRange(startTime, endTime)
}

function openRetryDialog(task: TaskEvent, type: 'failed' | 'orphan') {
  retryDialogState.value = { task, type }
  rerunPreflight.value = null
  rerunDialogOpen.value = true
}

function handleFailedRetryAction(task: TaskEvent) {
  openRetryDialog(task, 'failed')
}

function handleOrphanRetryAction(task: TaskEvent) {
  openRetryDialog(task, 'orphan')
}

function handleRerunSubmitted() {
  retryDialogState.value = null
  rerunDialogOpen.value = false
  rerunPreflight.value = null
}

function cancelRetry() {
  retryDialogState.value = null
  rerunPreflight.value = null
}

async function preflightRetry() {
  if (!retryDialogTask.value) return
  rerunPreflight.value = await taskActionsStore.preflightRerun([retryDialogTask.value.task_id])
}

async function handleResolveAction(task: TaskEvent, source: 'failed' | 'orphan') {
  if (!task.task_id) return
  setResolutionLoading(task.task_id, true)
  try {
    const alreadyResolved = isTaskResolved(task)
    if (source === 'orphan') {
      if (alreadyResolved) {
        await orphanTasksStore.clearTaskResolution(task.task_id)
      } else {
        await orphanTasksStore.resolveTask(task.task_id)
      }
    } else {
      if (alreadyResolved) {
        await failedTasksStore.clearTaskResolution(task.task_id)
      } else {
        await failedTasksStore.resolveTask(task.task_id)
      }
    }
  } catch (error) {
    notifyFailure('Could not change the resolution state', error)
  } finally {
    setResolutionLoading(task.task_id, false)
  }
}

// Mouse glow effect
const handleMouseMove = (e: MouseEvent) => {
  const glowElements = document.querySelectorAll('.glow-border')
  glowElements.forEach((element) => {
    const rect = element.getBoundingClientRect()

    const x = e.clientX - rect.left
    const y = e.clientY - rect.top

    ;(element as HTMLElement).style.setProperty('--mouse-x', `${x}px`)
    ;(element as HTMLElement).style.setProperty('--mouse-y', `${y}px`)
  })
}

const getCurrentState = computed((): UrlQueryState => ({
  search: tasksStore.filters.search || null,
  filters: tasksStore.filters.filters || null,
  sortBy: tasksStore.paginationParams.sort_by || null,
  sortOrder: tasksStore.paginationParams.sort_order === 'desc' ? 'desc' : 'asc',
  page: tasksStore.paginationParams.page > 0 ? tasksStore.paginationParams.page : undefined,
  pageSize: tasksStore.paginationParams.limit,
  startTime: tasksStore.filters.start_time || null,
  endTime: tasksStore.filters.end_time || null,
  environment: environmentStore.activeEnvironment?.id || null,
}))

let isRestoringFromUrl = false

/** A link to a later page or a fixed time range opens with the table paused. */
function opensPausedView(state: UrlQueryState) {
  return (state.page ?? 0) > 0 || Boolean(state.startTime) || Boolean(state.endTime)
}

/**
 * Refetch the panels around the table. Each store records its own error, so
 * one failing request neither hides the others nor stops the caller.
 */
function refreshSupportingData() {
  return Promise.allSettled([
    workersStore.fetchWorkers(),
    orphanTasksStore.fetchOrphanedTasks(),
    failedTasksStore.fetchFailedTasks({ hours: failedTasksStore.lookbackHours }),
    taskActionsStore.fetchConfig(),
    taskActionsStore.fetchActions(),
  ])
}

/** Everything the dashboard shows, fetched quietly (no loading flicker). */
function refreshAll() {
  return Promise.allSettled([tasksStore.fetchRecentEvents(true), refreshSupportingData()])
}

async function applyStateFromUrl(state: UrlQueryState) {
  isRestoringFromUrl = true
  const environmentChanged = Boolean(
    state.environment && state.environment !== environmentStore.activeEnvironment?.id,
  )

  try {
    if (environmentChanged) {
      try {
        await environmentStore.activateEnvironment(state.environment!)
      } catch {
        // Unknown or inaccessible environment in the URL: keep the active one.
      }
    }

    if (opensPausedView(state)) {
      tasksStore.setLiveMode(false)
    }

    const request = tasksStore.restoreView({
      search: state.search || null,
      filters: state.filters || null,
      start_time: state.startTime || null,
      end_time: state.endTime || null,
    }, {
      page: state.page ?? 0,
      limit: state.pageSize ?? 10,
      sort_by: state.sortBy || null,
      sort_order: state.sortOrder || 'desc',
    })

    // A changed environment also makes the live stream refetch everything (onLoad below).
    void urlQuerySync.updateQueryParams(getCurrentState.value)
    return request
  } finally {
    isRestoringFromUrl = false
  }
}

watch(getCurrentState, (state) => {
  if (isInitializing.value || isRestoringFromUrl) return
  void urlQuerySync.updateQueryParams(state)
}, { deep: true, flush: 'post' })

watch(() => route.query, () => {
  if (route.path !== dashboardPath || isInitializing.value) return
  if (urlQuerySync.matchesQueryParams(getCurrentState.value)) return
  void applyStateFromUrl(urlQuerySync.parseQueryParams())
})

watch(() => configStore.taskIssueLookbackHours, (hours) => {
  const normalized = normalizeLookback(hours)
  if (normalized === failedTasksStore.lookbackHours) {
    return
  }
  failedTasksStore.setLookbackHours(normalized)
  failedTasksStore.fetchFailedTasks({ hours: normalized }).catch(() => {
    // Recorded in failedTasksStore.fetchError and shown on the panel.
  })
})

// Load, then follow: after every (re)connect, a resync from the server and an
// environment change, the live stream holds its events back until this
// refetch is done, then applies them on top. While the page is still loading
// for the first time, that first load is the refetch.
let initialLoad: Promise<unknown> | null = null
const stopLoad = wsStore.onLoad(({ reason }) => {
  if (isInitializing.value) return initialLoad
  if (reason === 'environment') {
    // Different data: show loading instead of the old environment's rows.
    return Promise.allSettled([tasksStore.fetchRecentEvents().catch(() => {}), refreshSupportingData()])
  }
  return refreshAll()
})

let orphanTasksInterval: ReturnType<typeof setInterval> | null = null
let failedTasksInterval: ReturnType<typeof setInterval> | null = null
let workerInterval: ReturnType<typeof setInterval> | null = null

onMounted(async () => {
  document.addEventListener('mousemove', handleMouseMove)

  // Polling starts first, so a backend that is down at load still gets retried.
  orphanTasksInterval = setInterval(() => {
    orphanTasksStore.fetchOrphanedTasks().catch(() => {
      // recorded in orphanTasksStore.error
    })
  }, 60_000)
  failedTasksInterval = setInterval(() => {
    failedTasksStore.fetchFailedTasks({ hours: failedTasksStore.lookbackHours }).catch(() => {
      // recorded in failedTasksStore.error
    })
  }, 60_000)
  // Worker status also arrives live, but a poll catches workers that went away
  // without an event and anything missed while the socket was down.
  workerInterval = setInterval(() => {
    workersStore.fetchWorkers().catch(() => {
      // recorded in workersStore.error
    })
  }, 30_000)

  await configStore.fetchConfig().catch(() => {
    // The lookback falls back to its default.
  })
  failedTasksStore.setLookbackHours(normalizeLookback(configStore.taskIssueLookbackHours))

  const initialState = urlQuerySync.parseQueryParams()
  const initialEnvironmentId = initialState.environment || environmentStore.activeEnvironment?.id
  initialLoad = Promise.allSettled([applyStateFromUrl(initialState), refreshSupportingData()])
  await initialLoad

  tasksStore.setLiveMode(!opensPausedView(initialState))

  isInitializing.value = false
  void urlQuerySync.updateQueryParams(getCurrentState.value)
  if (environmentStore.activeEnvironment?.id !== initialEnvironmentId) {
    await refreshAll()
  }
})

onUnmounted(() => {
  stopLoad()
  if (orphanTasksInterval) clearInterval(orphanTasksInterval)
  if (failedTasksInterval) clearInterval(failedTasksInterval)
  if (workerInterval) clearInterval(workerInterval)

  // Clean up event listeners
  document.removeEventListener('mousemove', handleMouseMove)
})
</script>
