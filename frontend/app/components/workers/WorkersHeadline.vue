<script setup lang="ts">
/**
 * The Workers page's opening sentence. Which one is said is workerRules.workersHeadline();
 * this says it, and ends a red one with the one thing to do.
 */
import { computed } from 'vue'
import StatusIcon from '~/components/StatusIcon.vue'
import WorkerIcon from '~/components/workers/WorkerIcon.vue'
import { Button } from '~/components/ui/button'
import { formatShortTime } from '~/utils/taskFormat'
import {
  calmProofWords,
  calmTitleWords,
  plural,
  seconds,
  silentFor,
  twoNames,
  wentWords,
  workersHeadline,
  type WorkerFacts,
} from '~/utils/workerRules'
import { taskListPath } from '~/components/shell/navigation'

const props = defineProps<{ facts: WorkerFacts, now: Date }>()
const emit = defineEmits<{ select: [hostname: string], showOffline: [] }>()

const line = computed(() => workersHeadline(props.facts))

interface Said {
  icon: 'orphaned' | 'stranded' | 'late' | 'calm' | 'quiet'
  title: string
  detail?: string
  link?: { label: string, to: string | { path: string, query: Record<string, string> } }
  button?: { label: string, run: () => void }
}

const said = computed<Said>(() => {
  const l = line.value
  const at = (iso: string | null | undefined) => formatShortTime(iso, props.now)
  switch (l.kind) {
    case 'orphaned': {
      if (l.offline.length === 1) {
        const { worker } = l.offline[0]!
        const runs = l.runs.length
        const when = at(worker.offline_since)
        return {
          icon: 'orphaned',
          title: `${worker.hostname} ${wentWords(worker)}${when ? ` at ${when}` : ''} while running ${runs === 1 ? 'a task' : `${runs} tasks`}`,
          detail: `Kanchi marked ${runs === 1 ? 'that run' : 'those runs'} orphaned.`,
          link: runs === 1
            ? { label: 'Show the run', to: `/tasks/${l.runs[0]!.task_id}` }
            : { label: 'Show the runs', to: { path: taskListPath, query: { filters: `state:ORPHANED;worker:${worker.hostname}` } } },
        }
      }
      return {
        icon: 'orphaned',
        title: `${plural(l.runs.length, 'run')} were orphaned when ${l.offline.length} workers went offline`,
        detail: `${twoNames(l.offline.map(o => o.worker.hostname), 'worker')} were running them.`,
        button: { label: 'Show offline workers', run: () => emit('showOffline') },
      }
    }
    case 'none-online': {
      const when = l.last ? at(l.last.offline_since) : ''
      return {
        icon: 'stranded',
        title: 'No worker is online',
        detail: `Nothing takes tasks from the queues.${l.last && when ? ` The last one, ${l.last.hostname}, ${wentWords(l.last)} at ${when}.` : ''}`,
        button: { label: 'Show offline workers', run: () => emit('showOffline') },
      }
    }
    case 'stranded': {
      const names = l.queues.map(queue => queue.name)
      const waiting = l.queues.reduce((sum, queue) => sum + (queue.depth ?? 0), 0)
      const gone = l.offline.map(o => o.worker)
      const one = gone.length === 1 ? gone[0]! : null
      const when = one ? at(one.offline_since) : ''
      return {
        icon: 'stranded',
        title: names.length === 1
          ? `No online worker takes from ${names[0]}`
          : `No online worker takes from ${twoNames(names, 'queue')}`,
        detail: `${plural(waiting, 'message')} wait${waiting === 1 ? 's' : ''} in ${names.length === 1 ? 'it' : 'them'}. `
          + (one
            ? `${one.hostname} took from ${names.length === 1 ? 'it' : 'them'} until it ${wentWords(one)}${when ? ` at ${when}` : ''}.`
            : `${twoNames(gone.map(w => w.hostname), 'worker')} took from ${names.length === 1 ? 'it' : 'them'} until they went offline.`),
        button: one ? { label: `Show ${one.hostname}`, run: () => emit('select', one.hostname) } : { label: 'Show offline workers', run: () => emit('showOffline') },
      }
    }
    case 'blind':
      return {
        icon: 'quiet',
        title: 'Kanchi is not receiving events',
        detail: `So it cannot tell whether the ${l.online === 1 ? 'worker' : `${l.online} workers`} it last heard from ${l.online === 1 ? 'is' : 'are'} still online.`,
      }
    case 'late': {
      if (l.late.length === 1) {
        const worker = l.late[0]!
        return {
          icon: 'late',
          title: `${worker.hostname} is late with its heartbeat`,
          detail: `No heartbeat for ${seconds(silentFor(worker, props.now))}. It sends one every ${seconds(worker.heartbeat_interval_seconds ?? 2)}; Kanchi marks a worker offline after ${seconds(worker.offline_after_seconds ?? 30)} without one.`,
          button: { label: `Show ${worker.hostname}`, run: () => emit('select', worker.hostname) },
        }
      }
      return {
        icon: 'late',
        title: `${l.late.length} of ${l.online} workers are late with their heartbeats`,
        detail: `${twoNames(l.late.map(w => w.hostname), 'worker')}. Kanchi marks a worker offline after ${seconds(l.late[0]!.offline_after_seconds ?? 30)} without one.`,
      }
    }
    case 'calm':
      return { icon: 'calm', title: calmTitleWords(l), detail: calmProofWords(l) }
    case 'empty':
      return {
        icon: 'quiet',
        title: 'Kanchi has not heard from a worker yet',
        detail: 'A worker shows here once it sends an event; Celery workers send a heartbeat every 2 s.',
      }
  }
  return { icon: 'quiet', title: '' }
})
</script>

