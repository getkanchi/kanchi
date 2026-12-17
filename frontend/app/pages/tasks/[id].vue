<template>
  <div>
    <div
      v-if="task"
      class="mx-auto max-w-[760px]"
    >
      <DataFreshnessBanner
        :errors="[refreshError]"
        :loaded-at="loadedAt"
        @retry="fetchTaskData({ quiet: true })"
      />

      <NuxtLink
        :to="taskListPath"
        class="-ml-1 mb-4 inline-flex items-center gap-1 rounded-md px-1 text-sm text-fg-muted hover:text-fg"
      >
        <ChevronLeft class="size-4" />
        Tasks
      </NuxtLink>

      <!-- The same run as beside the list, on a page of its own. -->
      <RunDetail
        :task="task"
        :events="allEvents"
        mode="page"
        @rerun="openRetryDialog"
        @open="id => navigateTo(`/tasks/${id}`)"
      >
        <!-- Only for tasks that report progress; most never do. -->
        <template
          v-if="hasProgress"
          #after-timeline
        >
          <section
            aria-labelledby="run-progress"
            data-testid="task-progress"
          >
            <div class="mb-2.5 mt-[22px] flex justify-between gap-3 font-semibold text-fg">
              <h2 id="run-progress">
                Progress
              </h2>
              <span class="font-normal tabular-nums text-fg-subtle">
                <template v-if="currentProgress !== null">{{ Math.round(currentProgress) }}%</template>
                <template v-else>No updates</template>
              </span>
            </div>
            <div class="h-1.5 overflow-hidden rounded-full bg-fill">
              <div
                class="h-full rounded-full bg-fg-muted"
                :style="{ width: `${currentProgress || 0}%` }"
              />
            </div>
            <p
              v-if="currentMessage || currentProgress === null"
              class="mt-2 text-fg-muted"
            >
              {{ currentMessage || 'Awaiting first progress update' }}
            </p>
            <div
              v-if="progressSnapshot?.steps?.length"
              class="mt-4"
            >
              <TaskProgressSteps :snapshot="progressSnapshot" />
            </div>
          </section>
        </template>
      </RunDetail>
    </div>

    <!-- Loading: a quiet line, nothing pulses -->
    <p
      v-else-if="isLoading"
      class="mx-auto max-w-[760px] text-sm text-fg-subtle"
    >
      Loading task…
    </p>

    <!-- Error State: not found is told apart from a failed request -->
    <div
      v-else-if="loadError"
      class="mx-auto max-w-md py-24 text-center"
      data-testid="task-load-error"
      :data-kind="loadError.kind"
    >
      <h1 class="text-base font-medium text-fg">
        {{ loadError.title }}
      </h1>
      <p class="mb-6 mt-1 text-sm text-fg-muted">
        {{ loadError.detail }}
      </p>
      <div class="flex justify-center gap-2">
        <Button
          v-if="loadError.kind !== 'not-found'"
          @click="fetchTaskData()"
        >
          Try again
        </Button>
        <Button
          as-child
          variant="ghost"
        >
          <NuxtLink :to="taskListPath">
            Back to tasks
          </NuxtLink>
        </Button>
      </div>
    </div>

    <RerunReviewDrawer
      v-model:open="rerunDialogOpen"
      :task-ids="task ? [task.task_id] : []"
      :tasks="task ? [task] : []"
      :preflight="rerunPreflight"
      :is-loading="taskActionsStore.isCreating"
      :is-preflighting="taskActionsStore.isPreflighting"
      @preflight="preflightRerun"
      @submitted="handleRerunSubmitted"
      @cancel="rerunPreflight = null"
    />

    <TaskActionActivityDrawer />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { ChevronLeft } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import RunDetail from '~/components/tasks/RunDetail.vue'
import { taskListPath } from '~/components/shell/navigation'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import TaskActionActivityDrawer from '~/components/tasks/TaskActionActivityDrawer.vue'
import TaskProgressSteps from '~/components/tasks/TaskProgressSteps.vue'
import type { RerunPreflightResponse, TaskEvent } from '~/services/apiClient'
import DataFreshnessBanner from '~/components/DataFreshnessBanner.vue'
import { describeRequestError, type RequestErrorInfo, type RequestErrorKind } from '~/utils/requestError'
import { compareEvents } from '~/utils/eventOrder'

const route = useRoute()
const tasksStore = useTasksStore()
const taskActionsStore = useTaskActionsStore()
const rerunDialogOpen = ref(false)
const rerunPreflight = ref<RerunPreflightResponse | null>(null)

