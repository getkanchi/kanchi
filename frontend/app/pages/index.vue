<template>
  <div>
    <DataFreshnessBanner
      :errors="[judgedOverview.error.value, windowRange ? shownOverview.error.value : null, recent.error.value, workersStore.fetchError]"
      :loaded-at="overviewLoadedAt"
      @retry="refreshAll"
    />

    <header class="flex min-h-[52px] first:-mt-6 flex-wrap items-center justify-between gap-3">
      <h1 class="text-base font-semibold tracking-title text-fg">
        Dashboard
      </h1>
      <SegmentedControl
        v-model="range"
        :options="RANGES"
        label="Time range"
      />
    </header>

    <!-- A new install: what has to be true before anything shows, instead of a green zero. -->
    <FirstRunChecklist
      v-if="isFirstRun"
      class="my-6"
    />

    <template v-else-if="data && judged">
      <DashboardHeadline
        :overview="judged"
        :facts="workerFacts"
        :workers-known="Boolean(workersStore.loadedAt)"
        :last-event-at="healthStore.lastEventAt"
      />

      <section
        class="overflow-hidden rounded-2xl bg-raised shadow-raised"
        aria-label="Measurements"
      >
        <div
          class="grid grid-cols-3 divide-x divide-line-subtle"
          role="group"
          aria-label="Metric"
        >
          <MetricBox
            label="Failed"
            :value="formatCount(data.failed.total)"
            :red="boxes.failed.red"
            :context="contextOf(boxes.failed, formatCount)"
            :hint="recordHint('failed')"
            :pressed="metric === 'failed'"
            :values="smooth(data.failed.values.map(v => v ?? 0))"
            :band="data.failed.band"
            :hot="sinceBuckets(data, since)"
            @select="metric = 'failed'"
          />
          <MetricBox
            label="Runtime p95"
            :value="formatSeconds(data.runtime_p95.total)"
            :red="boxes.runtime.red"
            :context="contextOf(boxes.runtime, formatSeconds)"
            :hint="recordHint('runtime')"
            :pressed="metric === 'runtime'"
            :values="data.runtime_p95.values"
            :band="data.runtime_p95.band"
            :hot="runtimeRed"
            @select="metric = 'runtime'"
          />
          <MetricBox
            label="Processed"
            :value="formatCount(data.processed.total)"
            :context="contextOf(boxes.processed, formatCount)"
            :pressed="metric === 'processed'"
            :values="smooth(data.processed.values.map(v => v ?? 0))"
            :band="data.processed.band"
            @select="metric = 'processed'"
          />
        </div>
        <div class="border-t border-line-subtle px-3.5 pb-2 pt-[18px] sm:px-[18px]">
          <OverviewChart
            :overview="data"
            :metric="metric"
            :since="since"
            :runtime-red="runtimeRed"
          />
        </div>
      </section>

      <FailingTasks
        :tasks="data.tasks"
        :total="data.tasks_total"
        :start="data.start"
        :range-words="rangeWords(data.range)"
        :judged="judged"
        :named="namedTask"
        @rerun="openRerun"
      />
    </template>

    <p
      v-else-if="!judgedOverview.error.value"
      class="py-6 text-sm text-fg-subtle"
    >
      Loading the dashboard…
    </p>

    <RecentTasks
      :rows="recent.rows.value"
      :loaded="Boolean(recent.loadedAt.value)"
      :failed="Boolean(recent.error.value)"
      class="mb-6 mt-7"
    />

    <RerunReviewDrawer
      v-model:open="rerunOpen"
      :task-ids="rerunTaskId ? [rerunTaskId] : []"
      :preflight="rerunPreflight"
      :is-loading="taskActionsStore.isCreating && Boolean(rerunTaskId)"
      :is-preflighting="taskActionsStore.isPreflighting"
      @preflight="preflightRerun"
      @submitted="closeRerun"
      @cancel="closeRerun"
    />

    <TaskActionActivityDrawer />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useLocalStorage } from '@vueuse/core'
