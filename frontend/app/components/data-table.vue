<script setup lang="ts">
/**
 * The live task list: one 40 px row per run, newest first, with the run's panel beside it.
 *
 * Live updates without movement (design rule 21): a run on the page changes in place; while
 * the pointer or the focus is in the rows, or the list's top is scrolled out of view, new runs
 * wait above it ("N new tasks") and come in once that is over, fading in. Nothing spins.
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import { ChevronLeft, ChevronRight, ChevronsLeft, ChevronsRight, ArrowDown, ArrowUp, Pause, Play, RefreshCw } from 'lucide-vue-next'
import { formatClock } from '~/composables/useDateTimeFormatters'
import { useStillList } from '~/composables/useStillList'
import { useFilterParser, type ParsedFilter } from '~/composables/useFilterParser'
import type { TimeRange } from '~/components/TimeRangeFilter.vue'
import type { BulkTaskAction } from '~/components/common/BulkActionCombobox.vue'
import type { RerunPreflightResponse, TaskEvent } from '~/services/apiClient'
import { Button } from '~/components/ui/button'
import { Checkbox } from '~/components/ui/checkbox'
import { Sheet, SheetContent, SheetTitle } from '~/components/ui/sheet'
import { Select } from '~/components/common'
import SearchInput from '~/components/SearchInput.vue'
import TimeRangeFilter from '~/components/TimeRangeFilter.vue'
import TaskStatus from '~/components/TaskStatus.vue'
import RunDetail from '~/components/tasks/RunDetail.vue'
import TaskActionSelectionBar from '~/components/tasks/TaskActionSelectionBar.vue'
import TaskActionActivityButton from '~/components/tasks/TaskActionActivityButton.vue'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import { formatRowTime, formatRuntime, splitTaskName } from '~/utils/taskFormat'

interface Pagination { total?: number, total_pages?: number }

const props = defineProps<{
  data: TaskEvent[]
  isLiveMode: boolean
  pageIndex: number
  pageSize: number
  pagination?: Pagination
  isLoading?: boolean
  sorting?: { id: string, desc: boolean }[]
  searchQuery?: string
  filters?: ParsedFilter[]
  timeRange?: TimeRange
}>()

const emit = defineEmits<{
  toggleLiveMode: []
  setPageIndex: [index: number]
  setPageSize: [size: number]
  setSorting: [sorting: { id: string, desc: boolean }[]]
  setSearchQuery: [query: string]
  setFilters: [filters: ParsedFilter[]]
  setTimeRange: [range: TimeRange]
}>()

const tasksStore = useTasksStore()
const wsStore = useWebSocketStore()
const taskActionsStore = useTaskActionsStore()
const { filtersToQueryString } = useFilterParser()

/* ---------- search ---------- */

const searchInput = ref(props.searchQuery || '')
let searchTimeout: ReturnType<typeof setTimeout> | null = null
watch(() => props.searchQuery, (value) => {
  if (searchTimeout) clearTimeout(searchTimeout)
  searchInput.value = value || ''
})
const handleSearch = (value: string) => {
  searchInput.value = value
  if (searchTimeout) clearTimeout(searchTimeout)
  searchTimeout = setTimeout(() => emit('setSearchQuery', value), 300)
}

/* ---------- status filter: a shortcut for the state filter in the search field ---------- */

const STATUS_FILTERS = [
  { key: 'all', label: 'All', states: [] as string[] },
  { key: 'failed', label: 'Failed', states: ['FAILED', 'ORPHANED'] },
  { key: 'retry', label: 'Retry', states: ['RETRY'] },
  { key: 'running', label: 'Running', states: ['RUNNING'] },
  { key: 'success', label: 'Success', states: ['SUCCESS'] },
] as const

