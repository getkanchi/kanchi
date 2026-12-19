<script setup lang="ts">
/**
 * What a task said about its own progress through kanchi-sdk: a percentage, a message and its
 * steps, kept current by the live stream. Most tasks never report any, and then nothing shows.
 * The same beside the task list and on the run's page.
 */
import { computed, watch } from 'vue'
import TaskProgressSteps from '~/components/tasks/TaskProgressSteps.vue'

const props = defineProps<{ taskId: string }>()

const tasksStore = useTasksStore()

watch(() => props.taskId, (id) => {
  tasksStore.getTaskProgress(id).catch(() => {
    // No progress for most tasks; nothing shows.
  })
}, { immediate: true })

const snapshot = computed(() => tasksStore.getProgressSnapshot(props.taskId))
const percent = computed(() => snapshot.value?.latest?.progress ?? null)
const message = computed(() => snapshot.value?.latest?.message ?? '')
/** The task sent progress or step events. */
const reported = computed(() => {
  const s = snapshot.value
  return Boolean(s && (s.latest || s.history?.length || s.steps?.length))
})
</script>

<template>
  <section
    v-if="reported"
    aria-labelledby="run-progress"
    data-testid="task-progress"
  >
    <div class="mb-2.5 mt-[22px] flex justify-between gap-3 font-semibold text-fg">
      <h3 id="run-progress">
        Progress
      </h3>
      <span class="font-normal tabular-nums text-fg-subtle">
        <template v-if="percent !== null">{{ Math.round(percent) }}%</template>
        <template v-else>No updates</template>
      </span>
    </div>
    <div class="h-1.5 overflow-hidden rounded-full bg-fill">
      <div
        class="h-full rounded-full bg-fg-muted"
        :style="{ width: `${percent || 0}%` }"
      />
    </div>
    <p
      v-if="message || percent === null"
      class="mt-2 text-fg-muted"
    >
      {{ message || 'Awaiting first progress update' }}
    </p>
    <div
      v-if="snapshot?.steps?.length"
      class="mt-4"
    >
      <TaskProgressSteps :snapshot="snapshot" />
    </div>
  </section>
</template>
