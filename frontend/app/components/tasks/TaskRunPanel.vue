<script setup lang="ts">
/**
 * One run, beside the task list: which task, when, what went wrong, its arguments, its
 * attempts and its details, in the order a developer asks for them (plans/run-page.md in the
 * design repository). Kanchi shows what happened; whether to rerun is the developer's call.
 */
import { computed, ref, watch } from 'vue'
import { ArrowUpRight, RotateCcw, X } from 'lucide-vue-next'
import type { TaskEvent } from '~/services/apiClient'
import { Button } from '~/components/ui/button'
import TaskStatus from '~/components/TaskStatus.vue'
import CopyButton from '~/components/CopyButton.vue'
import PythonValueViewer from '~/components/PythonValueViewer.vue'
import { formatRuntime, formatShortTime, splitTaskName } from '~/utils/taskFormat'

const props = defineProps<{ task: TaskEvent }>()
const emit = defineEmits<{ close: [], rerun: [task: TaskEvent] }>()

const name = computed(() => splitTaskName(props.task.task_name))
const failed = computed(() => props.task.event_type === 'task-failed' || props.task.is_orphan)
const errorLine = computed(() => {
  if (props.task.is_orphan) {
    return `Its worker${props.task.hostname ? `, ${props.task.hostname},` : ''} went offline while it ran, so Kanchi marked it orphaned${props.task.orphaned_at ? ` at ${formatShortTime(props.task.orphaned_at)}` : ''}.`
  }
  return props.task.exception || null
})
const hasResult = computed(() => props.task.result !== undefined && props.task.result !== null && props.task.result !== '')
const resultText = computed(() => typeof props.task.result === 'string' ? props.task.result : JSON.stringify(props.task.result, null, 2))

/** The latest rerun of this run, newest last in rerun_by. */
const lastRerun = computed(() => {
  const reruns = props.task.rerun_by || []
  return reruns.length ? reruns[reruns.length - 1]! : null
})

/** The attempts Celery made: the run it retried, this one, and the retries after it. */
const attempts = computed(() => {
  const list: TaskEvent[] = []
  if (props.task.retry_of) list.push(props.task.retry_of)
  list.push(props.task)
  list.push(...(props.task.retried_by || []))
  return list.length > 1 ? list : []
})

const traceOpen = ref(false)
watch(() => props.task.task_id, () => {
  traceOpen.value = false
})

const details = computed(() => {
  const t = props.task
  return [
    ['Worker', t.hostname || ''],
    ['Queue', t.queue || t.routing_key || ''],
    ['Runtime', formatRuntime(t.runtime)],
    ['Retries', t.retries ? String(t.retries) : ''],
    ['ETA', t.eta ? formatShortTime(t.eta) : ''],
    ['Expires', t.expires ? formatShortTime(t.expires) : ''],
  ].filter(([, value]) => value) as [string, string][]
})
</script>

