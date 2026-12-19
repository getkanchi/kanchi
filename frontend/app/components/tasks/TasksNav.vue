<script setup lang="ts">
/**
 * The two views under Tasks: every run as it happens, and the task types Kanchi has seen.
 * Links, not buttons, so each view has its own address and the browser's back works.
 */
import { taskListPath, taskTypesPath } from '~/components/shell/navigation'

const route = useRoute()
const links = [
  { label: 'Runs', path: taskListPath },
  { label: 'Task types', path: taskTypesPath },
]
</script>

<template>
  <nav
    aria-label="Tasks"
    class="inline-flex rounded-xl bg-fill p-0.5"
  >
    <NuxtLink
      v-for="link in links"
      :key="link.path"
      :to="link.path"
      class="inline-flex h-control-sm items-center whitespace-nowrap rounded-lg px-3 text-sm font-medium text-fg-muted transition-colors duration-fast hover:text-fg aria-[current=page]:bg-[var(--segment-selected)] aria-[current=page]:text-fg aria-[current=page]:shadow-raised"
      :aria-current="route.path === link.path ? 'page' : undefined"
    >
      {{ link.label }}
    </NuxtLink>
  </nav>
</template>
