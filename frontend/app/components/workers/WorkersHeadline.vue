<script setup lang="ts">
/**
 * The Workers page's one sentence. Which one is said is workerRules.workersHeadline(), and
 * workersSay() words it; a red one ends with the one thing to do, as a link.
 */
import { computed } from 'vue'
import StatusIcon from '~/components/StatusIcon.vue'
import WorkerIcon from '~/components/workers/WorkerIcon.vue'
import { workersHeadline, workersSay, type WorkerFacts } from '~/utils/workerRules'

const props = defineProps<{ facts: WorkerFacts, now: Date, view: 'online' | 'offline' }>()
const emit = defineEmits<{ select: [hostname: string], showOffline: [] }>()

const line = computed(() => workersHeadline(props.facts))
const parts = computed(() => workersSay(line.value, props.now))

const icon = computed(() => {
  const kind = line.value.kind
  if (kind === 'orphaned') return 'orphaned'
  if (kind === 'none-online' || kind === 'stranded') return 'stranded'
  if (kind === 'late') return 'late'
  if (kind === 'calm') return 'calm'
  return 'quiet'
})

type Action = { label: string, to: string } | { label: string, run: () => void }

const action = computed<Action | null>(() => {
  const l = line.value
  if (l.kind === 'orphaned') {
    const one = l.runs.length === 1 ? l.runs[0]! : null
    if (one) return { label: 'Show the run', to: `/tasks/${one.task_id}` }
    return props.view === 'offline' ? null : { label: 'Show offline workers', run: () => emit('showOffline') }
  }
  if (l.kind === 'stranded') {
    const gone = l.offline.map(o => o.worker)
    if (gone.length === 1) return { label: `Show ${gone[0]!.hostname}`, run: () => emit('select', gone[0]!.hostname) }
    return props.view === 'offline' ? null : { label: 'Show the offline workers', run: () => emit('showOffline') }
  }
  return null
})
</script>

<template>
  <section
    aria-label="Current state"
    data-testid="workers-headline"
    :data-kind="line.kind"
    class="flex items-start gap-2 pb-3.5 text-base leading-5 text-fg"
  >
    <span class="mt-[2px] flex shrink-0 [&_svg]:size-4">
      <StatusIcon
        v-if="icon === 'orphaned'"
        status="orphaned"
      />
      <WorkerIcon
        v-else-if="icon === 'stranded' || icon === 'late'"
        :name="icon"
      />
      <svg
        v-else-if="icon === 'calm'"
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
    <p class="min-w-0 [overflow-wrap:anywhere]">
      <template
        v-for="(part, i) in parts"
        :key="i"
      >
        <b
          v-if="typeof part !== 'string'"
          class="font-medium"
        >{{ part.b }}</b><span v-else>{{ part }}</span>
      </template>
      <template v-if="action">
        {{ ' ' }}
        <NuxtLink
          v-if="'to' in action"
          :to="action.to"
          class="ml-0.5 whitespace-nowrap underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle"
        >{{ action.label }}</NuxtLink>
        <button
          v-else
          type="button"
          class="ml-0.5 whitespace-nowrap underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle"
          @click="action.run"
        >
          {{ action.label }}
        </button>
      </template>
    </p>
  </section>
</template>