const stateFilter = computed(() => (props.filters || []).filter(f => f.field === 'state'))
const activeStatus = computed(() => {
  const state = stateFilter.value
  if (state.length === 0) return 'all'
  if (state.length > 1 || !['is', 'in'].includes(state[0]!.operator)) return null
  const values = [...state[0]!.values].map(v => v.toUpperCase()).sort().join(',')
  return STATUS_FILTERS.find(s => [...s.states].sort().join(',') === values)?.key ?? null
})
function setStatus(key: typeof STATUS_FILTERS[number]['key']) {
  const others = (props.filters || []).filter(f => f.field !== 'state')
  const option = STATUS_FILTERS.find(s => s.key === key)!
  if (!option.states.length) {
    emit('setFilters', others)
    return
  }
  const values = [...option.states]
  const operator = values.length > 1 ? 'in' : 'is'
  const filter: ParsedFilter = { field: 'state', operator, values, raw: '' }
  filter.raw = filtersToQueryString([filter])
  emit('setFilters', [...others, filter])
}

/* ---------- states ---------- */

/** loading: nothing loaded yet; error: the first load failed; ready: data (possibly stale) is shown. */
const tableState = computed<'loading' | 'error' | 'ready'>(() => {
  if (tasksStore.loadedAt) return 'ready'
  return tasksStore.listError ? 'error' : 'loading'
})
const hasNarrowingFilters = computed(() =>
  Boolean(props.searchQuery) || (props.filters?.length ?? 0) > 0
  || Boolean(props.timeRange?.start) || Boolean(props.timeRange?.end))

/** live: following events; interrupted: wants to follow but the socket is down; off: paused by the user. */
const liveState = computed(() => {
  if (!props.isLiveMode) return 'off'
  return wsStore.isConnected ? 'live' : 'interrupted'
})
const liveTitle = computed(() => ({
  live: 'The list follows new events. Pause it to read without new rows coming in.',
  interrupted: 'The live connection is down; reconnecting. Rows may be out of date. Click to pause the list.',
  off: 'The list is paused. Resume to follow new events from the newest page.',
})[liveState.value])

/* ---------- the rows keep still while someone reads them ---------- */

const listEl = ref<HTMLElement | null>(null)
const headEl = ref<HTMLElement | null>(null)
const pointerIn = ref(false)
const focusIn = ref(false)
const scrolledPast = ref(false)
const held = computed(() => pointerIn.value || focusIn.value || scrolledPast.value)

const still = useStillList(() => props.data, row => row.task_id, held)
const rows = still.rows

// The user's own changes (page, size, sort, filters, search, time range) are taken at once.
watch(
  () => [props.pageIndex, props.pageSize, props.sorting, props.filters, props.searchQuery, props.timeRange],
  () => still.reset(),
  { deep: true },
)

let scroller: HTMLElement | null = null
function onScroll() {
  if (!scroller || !headEl.value) return
  scrolledPast.value = headEl.value.getBoundingClientRect().top < scroller.getBoundingClientRect().top - 1
}
onMounted(() => {
  scroller = listEl.value?.closest('main') ?? null
  scroller?.addEventListener('scroll', onScroll, { passive: true })
})
onUnmounted(() => {
  scroller?.removeEventListener('scroll', onScroll)
  if (searchTimeout) clearTimeout(searchTimeout)
})

function onFocusOut(event: FocusEvent) {
  focusIn.value = Boolean(listEl.value && event.relatedTarget instanceof Node && listEl.value.contains(event.relatedTarget))
}

function showWaiting() {
  still.release()
  headEl.value?.scrollIntoView({ block: 'nearest' })
}

/* ---------- size: columns give way on narrow screens ---------- */

const rootEl = ref<HTMLElement | null>(null)
const width = ref(1200)
useResizeObserver(rootEl, (entries) => {
  width.value = entries[0]?.contentRect.width ?? width.value
})
/** The run panel sits beside the list from this width; below it, it slides over the page. */
const SPLIT_FROM = 1040
const split = computed(() => width.value >= SPLIT_FROM)
const listWidth = computed(() => (split.value && selected.value ? width.value - 452 : width.value))
const showWorker = computed(() => listWidth.value >= 720)
const showRuntime = computed(() => listWidth.value >= 520)
const iconOnly = computed(() => listWidth.value < 520)

