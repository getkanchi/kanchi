<script setup lang="ts">
/**
 * One task type in the list: its name, its last 24 hours as bars, how many runs and failures,
 * its usual runtime and when Kanchi last saw it. A failure count is red only when it is not
 * zero; zero is grey (design rule 7).
 */
import { onMounted, ref, watch } from 'vue'
import type { TaskRegistryResponse, TaskRegistryStats, TaskTimelineResponse } from '~/services/apiClient'
import TaskFrequencyTimeline from '~/components/tasks/TaskFrequencyTimeline.vue'
import Tag from '~/components/common/Tag.vue'
import { formatRowTime, formatRuntime, splitModule } from '~/utils/taskFormat'

const props = defineProps<{
  task: TaskRegistryResponse
  selected?: boolean
  showActivity?: boolean
  showTags?: boolean
  showLastSeen?: boolean
}>()
const emit = defineEmits<{ open: [], stats: [name: string, stats: TaskRegistryStats | null] }>()

const taskRegistryStore = useTaskRegistryStore()
const environmentStore = useEnvironmentStore()
const stats = ref<TaskRegistryStats | null>(null)
const timeline = ref<TaskTimelineResponse | null>(null)

async function load() {
  const [statsData, timelineData] = await Promise.all([
    taskRegistryStore.fetchTaskStats(props.task.name, 24),
    taskRegistryStore.fetchTaskTimeline(props.task.name, 24, 60),
  ])
  stats.value = statsData
  timeline.value = timelineData
  emit('stats', props.task.name, statsData)
}

onMounted(load)
watch(() => environmentStore.activeEnvironment, load)

const name = splitModule(props.task.name)

function onKey(event: KeyboardEvent) {
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    emit('open')
  }
}
</script>

<template>
  <tr
    class="h-row cursor-pointer border-t border-line-subtle text-sm outline-none transition-colors duration-fast hover:bg-fill/60 focus-visible:bg-fill aria-selected:bg-selected"
    tabindex="0"
    :aria-selected="selected"
    @click="emit('open')"
    @keydown="onKey"
  >
    <td class="min-w-0 truncate pl-4 pr-3">
      <span
        class="font-medium text-fg"
        :title="task.name"
      >{{ task.human_readable_name || name.short }}</span>
      <span
        v-if="!task.human_readable_name && name.module"
        class="ml-2 text-fg-subtle"
      >{{ name.module }}</span>
      <span
        v-if="task.description"
        class="ml-2 text-fg-subtle"
      >{{ task.description }}</span>
    </td>
    <td
      v-if="showTags"
      class="truncate pr-3"
    >
      <span class="inline-flex gap-1">
        <Tag
          v-for="tag in task.tags.slice(0, 3)"
          :key="tag"
          size="xs"
        >{{ tag }}</Tag>
        <span
          v-if="task.tags.length > 3"
          class="text-2xs text-fg-subtle"
        >+{{ task.tags.length - 3 }}</span>
      </span>
    </td>
    <td
      v-if="showActivity"
      class="pr-4"
    >
      <TaskFrequencyTimeline
        v-if="timeline?.buckets"
        :buckets="timeline.buckets"
        compact
      />
    </td>
    <td class="pr-4 text-right tabular-nums text-fg-muted">
      {{ stats ? stats.total_executions.toLocaleString() : '' }}
    </td>
    <td
      class="pr-4 text-right tabular-nums"
      :class="stats?.failed ? 'font-medium text-danger' : 'text-fg-subtle'"
    >
      {{ stats ? stats.failed.toLocaleString() : '' }}
    </td>
    <td
      v-if="showActivity"
      class="pr-4 text-right tabular-nums text-fg-muted"
    >
      {{ formatRuntime(stats?.avg_runtime) }}
    </td>
    <td
      v-if="showLastSeen"
      class="pr-4 text-right tabular-nums text-fg-subtle"
    >
      {{ formatRowTime(task.last_seen) }}
    </td>
  </tr>
</template>
