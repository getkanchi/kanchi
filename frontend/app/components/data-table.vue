<script setup lang="ts" generic="TData, TValue">
import { formatClock } from '~/composables/useDateTimeFormatters'
import type { ColumnDef } from '@tanstack/vue-table'
import { computed, ref } from 'vue'
import {
  FlexRender,
  getCoreRowModel,
  getExpandedRowModel,
  useVueTable,
} from '@tanstack/vue-table'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { Button } from '@/components/ui/button'
import { ChevronRight, ChevronLeft, ChevronsLeft, ChevronsRight, ArrowUpDown, ArrowUp, ArrowDown, RefreshCw } from 'lucide-vue-next'

import { Badge } from '~/components/ui/badge'
import StatusDot from '~/components/StatusDot.vue'
import SearchInput from '~/components/SearchInput.vue'
import TimeRangeFilter from '~/components/TimeRangeFilter.vue'
import RetryChain from '~/components/RetryChain.vue'
import IconButton from '~/components/common/IconButton.vue'
import { Select } from '~/components/common'
import { Checkbox } from '~/components/ui/checkbox'
import type { ParsedFilter } from '~/composables/useFilterParser'
import type { TimeRange } from '~/components/TimeRangeFilter.vue'
import TaskDetailsSection from '~/components/common/TaskDetailsSection.vue'
import TaskProgressSteps from '~/components/tasks/TaskProgressSteps.vue'
import TaskActionSelectionBar from '~/components/tasks/TaskActionSelectionBar.vue'
import TaskActionActivityButton from '~/components/tasks/TaskActionActivityButton.vue'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import type { BulkTaskAction } from '~/components/common/BulkActionCombobox.vue'
import type { RerunPreflightResponse } from '~/services/apiClient'

const props = defineProps<{
  columns: ColumnDef<TData, TValue>[]
  data: TData[]
  isLiveMode: boolean
  secondsSinceUpdate?: number
  pageIndex: number
  pageSize: number
  pagination?: any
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

const expandedRows = ref(new Set<string>())
const searchInput = ref(props.searchQuery || '')
let searchTimeout: ReturnType<typeof setTimeout> | null = null

watch(() => props.searchQuery, (value) => {
  if (searchTimeout) clearTimeout(searchTimeout)
  searchInput.value = value || ''
})

onUnmounted(() => {
  if (searchTimeout) clearTimeout(searchTimeout)
})

// Use task action store for manual rerun functionality
const tasksStore = useTasksStore()
const wsStore = useWebSocketStore()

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
  live: 'Following new events. Click to pause the table.',
  interrupted: 'The live connection is down; reconnecting. Rows may be out of date. Click to pause the table.',
  off: 'The table is paused. Click to follow new events.',
})[liveState.value])
const taskActionsStore = useTaskActionsStore()
const currentRetryTaskId = ref<string | null>(null)
const singleRerunDialogOpen = ref(false)
const singleRerunPreflight = ref<RerunPreflightResponse | null>(null)
const selectedTaskIds = ref(new Set<string>())
const bulkAction = ref<BulkTaskAction>('rerun')
const rerunDialogOpen = ref(false)
const rerunPreflight = ref<RerunPreflightResponse | null>(null)

const handleSearch = (value: string) => {
  searchInput.value = value
  if (searchTimeout) {
    clearTimeout(searchTimeout)
  }
  searchTimeout = setTimeout(() => {
    emit('setSearchQuery', value)
  }, 300)
}

const table = useVueTable({
  get data() { return props.data },
  get columns() { return props.columns },
  getRowId: (row: any) => row?.task_id ?? row?.id,
  getCoreRowModel: getCoreRowModel(),
  getExpandedRowModel: getExpandedRowModel(),
  state: {
    get sorting() {
      return props.sorting || []
    },
  },
  onSortingChange: (updater) => {
    const newSorting = typeof updater === 'function'
      ? updater(props.sorting || [])
      : updater
    emit('setSorting', newSorting)
  },
  manualSorting: true,
})

const visibleTaskIds = computed(() =>
  table.getRowModel().rows
    .map(row => (row.original as any)?.task_id)
    .filter(Boolean),
)

const selectedCount = computed(() => selectedTaskIds.value.size)

const selectedTasks = computed(() => {
  const selected = selectedTaskIds.value
  const rows = props.data as any[]
  return rows.filter(task => selected.has(task.task_id))
})

const currentRerunTask = computed(() => {
  if (!currentRetryTaskId.value) return null
  return (props.data as any[]).find(task => task.task_id === currentRetryTaskId.value) || null
})

