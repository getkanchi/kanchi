<script setup lang="ts">
/**
 * One queue, beside the list: its state, the one sentence its numbers allow (red only when
 * messages wait and nothing takes them), its depth over the history Kanchi keeps, who takes
 * from it, its flow, and the tasks sent to it. GET /api/queues/{name} for the history and the
 * task names, read again at the broker's poll interval; the rest comes from the list.
 */
import { computed, onUnmounted, ref, watch } from 'vue'
import { ArrowRight, X } from 'lucide-vue-next'
import type { QueueDetail, QueueSummary, WorkerInfo } from '~/services/apiClient'
import { useApiService } from '~/services/apiClient'
import { Button } from '~/components/ui/button'
import QueueIcon from '~/components/queues/QueueIcon.vue'
import DepthChart from '~/components/queues/DepthChart.vue'
import { taskListPath } from '~/components/shell/navigation'
import { formatShortTime, splitTaskName } from '~/utils/taskFormat'
import { ageWords, goneConsumers, isStranded, queueIcon, queueSayWords, rateWords } from '~/utils/queueRules'
import { consumersOf, plural } from '~/utils/workerRules'

const props = defineProps<{ queue: QueueSummary, workers: WorkerInfo[], now: Date, pollSeconds: number }>()
const emit = defineEmits<{ close: [] }>()

const api = useApiService()
const detail = ref<QueueDetail | null>(null)
const detailError = ref(false)

let asked = 0
async function load() {
  const ask = ++asked
  try {
    const answer = await api.getQueue(props.queue.name)
    if (ask !== asked) return
    detail.value = answer
    detailError.value = false
  } catch {
    if (ask === asked) detailError.value = true
  }
}
let timer: ReturnType<typeof setInterval> | null = null
watch(() => [props.queue.name, props.pollSeconds] as const, () => {
  detail.value = null
  load()
  if (timer) clearInterval(timer)
  timer = setInterval(load, Math.max(5, props.pollSeconds) * 1000)
}, { immediate: true })
onUnmounted(() => {
  if (timer) clearInterval(timer)
})

const red = computed(() => isStranded(props.queue))
const icon = computed(() => queueIcon(props.queue))

const when = computed(() => {
  const q = props.queue
  if (q.depth === null || q.depth === undefined) return q.attention?.detail ?? 'Kanchi does not know how many messages wait.'
  if (!q.depth) return 'Nothing waits'
  const oldest = q.oldest_age_seconds ? `, the oldest for ${ageWords(q.oldest_age_seconds)}` : ''
  return `${q.depth.toLocaleString('en-US')} waiting${oldest}`
})

const say = computed(() => queueSayWords(props.queue, props.workers, props.now))
const goneOne = computed(() => {
  if (!red.value) return null
  const gone = goneConsumers([props.queue.name], props.workers)
  return gone.length === 1 ? gone[0]! : null
})

/* Who takes from it: the online workers that said so, with what each runs now. */
const consumers = computed(() => consumersOf(props.queue.name, props.workers))
const consumersNote = computed(() => {
  const q = props.queue
  if (q.consumers === null || q.consumers === undefined) return 'not known yet'
  if (q.consumers_from === 'broker') return `${q.consumers.toLocaleString('en-US')} by the broker's count`
  return `${q.consumers.toLocaleString('en-US')} online`
})

const flow = computed(() => {
  const q = props.queue
  const rows: Array<[string, string, string?]> = []
  if (q.sent_per_minute !== null && q.sent_per_minute !== undefined) rows.push(['Sent', `${rateWords(q.sent_per_minute)} a minute`, 'last 5 minutes'])
  if (q.finished_per_minute !== null && q.finished_per_minute !== undefined) rows.push(['Done', `${rateWords(q.finished_per_minute)} a minute`, 'last 5 minutes'])
  if (q.unacked !== null && q.unacked !== undefined) rows.push(['Unacked', q.unacked.toLocaleString('en-US'), 'taken by a worker, not finished'])
  const priorities = Object.entries(q.by_priority ?? {}).filter(([key]) => key !== '')
  if (priorities.length) {
    rows.push(['By priority', Object.entries(q.by_priority).map(([key, n]) => `${key === '' ? 'default' : key}: ${n.toLocaleString('en-US')}`).join(', ')])
  }
  if (q.exists === false) rows.push(['On the broker', 'No queue of this name'])
  return rows
})

const taskNames = computed(() => (detail.value?.task_names ?? []).slice().sort((a, b) => b.count - a.count).slice(0, 8))
</script>