/* ---------- sorting ---------- */

const sortState = computed(() => props.sorting?.[0] ?? null)
function sortBy(id: string) {
  const current = sortState.value
  const firstDesc = id === 'timestamp' || id === 'runtime'
  const desc = current?.id === id ? !current.desc : firstDesc
  emit('setSorting', [{ id, desc }])
}
const sortIcon = (id: string) => (sortState.value?.id === id ? (sortState.value.desc ? ArrowDown : ArrowUp) : null)
const ariaSort = (id: string) => (sortState.value?.id === id ? (sortState.value.desc ? 'descending' : 'ascending') : undefined)

/* ---------- the run panel ---------- */

const selectedId = ref<string | null>(null)
const selected = computed(() => {
  if (!selectedId.value) return null
  return rows.value.find(row => row.task_id === selectedId.value)
    ?? props.data.find(row => row.task_id === selectedId.value)
    ?? null
})
const sheetOpen = computed({
  get: () => !split.value && Boolean(selected.value),
  set: (open) => {
    if (!open) selectedId.value = null
  },
})
function select(row: TaskEvent) {
  selectedId.value = selectedId.value === row.task_id ? null : row.task_id
}
function onRowKeydown(event: KeyboardEvent, row: TaskEvent, index: number) {
  if (event.key === 'Enter' || event.key === ' ') {
    if (event.target !== event.currentTarget) return
    event.preventDefault()
    select(row)
    return
  }
  if (event.key === 'Escape' && selectedId.value) {
    selectedId.value = null
    return
  }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
  event.preventDefault()
  const next = rows.value[index + (event.key === 'ArrowDown' ? 1 : -1)]
  if (!next) return
  if (selectedId.value) selectedId.value = next.task_id
  const el = listEl.value?.querySelector<HTMLElement>(`[data-row="${CSS.escape(next.task_id)}"]`)
  el?.focus()
  el?.scrollIntoView({ block: 'nearest' })
}

/* ---------- selection and bulk actions ---------- */

const selectedTaskIds = ref(new Set<string>())
const bulkAction = ref<BulkTaskAction>('rerun')
const rerunDialogOpen = ref(false)
const rerunPreflight = ref<RerunPreflightResponse | null>(null)
const singleRerunTask = ref<TaskEvent | null>(null)
const singleRerunOpen = ref(false)
const singleRerunPreflight = ref<RerunPreflightResponse | null>(null)

