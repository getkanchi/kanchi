<script setup lang="ts">
/**
 * The Queues page's one sentence. Which one is said is queueRules.queuesHeadline(), and
 * queuesSay() words it; a red one about one queue ends with a link that opens it.
 */
import { computed } from 'vue'
import type { QueueBrokerStatus, QueueSummary } from '~/services/apiClient'
import WorkerIcon from '~/components/workers/WorkerIcon.vue'
import { queuesHeadline, queuesSay } from '~/utils/queueRules'

const props = defineProps<{
  queues: QueueSummary[]
  broker: QueueBrokerStatus | null
  /** The queue open beside the list: no link to open it again. */
  selected: string | null
}>()
const emit = defineEmits<{ open: [name: string] }>()

const line = computed(() => queuesHeadline(props.queues, props.broker))
const parts = computed(() => queuesSay(line.value))
const red = computed(() => line.value.kind === 'stranded')
const calm = computed(() => line.value.kind === 'calm' && (line.value.consumersKnown || !line.value.holding.length))

const action = computed(() => {
  const l = line.value
  if (l.kind !== 'stranded') return null
  if (l.queues.length === 1 && props.selected !== l.queues[0]!.name) return { label: `Open ${l.queues[0]!.name}`, name: l.queues[0]!.name }
  return null
})
</script>

<template>
  <section
    aria-label="Current state"
    data-testid="queues-headline"
    :data-kind="line.kind"
    class="flex items-start gap-2 pb-3.5 text-base leading-5 text-fg"
  >
    <span class="mt-[2px] flex shrink-0 [&_svg]:size-4">
      <WorkerIcon
        v-if="red"
        name="stranded"
      />
      <svg
        v-else-if="calm"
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
        <button
          type="button"
          class="ml-0.5 whitespace-nowrap underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle"
          @click="emit('open', action.name)"
        >
          {{ action.label }}
        </button>
      </template>
    </p>
  </section>
</template>