<template>
  <section
    class="min-w-0"
    aria-label="Queue"
    data-testid="queue-panel"
  >
    <header class="px-5 pb-4 pt-3.5">
      <div class="flex items-center gap-1.5">
        <span
          class="mr-auto inline-flex items-center gap-1.5 text-sm"
          :class="red ? 'text-danger' : 'text-fg-muted'"
        >
          <QueueIcon :name="icon" />
          {{ queue.attention?.label ?? 'Unknown' }}
        </span>
        <Button
          variant="ghost"
          size="icon"
          aria-label="Close"
          @click="emit('close')"
        >
          <X />
        </Button>
      </div>
      <h2 class="mt-2 break-all text-xl font-semibold tracking-heading text-fg">
        {{ queue.name }}
      </h2>
      <p class="mt-0.5 text-sm text-fg-subtle">
        {{ when }}
      </p>

      <p
        v-if="say"
        class="mt-3.5 grid grid-cols-[16px_minmax(0,1fr)] gap-2.5 rounded-xl p-3.5 text-sm text-fg shadow-[inset_0_0_0_1px_var(--border-subtle)] [overflow-wrap:anywhere]"
        data-testid="queue-say"
      >
        <span class="mt-0.5"><QueueIcon :name="icon" /></span>
        <span>
          {{ say }}
          <NuxtLink
            v-if="goneOne"
            :to="{ path: '/workers', query: { view: 'offline', worker: goneOne.hostname } }"
            class="underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle"
          >Show {{ goneOne.hostname }}</NuxtLink>
        </span>
      </p>

      <div class="mt-3.5 flex flex-wrap gap-1.5">
        <Button
          as-child
          size="sm"
        >
          <NuxtLink :to="{ path: taskListPath, query: { filters: `queue:${queue.name}` } }">
            Tasks on this queue
            <ArrowRight />
          </NuxtLink>
        </Button>
      </div>
    </header>

    <div class="space-y-6 px-5 pb-7 pt-1">
      <section aria-label="Waiting">
        <h3 class="mb-2 flex items-baseline justify-between gap-2 text-sm font-medium text-fg">
          Waiting
          <span class="text-xs font-normal text-fg-subtle">read every {{ pollSeconds }} s</span>
        </h3>
        <DepthChart
          v-if="detail"
          :name="queue.name"
          :history="detail.history ?? []"
          :now="now"
        />
        <p
          v-else
          class="text-sm text-fg-subtle"
        >
          {{ detailError ? 'Kanchi could not read this queue\'s history.' : 'Loading…' }}
        </p>
      </section>

      <section aria-label="Consumers">
        <h3 class="mb-2 flex items-baseline justify-between gap-2 text-sm font-medium text-fg">
          Consumers
          <span class="text-xs font-normal text-fg-subtle">{{ consumersNote }}</span>
        </h3>
        <ul
          v-if="consumers.length"
          data-testid="queue-consumers"
        >
          <li
            v-for="worker in consumers.slice(0, 8)"
            :key="worker.hostname"
            class="flex h-row items-center justify-between gap-3 border-b border-line-subtle text-sm last:border-b-0"
          >
            <NuxtLink
              :to="{ path: '/workers', query: { worker: worker.hostname } }"
              class="truncate text-fg underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle"
              :title="worker.hostname"
            >{{ worker.hostname }}</NuxtLink>
            <span class="flex-none tabular-nums text-fg-subtle">{{ plural(worker.active_tasks, 'running', 'running') }}</span>
          </li>
          <li
            v-if="consumers.length > 8"
            class="pt-2 text-sm text-fg-subtle"
          >
            And {{ consumers.length - 8 }} more
          </li>
        </ul>
        <p
          v-else
          class="text-sm"
          :class="red ? 'text-danger' : 'text-fg-subtle'"
        >
          {{ queue.consumers_from === 'broker' && queue.consumers ? 'The broker counts them; Kanchi does not know their names.' : 'No online worker says it takes from this queue.' }}
        </p>
      </section>

      <section
        v-if="flow.length"
        aria-label="Flow"
      >
        <h3 class="mb-2 text-sm font-medium text-fg">
          Flow
        </h3>
        <dl class="grid grid-cols-[96px_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm">
          <template
            v-for="[label, value, note] in flow"
            :key="label"
          >
            <dt class="text-fg-subtle">
              {{ label }}
            </dt>
            <dd class="break-words text-fg-muted">
              {{ value }}<span
                v-if="note"
                class="ml-2 text-fg-subtle"
              >{{ note }}</span>
            </dd>
          </template>
        </dl>
      </section>

      <section
        v-if="taskNames.length"
        aria-label="Tasks sent here"
      >
        <h3 class="mb-2 text-sm font-medium text-fg">
          Tasks seen on it
        </h3>
        <ul data-testid="queue-task-names">
          <li
            v-for="task in taskNames"
            :key="task.name"
            class="flex h-row items-center justify-between gap-3 border-b border-line-subtle text-sm last:border-b-0"
          >
            <NuxtLink
              :to="{ path: taskListPath, query: { filters: `task:${task.name};queue:${queue.name}` } }"
              class="min-w-0 truncate text-fg underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle"
              :title="task.name"
            >{{ splitTaskName(task.name).short }} <span class="text-fg-subtle">{{ splitTaskName(task.name).app }}</span></NuxtLink>
            <span class="flex-none tabular-nums text-fg-subtle">{{ formatShortTime(task.last_seen, now) }}</span>
          </li>
        </ul>
      </section>
    </div>
  </section>
</template>
