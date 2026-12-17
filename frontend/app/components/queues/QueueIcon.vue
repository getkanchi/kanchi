<script setup lang="ts">
/**
 * A queue's state on the 16 grid of the status icons (utils/queueRules.queueIcon). Red only
 * for "bad": messages wait and no online worker takes them. Growing and old messages are drawn
 * in the text colour, waiting and empty in the subtle one.
 */
import WorkerIcon from '~/components/workers/WorkerIcon.vue'
import type { QueueIconName } from '~/utils/queueRules'

defineProps<{ name: QueueIconName }>()
</script>

<template>
  <WorkerIcon
    v-if="name === 'bad'"
    name="stranded"
  />
  <WorkerIcon
    v-else-if="name === 'old'"
    name="late"
  />
  <svg
    v-else
    width="16"
    height="16"
    viewBox="0 0 16 16"
    fill="none"
    stroke-width="1.5"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    class="flex-none"
  >
    <g
      v-if="name === 'growing'"
      stroke="var(--fg-default)"
    >
      <path d="M2.5 11.5 6.3 7.7l2.5 2.5 4.7-4.7" />
      <path d="M10.3 5.5h3.2v3.2" />
    </g>
    <g
      v-else-if="name === 'missing'"
      stroke="var(--fg-default)"
    >
      <circle
        cx="8"
        cy="8"
        r="6"
      />
      <path d="m3.9 12.1 8.2-8.2" />
    </g>
    <g
      v-else-if="name === 'waiting'"
      stroke="var(--fg-subtle)"
    >
      <circle
        cx="8"
        cy="8"
        r="6"
      />
      <circle
        cx="8"
        cy="8"
        r="1.8"
        fill="var(--fg-subtle)"
        stroke="none"
      />
    </g>
    <circle
      v-else-if="name === 'empty'"
      cx="8"
      cy="8"
      r="6"
      stroke="var(--fg-subtle)"
      stroke-dasharray="2 2.7"
    />
    <g
      v-else
      stroke="var(--fg-subtle)"
    >
      <circle
        cx="8"
        cy="8"
        r="6"
      />
      <path d="M6.6 6.4a1.5 1.5 0 1 1 2 1.4c-.4.2-.6.5-.6.9v.2M8 11h.01" />
    </g>
  </svg>
</template>
