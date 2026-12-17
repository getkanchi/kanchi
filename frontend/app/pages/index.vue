<template>
  <div>
    <DataFreshnessBanner
      :errors="[recent.error.value, failedTasksStore.fetchError, workersStore.fetchError]"
      :loaded-at="recent.loadedAt.value"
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

    <RecentTasks
      :rows="recent.rows.value"
      :loaded="Boolean(recent.loadedAt.value)"
      :failed="Boolean(recent.error.value)"
      class="mb-6"
    />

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
import { formatLookbackLabel, normalizeLookback } from '~/utils/taskIssueLookback'
import RecentTasks from '~/components/dashboard/RecentTasks.vue'
import WorkerStatusSummary from '~/components/WorkerStatusSummary.vue'
import DataFreshnessBanner from '~/components/DataFreshnessBanner.vue'
import FirstRunChecklist from '~/components/FirstRunChecklist.vue'
import TaskIssueSummary from '~/components/TaskIssueSummary.vue'
import TaskActionActivityDrawer from '~/components/tasks/TaskActionActivityDrawer.vue'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import { Button } from '~/components/ui/button'
import { Badge } from '~/components/ui/badge'
import TimeDisplay from '~/components/TimeDisplay.vue'
import type { RerunPreflightResponse, TaskEvent } from '~/services/apiClient'
import { ChevronRight, RefreshCw, Check, Loader2 } from 'lucide-vue-next'
import { describeRequestError } from '~/utils/requestError'

definePageMeta({ middleware: ['task-list-links'] })

const recent = useRecentTasks(8)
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
const taskActionsStore = useTaskActionsStore()

// Track if we're initializing from URL to avoid duplicate fetches
const isInitializing = ref(true)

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
 * No task has ever been recorded: the latest tasks loaded with nothing in them, and no failure
 * is known either.
 */
const isFirstRun = computed(() => {
  return Boolean(recent.loadedAt.value) && !recent.error.value
    && (recent.total.value ?? 0) === 0 && recent.rows.value.length === 0
    && Boolean(failedTasksStore.lastFetchedAt) && failedTasksStore.failedTasks.length === 0
    && uniqueOrphanedTasks.value.length === 0
})

const failedCardStatus = computed(() => failedTasksStore.failedTasks.length > 0 ? 'error' : 'success')
const failedSummaryVariant = computed(() => failedTasksStore.failedTasks.length > 0 ? 'error' : 'success')
const orphanCardStatus = computed(() => uniqueOrphanedTasks.value.length > 0 ? 'warning' : 'success')
const orphanSummaryVariant = computed(() => uniqueOrphanedTasks.value.length > 0 ? 'warning' : 'success')
const failedTasksLookbackHours = computed(() => failedTasksStore.lookbackHours)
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

function handleLookbackChange(hours: number) {
  const normalized = normalizeLookback(hours)
  failedTasksStore.setLookbackHours(normalized)
  failedTasksStore.fetchFailedTasks({ hours: normalized }).catch(() => {
    // Recorded in failedTasksStore.fetchError and shown on the panel.
  })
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
  return Promise.allSettled([recent.load(), refreshSupportingData()])
}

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
    return Promise.allSettled([recent.load(), refreshSupportingData()])
  }
  return refreshAll()
})

let orphanTasksInterval: ReturnType<typeof setInterval> | null = null
let failedTasksInterval: ReturnType<typeof setInterval> | null = null
let workerInterval: ReturnType<typeof setInterval> | null = null

onMounted(async () => {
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

  initialLoad = Promise.allSettled([recent.load(), refreshSupportingData()])
  await initialLoad
  isInitializing.value = false
})

onUnmounted(() => {
  stopLoad()
  if (orphanTasksInterval) clearInterval(orphanTasksInterval)
  if (failedTasksInterval) clearInterval(failedTasksInterval)
  if (workerInterval) clearInterval(workerInterval)
})
</script>