import RecentTasks from '~/components/dashboard/RecentTasks.vue'
import DashboardHeadline from '~/components/dashboard/DashboardHeadline.vue'
import MetricBox from '~/components/dashboard/MetricBox.vue'
import OverviewChart from '~/components/dashboard/OverviewChart.vue'
import FailingTasks from '~/components/dashboard/FailingTasks.vue'
import SegmentedControl from '~/components/common/SegmentedControl.vue'
import DataFreshnessBanner from '~/components/DataFreshnessBanner.vue'
import FirstRunChecklist from '~/components/FirstRunChecklist.vue'
import TaskActionActivityDrawer from '~/components/tasks/TaskActionActivityDrawer.vue'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import type { FailingTaskOverview, RerunPreflightResponse } from '~/services/apiClient'
import { useDashboardOverview } from '~/composables/useDashboardOverview'
import {
  JUDGED_RANGE,
  RANGES,
  boxState,
  formatCount,
  formatSeconds,
  headline,
  judgedBuckets,
  rangeWords,
  redBuckets,
  sinceBuckets,
  smooth,
  type BoxState,
  type MetricKey,
  type OverviewRangeKey,
} from '~/utils/overviewRules'

definePageMeta({ middleware: ['task-list-links'] })

const range = useLocalStorage<OverviewRangeKey>('kanchi.dashboard.range', '6h')
if (!RANGES.some(r => r.value === range.value)) range.value = '6h'

/**
 * The chart below the boxes: Processed unless the address names another (?metric=failed or
 * runtime). Choosing a box puts it in the address, so a shared link opens the same chart.
 */
const METRICS: MetricKey[] = ['processed', 'failed', 'runtime']
const route = useRoute()
const metric = computed<MetricKey>({
  get: () => {
    const asked = route.query.metric
    return METRICS.includes(asked as MetricKey) ? asked as MetricKey : 'processed'
  },
  set: (value) => {
    const query = { ...route.query }
    if (value === 'processed') delete query.metric
    else query.metric = value
    void navigateTo({ query }, { replace: true })
  },
})

/**
 * Two overviews. What is unusual is judged once, on the judged range (6 hours, with its band):
 * the sentence, the named failure's "since", each failing row's state, the red buckets and the
 * red boxes. The chosen range is only the window: its bars, its counts, its failing tasks. On
 * the judged range itself one overview is both. Until a newly chosen range has arrived, the
 * judged one stands in for it, so nothing blinks.
 */
const judgedOverview = useDashboardOverview(ref(JUDGED_RANGE))
const windowRange = computed(() => (range.value === JUDGED_RANGE ? null : range.value))
const shownOverview = useDashboardOverview(windowRange)
const judged = judgedOverview.data
const data = computed(() => (windowRange.value ? shownOverview.data.value ?? judged.value : judged.value))
/** The older of the two, for the stale-data banner. */
const overviewLoadedAt = computed(() => {
  const a = judgedOverview.loadedAt.value
  const b = windowRange.value ? shownOverview.loadedAt.value : a
  return a && b ? (a < b ? a : b) : null
})
const recent = useRecentTasks(8)
const workersStore = useWorkersStore()
const { facts: workerFacts, fetchFacts: fetchWorkerFacts } = useWorkerFacts()
const healthStore = useHealthStore()
const wsStore = useWebSocketStore()
const taskActionsStore = useTaskActionsStore()

/** Red from the judged range; the context ("↑ from 40") is about the shown number, so from the shown range. */
const boxes = computed(() => {
  const o = data.value
  const j = judged.value
  const none: BoxState = { red: false, context: null }
  if (!o || !j) return { failed: none, runtime: none, processed: none }
  return {
    failed: { red: boxState('failed', j.failed).red, context: boxState('failed', o.failed).context },
    runtime: { red: boxState('runtime', j.runtime_p95).red, context: boxState('runtime', o.runtime_p95).context },
    processed: { red: false, context: boxState('processed', o.processed).context },
  }
})

