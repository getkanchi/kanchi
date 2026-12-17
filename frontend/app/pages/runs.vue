<template>
  <div>
    <DataFreshnessBanner
      :errors="[tasksStore.listError]"
      :loaded-at="tasksStore.loadedAt"
      @retry="refreshList"
    />

    <header class="flex min-h-[52px] first:-mt-6 flex-wrap items-center justify-between gap-3">
      <h1 class="text-base font-semibold tracking-title text-fg">
        Tasks
      </h1>
      <div class="flex items-center gap-2">
        <TasksNav />
        <LiveToggle
          :is-live-mode="tasksStore.isLiveMode"
          @toggle="tasksStore.toggleLiveMode"
        />
      </div>
    </header>
    <TasksSay />

    <DataTable
      v-model:selected="openRun"
      :pinned-run="pinnedRun"
      :data="tasksStore.paginatedEvents"
      :is-live-mode="tasksStore.isLiveMode"
      :page-index="tasksStore.currentPage"
      :page-size="tasksStore.paginationParams.limit"
      :pagination="tasksStore.pagination"
      :is-loading="tasksStore.isLoading"
      :sorting="currentSorting"
      :search-query="tasksStore.filters.search || ''"
      :filters="currentFilters"
      :time-range="timeRange"
      @toggle-live-mode="tasksStore.toggleLiveMode"
      @set-page-index="tasksStore.setPage"
      @set-page-size="tasksStore.setPageSize"
      @set-sorting="handleSetSorting"
      @set-search-query="tasksStore.setSearchQuery"
      @set-filters="handleSetFilters"
      @set-time-range="handleSetTimeRange"
    />

    <TaskActionActivityDrawer />
  </div>
</template>

<script setup lang="ts">
/**
 * Every run as it happens: the live task list, which was the dashboard on main. Its state
 * lives in the URL with the same parameters as before (search, filters, sortBy, sortOrder,
 * page, pageSize, startTime, endTime, environment), plus `task` for the run open in the panel;
 * old dashboard links with them forward here (middleware/task-list-links.ts).
 */
import { ref, computed, watch, onMounted, onUnmounted } from 'vue'
import DataTable from '~/components/data-table.vue'
import DataFreshnessBanner from '~/components/DataFreshnessBanner.vue'
import TaskActionActivityDrawer from '~/components/tasks/TaskActionActivityDrawer.vue'
import TasksNav from '~/components/tasks/TasksNav.vue'
import TasksSay from '~/components/tasks/TasksSay.vue'
import LiveToggle from '~/components/tasks/LiveToggle.vue'
import { useFilterParser } from '~/composables/useFilterParser'
import type { ParsedFilter } from '~/composables/useFilterParser'
import type { TimeRange } from '~/components/TimeRangeFilter.vue'
import { useUrlQuerySync } from '~/composables/useUrlQuerySync'
import { compareEvents } from '~/utils/eventOrder'
import type { UrlQueryState } from '~/composables/useUrlQuerySync'
import type { TaskEvent } from '~/services/apiClient'
import { DEFAULT_PAGE_SIZE } from '~/stores/tasks'

const tasksStore = useTasksStore()
const wsStore = useWebSocketStore()
const environmentStore = useEnvironmentStore()
const taskActionsStore = useTaskActionsStore()
const { queryStringToFilters, filtersToQueryString } = useFilterParser()
const urlQuerySync = useUrlQuerySync()
const route = useRoute()
const listPath = route.path

/** The run open in the panel, and that run when it is not on the current page. */
const openRun = ref<string | null>(null)
const pinnedRun = ref<TaskEvent | null>(null)

/** A link to a run that is not on the page still opens it: fetch its latest state. */
async function pinOpenRun() {
  const id = openRun.value
  if (!id || tasksStore.paginatedEvents.some(row => row.task_id === id) || pinnedRun.value?.task_id === id) return
  try {
    const events = await tasksStore.getTaskEvents(id)
    const latest = events?.length ? [...events].sort((a, b) => compareEvents(b, a))[0] : null
    if (openRun.value === id) pinnedRun.value = latest ?? null
  } catch {
    // An unknown run: the panel stays closed.
  }
}

// Track if we're initializing from URL to avoid duplicate fetches
const isInitializing = ref(true)
let isRestoringFromUrl = false

const timeRange = computed<TimeRange>(() => ({
  start: tasksStore.filters.start_time ? new Date(tasksStore.filters.start_time) : null,
  end: tasksStore.filters.end_time ? new Date(tasksStore.filters.end_time) : null,
}))

const currentSorting = computed(() => {
  const { sort_by, sort_order } = tasksStore.paginationParams
  if (!sort_by) return []
  return [{ id: sort_by, desc: sort_order === 'desc' }]
})

const currentFilters = computed((): ParsedFilter[] => {
  const filters = tasksStore.filters
  return filters.filters ? queryStringToFilters(filters.filters) : []
})

function handleSetSorting(sorting: { id: string, desc: boolean }[]) {
  const sort = sorting[0]
  if (sort) tasksStore.setSorting(sort.id, sort.desc ? 'desc' : 'asc')
  else tasksStore.setSorting(null)
}

function handleSetFilters(filters: ParsedFilter[]) {
  tasksStore.setFilters({ filters: filtersToQueryString(filters) || null })
}

function handleSetTimeRange(range: TimeRange) {
  tasksStore.setTimeRange(range.start ? range.start.toISOString() : null, range.end ? range.end.toISOString() : null)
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
  task: openRun.value,
}))

/** A link to a later page or a fixed time range opens with the table paused. */
function opensPausedView(state: UrlQueryState) {
  return (state.page ?? 0) > 0 || Boolean(state.startTime) || Boolean(state.endTime)
}

/** The list and the bulk actions' state, fetched quietly (no loading flicker). */
function refreshList() {
  return Promise.allSettled([
    tasksStore.fetchRecentEvents(true),
    taskActionsStore.fetchConfig(),
    taskActionsStore.fetchActions(),
  ])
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
    openRun.value = state.task || null

    const request = tasksStore.restoreView({
      search: state.search || null,
      filters: state.filters || null,
      start_time: state.startTime || null,
      end_time: state.endTime || null,
    }, {
      page: state.page ?? 0,
      limit: state.pageSize ?? DEFAULT_PAGE_SIZE,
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

watch(openRun, () => {
  if (!isInitializing.value) void pinOpenRun()
})

watch(() => route.query, () => {
  if (route.path !== listPath || isInitializing.value) return
  if (urlQuerySync.matchesQueryParams(getCurrentState.value)) return
  void applyStateFromUrl(urlQuerySync.parseQueryParams())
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
    return tasksStore.fetchRecentEvents().catch(() => {})
  }
  return refreshList()
})

onMounted(async () => {
  const initialState = urlQuerySync.parseQueryParams()
  const initialEnvironmentId = initialState.environment || environmentStore.activeEnvironment?.id
  initialLoad = Promise.allSettled([
    applyStateFromUrl(initialState),
    taskActionsStore.fetchConfig(),
    taskActionsStore.fetchActions(),
  ])
  await initialLoad
  void pinOpenRun()

  tasksStore.setLiveMode(!opensPausedView(initialState))

  isInitializing.value = false
  void urlQuerySync.updateQueryParams(getCurrentState.value)
  if (environmentStore.activeEnvironment?.id !== initialEnvironmentId) {
    await refreshList()
  }
})

onUnmounted(() => {
  stopLoad()
})
</script>
