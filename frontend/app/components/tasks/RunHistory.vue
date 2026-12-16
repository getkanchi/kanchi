<script setup lang="ts">
/**
 * What already happened to a run, said beside Rerun: whether it was rerun and how that went,
 * whether it is itself a rerun, and whether someone resolved it. The developer decides whether
 * to rerun again; Kanchi only shows what happened (plans/run-page.md, change 3).
 */
import { computed } from 'vue'
import type { TaskEvent } from '~/services/apiClient'
import TaskStatus from '~/components/TaskStatus.vue'
import { formatShortTime } from '~/utils/taskFormat'

const props = defineProps<{ task: TaskEvent }>()

/** The latest rerun of this run, newest last in rerun_by. */
const lastRerun = computed(() => {
  const reruns = props.task.rerun_by || []
  return reruns.length ? reruns[reruns.length - 1]! : null
})
const shown = computed(() => Boolean(lastRerun.value || props.task.rerun_of || props.task.resolved))
</script>

<template>
  <div
    v-if="shown"
    class="space-y-1 text-sm text-fg-muted"
    data-testid="run-history"
  >
    <p
      v-if="lastRerun"
      class="flex flex-wrap items-center gap-x-2"
    >
      <span>{{ (task.rerun_count ?? 0) > 1 ? `Rerun ${task.rerun_count} times, last` : 'Rerun' }} at {{ formatShortTime(lastRerun.timestamp) }}:</span>
      <NuxtLink
        :to="`/tasks/${lastRerun.task_id}`"
        class="text-fg underline decoration-line underline-offset-[3px]"
      >
        <TaskStatus :status="lastRerun.event_type" />
      </NuxtLink>
    </p>
    <p v-if="task.rerun_of">
      A rerun of
      <NuxtLink
        :to="`/tasks/${task.rerun_of.task_id}`"
        class="text-fg underline decoration-line underline-offset-[3px]"
      >the run from {{ formatShortTime(task.rerun_of.timestamp) }}</NuxtLink>.
    </p>
    <p v-if="task.resolved">
      Resolved{{ task.resolved_by ? ` by ${task.resolved_by}` : '' }}{{ task.resolved_at ? ` at ${formatShortTime(task.resolved_at)}` : '' }}.
    </p>
  </div>
</template>