const visibleTaskIds = computed(() => rows.value.map(row => row.task_id).filter(Boolean))
const selectedCount = computed(() => selectedTaskIds.value.size)
const selectedTasks = computed(() => props.data.filter(task => selectedTaskIds.value.has(task.task_id)))
const headerChecked = computed(() => {
  if (visibleTaskIds.value.length === 0) return false
  const n = visibleTaskIds.value.filter(id => selectedTaskIds.value.has(id)).length
  if (n === 0) return false
  return n === visibleTaskIds.value.length ? true : 'indeterminate'
})
const clearSelection = () => {
  selectedTaskIds.value = new Set()
}
const setTaskSelected = (taskId: string | undefined, checked: boolean | 'indeterminate') => {
  if (!taskId) return
  const next = new Set(selectedTaskIds.value)
  if (checked === true) {
    if (next.size >= taskActionsStore.maxSelectionSize && !next.has(taskId)) return
    next.add(taskId)
  } else {
    next.delete(taskId)
  }
  selectedTaskIds.value = next
}
const toggleVisibleSelection = (checked: boolean | 'indeterminate') => {
  const next = new Set(selectedTaskIds.value)
  if (checked === true) {
    for (const taskId of visibleTaskIds.value) {
      if (next.size >= taskActionsStore.maxSelectionSize && !next.has(taskId)) break
      next.add(taskId)
    }
  } else {
    visibleTaskIds.value.forEach(taskId => next.delete(taskId))
  }
  selectedTaskIds.value = next
}
const executeBulkAction = async () => {
  if (selectedTaskIds.value.size === 0) return
  if (bulkAction.value === 'rerun') {
    rerunDialogOpen.value = true
    return
  }
  await taskActionsStore.createAction(bulkAction.value, Array.from(selectedTaskIds.value))
  clearSelection()
}
const preflightSelectedRerun = async () => {
  rerunPreflight.value = await taskActionsStore.preflightRerun(Array.from(selectedTaskIds.value))
}
const handleSelectedRerunSubmitted = () => {
  rerunDialogOpen.value = false
  rerunPreflight.value = null
  clearSelection()
}
const openSingleRerun = (task: TaskEvent) => {
  singleRerunTask.value = task
  singleRerunPreflight.value = null
  singleRerunOpen.value = true
}
const preflightSingleRerun = async () => {
  if (!singleRerunTask.value) return
  singleRerunPreflight.value = await taskActionsStore.preflightRerun([singleRerunTask.value.task_id])
}
const handleSingleRerunSubmitted = () => {
  singleRerunOpen.value = false
  singleRerunPreflight.value = null
  singleRerunTask.value = null
}

/* ---------- pages ---------- */

const total = computed(() => props.pagination?.total || 0)
const totalPages = computed(() => props.pagination?.total_pages || 1)
const firstShown = computed(() => props.pageIndex * props.pageSize + 1)
const lastShown = computed(() => Math.min((props.pageIndex + 1) * props.pageSize, total.value))
const nf = (n: number) => n.toLocaleString('en-US')
</script>

