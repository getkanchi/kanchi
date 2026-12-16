<script setup lang="ts">
/**
 * The icon of a task state (design prototype, status icons). Only Failed and Orphaned are red;
 * running is still, never spinning (design rule 21).
 */
import type { TaskStatusKey } from '~/composables/useTaskStatus'

defineProps<{ status: TaskStatusKey }>()
</script>

<template>
  <svg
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
    <template v-if="status === 'success'">
      <g stroke="var(--fg-subtle)">
        <circle
          cx="8"
          cy="8"
          r="6"
        />
        <path d="m5.6 8.2 1.7 1.7 3.2-3.6" />
      </g>
    </template>
    <template v-else-if="status === 'failed'">
      <circle
        cx="8"
        cy="8"
        r="6.7"
        fill="var(--danger)"
      />
      <path
        d="m5.9 5.9 4.2 4.2m0-4.2-4.2 4.2"
        stroke="var(--bg-surface)"
      />
    </template>
    <template v-else-if="status === 'running'">
      <circle
        cx="8"
        cy="8"
        r="6"
        stroke="var(--bg-track)"
        stroke-width="1.8"
      />
      <path
        d="M8 2a6 6 0 0 1 6 6"
        stroke="var(--fg-muted)"
        stroke-width="1.8"
      />
    </template>
    <template v-else-if="status === 'pending'">
      <circle
        cx="8"
        cy="8"
        r="6"
        stroke="var(--fg-subtle)"
        stroke-dasharray="2 2.7"
      />
    </template>
    <template v-else-if="status === 'received'">
      <circle
        cx="8"
        cy="8"
        r="6"
        stroke="var(--fg-muted)"
      />
      <circle
        cx="8"
        cy="8"
        r="1.8"
        fill="var(--fg-muted)"
      />
    </template>
    <template v-else-if="status === 'retry'">
      <g stroke="var(--fg-muted)">
        <path d="M14 8a6 6 0 1 1-1.8-4.3" />
        <path d="M14.2 1.5v3h-3" />
      </g>
    </template>
    <template v-else-if="status === 'revoked'">
      <g stroke="var(--fg-subtle)">
        <circle
          cx="8"
          cy="8"
          r="6"
        />
        <path d="m4 12 8-8" />
      </g>
    </template>
    <template v-else-if="status === 'orphaned'">
      <g stroke="var(--danger)">
        <path d="M2.8 5.2A6 6 0 0 1 8 2m5.2 8.8A6 6 0 0 1 8 14M2.2 9.6a6 6 0 0 0 1.6 2.7M13.8 6.4a6 6 0 0 0-1.6-2.7" />
        <path
          d="M8 5.3v3M8 10.6h.01"
          stroke-width="1.8"
        />
      </g>
    </template>
    <template v-else>
      <circle
        cx="8"
        cy="8"
        r="6"
        stroke="var(--fg-subtle)"
      />
      <path
        d="M8 11h.01"
        stroke="var(--fg-subtle)"
        stroke-width="1.8"
      />
    </template>
  </svg>
</template>
