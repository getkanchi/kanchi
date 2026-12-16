<template>
  <div>
    <div
      v-if="task"
      class="mx-auto max-w-screen-xl"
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

      <!-- Which task, when, and what happened already: the first things a developer asks. -->
      <header class="mb-8">
        <div class="flex flex-wrap items-start gap-x-6 gap-y-4">
          <div class="min-w-0 flex-[1_1_320px]">
            <TaskStatus
              :status="task.event_type"
              :orphaned="task.is_orphan"
            />
            <h1 class="mt-2 break-words text-xl font-semibold tracking-heading text-fg sm:text-2xl">
              <span
                v-if="name.module"
                class="font-normal text-fg-subtle"
              >{{ name.module }}.</span>{{ name.short }}
            </h1>
            <div class="mt-1 flex items-center gap-1.5 text-fg-subtle">
              <span class="truncate font-mono text-xs tracking-mono">{{ task.task_id }}</span>
              <CopyButton
                :text="task.task_id"
                :copy-key="`task-id-${task.task_id}`"
                title="Copy task ID"
                size="xs"
                variant="ghost"
              />
            </div>
            <p class="mt-1.5 text-sm text-fg-muted">
              <span class="tabular-nums">{{ formatFullTime(task.timestamp) }}</span><template v-if="task.runtime">
                · ran {{ formatRuntime(task.runtime) }}
              </template><template v-if="task.hostname">
                · {{ task.hostname }}
              </template>
            </p>
          </div>

          <div class="flex flex-wrap items-center gap-1.5">
            <Button
              :disabled="taskActionsStore.isCreating || !task"
              @click="openRetryDialog"
            >
              <RotateCcw />
              Rerun
            </Button>
            <Button
              variant="ghost"
              @click="handleTaskIdUrlCopy"
            >
              <Check v-if="isTaskUrlCopied" />
              <LinkIcon v-else />
              {{ isTaskUrlCopied ? 'Copied' : 'Copy link' }}
            </Button>
          </div>
        </div>
        <RunHistory
          :task="task"
          class="mt-3"
        />
      </header>

      <div class="grid gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div class="min-w-0 space-y-8">
          <!-- What went wrong, with its traceback open: main does not group failures yet, so
               this run's traceback is its own (plans/run-page.md, page order). -->
          <section
            v-if="failed && (errorLine || task.traceback)"
            aria-labelledby="run-error"
            class="space-y-2.5"
          >
            <h2
              id="run-error"
              class="text-sm font-medium text-fg"
            >
              {{ task.is_orphan ? 'Why it is orphaned' : 'Error' }}
            </h2>
            <p
              v-if="errorLine"
              class="break-words rounded-xl bg-danger-bg px-3.5 py-3 font-mono text-xs tracking-mono text-fg shadow-[inset_0_0_0_1px_var(--danger-border)]"
            >
              {{ errorLine }}
            </p>
            <div
              v-if="task.traceback"
              class="relative"
            >
              <pre class="max-h-[480px] overflow-auto whitespace-pre-wrap break-words rounded-xl bg-sunken p-3.5 pr-10 font-mono text-xs leading-[18px] tracking-mono text-fg-muted">{{ task.traceback }}</pre>
              <CopyButton
                :text="task.traceback"
                :copy-key="`task-trace-${task.task_id}`"
                title="Copy traceback"
                size="xs"
                variant="ghost"
                class="absolute right-2 top-2"
              />
            </div>
          </section>

          <!-- Progress: only for tasks that report it -->
          <section
            v-if="hasProgress"
            aria-labelledby="run-progress"
            data-testid="task-progress"
          >
            <div class="mb-2 flex items-center justify-between gap-3">
              <h2
                id="run-progress"
                class="text-sm font-medium text-fg"
              >
                Progress
              </h2>
              <span class="text-sm tabular-nums text-fg-muted">
                <span v-if="currentProgress !== null">{{ Math.round(currentProgress) }}%</span>
                <span v-else>No updates</span>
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
              class="mt-2 text-sm text-fg-muted"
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

          <section
            aria-labelledby="run-arguments"
            class="space-y-4"
          >
            <h2
              id="run-arguments"
              class="text-sm font-medium text-fg"
            >
              Arguments
            </h2>
            <PythonValueViewer
              :value="task.args"
              title="Positional"
              copy-key="task-args"
              empty-message="No positional arguments"
            />
            <PythonValueViewer
              :value="task.kwargs"
              title="Keyword"
              copy-key="task-kwargs"
              empty-message="No keyword arguments"
            />
          </section>

          <section
            v-if="task.submitted_rerun_args || task.submitted_rerun_kwargs"
            aria-labelledby="run-submitted"
            class="space-y-4"
          >
            <div>
              <h2
                id="run-submitted"
                class="text-sm font-medium text-fg"
              >
                Arguments Kanchi sent
              </h2>
              <p class="mt-0.5 text-sm text-fg-muted">
                What Kanchi sent when it started this rerun; the arguments above are what the worker reported.
              </p>
            </div>
            <PythonValueViewer
              :value="task.submitted_rerun_args || []"
              title="Positional"
              copy-key="task-submitted-args"
              empty-message="No positional arguments"
            />
            <PythonValueViewer
              :value="task.submitted_rerun_kwargs || {}"
              title="Keyword"
              copy-key="task-submitted-kwargs"
              empty-message="No keyword arguments"
            />
          </section>

          <section
            v-if="task.result !== null && task.result !== undefined"
            aria-labelledby="run-result"
            class="space-y-2.5"
          >
            <h2
              id="run-result"
              class="text-sm font-medium text-fg"
            >
              Result
            </h2>
            <PayloadTruncationNotice
              :value="task.result"
              subject="Result"
            />
            <pre class="max-h-[480px] overflow-auto rounded-xl bg-sunken p-3.5 font-mono text-xs tracking-mono text-fg-muted">{{ formatJson(task.result) }}</pre>
          </section>

          <details class="group">
            <summary class="inline-flex h-control-sm cursor-pointer list-none items-center gap-1 rounded-md px-2 -ml-2 text-sm text-fg-muted hover:bg-fill hover:text-fg">
              <ChevronRight class="size-4 transition-transform group-open:rotate-90" />
              Raw event
            </summary>
            <p class="mb-2 mt-2 text-sm text-fg-muted">
              Kanchi's record of this run, not the payload Celery sent.
            </p>
            <pre class="max-h-[480px] overflow-auto rounded-xl bg-sunken p-3.5 font-mono text-xs tracking-mono text-fg-muted">{{ formatJson(task) }}</pre>
          </details>
        </div>

        <aside class="min-w-0 space-y-8">
          <section aria-labelledby="run-details">
            <h2
              id="run-details"
              class="mb-2.5 text-sm font-medium text-fg"
            >
              Details
            </h2>
            <dl class="grid grid-cols-[96px_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm">
              <template
                v-for="[label, value] in details"
                :key="label"
              >
                <dt class="text-fg-subtle">
                  {{ label }}
                </dt>
                <dd class="break-words text-fg-muted">
                  {{ value }}
                </dd>
              </template>
              <template
                v-for="link in relatedLinks"
                :key="link.label"
              >
                <dt class="text-fg-subtle">
                  {{ link.label }}
                </dt>
                <dd class="min-w-0">
                  <NuxtLink
                    :to="`/tasks/${link.id}`"
                    class="block truncate font-mono text-xs tracking-mono text-fg underline decoration-line underline-offset-[3px]"
                  >
                    {{ link.id }}
                  </NuxtLink>
                </dd>
              </template>
            </dl>
          </section>

          <section
            v-if="attempts.length"
            aria-labelledby="run-attempts"
          >
            <h2
              id="run-attempts"
              class="mb-2.5 text-sm font-medium text-fg"
            >
              Attempts
            </h2>
            <ol class="space-y-1.5">
              <li
                v-for="(attempt, index) in attempts"
                :key="attempt.task_id"
                class="flex items-center gap-3 text-sm"
              >
                <span class="w-4 text-right tabular-nums text-fg-subtle">{{ index + 1 }}</span>
                <NuxtLink
                  v-if="attempt.task_id !== task.task_id"
                  :to="`/tasks/${attempt.task_id}`"
                  class="w-24 underline decoration-line underline-offset-[3px]"
                >
                  <TaskStatus
                    :status="attempt.event_type"
                    :orphaned="attempt.is_orphan"
                  />
                </NuxtLink>
                <TaskStatus
                  v-else
                  :status="attempt.event_type"
                  :orphaned="attempt.is_orphan"
                  class="w-24"
                />
                <span class="tabular-nums text-fg-muted">{{ formatShortTime(attempt.timestamp) }}</span>
                <span
                  v-if="attempt.task_id === task.task_id"
                  class="text-fg-subtle"
                >this run</span>
              </li>
            </ol>
          </section>

          <section
            v-if="reruns.length"
            aria-labelledby="run-reruns"
          >
            <h2
              id="run-reruns"
              class="mb-2.5 text-sm font-medium text-fg"
            >
              Reruns
            </h2>
            <ol class="space-y-1.5">
              <li
                v-for="rerun in reruns"
                :key="rerun.task_id"
                class="flex items-center gap-3 text-sm"
              >
                <NuxtLink
                  :to="`/tasks/${rerun.task_id}`"
                  class="w-24 underline decoration-line underline-offset-[3px]"
                >
                  <TaskStatus
                    :status="rerun.event_type"
                    :orphaned="rerun.is_orphan"
                  />
                </NuxtLink>
                <span class="tabular-nums text-fg-muted">{{ formatShortTime(rerun.timestamp) }}</span>
              </li>
            </ol>
          </section>

          <section aria-labelledby="run-events">
            <h2
              id="run-events"
              class="mb-2.5 text-sm font-medium text-fg"
            >
              Events
            </h2>
            <ol
              v-if="allEvents.length > 0"
              class="space-y-1.5"
            >
              <li
                v-for="(event, idx) in allEvents"
                :key="idx"
                class="flex items-baseline gap-3 text-sm"
              >
                <span class="w-[72px] shrink-0 tabular-nums text-fg-subtle">{{ formatRowTime(event.timestamp) }}</span>
                <span :class="event.event_type === 'task-failed' ? 'text-fg' : 'text-fg-muted'">{{ formatEventType(event.event_type) }}</span>
                <span
                  v-if="event.hostname && event.hostname !== task.hostname"
                  class="min-w-0 truncate text-fg-subtle"
                >{{ event.hostname }}</span>
              </li>
            </ol>
            <p
              v-else
              class="text-sm text-fg-muted"
            >
              No events found
            </p>
          </section>
        </aside>
      </div>
    </div>

    <!-- Loading: a quiet line, nothing pulses -->
    <p
      v-else-if="isLoading"
      class="mx-auto max-w-screen-xl text-sm text-fg-subtle"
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
import { Check, ChevronLeft, ChevronRight, Link as LinkIcon, RotateCcw } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import TaskStatus from '~/components/TaskStatus.vue'
import CopyButton from '~/components/CopyButton.vue'
import RunHistory from '~/components/tasks/RunHistory.vue'
import { taskListPath } from '~/components/shell/navigation'
import { formatFullTime, formatRowTime, formatRuntime, formatShortTime, splitModule } from '~/utils/taskFormat'
import PayloadTruncationNotice from '~/components/PayloadTruncationNotice.vue'
import PythonValueViewer from '~/components/PythonValueViewer.vue'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import TaskActionActivityDrawer from '~/components/tasks/TaskActionActivityDrawer.vue'
import TaskProgressSteps from '~/components/tasks/TaskProgressSteps.vue'
import type { RerunPreflightResponse, TaskEvent } from '~/services/apiClient'
import { useCopy } from '~/composables/useCopy'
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