<template>
  <section
    class="flex min-w-0 flex-col"
    aria-label="Task run"
    data-testid="task-run-panel"
  >
    <header class="px-5 pb-4 pt-3.5">
      <div class="flex items-center gap-1.5">
        <TaskStatus
          :status="task.event_type"
          :orphaned="task.is_orphan"
          class="mr-auto"
        />
        <Button
          variant="ghost"
          size="icon"
          aria-label="Close"
          @click="emit('close')"
        >
          <X />
        </Button>
      </div>
      <h2 class="mt-2 break-words text-xl font-semibold tracking-heading text-fg">
        {{ name.short }}
      </h2>
      <p
        class="mt-0.5 break-all text-sm text-fg-subtle"
        :title="task.task_name"
      >
        {{ task.task_name }}
      </p>
      <div class="mt-0.5 flex items-center gap-1.5 text-fg-subtle">
        <span class="truncate font-mono text-xs tracking-mono">{{ task.task_id }}</span>
        <CopyButton
          :text="task.task_id"
          :copy-key="`run-id-${task.task_id}`"
          title="Copy task ID"
          size="xs"
          variant="ghost"
        />
      </div>
      <p class="mt-1 text-sm text-fg-muted">
        {{ formatShortTime(task.timestamp) }}<template v-if="task.runtime">
          · ran {{ formatRuntime(task.runtime) }}
        </template><template v-if="task.hostname">
          · {{ task.hostname }}
        </template>
      </p>

      <div class="mt-3.5 flex flex-wrap gap-1.5">
        <Button
          size="sm"
          @click="emit('rerun', task)"
        >
          <RotateCcw />
          Rerun
        </Button>
        <Button
          as-child
          size="sm"
          variant="ghost"
        >
          <NuxtLink :to="`/tasks/${task.task_id}`">
            Open run page
            <ArrowUpRight />
          </NuxtLink>
        </Button>
      </div>

      <!-- What happened already, before anyone reruns it again. -->
      <div
        v-if="lastRerun || task.rerun_of || task.resolved"
        class="mt-3 space-y-1 text-sm text-fg-muted"
      >
        <p
          v-if="lastRerun"
          class="flex flex-wrap items-center gap-x-2"
        >
          <span>{{ task.rerun_count > 1 ? `Rerun ${task.rerun_count} times, last` : 'Rerun' }} at {{ formatShortTime(lastRerun.timestamp) }}:</span>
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
    </header>

    <div class="space-y-5 border-t border-line-subtle px-5 pb-7 pt-4">
      <!-- What went wrong -->
      <div
        v-if="failed && (errorLine || task.traceback)"
        class="space-y-2"
      >
        <p
          v-if="errorLine"
          class="break-words rounded-xl bg-danger-bg px-3 py-2.5 font-mono text-xs tracking-mono text-fg shadow-[inset_0_0_0_1px_var(--danger-border)]"
        >
          {{ errorLine }}
        </p>
        <div v-if="task.traceback">
          <div class="flex items-center gap-1">
            <Button
              size="sm"
              variant="ghost"
              :aria-expanded="traceOpen"
              @click="traceOpen = !traceOpen"
            >
              {{ traceOpen ? 'Hide traceback' : 'Show traceback' }}
            </Button>
            <CopyButton
              :text="task.traceback"
              :copy-key="`run-trace-${task.task_id}`"
              title="Copy traceback"
              size="xs"
              variant="ghost"
            />
          </div>
          <pre
            v-if="traceOpen"
            class="mt-1.5 max-h-[360px] overflow-auto rounded-lg bg-sunken p-3 font-mono text-xs leading-[18px] tracking-mono text-fg-muted"
          >{{ task.traceback }}</pre>
        </div>
      </div>

      <!-- Its arguments -->
      <div class="space-y-4">
        <PythonValueViewer
          :value="task.args"
          title="Arguments"
          :copy-key="`run-args-${task.task_id}`"
          empty-message="No arguments"
        />
        <PythonValueViewer
          :value="task.kwargs"
          title="Keyword arguments"
          :copy-key="`run-kwargs-${task.task_id}`"
          empty-message="No keyword arguments"
        />
      </div>

      <div v-if="hasResult">
        <h3 class="mb-1.5 text-xs font-medium text-fg-subtle">
          Result
        </h3>
        <pre class="max-h-[240px] overflow-auto rounded-lg bg-sunken p-3 font-mono text-xs tracking-mono text-fg-muted">{{ resultText }}</pre>
      </div>

      <!-- Its attempts -->
      <div v-if="attempts.length">
        <h3 class="mb-1.5 text-xs font-medium text-fg-subtle">
          Attempts
        </h3>
        <ol class="space-y-1">
          <li
            v-for="(attempt, index) in attempts"
            :key="attempt.task_id"
            class="flex items-center gap-3 text-sm"
          >
            <span class="w-5 text-right tabular-nums text-fg-subtle">{{ index + 1 }}</span>
            <TaskStatus
              :status="attempt.event_type"
              :orphaned="attempt.is_orphan"
              class="w-28"
            />
            <span class="tabular-nums text-fg-muted">{{ formatShortTime(attempt.timestamp) }}</span>
            <span
              v-if="attempt.task_id === task.task_id"
              class="text-fg-subtle"
            >this run</span>
          </li>
        </ol>
      </div>

      <!-- Its details -->
      <dl
        v-if="details.length"
        class="grid grid-cols-[96px_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-sm"
      >
        <template
          v-for="[label, value] in details"
          :key="label"
        >
          <dt class="text-fg-subtle">
            {{ label }}
          </dt>
          <dd class="break-words text-fg-muted">
            {{ value }}
          </dd>
        </template>
      </dl>
    </div>
  </section>
</template>
