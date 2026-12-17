<script setup lang="ts">
/**
 * The task list's one sentence: the task failing more often than usual, as the dashboard
 * opens with it (overviewRules.failingState over the dashboard's default range), with the way
 * to its failures; or that none is. Nothing is said until the overview has loaded.
 */
import { computed, onMounted, onUnmounted, ref } from 'vue'
import StatusIcon from '~/components/StatusIcon.vue'
import { taskListPath } from '~/components/shell/navigation'
import { useDashboardOverview } from '~/composables/useDashboardOverview'
import { formatShortTime, splitModule } from '~/utils/taskFormat'
import { failingState, formatCount, type OverviewRangeKey } from '~/utils/overviewRules'

const range = ref<OverviewRangeKey>('6h')
const overview = useDashboardOverview(range)
const wsStore = useWebSocketStore()

onMounted(() => {
  overview.load()
})
const stopLoad = wsStore.onLoad(() => overview.load())
onUnmounted(stopLoad)

const failing = computed(() => {
  const data = overview.data.value
  if (!data) return null
  const task = data.tasks.find(t => failingState(t) === 'unusual')
  if (!task) return null
  const orphaned = task.kind === 'orphaned'
  const count = task.unusual_since ? (task.count_since ?? task.count) : task.count
  return {
    orphaned,
    name: splitModule(task.task_name).short,
    words: `${orphaned ? ' has orphaned runs' : ' is failing'}: ${formatCount(count)} ${orphaned ? (count === 1 ? 'orphaned run' : 'orphaned runs') : (count === 1 ? 'failure' : 'failures')} since ${formatShortTime(task.unusual_since ?? task.first_at)}.`,
    to: { path: taskListPath, query: { filters: `state:${orphaned ? 'ORPHANED' : 'FAILED'};task:${task.task_name}`, task: task.latest_task_id } },
  }
})
</script>

<template>
  <section
    v-if="overview.data.value"
    aria-label="Current state"
    data-testid="tasks-say"
    class="flex items-start gap-2 pb-3.5 text-base leading-5 text-fg"
  >
    <template v-if="failing">
      <span class="mt-[2px] flex shrink-0 [&_svg]:size-4">
        <StatusIcon :status="failing.orphaned ? 'orphaned' : 'failed'" />
      </span>
      <p class="min-w-0 [overflow-wrap:anywhere]">
        <b class="font-medium">{{ failing.name }}</b><span>{{ failing.words }}</span>
        {{ ' ' }}
        <NuxtLink
          :to="failing.to"
          class="ml-0.5 whitespace-nowrap underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle"
        >
          {{ failing.orphaned ? 'View the runs' : 'View failures' }}
        </NuxtLink>
      </p>
    </template>
    <template v-else>
      <span class="mt-[2px] flex shrink-0 [&_svg]:size-4">
        <svg
          viewBox="0 0 16 16"
          fill="none"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <circle
            cx="8"
            cy="8"
            r="6.7"
            fill="var(--success)"
          />
          <path
            d="m5.3 8.2 1.9 1.9 3.5-4"
            stroke="var(--bg-surface)"
          />
        </svg>
      </span>
      <p class="min-w-0">
        No task is failing more often than usual.
      </p>
    </template>
  </section>
</template>
