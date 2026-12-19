<script setup lang="ts">
/**
 * One worker, beside the list: whether it is there, what its going left behind (red only
 * for that), what it runs now, the queues it takes from and its own numbers. Every sentence
 * is a rule over what GET /api/workers, /api/tasks/orphaned and /api/queues report.
 */
import { computed, ref, watch } from 'vue'
import { ArrowRight, X } from 'lucide-vue-next'
import type { TaskEvent, WorkerInfo } from '~/services/apiClient'
import { useApiService } from '~/services/apiClient'
import { Button } from '~/components/ui/button'
import StatusIcon from '~/components/StatusIcon.vue'
import WorkerIcon from '~/components/workers/WorkerIcon.vue'
import { taskListPath } from '~/components/shell/navigation'
import { formatRowTime, formatShortTime, splitTaskName } from '~/utils/taskFormat'
import {
  consumersOf,
  offlineWorkers,
  perMinute,
  plural,
  seconds,
  silentFor,
  wentWords,
  type WorkerFacts,
} from '~/utils/workerRules'

const props = defineProps<{ worker: WorkerInfo, facts: WorkerFacts, now: Date }>()
const emit = defineEmits<{ close: [] }>()

const api = useApiService()

const online = computed(() => props.worker.status === 'online')
const late = computed(() => online.value && props.worker.heartbeat_late === true)
const gone = computed(() => offlineWorkers(props.facts).find(o => o.worker.hostname === props.worker.hostname) ?? null)

const state = computed(() => {
  if (!online.value) return { icon: 'offline' as const, word: 'Offline' }
  if (late.value) return { icon: 'late' as const, word: 'Heartbeat late' }
  return { icon: 'online' as const, word: 'Online' }
})

const when = computed(() => {
  const w = props.worker
  if (!online.value) {
    const at = w.offline_since
    if (!at) return 'Offline'
    const ago = seconds((props.now.getTime() - Date.parse(at)) / 1000)
    const how = wentWords(w)
    return `${how.charAt(0).toUpperCase()}${how.slice(1)} at ${formatRowTime(at, props.now)}, ${ago} ago`
  }
  const heard = `last heartbeat ${seconds(silentFor(w, props.now))} ago`
  return w.online_since ? `Online since ${formatShortTime(w.online_since, props.now)}, ${heard}` : `Online, ${heard}`
})

/* What needs saying first. Red only for consequences. */
interface Callout { icon: 'orphaned' | 'stranded' | 'late', text: string, link?: { label: string, to: string | { path: string, query: Record<string, string> } } }

const callouts = computed<Callout[]>(() => {
  const w = props.worker
  const out: Callout[] = []
  if (late.value) {
    out.push({
      icon: 'late',
      text: `No heartbeat for ${seconds(silentFor(w, props.now))}. It sends one every ${seconds(w.heartbeat_interval_seconds ?? 2)}; Kanchi marks a worker offline after ${seconds(w.offline_after_seconds ?? 30)} without one.`,
    })
  }
  const o = gone.value
  if (o) {
    // One line per task name: the worker is this panel's subject, so it is "it".
    const byName = new Map<string, TaskEvent[]>()
    for (const run of o.orphans) byName.set(run.task_name ?? '', [...(byName.get(run.task_name ?? '') ?? []), run])
    const groups = [...byName.entries()]
    for (const [name, runs] of groups.slice(0, 3)) {
      const short = splitTaskName(name).short || 'a task'
      out.push(runs.length === 1
        ? {
            icon: 'orphaned',
            text: `It had not finished ${short} when it ${wentWords(w)}. Kanchi marked that run orphaned.`,
            link: { label: 'Show the run', to: `/tasks/${runs[0]!.task_id}` },
          }
        : {
            icon: 'orphaned',
            text: `It had not finished ${runs.length} runs of ${short} when it ${wentWords(w)}. Kanchi marked them orphaned.`,
            link: { label: 'Show the runs', to: { path: taskListPath, query: { filters: `state:ORPHANED;worker:${w.hostname};task:${name}` } } },
          })
    }
    const rest = groups.slice(3).reduce((sum, [, runs]) => sum + runs.length, 0)
    if (rest) {
      out.push({
        icon: 'orphaned',
        text: `And ${plural(rest, 'run')} of other tasks.`,
        link: { label: 'Show all its orphaned runs', to: { path: taskListPath, query: { filters: `state:ORPHANED;worker:${w.hostname}` } } },
      })
    }
    if (o.stranded.length) {
      const names = o.stranded.map(queue => queue.name)
      const waiting = o.stranded.reduce((sum, queue) => sum + (queue.depth ?? 0), 0)
      const one = names.length === 1
      out.push({
        icon: 'stranded',
        text: `No online worker takes from ${listWords(names)} now; ${plural(waiting, 'message')} ${waiting === 1 ? 'waits' : 'wait'} in ${one ? 'it' : 'them'}.`,
      })
    }
  }
  return out
})

