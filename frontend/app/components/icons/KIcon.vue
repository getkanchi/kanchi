<script setup lang="ts">
/**
 * The app's own 16 px line icons, drawn on a 16 grid with a 1.5 stroke (as the design
 * prototype draws them). Lucide stays for the rest; these are the ones the shell uses.
 */
export type KIconName = 'dashboard' | 'tasks' | 'queues' | 'workers' | 'workflows' | 'settings' | 'search' | 'sun' | 'moon' | 'chevron'

withDefaults(defineProps<{ name: KIconName, size?: number }>(), { size: 16 })
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 16 16"
    fill="none"
    stroke="currentColor"
    stroke-width="1.5"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
    class="block flex-none"
  >
    <template v-if="name === 'dashboard'">
      <rect
        x="2"
        y="2"
        width="5"
        height="6"
        rx="1.2"
      />
      <rect
        x="9"
        y="2"
        width="5"
        height="3.5"
        rx="1.2"
      />
      <rect
        x="2"
        y="10.5"
        width="5"
        height="3.5"
        rx="1.2"
      />
      <rect
        x="9"
        y="8"
        width="5"
        height="6"
        rx="1.2"
      />
    </template>
    <template v-else-if="name === 'tasks'">
      <path d="M6 4h8M6 8h8M6 12h8" />
      <path
        d="M2.2 4h.01M2.2 8h.01M2.2 12h.01"
        stroke-width="2"
      />
    </template>
    <path
      v-else-if="name === 'queues'"
      d="M2.5 4.5h11M2.5 8h11M2.5 11.5h6"
    />
    <template v-else-if="name === 'workers'">
      <rect
        x="2.5"
        y="3"
        width="11"
        height="4"
        rx="1.2"
      />
      <rect
        x="2.5"
        y="9"
        width="11"
        height="4"
        rx="1.2"
      />
      <path
        d="M5 5h.01M5 11h.01"
        stroke-width="2"
      />
    </template>
    <template v-else-if="name === 'workflows'">
      <circle
        cx="3.8"
        cy="4"
        r="1.8"
      />
      <circle
        cx="12.2"
        cy="12"
        r="1.8"
      />
      <path d="M5.6 4H9a2 2 0 0 1 2 2v0a2 2 0 0 1-2 2H7a2 2 0 0 0-2 2v0a2 2 0 0 0 2 2h3.4" />
    </template>
    <template v-else-if="name === 'settings'">
      <path d="M2 5h6M12 5h2M2 11h2M8 11h6" />
      <circle
        cx="10"
        cy="5"
        r="1.8"
      />
      <circle
        cx="6"
        cy="11"
        r="1.8"
      />
    </template>
    <template v-else-if="name === 'search'">
      <circle
        cx="7"
        cy="7"
        r="4.3"
      />
      <path d="m10.3 10.3 3.2 3.2" />
    </template>
    <template v-else-if="name === 'sun'">
      <circle
        cx="8"
        cy="8"
        r="2.8"
      />
      <path d="M8 1.8v1.2M8 13v1.2M1.8 8H3M13 8h1.2M3.6 3.6l.9.9M11.5 11.5l.9.9M12.4 3.6l-.9.9M4.5 11.5l-.9.9" />
    </template>
    <template v-else-if="name === 'moon'">
      <path d="M13 9.6A5.5 5.5 0 0 1 6.4 3a5.5 5.5 0 1 0 6.6 6.6z" />
    </template>
    <template v-else-if="name === 'chevron'">
      <path d="m5 6.5 3 3 3-3" />
    </template>
  </svg>
</template>