const name = computed(() => splitModule(task.value?.task_name))
const failed = computed(() => task.value?.event_type === 'task-failed' || Boolean(task.value?.is_orphan))
const errorLine = computed(() => {
  const t = task.value
  if (!t) return null
  if (t.is_orphan) {
    return `Its worker${t.hostname ? `, ${t.hostname},` : ''} went offline while it ran, so Kanchi marked it orphaned${t.orphaned_at ? ` at ${formatShortTime(t.orphaned_at)}` : ''}.`
  }
  return t.exception || null
})

/** The attempts Celery made: the run it retried, this one, and the retries after it. */
const attempts = computed(() => {
  const t = task.value
  if (!t) return []
  const list: TaskEvent[] = []
  if (t.retry_of) list.push(t.retry_of)
  list.push(t)
  list.push(...(t.retried_by || []))
  return list.length > 1 ? list : []
})
const reruns = computed(() => task.value?.rerun_by || [])

/** Only what Kanchi knows: an unknown queue is left out, not called "default". */
const details = computed(() => {
  const t = task.value
  if (!t) return []
  return [
    ['Worker', t.hostname || ''],
    ['Queue', t.queue || t.routing_key || ''],
    ['Exchange', t.exchange || ''],
    ['Runtime', formatRuntime(t.runtime)],
    ['Retries', t.retries ? String(t.retries) : ''],
    ['ETA', t.eta ? formatFullTime(t.eta) : ''],
    ['Expires', t.expires ? formatFullTime(t.expires) : ''],
  ].filter(([, value]) => value) as [string, string][]
})
const relatedLinks = computed(() => {
  const t = task.value
  if (!t) return []
  const links: { label: string, id: string }[] = []
  if (t.parent_id) links.push({ label: 'Parent', id: t.parent_id })
  if (t.root_id && t.root_id !== t.parent_id && t.root_id !== t.task_id) links.push({ label: 'Root', id: t.root_id })
  return links
})

