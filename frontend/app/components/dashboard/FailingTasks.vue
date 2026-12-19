<script setup lang="ts">
/**
 * Tasks with failed or orphaned runs in the shown range, with their counts there. Each row's
 * state is judged on the judged overview, the same whatever range is shown
 * (overviewRules.judgedRow): a red row is outside what Kanchi has seen at this time of day (or
 * has nothing to compare with), counts its failures since when it became so and says since
 * when, as the headline does, and ends in "Rerun one", the inline action of
 * design rule 20. A grey row says why it is grey: "as usual", "resolved", or, for a task that
 * failed in the shown range but not in the judged one, when it last failed. Red rows come
 * first. The list is never cut off silently: when there are more failing tasks than rows (the
 * backend sends at most 20, this shows at most `limit`), the last line says how many more and
 * links them, as View all does, to the task list for the same range.
 */
import { computed } from 'vue'
import type { DashboardOverview, FailingTaskOverview } from '~/services/apiClient'
import StatusIcon from '~/components/StatusIcon.vue'
import { Button } from '~/components/ui/button'
import { taskListPath } from '~/components/shell/navigation'
import { exceptionText, formatShortDayOrTime, formatShortTime, splitModule } from '~/utils/taskFormat'
import { formatCount, judgedRow, rangeWords as wordsFor, sameTask } from '~/utils/overviewRules'

const props = withDefaults(defineProps<{
  tasks: FailingTaskOverview[]
  /** How many failing tasks the range has; `tasks` may hold fewer. */
  total: number
  /** Where the range starts: View all shows the task list from there. */
  start: string
  /** "24 hours" */
  rangeWords: string
  /** Where each row's state comes from (overviewRules.JUDGED_RANGE). */
  judged: DashboardOverview
  /** The headline already names this one: the heading says "Also failing". */
  named?: FailingTaskOverview | null
  limit?: number
}>(), { named: null, limit: 8 })

defineEmits<{ rerun: [task: FailingTaskOverview] }>()

/** At most 24 bars: neighbouring buckets are added together. */
function spark(buckets: number[]) {
  const group = Math.max(1, Math.ceil(buckets.length / 24))
  const bars: number[] = []
  for (let i = 0; i < buckets.length; i += group) bars.push(buckets.slice(i, i + group).reduce((a, b) => a + b, 0))
  const max = Math.max(1, ...bars)
  return bars.map(v => (v ? Math.max(14, (v / max) * 100) : 9))
}

const rows = computed(() => props.tasks
  .filter(task => !sameTask(task, props.named))
  .map(task => ({ task, ...judgedRow(task, props.judged) }))
  // Red first; otherwise the order the backend sent. (sort is stable)
  .sort((a, b) => Number(b.state === 'unusual') - Number(a.state === 'unusual'))
  .slice(0, props.limit)
  .map(({ task, state, since, sinceCount }) => {
    const orphaned = task.kind === 'orphaned'
    // A red row counts from its "since"; a grey one counts the shown range.
    const count = state === 'unusual' ? sinceCount! : task.count
    const { short } = splitModule(task.task_name)
    return {
      key: `${task.kind}:${task.task_name}`,
      task,
      red: state === 'unusual',
      short,
      // Narrow screens wrap a long name after its underscores, never inside a word.
      parts: short.split(/(?<=_)/),
      detail: orphaned ? 'Its worker went offline while it ran.' : (exceptionText(task.exception) || 'No exception was reported.'),
      bars: spark(task.buckets),
      // The column has room for "since 14:02"; before today it says the day, and the title the time.
      trailing: state === 'unusual'
        ? `since ${formatShortDayOrTime(since!)}`
        : state === 'earlier' ? `last ${formatShortDayOrTime(task.last_at)}` : state === 'usual' ? 'as usual' : 'resolved',
      trailingTitle: state === 'unusual'
        ? `since ${formatShortTime(since!)}`
        : state === 'earlier' ? earlierTitle(task) : undefined,
      count,
      countLabel: `${formatCount(count)} ${orphaned ? (count === 1 ? 'orphaned run' : 'orphaned runs') : (count === 1 ? 'failure' : 'failures')}`,
      to: {
        path: taskListPath,
        query: { filters: `state:${orphaned ? 'ORPHANED' : 'FAILED'};task:${task.task_name}`, task: task.latest_task_id },
      },
    }
  }))

/** Why a task that failed in the shown range is grey: none in the judged range. */
function earlierTitle(task: FailingTaskOverview) {
  const last = `Last failed ${formatShortTime(task.last_at)}`
  return Date.parse(task.last_at) < Date.parse(props.judged.start) ? `${last}; none in the last ${wordsFor(props.judged.range)}` : last
}