function contextOf(state: BoxState, format: (v: number) => string) {
  return state.context ? { direction: state.context.direction, text: format(state.context.usual) } : null
}

/** The tooltip on a red box: the judged range's number and its record (rule 19). */
function recordHint(which: 'failed' | 'runtime') {
  const j = judged.value
  if (!j) return ''
  const series = which === 'failed' ? j.failed : j.runtime_p95
  if (!boxes.value[which].red || !series.usual) return ''
  const format = which === 'failed' ? formatCount : formatSeconds
  return `${format(series.total)} in the last ${rangeWords(j.range)}: more than at this time on any of the last ${series.history_days} days, when the most was ${format(series.usual.high)}`
}

/** The task the headline names, judged on the judged range; the list below says "Also failing" and leaves it out. */
const namedTask = computed(() => {
  const j = judged.value
  if (!j) return null
  const line = headline(j, workerFacts.value)
  return line.kind === 'failing' ? line.task : null
})
/** When it began, as the headline says it: failures are red on the charts from there. */
const since = computed(() => (namedTask.value ? namedTask.value.unusual_since ?? namedTask.value.first_at : null))
/** The judged runtime's red buckets (overviewRules.redBuckets), on the shown range's buckets. */
const runtimeRed = computed(() => {
  const o = data.value
  const j = judged.value
  if (!o || !j) return []
  return judgedBuckets(o, j, redBuckets(j.runtime_p95.values, j.runtime_p95.band, false))
})

/**
 * A new install: no task has run (the latest tasks loaded empty) and the overview counted no
 * failure.
 */
const isFirstRun = computed(() => {
  return Boolean(recent.loadedAt.value) && !recent.error.value
    && (recent.total.value ?? 0) === 0 && recent.rows.value.length === 0
    && Boolean(data.value) && data.value!.tasks.length === 0
})

// Rerun one: the latest failed (or orphaned) run of the task, through the same review as
// everywhere else.
const rerunOpen = ref(false)
const rerunTaskId = ref<string | null>(null)
const rerunPreflight = ref<RerunPreflightResponse | null>(null)

function openRerun(task: FailingTaskOverview) {
  rerunTaskId.value = task.latest_task_id
  rerunPreflight.value = null
  rerunOpen.value = true
}

async function preflightRerun() {
  if (!rerunTaskId.value) return
  rerunPreflight.value = await taskActionsStore.preflightRerun([rerunTaskId.value])
}

function closeRerun() {
  rerunOpen.value = false
  rerunTaskId.value = null
  rerunPreflight.value = null
}

/** Everything the dashboard shows, fetched quietly (no loading flicker). */
function refreshAll() {
  return Promise.allSettled([
    judgedOverview.load(),
    shownOverview.load(),
    recent.load(),
    fetchWorkerFacts(),
    taskActionsStore.fetchConfig(),
    taskActionsStore.fetchActions(),
  ])
}

// After every (re)connect, a resync from the server and an environment change, the live stream
// holds its events back until this refetch is done. While the page is still loading for the
// first time, that first load is the refetch.
let initialLoad: Promise<unknown> | null = null
let loading = true
const stopLoad = wsStore.onLoad(() => (loading ? initialLoad : refreshAll()))

let workerInterval: ReturnType<typeof setInterval> | null = null

onMounted(async () => {
  // Worker status also arrives live, but a poll catches workers that went away without an
  // event, anything missed while the socket was down, and queue depth (failures stay in
  // their stores).
  workerInterval = setInterval(fetchWorkerFacts, 30_000)
  initialLoad = refreshAll()
  await initialLoad
  loading = false
})

onUnmounted(() => {
  stopLoad()
  if (workerInterval) clearInterval(workerInterval)
})
</script>