const task = ref<TaskEvent | null>(null)
const allEvents = ref<TaskEvent[]>([])
const isLoading = ref(true)
/** Why the task could not be shown at all. */
const loadError = ref<{ kind: 'not-found' | RequestErrorKind, title: string, detail: string } | null>(null)
/** A refresh failed while the task was already shown. */
const refreshError = ref<RequestErrorInfo | null>(null)
const loadedAt = ref<Date | null>(null)

const taskId = computed(() => route.params.id as string)
const progressSnapshot = computed(() => tasksStore.getProgressSnapshot(taskId.value))
const currentProgress = computed(() => progressSnapshot.value?.latest?.progress ?? null)
const currentMessage = computed(() => progressSnapshot.value?.latest?.message ?? '')
/** The task has sent progress or step events (most tasks never do). */
const hasProgress = computed(() => {
  const snapshot = progressSnapshot.value
  return Boolean(snapshot && (snapshot.latest || snapshot.history?.length || snapshot.steps?.length))
})

function sortNewestFirst(events: TaskEvent[]) {
  return [...events].sort((a, b) => compareEvents(b, a))
}

function describeLoadFailure(err: unknown) {
  const info = describeRequestError(err)
  if (info.status === 404) {
    return { kind: 'not-found' as const, title: 'Task not found', detail: `Kanchi has no events for task ${taskId.value}.` }
  }
  const titles: Record<RequestErrorKind, string> = {
    unreachable: 'Could not reach the Kanchi backend',
    rejected: 'The backend refused to show this task',
    failed: 'The backend failed to load this task',
    unknown: 'Could not load this task',
  }
  return { kind: info.kind, title: titles[info.kind], detail: info.summary }
}

async function fetchTaskData(options: { quiet?: boolean } = {}) {
  const id = taskId.value
  if (!id) {
    loadError.value = { kind: 'not-found', title: 'Task not found', detail: 'No task ID in the address.' }
    isLoading.value = false
    return
  }

  try {
    if (!options.quiet) isLoading.value = true

    const [events] = await Promise.all([
      tasksStore.getTaskEvents(id),
      tasksStore.getTaskProgress(id).catch(() => {
        // No progress for most tasks; the section stays hidden.
      }),
    ])

    if (!events || events.length === 0) {
      loadError.value = { kind: 'not-found', title: 'Task not found', detail: `Kanchi has no events for task ${id}.` }
      return
    }

    allEvents.value = sortNewestFirst(events)
    task.value = allEvents.value[0]!
    loadError.value = null
    refreshError.value = null
    loadedAt.value = new Date()
  } catch (err) {
    if (task.value) {
      // Keep showing what we have, dated, and say the refresh failed.
      refreshError.value = describeRequestError(err)
    } else {
      loadError.value = describeLoadFailure(err)
    }
  } finally {
    isLoading.value = false
  }
}

// Live: the task's latest state shows at once. The socket may coalesce a
// task's events into its newest one, so the event list is then refetched
// (at most once a second) to fill in any step it skipped. After a reconnect,
// a resync or an environment change the live stream asks for a refetch too.
const wsStore = useWebSocketStore()
let eventsRefetch: ReturnType<typeof setTimeout> | null = null
const stopTaskEvents = wsStore.onTaskEvents((events) => {
  const mine = events.filter(event => event.task_id === taskId.value)
  if (!mine.length || !task.value) return
  const known = (event: TaskEvent) => allEvents.value.some(e => e.event_type === event.event_type && e.timestamp === event.timestamp)
  const fresh = mine.filter(event => !known(event))
  if (!fresh.length) return
  allEvents.value = sortNewestFirst([...fresh, ...allEvents.value])
  // Keep fields only the aggregated row carries (retry chain, resolution) when the event lacks them.
  task.value = { ...task.value, ...allEvents.value[0]! }
  if (eventsRefetch === null) {
    eventsRefetch = setTimeout(() => {
      eventsRefetch = null
      void fetchTaskData({ quiet: true })
    }, 1_000)
  }
})
const stopLoad = wsStore.onLoad(() => {
  if (task.value) return fetchTaskData({ quiet: true })
})

onMounted(async () => {
  await fetchTaskData()
})

onUnmounted(() => {
  stopTaskEvents()
  stopLoad()
  if (eventsRefetch !== null) clearTimeout(eventsRefetch)
})

watch(taskId, () => {
  task.value = null
  allEvents.value = []
  loadError.value = null
  refreshError.value = null
  loadedAt.value = null
  void fetchTaskData()
})

const openRetryDialog = () => {
  rerunPreflight.value = null
  rerunDialogOpen.value = true
}

const preflightRerun = async () => {
  if (!task.value?.task_id) return
  rerunPreflight.value = await taskActionsStore.preflightRerun([task.value.task_id])
}

const handleRerunSubmitted = async () => {
  rerunDialogOpen.value = false
  rerunPreflight.value = null
  await fetchTaskData()
}
</script>