const hasAction = computed(() => rows.value.some(row => row.red))
const heading = computed(() => (props.named ? 'Also failing' : 'Failures'))
const allLink = computed(() => ({ path: taskListPath, query: { filters: 'state:in:FAILED,ORPHANED', startTime: props.start } }))
/** Failing tasks not on screen: the named one is in the headline, the rest are rows. */
const more = computed(() => {
  const named = props.tasks.some(task => sameTask(task, props.named)) ? 1 : 0
  return Math.max(0, props.total - named - rows.value.length)
})
</script>

<template>
  <section
    v-if="rows.length || !named"
    aria-labelledby="failing-tasks"
    data-testid="failing-tasks"
    class="mt-7"
  >
    <div class="mb-2.5 flex min-h-control-md items-center gap-2">
      <h2
        id="failing-tasks"
        class="text-lg font-semibold tracking-title text-fg"
      >
        {{ heading }}
      </h2>
      <span class="text-sm text-fg-subtle">last {{ rangeWords }}</span>
      <NuxtLink
        :to="allLink"
        class="ml-auto rounded-md px-1 text-sm text-fg-muted underline decoration-line underline-offset-[3px] hover:text-fg"
      >
        View all
      </NuxtLink>
    </div>
    <div class="overflow-hidden rounded-2xl bg-raised shadow-raised">
      <p
        v-if="!rows.length"
        class="px-[18px] py-3 text-sm text-fg-muted"
      >
        No task failed in the last {{ rangeWords }}.
      </p>
      <div
        v-for="row in rows"
        :key="row.key"
        class="relative grid items-center gap-x-3.5 border-b border-line-subtle px-3.5 py-3 transition-colors duration-fast last:border-b-0 hover:bg-hover sm:px-[18px]"
        :class="hasAction
          ? 'grid-cols-[16px_minmax(0,1fr)_44px_86px] md:grid-cols-[16px_minmax(0,1fr)_108px_44px_82px_86px]'
          : 'grid-cols-[16px_minmax(0,1fr)_44px] md:grid-cols-[16px_minmax(0,1fr)_108px_44px_82px]'"
        data-testid="failing-task"
        :data-state="row.red ? 'unusual' : 'quiet'"
      >
        <StatusIcon
          v-if="row.red"
          :status="row.task.kind === 'orphaned' ? 'orphaned' : 'failed'"
        />
        <svg
          v-else
          width="16"
          height="16"
          viewBox="0 0 16 16"
          fill="none"
          stroke="var(--fg-subtle)"
          stroke-width="1.5"
          stroke-linecap="round"
          aria-hidden="true"
        >
          <circle
            cx="8"
            cy="8"
            r="6"
          />
          <path d="m6.2 6.2 3.6 3.6m0-3.6-3.6 3.6" />
        </svg>
        <div class="min-w-0">
          <NuxtLink
            :to="row.to"
            class="block font-medium after:absolute after:inset-0 focus-visible:outline-none md:truncate"
            :class="row.red ? 'text-fg' : 'text-fg-muted'"
            :title="row.task.task_name"
          ><template
            v-for="(part, i) in row.parts"
            :key="i"
          >{{ part }}<wbr v-if="i < row.parts.length - 1"></template></NuxtLink>
          <p
            class="mt-px truncate text-sm"
            :class="row.red ? 'text-fg-muted' : 'text-fg-subtle'"
            :title="row.detail"
          >
            <span class="md:hidden">{{ row.trailing }} · </span>{{ row.detail }}
          </p>
        </div>
        <div
          class="hidden h-[22px] items-end gap-0.5 md:flex"
          aria-hidden="true"
        >
          <i
            v-for="(height, i) in row.bars"
            :key="i"
            class="min-h-0.5 flex-1 rounded-xs"
            :class="height === 9 ? 'bg-track' : row.red ? 'bg-danger/50' : 'bg-mark'"
            :style="{ height: `${height}%` }"
          />
        </div>
        <span
          class="text-right font-medium tabular-nums"
          :class="row.red ? 'text-fg' : 'text-fg-muted'"
        ><span aria-hidden="true">{{ formatCount(row.count) }}</span><span class="sr-only">{{ row.countLabel }}</span></span>
        <span
          class="hidden whitespace-nowrap text-right text-sm text-fg-subtle md:block"
          :title="row.trailingTitle"
        >{{ row.trailing }}</span>
        <Button
          v-if="row.red"
          size="sm"
          class="relative z-[1] justify-self-end"
          :aria-label="`Rerun one ${row.task.task_name}`"
          @click="$emit('rerun', row.task)"
        >
          Rerun one
        </Button>
        <span v-else-if="hasAction" />
      </div>
      <div
        v-if="more && rows.length"
        class="flex min-h-[44px] items-center gap-3 px-3.5 py-2 text-sm text-fg-muted sm:px-[18px]"
        data-testid="failing-more"
      >
        {{ formatCount(more) }} more
        <NuxtLink
          :to="allLink"
          class="ml-auto rounded-md px-1 text-fg-muted underline decoration-line underline-offset-[3px] hover:text-fg"
        >
          View all
        </NuxtLink>
      </div>
    </div>
  </section>
</template>
