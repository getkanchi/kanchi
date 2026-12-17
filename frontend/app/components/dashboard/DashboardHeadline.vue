<script setup lang="ts">
/**
 * The dashboard's opening sentence (design rule 20): the one thing to know first, and what to do
 * about it. Which sentence is chosen is overviewRules.headline(); this says it, with the counts
 * that back it, and ends a red one with its action.
 */
import { computed } from 'vue'
import { useIntervalFn, useNow } from '@vueuse/core'
import type { DashboardOverview, WorkerInfo } from '~/services/apiClient'
import StatusIcon from '~/components/StatusIcon.vue'
import { Button } from '~/components/ui/button'
import { taskListPath } from '~/components/shell/navigation'
import { exceptionText, formatShortTime, splitModule } from '~/utils/taskFormat'
import { formatCount, formatSeconds, headline, rangeWords } from '~/utils/overviewRules'

const props = defineProps<{
  overview: DashboardOverview
  workers: WorkerInfo[]
  /** False until the worker list has loaded: then calm says nothing about workers. */
  workersKnown: boolean
  lastEventAt: Date | null
}>()

const now = useNow({ scheduler: cb => useIntervalFn(cb, 1000) })
const line = computed(() => headline(props.overview, props.workers))
const words = computed(() => rangeWords(props.overview.range))

function plural(n: number, one: string, many = `${one}s`) {
  return `${formatCount(n)} ${n === 1 ? one : many}`
}

/** "a, b and 2 more". */
function names(list: string[], shown = 2) {
  if (list.length <= shown + 1) return list.length > 1 ? `${list.slice(0, -1).join(', ')} and ${list.at(-1)}` : list[0] ?? ''
  return `${list.slice(0, shown).join(', ')} and ${list.length - shown} more`
}

const failing = computed(() => {
  const l = line.value
  if (l.kind !== 'failing') return null
  const task = l.task
  const { short } = splitModule(task.task_name)
  const orphaned = task.kind === 'orphaned'
  // "Since" is when the latest unusual stretch began (counted by the backend); without one,
  // the first failure in the range, so the count after it is the whole range's.
  const since = formatShortTime(task.unusual_since ?? task.first_at)
  const sinceCount = task.unusual_since ? (task.count_since ?? task.count) : task.count
  const noun = orphaned ? 'orphaned run' : 'failure'
  const state = orphaned ? 'ORPHANED' : 'FAILED'
  return {
    task,
    title: orphaned ? `${short} has orphaned runs` : `${short} is failing`,
    why: orphaned ? 'Its worker went offline while it ran.' : exceptionText(task.exception),
    counts: `${plural(sinceCount, noun)} since ${since}`,
    to: { path: taskListPath, query: { filters: `state:${state};task:${task.task_name}`, task: task.latest_task_id } },
  }
})

const offline = computed(() => {
  const l = line.value
  if (l.kind !== 'workers') return null
  const hosts = l.offline.map(w => w.hostname)
  const one = hosts.length === 1
  const last = one ? formatShortTime(l.offline[0]!.timestamp) : ''
  return {
    title: one ? `${hosts[0]} is offline` : `${hosts.length} of ${l.total} workers are offline`,
    why: one ? (last ? `Last heard from at ${last}.` : '') : `${names(hosts)}.`,
    action: one ? 'View its tasks' : 'View their tasks',
    to: { path: taskListPath, query: { filters: one ? `worker:${hosts[0]}` : `worker:in:${hosts.join(',')}` } },
  }
})

const slow = computed(() => {
  const l = line.value
  if (l.kind !== 'slow') return null
  return {
    title: `Tasks run slower than on any of the last ${l.days} days`,
    why: `Runtime p95 is ${formatSeconds(l.value)} over the last ${words.value}; the most at this time before was ${formatSeconds(l.record)}.`,
    to: { path: taskListPath, query: { sortBy: 'runtime', sortOrder: 'desc' } },
  }
})

const lastEvent = computed(() => {
  if (!props.lastEventAt) return ''
  const seconds = Math.max(0, Math.round((now.value.getTime() - props.lastEventAt.getTime()) / 1000))
  if (seconds < 60) return `Last event ${seconds} s ago.`
  if (seconds < 3600) return `Last event ${Math.floor(seconds / 60)} min ago.`
  return `Last event at ${formatShortTime(props.lastEventAt.toISOString())}.`
})