/** "a", "a and b", "a, b and c", "a, b, c and 3 more". */
function listWords(names: string[], shown = 4): string {
  if (names.length > shown + 1) return `${names.slice(0, shown).join(', ')} and ${names.length - shown} more`
  return names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names.at(-1)}` : names[0] ?? ''
}

/* The queues it takes from, with what the broker says about them. */
const queueRows = computed(() => {
  const names = props.worker.queues
  if (!names) return null
  const byName = new Map((props.facts.queues ?? []).map(queue => [queue.name, queue]))
  return [...names].sort().map((name) => {
    const queue = byName.get(name)
    const others = consumersOf(name, props.facts.workers).filter(c => c.hostname !== props.worker.hostname)
    const depth = queue?.depth
    return {
      name,
      waiting: depth === null || depth === undefined ? '' : depth === 0 ? 'empty' : `${depth.toLocaleString('en-US')} waiting`,
      level: queue?.attention?.level ?? null,
      label: queue?.attention?.label ?? '',
      others: others.length,
    }
  })
})

/* What it runs now: its own count from the heartbeat, and the runs Kanchi has as started there. */
const running = ref<TaskEvent[] | null>(null)
let asked = 0
async function loadRunning() {
  const ask = ++asked
  running.value = null
  if (!online.value || !props.worker.active_tasks) {
    running.value = []
    return
  }
  try {
    const page = await api.getRecentEvents({ filters: `state:RUNNING;worker:${props.worker.hostname}`, limit: 8, page: 0, aggregate: true })
    if (ask === asked) running.value = page.data
  } catch {
    if (ask === asked) running.value = []
  }
}
watch(() => [props.worker.hostname, online.value, props.worker.active_tasks > 0], loadRunning, { immediate: true })

const facts = computed(() => {
  const w = props.worker
  const rows: Array<[string, string, string?]> = []
  if (online.value) {
    rows.push(['Per minute', w.tasks_per_minute === null || w.tasks_per_minute === undefined ? 'Not known in this process' : `${perMinute(w.tasks_per_minute)} tasks`, 'finished, last 5 minutes'])
    rows.push(['Processed', `${w.processed_tasks.toLocaleString('en-US')} since it started`])
    if (w.loadavg?.length) rows.push(['Load', w.loadavg.map(v => v.toFixed(2)).join('  '), '1, 5, 15 min'])
  } else {
    rows.push(['Processed', `${w.processed_tasks.toLocaleString('en-US')} before it went`])
    rows.push(['Last heard', formatRowTime(w.timestamp, props.now)])
    rows.push(['How it went', w.offline_reason === 'silent'
      ? 'Its heartbeats stopped and it said nothing'
      : w.offline_reason === 'shut_down' ? 'It sent a goodbye (worker-offline)' : 'Not known yet'])
  }
  if (w.sw_ver) rows.push(['Software', `Celery ${w.sw_ver}${w.sw_sys ? ` on ${w.sw_sys}` : ''}`])
  if (online.value) rows.push(['Heartbeat', `Every ${seconds(w.heartbeat_interval_seconds ?? 2)}`])
  return rows
})

function since(iso: string) {
  return seconds((props.now.getTime() - Date.parse(iso)) / 1000)
}
</script>

<template>
  <section
    class="flex min-w-0 flex-col"
    aria-label="Worker"
    data-testid="worker-panel"
  >
    <header class="px-5 pb-4 pt-3.5">
      <div class="flex items-center gap-1.5">
        <span class="mr-auto inline-flex items-center gap-1.5 text-sm text-fg-muted">
          <WorkerIcon :name="state.icon" />
          {{ state.word }}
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
        {{ worker.hostname }}
      </h2>
      <p class="mt-0.5 text-sm text-fg-subtle">
        {{ when }}
      </p>

      <div
        v-if="callouts.length"
        class="mt-3.5 space-y-2.5 rounded-xl p-3.5 shadow-[inset_0_0_0_1px_var(--border-subtle)]"
        data-testid="worker-callouts"
      >
        <p
          v-for="(callout, i) in callouts"
          :key="i"
          class="grid grid-cols-[16px_minmax(0,1fr)] gap-2.5 text-sm text-fg [overflow-wrap:anywhere]"
        >
          <span class="mt-0.5">
            <StatusIcon
              v-if="callout.icon === 'orphaned'"
              status="orphaned"
            />
            <WorkerIcon
              v-else
              :name="callout.icon"
            />
          </span>
          <span>
            {{ callout.text }}
            <NuxtLink
              v-if="callout.link"
              :to="callout.link.to"
              class="underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle"
            >{{ callout.link.label }}</NuxtLink>
          </span>
        </p>
      </div>

      <div class="mt-3.5 flex flex-wrap gap-1.5">
        <Button
          as-child
          size="sm"
        >
          <NuxtLink :to="{ path: taskListPath, query: { filters: `worker:${worker.hostname}` } }">
            Tasks on this worker
            <ArrowRight />
          </NuxtLink>
        </Button>
      </div>
    </header>

    <div class="space-y-6 px-5 pb-7 pt-1">
      <section
        v-if="online"
        aria-label="Running now"
      >
        <h3 class="mb-2 flex items-baseline justify-between gap-3 text-sm font-medium text-fg">
          Running now
          <span
            v-if="worker.active_tasks"
            class="text-xs font-normal text-fg-subtle"
          >{{ worker.active_tasks }} by its last heartbeat</span>
        </h3>
        <p
          v-if="!worker.active_tasks"
          class="text-sm text-fg-subtle"
        >
          Nothing
        </p>
        <p
          v-else-if="running === null"
          class="text-sm text-fg-subtle"
        >
          Loading…
        </p>
        <ul
          v-else-if="running.length"
          class="divide-y divide-line-subtle text-sm"
          data-testid="worker-running"
        >
          <li
            v-for="run in running"
            :key="run.task_id"
            class="flex h-9 items-center gap-3"
          >
            <NuxtLink
              :to="`/tasks/${run.task_id}`"
              class="min-w-0 flex-1 truncate hover:underline"
              :title="run.task_name"
            >
              <span class="font-medium text-fg">{{ splitTaskName(run.task_name).short }}</span>
              <span
                v-if="splitTaskName(run.task_name).app"
                class="ml-1.5 text-fg-subtle"
              >{{ splitTaskName(run.task_name).app }}</span>
            </NuxtLink>
            <span class="flex-none tabular-nums text-fg-subtle">for {{ since(run.timestamp) }}</span>
          </li>
        </ul>
        <p
          v-else
          class="text-sm text-fg-subtle"
        >
          Kanchi has no start event for them.
        </p>
      </section>

      <section aria-label="Queues">
        <h3 class="mb-2 text-sm font-medium text-fg">
          Queues
        </h3>
        <p
          v-if="queueRows === null"
          class="text-sm text-fg-subtle"
        >
          {{ online ? 'It has not said which queues it takes from yet.' : 'Kanchi did not learn which queues it took from.' }}
        </p>
        <ul
          v-else
          class="divide-y divide-line-subtle text-sm"
          data-testid="worker-queues"
        >
          <li
            v-for="row in queueRows"
            :key="row.name"
            class="grid h-9 grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-3"
          >
            <NuxtLink
              :to="{ path: '/queues', query: { queue: row.name } }"
              class="truncate font-medium text-fg underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle"
              :title="row.name"
            >{{ row.name }}</NuxtLink>
            <span class="tabular-nums text-fg-subtle">{{ row.waiting }}</span>
            <span
              class="inline-flex items-center gap-1.5"
              :class="row.level === 'bad' ? 'text-danger' : 'text-fg-muted'"
            >
              <WorkerIcon
                v-if="row.level === 'bad'"
                name="stranded"
              />
              <template v-if="online">{{ row.level === 'bad' || row.level === 'warn' ? row.label : '' }}</template>
              <template v-else>{{ row.others ? `${plural(row.others, 'consumer')} online` : 'No consumer online' }}</template>
            </span>
          </li>
        </ul>
      </section>

      <section aria-label="This worker">
        <h3 class="mb-2 text-sm font-medium text-fg">
          This worker
        </h3>
        <dl class="grid grid-cols-[96px_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm">
          <template
            v-for="[label, value, note] in facts"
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
    </div>
  </section>
</template>