<template>
  <section
    aria-label="Current state"
    data-testid="workers-headline"
    :data-kind="line.kind"
    class="grid grid-cols-[22px_minmax(0,1fr)] items-start gap-x-3 pb-5 pt-3 sm:grid-cols-[22px_minmax(0,1fr)_auto]"
  >
    <span class="mt-[3px] [&_svg]:size-[22px]">
      <StatusIcon
        v-if="said.icon === 'orphaned'"
        status="orphaned"
      />
      <WorkerIcon
        v-else-if="said.icon === 'stranded' || said.icon === 'late'"
        :name="said.icon"
      />
      <svg
        v-else-if="said.icon === 'calm'"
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
      <svg
        v-else
        viewBox="0 0 16 16"
        fill="none"
        stroke="var(--fg-subtle)"
        stroke-width="1.5"
        aria-hidden="true"
      >
        <circle
          cx="8"
          cy="8"
          r="6.2"
        />
      </svg>
    </span>
    <div class="min-w-0">
      <h2 class="text-2xl font-semibold tracking-heading text-fg [overflow-wrap:anywhere]">
        {{ said.title }}
      </h2>
      <p
        v-if="said.detail"
        class="mt-1 max-w-[84ch] text-base [overflow-wrap:anywhere]"
        :class="said.icon === 'calm' || said.icon === 'quiet' ? 'text-fg-subtle' : 'text-fg-muted'"
      >
        {{ said.detail }}
      </p>
    </div>
    <Button
      v-if="said.link"
      as-child
      :variant="said.icon === 'orphaned' || said.icon === 'stranded' ? 'primary' : 'default'"
      class="col-start-2 mt-3 justify-self-start sm:col-start-3 sm:mt-0"
    >
      <NuxtLink :to="said.link.to">{{ said.link.label }}</NuxtLink>
    </Button>
    <Button
      v-else-if="said.button"
      :variant="said.icon === 'orphaned' || said.icon === 'stranded' ? 'primary' : 'default'"
      class="col-start-2 mt-3 justify-self-start sm:col-start-3 sm:mt-0"
      @click="said.button.run"
    >
      {{ said.button.label }}
    </Button>
  </section>
</template>