const calm = computed(() => {
  const l = line.value
  if (l.kind !== 'calm') return null
  const title = l.usual
    ? 'Everything is running as usual'
    : l.failures === 0
      ? `No task failed in the last ${words.value}`
      : `Every failure in the last ${words.value} is resolved`
  const proof = !props.workersKnown
    ? ''
    : l.workers === 0
      ? 'No worker has reported yet.'
      : l.workers === 1
        ? 'The only worker is online.'
        : l.workers === 2 ? 'Both workers are online.' : `All ${l.workers} workers are online.`
  return { title, proof: [proof, lastEvent.value].filter(Boolean).join(' ') }
})
</script>

<template>
  <section
    aria-label="Current state"
    data-testid="dashboard-headline"
    class="grid grid-cols-[22px_minmax(0,1fr)] items-start gap-x-3 pb-[26px] pt-4 sm:grid-cols-[22px_minmax(0,1fr)_auto]"
  >
    <template v-if="failing">
      <span class="mt-[3px] [&_svg]:size-[22px]"><StatusIcon :status="failing.task.kind === 'orphaned' ? 'orphaned' : 'failed'" /></span>
      <div class="min-w-0">
        <h2
          class="text-2xl font-semibold tracking-heading text-fg [overflow-wrap:anywhere]"
          :title="failing.task.task_name"
        >
          {{ failing.title }}
        </h2>
        <p
          v-if="failing.why"
          class="mt-1 line-clamp-2 max-w-[84ch] text-base text-fg-muted [overflow-wrap:anywhere]"
          :title="failing.why"
        >
          {{ failing.why }}
        </p>
        <p class="mt-1 text-base text-fg-subtle">
          {{ failing.counts }}
        </p>
      </div>
      <Button
        as-child
        variant="primary"
        class="col-start-2 mt-3 justify-self-start sm:col-start-3 sm:mt-0"
      >
        <NuxtLink :to="failing.to">View failures</NuxtLink>
      </Button>
    </template>

    <template v-else-if="offline">
      <span class="mt-[3px] [&_svg]:size-[22px]"><StatusIcon status="failed" /></span>
      <div class="min-w-0">
        <h2 class="text-2xl font-semibold tracking-heading text-fg [overflow-wrap:anywhere]">
          {{ offline.title }}
        </h2>
        <p
          v-if="offline.why"
          class="mt-1 text-base text-fg-muted [overflow-wrap:anywhere]"
        >
          {{ offline.why }}
        </p>
      </div>
      <Button
        as-child
        variant="primary"
        class="col-start-2 mt-3 justify-self-start sm:col-start-3 sm:mt-0"
      >
        <NuxtLink :to="offline.to">{{ offline.action }}</NuxtLink>
      </Button>
    </template>

    <template v-else-if="slow">
      <svg
        viewBox="0 0 16 16"
        class="mt-[3px] size-[22px]"
        fill="none"
        stroke-width="1.5"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <circle
          cx="8"
          cy="8"
          r="6.7"
          fill="var(--danger)"
        />
        <path
          d="M8 11V5m-2.6 2.6L8 5l2.6 2.6"
          stroke="var(--bg-surface)"
        />
      </svg>
      <div class="min-w-0">
        <h2 class="text-2xl font-semibold tracking-heading text-fg">
          {{ slow.title }}
        </h2>
        <p class="mt-1 text-base text-fg-muted">
          {{ slow.why }}
        </p>
      </div>
      <Button
        as-child
        variant="primary"
        class="col-start-2 mt-3 justify-self-start sm:col-start-3 sm:mt-0"
      >
        <NuxtLink :to="slow.to">View the slowest</NuxtLink>
      </Button>
    </template>

    <template v-else-if="calm">
      <svg
        viewBox="0 0 16 16"
        class="mt-[3px] size-[22px]"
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
      <div class="min-w-0">
        <h2 class="text-2xl font-semibold tracking-heading text-fg">
          {{ calm.title }}
        </h2>
        <p class="mt-1 text-base text-fg-subtle">
          {{ calm.proof }}
        </p>
      </div>
    </template>
  </section>
</template>