const taskId = computed(() => route.params.id as string)
const progressSnapshot = computed(() => tasksStore.getProgressSnapshot(taskId.value))
const currentProgress = computed(() => progressSnapshot.value?.latest?.progress ?? null)
const currentMessage = computed(() => progressSnapshot.value?.latest?.message ?? '')
/** The task has sent progress or step events (most tasks never do). */
const hasProgress = computed(() => {
  const snapshot = progressSnapshot.value
  return Boolean(snapshot && (snapshot.latest || snapshot.history?.length || snapshot.steps?.length))
})

const shareUrl = computed(() => {
  if (typeof window === 'undefined') return ''
  return window.location.href
})

const { copyToClipboard, isCopied } = useCopy()
const shareCopyKey = computed(() => task.value?.task_id ? `task-url-${task.value.task_id}` : 'task-url')
const isTaskUrlCopied = computed(() => isCopied(shareCopyKey.value))

function formatJson(data: any): string {
  try {
    return JSON.stringify(data, null, 2)
  } catch {
    return String(data)
  }
}

/** "task-failed" → "Failed". */
function formatEventType(eventType: string): string {
  const word = eventType.replace('task-', '').replace(/-/g, ' ')
  return word.charAt(0).toUpperCase() + word.slice(1)
}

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
        // No progress for most tasks; the Progress card stays hidden.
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

const handleTaskIdUrlCopy = async () => {
  if (!shareUrl.value) return
  await copyToClipboard(shareUrl.value, shareCopyKey.value)
}
</script>