<template>
  <div
    ref="rootEl"
    class="min-w-0"
    data-testid="task-table"
  >
    <!-- Filters -->
    <div class="flex flex-wrap items-center gap-2 pb-3">
      <SearchInput
        :model-value="searchInput"
        :filters="filters || []"
        class="min-w-[200px] flex-[1_1_320px]"
        @update:model-value="handleSearch"
        @update:filters="emit('setFilters', $event)"
      />
      <div
        class="-m-0.5 flex gap-1 overflow-x-auto p-0.5 [scrollbar-width:none]"
        role="group"
        aria-label="Status"
      >
        <Button
          v-for="option in STATUS_FILTERS"
          :key="option.key"
          variant="ghost"
          :class="activeStatus === option.key ? 'bg-selected text-fg' : ''"
          :aria-pressed="activeStatus === option.key"
          @click="setStatus(option.key)"
        >
          {{ option.label }}
        </Button>
      </div>
      <TimeRangeFilter
        :model-value="timeRange || { start: null, end: null }"
        :disabled="isLiveMode"
        @update:model-value="emit('setTimeRange', $event)"
        @disable-live-mode="emit('toggleLiveMode')"
      />
      <div class="ml-auto flex shrink-0 items-center gap-1">
        <Button
          v-if="tasksStore.pendingNewCount > 0"
          variant="default"
          data-testid="pending-new-tasks"
          @click="tasksStore.fetchRecentEvents()"
        >
          <RefreshCw />
          {{ tasksStore.pendingNewCount }} new, refresh
        </Button>
        <TaskActionActivityButton />
        <!-- The list follows events only while the socket is really open. -->
        <Button
          variant="ghost"
          data-testid="live-toggle"
          :data-state="liveState"
          :title="liveTitle"
          :class="liveState === 'interrupted' ? 'text-fg' : ''"
          @click="emit('toggleLiveMode')"
        >
          <template v-if="liveState === 'live'">
            <Pause />
            Pause
          </template>
          <template v-else-if="liveState === 'interrupted'">
            Live paused: reconnecting
          </template>
          <template v-else>
            <Play />
            Resume
          </template>
        </Button>
      </div>
    </div>

    <TaskActionSelectionBar
      v-model:action="bulkAction"
      :selected-count="selectedCount"
      :max-selection-size="taskActionsStore.maxSelectionSize"
      :is-loading="taskActionsStore.isCreating || taskActionsStore.isPreflighting"
      @execute="executeBulkAction"
      @clear="clearSelection"
    />

    <div
      class="grid items-start border-t border-line-subtle"
      :class="split && selected ? 'grid-cols-[minmax(0,1fr)_452px]' : 'grid-cols-[minmax(0,1fr)]'"
    >
      <div
        ref="listEl"
        class="relative min-w-0"
      >
        <table class="w-full table-fixed border-collapse text-sm">
          <colgroup>
            <col class="w-9">
            <col :class="iconOnly ? 'w-8' : 'w-[112px]'">
            <col>
            <col
              v-if="showRuntime"
              class="w-[96px]"
            >
            <col
              v-if="showWorker"
              class="w-[200px]"
            >
            <col class="w-[84px]">
          </colgroup>
          <thead ref="headEl">
            <tr class="h-row-header border-b border-line-subtle text-left text-xs text-fg-subtle">
              <th class="pl-2.5 font-normal">
                <Checkbox
                  :checked="headerChecked"
                  aria-label="Select visible tasks"
                  @update:checked="toggleVisibleSelection"
                />
              </th>
              <th
                v-for="col in [
                  { id: 'event_type', label: 'Status', show: true },
                  { id: 'task_name', label: 'Task', show: true },
                  { id: 'runtime', label: 'Runtime', show: showRuntime, end: true },
                  { id: 'hostname', label: 'Worker', show: showWorker },
                  { id: 'timestamp', label: 'Time', show: true, end: true },
                ].filter(c => c.show)"
                :key="col.id"
                class="px-2 font-normal"
                :class="col.end ? 'text-right' : ''"
                :aria-sort="ariaSort(col.id)"
              >
                <button
                  type="button"
                  class="inline-flex h-control-xs items-center gap-1 rounded-md hover:text-fg-muted"
                  :class="[col.end ? 'flex-row-reverse' : '', iconOnly && col.id === 'event_type' ? 'sr-only' : '']"
                  @click="sortBy(col.id)"
                >
                  {{ col.label }}
                  <component
                    :is="sortIcon(col.id)"
                    v-if="sortIcon(col.id)"
                    class="size-3.5"
                  />
                </button>
              </th>
            </tr>
          </thead>
          <tbody
            @mouseenter="pointerIn = true"
            @mouseleave="pointerIn = false"
            @focusin="focusIn = true"
            @focusout="onFocusOut"
          >
            <template v-if="rows.length">
              <tr
                v-for="(row, index) in rows"
                :key="row.task_id"
                :data-row="row.task_id"
                tabindex="0"
                :aria-selected="selectedId === row.task_id"
                class="group h-row cursor-pointer outline-none transition-colors duration-fast hover:bg-hover focus-visible:bg-hover focus-visible:shadow-[inset_0_0_0_2px_var(--focus-color)]"
                :class="[
                  selectedId === row.task_id ? 'bg-selected hover:bg-selected' : '',
                  still.fresh.value.has(row.task_id) ? 'task-row-in' : '',
                ]"
                @click="select(row)"
                @keydown="onRowKeydown($event, row, index)"
              >
                <td
                  class="relative pl-2.5"
                  @click.stop
                >
                  <span
                    v-if="selectedId === row.task_id"
                    class="absolute bottom-2 left-0 top-2 w-0.5 rounded-r-xs bg-fg"
                    aria-hidden="true"
                  />
                  <Checkbox
                    :checked="selectedTaskIds.has(row.task_id)"
                    :aria-label="`Select task ${row.task_id}`"
                    @update:checked="setTaskSelected(row.task_id, $event)"
                  />
                </td>
                <td class="px-2">
                  <TaskStatus
                    :status="row.event_type"
                    :orphaned="row.is_orphan"
                    :icon-only="iconOnly"
                  />
                </td>
                <td
                  class="truncate px-2"
                  :title="row.task_name"
                  :aria-label="row.task_name"
                >
                  <span class="font-medium text-fg">{{ splitTaskName(row.task_name).short }}</span>
                  <span
                    v-if="splitTaskName(row.task_name).app"
                    class="ml-1.5 text-fg-subtle"
                  >{{ splitTaskName(row.task_name).app }}</span>
                  <span
                    v-if="row.is_rerun"
                    class="ml-1.5 text-fg-subtle"
                  >rerun</span>
                  <span
                    v-else-if="row.is_retry"
                    class="ml-1.5 text-fg-subtle"
                  >retry</span>
                </td>
                <td
                  v-if="showRuntime"
                  class="px-2 text-right tabular-nums text-fg-muted"
                >
                  {{ formatRuntime(row.runtime) }}
                </td>
                <td
                  v-if="showWorker"
                  class="truncate px-2 text-fg-muted"
                  :title="row.hostname || undefined"
                >
                  {{ row.hostname || '' }}
                </td>
                <td
                  class="px-2 pr-3 text-right tabular-nums text-fg-subtle"
                  :title="new Date(row.timestamp).toLocaleString()"
                >
                  {{ formatRowTime(row.timestamp) }}
                </td>
              </tr>
            </template>
            <tr v-else-if="tableState === 'loading'">
              <td
                colspan="6"
                class="h-24 px-3 text-center text-fg-muted"
              >
                <span role="status">Loading tasks…</span>
              </td>
            </tr>
            <tr v-else-if="tableState === 'error'">
              <td
                colspan="6"
                class="px-3 py-10 text-center"
              >
                <div
                  role="alert"
                  class="flex flex-col items-center gap-2"
                >
                  <p class="font-medium text-fg">
                    Could not load tasks
                  </p>
                  <p class="text-fg-muted">
                    {{ tasksStore.listError?.summary }}
                  </p>
                  <Button
                    size="sm"
                    @click="tasksStore.fetchRecentEvents()"
                  >
                    Try again
                  </Button>
                </div>
              </td>
            </tr>
            <tr v-else>
              <td
                colspan="6"
                class="px-3 py-14 text-center text-fg-muted"
              >
                {{ hasNarrowingFilters ? 'No tasks match these filters.' : 'No task events recorded yet.' }}
              </td>
            </tr>
          </tbody>
        </table>

        <!-- New runs that wait while the list keeps still. -->
        <Transition
          enter-from-class="-translate-y-3 opacity-0"
          leave-to-class="-translate-y-3 opacity-0"
        >
          <button
            v-if="still.waiting.value > 0"
            type="button"
            class="absolute left-1/2 top-[42px] z-float h-control-md -translate-x-1/2 rounded-full bg-solid px-3.5 font-medium text-on-solid shadow-overlay transition-[opacity,transform] duration-base ease-out"
            data-testid="waiting-new-tasks"
            @click="showWaiting"
          >
            {{ still.waiting.value }} new {{ still.waiting.value === 1 ? 'task' : 'tasks' }}
          </button>
        </Transition>

        <!-- Pages -->
        <div class="flex flex-wrap items-center justify-between gap-3 border-t border-line-subtle px-3 py-2.5 text-xs text-fg-subtle">
          <div class="flex flex-wrap items-center gap-x-3">
            <span v-if="isLoading && !rows.length">Loading…</span>
            <span
              v-else-if="total > 0"
              class="tabular-nums"
            >{{ nf(firstShown) }}–{{ nf(lastShown) }} of {{ nf(total) }}</span>
            <span
              v-if="tasksStore.loadedAt"
              :class="tasksStore.listError ? 'text-fg' : ''"
              data-testid="table-freshness"
            >
              <template v-if="tasksStore.listError">
                Could not refresh: {{ tasksStore.listError.summary }} Showing data from {{ formatClock(tasksStore.loadedAt) }}.
              </template>
              <template v-else>
                Updated {{ formatClock(tasksStore.loadedAt) }}
              </template>
            </span>
          </div>
          <div class="flex items-center gap-1">
            <Select
              :model-value="pageSize"
              size="sm"
              aria-label="Rows per page"
              @update:model-value="(val) => emit('setPageSize', parseInt(String(val)))"
            >
              <option
                v-for="n in [5, 10, 20, 50, 100]"
                :key="n"
                :value="n"
              >
                {{ n }} per page
              </option>
            </Select>
            <Button
              variant="ghost"
              size="icon"
              aria-label="First page"
              :disabled="!tasksStore.hasPrevPage"
              @click="emit('setPageIndex', 0)"
            >
              <ChevronsLeft />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Previous page"
              :disabled="!tasksStore.hasPrevPage"
              @click="emit('setPageIndex', pageIndex - 1)"
            >
              <ChevronLeft />
            </Button>
            <span class="px-1 tabular-nums">Page {{ pageIndex + 1 }} of {{ totalPages }}</span>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Next page"
              :disabled="!tasksStore.hasNextPage"
              @click="emit('setPageIndex', pageIndex + 1)"
            >
              <ChevronRight />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Last page"
              :disabled="!tasksStore.hasNextPage"
              @click="emit('setPageIndex', totalPages - 1)"
            >
              <ChevronsRight />
            </Button>
          </div>
        </div>
      </div>

      <!-- The run, beside the list on wide screens. -->
      <aside
        v-if="split && selected"
        class="sticky top-0 h-[calc(100dvh-16px)] min-w-0 self-start overflow-hidden border-l border-line-subtle"
        aria-label="Task detail"
      >
        <RunDetail
          :task="selected"
          @close="selectedId = null"
          @rerun="openSingleRerun"
          @open="id => selectedId = id"
        />
      </aside>
    </div>
  </div>

  <!-- On narrower screens the run slides over the page. -->
  <Sheet v-model:open="sheetOpen">
    <SheetContent class="flex w-full max-w-[452px] flex-col overflow-hidden p-0 [&>button.absolute]:hidden">
      <SheetTitle class="sr-only">
        Task run
      </SheetTitle>
      <RunDetail
        v-if="selected"
        :task="selected"
        @close="selectedId = null"
        @rerun="openSingleRerun"
        @open="id => selectedId = id"
      />
    </SheetContent>
  </Sheet>

  <RerunReviewDrawer
    v-model:open="singleRerunOpen"
    :task-ids="singleRerunTask ? [singleRerunTask.task_id] : []"
    :tasks="singleRerunTask ? [singleRerunTask] : []"
    :preflight="singleRerunPreflight"
    :is-loading="taskActionsStore.isCreating"
    :is-preflighting="taskActionsStore.isPreflighting"
    @preflight="preflightSingleRerun"
    @submitted="handleSingleRerunSubmitted"
    @cancel="singleRerunPreflight = null"
  />

  <RerunReviewDrawer
    v-model:open="rerunDialogOpen"
    :task-ids="Array.from(selectedTaskIds)"
    :tasks="selectedTasks"
    :preflight="rerunPreflight"
    :is-loading="taskActionsStore.isCreating"
    :is-preflighting="taskActionsStore.isPreflighting"
    @preflight="preflightSelectedRerun"
    @submitted="handleSelectedRerunSubmitted"
    @cancel="rerunPreflight = null"
  />
</template>

<style scoped>
/* A run that arrives while nobody holds the list grows in from nothing and fades in. */
.task-row-in {
  animation: task-row-in var(--duration-enter) var(--ease-out);
}

@keyframes task-row-in {
  from {
    opacity: 0;
  }
  40% {
    opacity: 0;
  }
}
</style>
