<template>
  <div
    class="h-1.5 w-1.5 flex-none rounded-full"
    :class="dotClass"
  />
</template>

<script setup lang="ts">
import { computed } from 'vue'

const { getDotColorClass } = useTaskStatus()

const props = defineProps<{
  status: 'online' | 'offline' | 'warning' | 'error' | 'info' | 'success' | 'muted'
  /** Kept for callers; the dot never pulses (design rule 21: nothing moves on its own). */
  pulse?: boolean
}>()

const dotClass = computed(() => {
  return getDotColorClass(props.status)
})
</script>
