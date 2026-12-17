<script setup lang="ts">
/**
 * Icons of the Workers page, on the 16 grid of the status icons. Red only for what needs a
 * person: "stranded" (messages wait and nobody takes them). Late and offline are facts,
 * drawn in the text colours.
 */
defineProps<{ name: 'late' | 'offline' | 'online' | 'stranded' }>()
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
    <g
      v-if="name === 'late'"
      stroke="var(--fg-default)"
    >
      <circle
        cx="8"
        cy="8"
        r="6"
      />
      <path d="M8 4.8v3.4l2.2 1.4" />
    </g>
    <g
      v-else-if="name === 'offline'"
      stroke="var(--fg-subtle)"
    >
      <circle
        cx="8"
        cy="8"
        r="6"
      />
      <path d="M5.2 8h5.6" />
    </g>
    <g
      v-else-if="name === 'online'"
      stroke="var(--fg-subtle)"
    >
      <circle
        cx="8"
        cy="8"
        r="6"
      />
      <path d="m5.6 8.2 1.7 1.7 3.2-3.6" />
    </g>
    <template v-else>
      <circle
        cx="8"
        cy="8"
        r="6.7"
        fill="var(--danger)"
      />
      <path
        d="M8 4.7v4M8 11.2h.01"
        stroke="var(--bg-surface)"
        stroke-width="1.8"
      />
    </template>
  </svg>
</template>
