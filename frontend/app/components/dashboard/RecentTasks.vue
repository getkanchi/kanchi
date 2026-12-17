<script setup lang="ts">
/**
 * The latest runs on the dashboard, newest first, each a link to its run page; "View all" leads
 * to the task list. Rows hold still while the pointer or focus is on them: new runs wait above
 * as "N new tasks" (design rule 21).
 */
import { computed, ref } from 'vue'
import type { TaskEvent } from '~/services/apiClient'
import TaskStatus from '~/components/TaskStatus.vue'
import { useStillList } from '~/composables/useStillList'
import { taskListPath } from '~/components/shell/navigation'
import { formatRowTime, formatRuntime, splitTaskName } from '~/utils/taskFormat'

const props = defineProps<{
  rows: TaskEvent[]
  loaded: boolean
  failed?: boolean
}>()

const pointerIn = ref(false)
const focusIn = ref(false)
const held = computed(() => pointerIn.value || focusIn.value)
const still = useStillList(() => props.rows, row => row.task_id, held)

function onFocusOut(event: FocusEvent) {
  const next = event.relatedTarget as Node | null
  if (!next || !(event.currentTarget as HTMLElement).contains(next)) focusIn.value = false
}
</script>

<template>
  <section
    aria-labelledby="recent-tasks"
    data-testid="recent-tasks"
  >
    <div class="mb-2 flex items-center justify-between gap-3">
      <h2
        id="recent-tasks"
        class="text-base font-semibold tracking-heading text-fg"
      >
        Recent tasks
      </h2>
      <div class="flex items-center gap-2">
        <button
          v-if="still.waiting.value"
          type="button"
          class="h-control-xs rounded-full bg-fill px-2.5 text-xs font-medium text-fg hover:bg-fill-hover"
          data-testid="recent-waiting"
          @click="still.release()"
        >
          {{ still.waiting.value }} new {{ still.waiting.value === 1 ? 'task' : 'tasks' }}
        </button>
        <NuxtLink
          :to="taskListPath"
          class="rounded-md px-1 text-sm text-fg-muted underline decoration-line underline-offset-[3px] hover:text-fg"
        >
          View all
        </NuxtLink>
      </div>
    </div>

    <p
      v-if="!loaded"
      class="py-3 text-sm text-fg-subtle"
    >
      {{ failed ? 'Kanchi could not load the latest tasks.' : 'Loading the latest tasks…' }}
    </p>
    <p
      v-else-if="!still.rows.value.length"
      class="py-3 text-sm text-fg-muted"
    >
      No task has run yet.
    </p>
    <ul
      v-else
      @mouseenter="pointerIn = true"
      @mouseleave="pointerIn = false"
      @focusin="focusIn = true"
      @focusout="onFocusOut"
    >
      <li
        v-for="row in still.rows.value"
        :key="row.task_id"
        class="border-t border-line-subtle first:border-t-0"
        :class="still.fresh.value.has(row.task_id) ? 'recent-row-in' : ''"
      >
        <NuxtLink
          :to="`/tasks/${row.task_id}`"
          class="grid h-row grid-cols-[28px_minmax(0,1fr)_72px] items-center gap-x-3 rounded-md px-2 text-sm hover:bg-hover sm:grid-cols-[104px_minmax(0,1fr)_84px] lg:grid-cols-[104px_minmax(0,1fr)_88px_200px_84px]"
        >
          <TaskStatus
            :status="row.event_type"
            :orphaned="row.is_orphan"
            class="sm:hidden"
            icon-only
          />
          <TaskStatus
            :status="row.event_type"
            :orphaned="row.is_orphan"
            class="hidden sm:inline-flex"
          />
          <span
            class="min-w-0 truncate"
            :title="row.task_name"
          >
            <span class="font-medium text-fg">{{ splitTaskName(row.task_name).short }}</span>
            <span
              v-if="splitTaskName(row.task_name).app"
              class="ml-2 text-fg-subtle"
            >{{ splitTaskName(row.task_name).app }}</span>
          </span>
          <span class="hidden text-right tabular-nums text-fg-muted lg:block">{{ formatRuntime(row.runtime) }}</span>
          <span class="hidden min-w-0 truncate text-fg-muted lg:block">{{ row.hostname }}</span>
          <span class="text-right tabular-nums text-fg-subtle">{{ formatRowTime(row.timestamp) }}</span>
        </NuxtLink>
      </li>
    </ul>
  </section>
</template>

<style scoped>
/* A run that came in live fades in where it lands; nothing slides under the pointer. */
.recent-row-in {
  animation: recent-row-in var(--duration-enter) var(--ease-out);
}

@keyframes recent-row-in {
  from { opacity: 0; }
  40% { opacity: 0; }
}

@media (prefers-reduced-motion: reduce) {
  .recent-row-in { animation: none; }
}
</style>
