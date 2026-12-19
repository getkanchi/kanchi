<script setup lang="ts">
/**
 * A task's state as an icon and a word. Colour means a person has to act (design rule 7), so
 * only Failed and Orphaned are red, and they carry a second cue: their own icon, and a stronger
 * word. Every other state is grey. Nothing spins: running is a still icon (rule 21).
 */
import { computed } from 'vue'
import { taskStatusFrom, type TaskStatusKey } from '~/composables/useTaskStatus'

const props = withDefaults(defineProps<{
  /** A status (SUCCESS, failed, ...) or a Celery event type (task-failed, ...). */
  status?: string | null
  /** True for a task Kanchi marked orphaned; wins over the status. */
  orphaned?: boolean
  /** Hide the word, e.g. in a narrow column; it stays the accessible name. */
  iconOnly?: boolean
}>(), {
  status: null,
  orphaned: false,
  iconOnly: false,
})

const LABELS: Record<TaskStatusKey, string> = {
  success: 'Success',
  failed: 'Failed',
  running: 'Running',
  pending: 'Pending',
  received: 'Received',
  retry: 'Retry',
  revoked: 'Revoked',
  orphaned: 'Orphaned',
  unknown: 'Unknown',
}

const key = computed<TaskStatusKey>(() => props.orphaned ? 'orphaned' : taskStatusFrom(props.status))
const label = computed(() => LABELS[key.value])
const needsPerson = computed(() => key.value === 'failed' || key.value === 'orphaned')
</script>

<template>
  <span
    class="inline-flex min-w-0 items-center gap-2 whitespace-nowrap"
    :class="needsPerson ? 'text-fg' : 'text-fg-muted'"
    :data-status="key"
    :aria-label="iconOnly ? label : undefined"
    :role="iconOnly ? 'img' : undefined"
  >
    <StatusIcon :status="key" />
    <span
      v-if="!iconOnly"
      class="truncate"
    >{{ label }}</span>
  </span>
</template>