const headerChecked = computed(() => {
  if (visibleTaskIds.value.length === 0) return false
  const selectedVisible = visibleTaskIds.value.filter(id => selectedTaskIds.value.has(id)).length
  if (selectedVisible === 0) return false
  if (selectedVisible === visibleTaskIds.value.length) return true
  return 'indeterminate'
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

const toggleRowExpansion = (taskId: string | undefined) => {
  if (!taskId) return
  if (expandedRows.value.has(taskId)) {
    expandedRows.value.delete(taskId)
  } else {
    expandedRows.value.add(taskId)
    // Fetch progress/steps snapshot lazily when expanding
    if (!tasksStore.getProgressSnapshot(taskId)) {
      tasksStore.getTaskProgress(taskId).catch(() => {
        // Most tasks report no progress; the row simply shows none.
      })
    }
  }
}

const openSingleRerun = (task: any) => {
  currentRetryTaskId.value = task?.task_id || null
  singleRerunPreflight.value = null
  singleRerunDialogOpen.value = Boolean(currentRetryTaskId.value)
}

const preflightSelectedRerun = async () => {
  rerunPreflight.value = await taskActionsStore.preflightRerun(Array.from(selectedTaskIds.value))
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

const handleSelectedRerunSubmitted = () => {
  rerunDialogOpen.value = false
  rerunPreflight.value = null
  clearSelection()
}

const preflightSingleRerun = async () => {
  if (!currentRetryTaskId.value) return
  singleRerunPreflight.value = await taskActionsStore.preflightRerun([currentRetryTaskId.value])
}

const handleSingleRerunSubmitted = () => {
  singleRerunDialogOpen.value = false
  singleRerunPreflight.value = null
  currentRetryTaskId.value = null
}

const cancelSingleRerun = () => {
  currentRetryTaskId.value = null
  singleRerunPreflight.value = null
}

const mapTaskToRetryChainFormat = (task: any) => {
  if (!task) return null

  const { eventTypeToStatus } = useTaskStatus()

  return {
    task_id: task.task_id || '',
    status: task.is_orphan ? 'orphaned' : eventTypeToStatus(task.event_type || 'unknown'),
    timestamp: task.timestamp || '',
    is_retry: task.is_retry || false,
    is_orphan: task.is_orphan || false,
    has_retries: task.has_retries || false,
    event_type: task.event_type || 'unknown',
  }
}

const { eventTypeToStatus, getStatusVariant, formatStatus } = useTaskStatus()

const getStatusMeta = (task: any) => {
  const status = task?.is_orphan ? 'ORPHANED' : eventTypeToStatus(task?.event_type || 'unknown')
  return {
    label: formatStatus(status),
    variant: getStatusVariant(status),
  }
}

const getRuntimeLabel = (runtime?: number | null) => {
  if (runtime === undefined || runtime === null) return '-'
  return `${runtime.toFixed(2)}s`
}

const getRetryCount = (task: any) => {
  const retriedBy = Array.isArray(task?.retried_by) ? task.retried_by.length : 0
  const retryOf = task?.retry_of ? 1 : 0
  return retriedBy + retryOf
}

const getProgressSnapshot = (taskId: string) => {
  return tasksStore.getProgressSnapshot(taskId)
}

const getProgressPercent = (snapshot: any) => snapshot?.latest?.progress ?? null
const getProgressMessage = (snapshot: any) => snapshot?.latest?.message || ''
</script>

<template>
  <div
    class="border border-border-subtle rounded-md bg-background-surface glow-border"
    data-testid="task-table"
  >
    <!-- Header with search and live mode controls -->
    <div class="flex items-center border-border-subtle justify-between p-4 border-b">
      <div class="flex items-center gap-3 flex-1">
        <!-- Search input with filters -->
        <SearchInput
          :model-value="searchInput"
          :filters="filters || []"
          @update:model-value="handleSearch"
          @update:filters="emit('setFilters', $event)"
        />

        <!-- Time Range Filter -->
        <TimeRangeFilter
          :model-value="timeRange || { start: null, end: null }"
          :disabled="isLiveMode"
          @update:model-value="emit('setTimeRange', $event)"
          @disable-live-mode="emit('toggleLiveMode')"
        />
      </div>

      <div class="ml-4 flex shrink-0 items-center gap-2">
        <Button
          v-if="tasksStore.pendingNewCount > 0"
          variant="outline"
          size="xs"
          data-testid="pending-new-tasks"
          @click="tasksStore.fetchRecentEvents()"
        >
          <RefreshCw class="h-3.5 w-3.5" />
          {{ tasksStore.pendingNewCount }} new, refresh
        </Button>
        <TaskActionActivityButton />

        <!-- Live mode: the table follows events only while the socket is really open. -->
        <button
          type="button"
          class="rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
          data-testid="live-toggle"
          :data-state="liveState"
          :title="liveTitle"
          @click="emit('toggleLiveMode')"
        >
          <Badge
            v-if="liveState === 'live'"
            variant="success"
            class="cursor-pointer"
          >
            <StatusDot
              status="success"
              :pulse="true"
              class="mr-1.5"
            />
            Live
          </Badge>
          <Badge
            v-else-if="liveState === 'interrupted'"
            variant="pending"
            class="cursor-pointer"
          >
            <StatusDot
              status="warning"
              class="mr-1.5"
            />
            Live paused: reconnecting
          </Badge>
          <Badge
            v-else
            variant="outline"
            class="cursor-pointer"
          >
            <StatusDot
              status="muted"
              class="mr-1.5"
            />
            Start Live Mode
          </Badge>
        </button>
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

    <Table>
      <TableHeader>
        <TableRow
          v-for="headerGroup in table.getHeaderGroups()"
          :key="headerGroup.id"
          class="border-border-subtle"
        >
          <TableHead class="w-10 pl-4 pr-0">
            <Checkbox
              :checked="headerChecked"
              aria-label="Select visible tasks"
              @update:checked="toggleVisibleSelection"
            />
          </TableHead>
          <TableHead class="w-12" />
          <TableHead
            v-for="header in headerGroup.headers"
            :key="header.id"
            :class="header.column.columnDef.meta?.columnClass"
          >
            <div
              v-if="!header.isPlaceholder"
              :class="{
                'cursor-pointer select-none flex items-center gap-2': header.column.getCanSort(),
                'cursor-default': !header.column.getCanSort(),
              }"
              @click="header.column.getCanSort() ? header.column.getToggleSortingHandler()?.({}) : undefined"
            >
              <FlexRender
                :render="header.column.columnDef.header"
                :props="header.getContext()"
              />
              <div
                v-if="header.column.getCanSort()"
                class="ml-auto"
              >
                <ArrowUpDown
                  v-if="!header.column.getIsSorted()"
                  class="h-4 w-4 text-fg-subtle"
                />
                <ArrowUp
                  v-else-if="header.column.getIsSorted() === 'asc'"
                  class="h-4 w-4 text-fg-muted"
                />
                <ArrowDown
                  v-else-if="header.column.getIsSorted() === 'desc'"
                  class="h-4 w-4 text-fg-muted"
                />
              </div>
            </div>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        <template v-if="table.getRowModel().rows?.length">
          <template
            v-for="row in table.getRowModel().rows"
            :key="row.id"
          >
            <TableRow
              class="border-border-subtle cursor-pointer hover:bg-background-hover-subtle transition-colors duration-150"
              @click="toggleRowExpansion(row.original.task_id)"
            >
              <TableCell
                class="w-10 pl-4 pr-0"
                @click.stop
              >
                <Checkbox
                  :checked="selectedTaskIds.has(row.original.task_id)"
                  :aria-label="`Select task ${row.original.task_id}`"
                  @update:checked="setTaskSelected(row.original.task_id, $event)"
                />
              </TableCell>
              <TableCell class="w-12">
                <ChevronRight
                  class="h-4 w-4 text-fg-subtle transition-transform duration-200 ease-in-out"
                  :class="expandedRows.has(row.original.task_id) ? 'rotate-90' : 'rotate-0'"
                />
              </TableCell>
              <TableCell
                v-for="cell in row.getVisibleCells()"
                :key="cell.id"
                :class="cell.column.columnDef.meta?.columnClass"
              >
                <FlexRender
                  :render="cell.column.columnDef.cell"
                  :props="cell.getContext()"
                />
              </TableCell>
            </TableRow>

            <TableRow class="bg-background-raised border-border-subtle cursor-default">
              <TableCell
                :colspan="columns.length + 2"
                class="p-0"
              >
                <Transition
                  enter-active-class="transition-[opacity,transform,max-height] duration-250 ease-out"
                  enter-from-class="opacity-0 -translate-y-1 max-h-[0px]"
                  enter-to-class="opacity-100 translate-y-0 max-h-[500px]"
                  leave-active-class="transition-[opacity,transform,max-height] duration-150 ease-in"
                  leave-from-class="opacity-100 translate-y-0 max-h-[500px]"
                  leave-to-class="opacity-0 -translate-y-1 max-h-[0px]"
                >
                  <div v-if="expandedRows.has(row.original.task_id)">
                    <TaskDetailsSection
                      :task-name="row.original.human_readable_name || row.original.task_name || 'Task'"
                      :status-label="getStatusMeta(row.original).label"
                      :status-variant="getStatusMeta(row.original).variant"
                      :started-timestamp="row.original.timestamp"
                      :runtime-label="getRuntimeLabel(row.original.runtime)"
                      :retry-label="getRetryCount(row.original)"
                      :task-id="row.original.task_id"
                      :routing-key="row.original.routing_key"
                      :hostname="row.original.hostname"
                      :args="row.original.args"
                      :kwargs="row.original.kwargs"
                      :result="row.original.result"
                      :traceback="row.original.traceback"
                    >
                      <template #meta-extra>
                        <div
                          v-if="getProgressPercent(getProgressSnapshot(row.original.task_id)) !== null"
                          class="flex items-center gap-2"
                        >
                          <span class="text-[11px] uppercase text-text-muted tracking-wider">Progress</span>
                          <span class="text-xs font-mono text-text-primary">
                            {{ Math.round(getProgressPercent(getProgressSnapshot(row.original.task_id)) as number) }}%
                          </span>
                        </div>
                      </template>
                      <template #actions>
                        <NuxtLink :to="`/tasks/${row.original.task_id}`">
                          <Button
                            variant="outline"
                            size="xs"
                          >
                            <ChevronRight class="h-4 w-4" />
                            Open
                          </Button>
                        </NuxtLink>
                        <Button
                          variant="outline"
                          size="xs"
                          :disabled="taskActionsStore.isCreating"
                          :loading="taskActionsStore.isCreating && currentRetryTaskId === row.original.task_id"
                          @click="openSingleRerun(row.original)"
                        >
                          <RefreshCw class="h-4 w-4" />
                          Rerun
                        </Button>
                      </template>

                      <!-- Retry Chain Section -->
                      <div
                        v-if="row.original.is_retry || row.original.has_retries"
                        class="p-4 border border-border-subtle rounded-md bg-background-surface"
                      >
                        <RetryChain
                          :current-task="mapTaskToRetryChainFormat(row.original)!"
                          :parent-task="row.original.retry_of ? mapTaskToRetryChainFormat(row.original.retry_of) : undefined"
                          :retries="row.original.retried_by ? row.original.retried_by
                            .map((retryTask: unknown, index: number) => {
                              const mapped = mapTaskToRetryChainFormat(retryTask)
                              return mapped ? { ...mapped, retry_number: index + 2 } : null
                            })
                            .filter((task: unknown) => task !== null) : []"
                          :show-details="false"
                        />
                      </div>

                      <!-- Progress & Steps -->
                      <div
                        v-if="getProgressSnapshot(row.original.task_id)"
                        class="p-4 border border-border-subtle rounded-md bg-background-surface space-y-3"
                      >
                        <div
                          v-if="getProgressPercent(getProgressSnapshot(row.original.task_id)) !== null"
                          class="flex items-center justify-between gap-3"
                        >
                          <h4 class="text-sm font-medium text-text-primary">
                            Progress
                          </h4>
                          <span class="text-xs font-mono text-text-primary">
                            {{ Math.round(getProgressPercent(getProgressSnapshot(row.original.task_id)) as number) }}%
                          </span>
                        </div>
                        <div
                          v-if="getProgressPercent(getProgressSnapshot(row.original.task_id)) !== null"
                          class="h-2 rounded-full bg-border-subtle overflow-hidden"
                        >
                          <div
                            class="h-full bg-primary transition-all duration-300"
                            :style="{ width: `${getProgressPercent(getProgressSnapshot(row.original.task_id)) || 0}%` }"
                          />
                        </div>
                        <p
                          v-if="getProgressMessage(getProgressSnapshot(row.original.task_id))"
                          class="text-xs text-text-muted"
                        >
                          {{ getProgressMessage(getProgressSnapshot(row.original.task_id)) }}
                        </p>

                        <div
                          v-if="getProgressSnapshot(row.original.task_id)?.steps?.length"
                          class="pt-2"
                        >
                          <TaskProgressSteps :snapshot="getProgressSnapshot(row.original.task_id)" />
                        </div>
                      </div>
                    </TaskDetailsSection>
                  </div>
                </Transition>
              </TableCell>
            </TableRow>
          </template>
        </template>
        <template v-else-if="tableState === 'loading'">
          <TableRow
            v-for="n in 3"
            :key="`loading-${n}`"
            class="border-border-subtle"
            :aria-hidden="n > 1 ? 'true' : undefined"
          >
            <TableCell
              :colspan="columns.length + 2"
              class="h-12"
            >
              <span
                v-if="n === 1"
                role="status"
                class="text-sm text-text-muted"
              >Loading tasks…</span>
              <div
                v-else
                class="h-3 w-2/3 rounded bg-background-hover-subtle animate-pulse"
              />
            </TableCell>
          </TableRow>
        </template>
        <template v-else-if="tableState === 'error'">
          <TableRow class="border-border-subtle">
            <TableCell
              :colspan="columns.length + 2"
              class="h-24 text-center"
            >
              <div
                role="alert"
                class="flex flex-col items-center gap-2"
              >
                <p class="text-sm font-medium text-text-primary">
                  Could not load tasks
                </p>
                <p class="text-xs text-status-warning">
                  {{ tasksStore.listError?.summary }}
                </p>
                <Button
                  variant="outline"
                  size="xs"
                  @click="tasksStore.fetchRecentEvents()"
                >
                  <RefreshCw class="h-3.5 w-3.5" />
                  Try again
                </Button>
              </div>
            </TableCell>
          </TableRow>
        </template>
        <template v-else>
          <TableRow class="border-border-subtle">
            <TableCell
              :colspan="columns.length + 2"
              class="h-24 text-center"
            >
              {{ hasNarrowingFilters ? 'No tasks match these filters.' : 'No task events recorded yet.' }}
            </TableCell>
          </TableRow>
        </template>
      </TableBody>
    </Table>

    <div class="flex items-center justify-between p-4 border-t border-border-subtle">
      <div class="flex items-center space-x-2">
        <span
          v-if="isLoading"
          class="text-sm text-fg-subtle"
        >
          Loading...
        </span>
        <span
          v-else-if="(pagination?.total || 0) > 0"
          class="text-sm text-fg-subtle"
        >
          Showing {{ pageIndex * pageSize + 1 }} to
          {{ Math.min((pageIndex + 1) * pageSize, pagination?.total || 0) }}
          of {{ pagination?.total || 0 }} entries
        </span>
        <span
          v-if="tasksStore.loadedAt"
          class="text-xs"
          :class="tasksStore.listError ? 'text-status-warning' : 'text-text-muted'"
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

      <div class="flex items-center space-x-2">
        <div class="flex items-center space-x-2">
          <span class="text-sm text-fg-subtle">Show</span>
          <Select
            :model-value="pageSize"
            size="sm"
            @update:model-value="(val) => emit('setPageSize', parseInt(String(val)))"
          >
            <option value="5">
              5
            </option>
            <option value="10">
              10
            </option>
            <option value="20">
              20
            </option>
            <option value="50">
              50
            </option>
            <option value="100">
              100
            </option>
          </Select>
          <span class="text-sm text-fg-subtle">per page</span>
        </div>

        <div class="flex items-center space-x-1">
          <IconButton
            :icon="ChevronsLeft"
            variant="ghost"
            size="md"
            :disabled="!tasksStore.hasPrevPage"
            @click="emit('setPageIndex', 0)"
          />
          <IconButton
            :icon="ChevronLeft"
            variant="ghost"
            size="md"
            :disabled="!tasksStore.hasPrevPage"
            @click="emit('setPageIndex', pageIndex - 1)"
          />

          <span class="px-2 text-sm text-fg-subtle">
            Page {{ pageIndex + 1 }} of {{ pagination?.total_pages || 1 }}
          </span>

          <IconButton
            :icon="ChevronRight"
            variant="ghost"
            size="md"
            :disabled="!tasksStore.hasNextPage"
            @click="emit('setPageIndex', pageIndex + 1)"
          />
          <IconButton
            :icon="ChevronsRight"
            variant="ghost"
            size="md"
            :disabled="!tasksStore.hasNextPage"
            @click="emit('setPageIndex', (pagination?.total_pages || 1) - 1)"
          />
        </div>
      </div>
    </div>
  </div>

  <RerunReviewDrawer
    v-model:open="singleRerunDialogOpen"
    :task-ids="currentRetryTaskId ? [currentRetryTaskId] : []"
    :tasks="currentRerunTask ? [currentRerunTask] : []"
    :preflight="singleRerunPreflight"
    :is-loading="taskActionsStore.isCreating"
    :is-preflighting="taskActionsStore.isPreflighting"
    @preflight="preflightSingleRerun"
    @submitted="handleSingleRerunSubmitted"
    @cancel="cancelSingleRerun"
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
