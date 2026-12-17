<script setup lang="ts">
/**
 * A workflow's latest runs, newest first: what set each one off, what each action did, and the
 * error when one failed. A run opens in place; `open` (the page's `?run=`) opens one and brings
 * it into view, which is where "Show the run" on the workflow list lands.
 */
import { computed, nextTick, ref, watch } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import StatusIcon from '~/components/StatusIcon.vue'
import type { WorkflowDefinition, WorkflowExecutionRecord } from '~/types/workflow'
import type { TaskStatusKey } from '~/composables/useTaskStatus'
import { splitModule } from '~/utils/taskFormat'
import { actionOutcomes, triggeredWords } from '~/utils/workflowRules'
import { runIsFinished } from '~/utils/workflowRuns'

const props = defineProps<{
  workflow: WorkflowDefinition
  runs: WorkflowExecutionRecord[]
  /** A run to open and show. */
  open?: number | null
}>()

const store = useWorkflowsStore()
const expanded = ref(new Set<number>())

function toggle(id: number) {
  const next = new Set(expanded.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  expanded.value = next
}

watch(() => [props.open, props.runs.length] as const, async ([open]) => {
  if (!open || !props.runs.some(run => run.id === open) || expanded.value.has(open)) return
  expanded.value = new Set([...expanded.value, open])
  await nextTick()
  document.getElementById(`run-${open}`)?.scrollIntoView({ block: 'center' })
}, { immediate: true })

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
const pad = (n: number) => String(n).padStart(2, '0')

/** "15:21:07" today, "17 Dec 15:21" before: runs often come seconds apart. */
function when(iso: string) {
  const t = new Date(iso)
  if (Number.isNaN(t.getTime())) return ''
  if (t.toDateString() === new Date().toDateString()) return `${pad(t.getHours())}:${pad(t.getMinutes())}:${pad(t.getSeconds())}`
  return `${t.getDate()} ${MONTHS[t.getMonth()]} ${pad(t.getHours())}:${pad(t.getMinutes())}`
}

function duration(ms: number | null | undefined) {
  if (ms === null || ms === undefined) return ''
  return ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`
}

const ICONS: Record<string, TaskStatusKey> = {
  completed: 'success',
  failed: 'failed',
  running: 'running',
  pending: 'pending',
  rate_limited: 'revoked',
  circuit_open: 'revoked',
}

const rows = computed(() => props.runs.map((run) => {
  const defined = (run.workflow_snapshot?.actions as WorkflowDefinition['actions'] | undefined) ?? props.workflow.actions
  const outcomes = actionOutcomes(run.actions_executed, defined, store.actionConfigs)
  const event = run.trigger_event ?? {}
  // A run still going has done nothing yet that Kanchi knows of: its actions are recorded
  // when it ends, and the run arrives again then.
  const plain = run.status === 'rate_limited'
    ? 'Skipped: it reached its hourly limit.'
    : run.status === 'circuit_open'
      ? 'Skipped: its circuit breaker was open.'
      : runIsFinished(run) ? null : 'Running its actions now.'
  const facts: Array<{ label: string, value: string, to?: string, mono?: boolean, parts?: string[] }> = []
  if (typeof event.task_id === 'string' && event.task_id) {
    const name = typeof event.task_name === 'string' ? splitModule(event.task_name).short : event.task_id
    // Long task names break after an underscore on a phone, not in the middle of a word.
    facts.push({ label: 'Task', value: name, parts: name.split(/(?<=_)/), to: `/tasks/${encodeURIComponent(event.task_id)}` })
  }
  if (typeof event.hostname === 'string' && event.hostname) facts.push({ label: 'Worker', value: event.hostname })
  if (typeof event.queue === 'string' && event.queue) facts.push({ label: 'Queue', value: event.queue })
  if (typeof event.exception === 'string' && event.exception) facts.push({ label: 'Exception', value: event.exception, mono: true })
  return {
    run,
    icon: ICONS[run.status] ?? ('pending' as TaskStatusKey),
    time: when(run.triggered_at),
    triggered: triggeredWords(run.trigger_type, event),
    summary: plain ?? (outcomes.length ? outcomes.map(o => `${o.title}: ${o.words}`).join(' · ') : 'No action ran.'),
    failed: run.status === 'failed',
    // A failed action already says its error under "What it did"; the box is for the rest.
    showError: Boolean(run.error_message) && !outcomes.some(o => o.ok === false),
    outcomes,
    facts,
    duration: duration(run.duration_ms),
  }
}))
</script>

<template>
  <ol
    class="overflow-hidden rounded-2xl bg-raised shadow-raised"
    data-testid="workflow-runs"
  >
    <li
      v-for="row in rows"
      :id="`run-${row.run.id}`"
      :key="row.run.id"
      class="border-b border-line-subtle last:border-b-0"
      data-testid="workflow-run"
      :data-state="row.run.status"
    >
      <button
        type="button"
        class="grid w-full grid-cols-[16px_minmax(0,1fr)_16px] items-center gap-x-3 px-3.5 py-2.5 text-left transition-colors duration-fast hover:bg-hover sm:grid-cols-[16px_92px_minmax(0,1fr)_64px_16px] sm:px-[18px]"
        :aria-expanded="expanded.has(row.run.id)"
        @click="toggle(row.run.id)"
      >
        <StatusIcon :status="row.icon" />
        <span class="hidden text-sm tabular-nums text-fg-muted sm:block">{{ row.time }}</span>
        <span class="min-w-0">
          <span class="block truncate text-fg"><span class="text-fg-muted sm:hidden">{{ row.time }} · </span>{{ row.triggered }}</span>
          <span
            class="block truncate text-sm"
            :class="row.failed ? 'text-fg-muted' : 'text-fg-subtle'"
            :title="row.summary"
          >{{ row.summary }}</span>
        </span>
        <span class="hidden text-right text-sm tabular-nums text-fg-subtle sm:block">{{ row.duration }}</span>
        <ChevronDown
          class="size-4 text-fg-subtle transition-transform duration-base"
          :class="expanded.has(row.run.id) && 'rotate-180'"
          aria-hidden="true"
        />
      </button>

      <div
        v-if="expanded.has(row.run.id)"
        class="space-y-4 border-t border-line-subtle bg-surface px-3.5 py-4 sm:pl-[46px] sm:pr-[18px]"
      >
        <div
          v-if="row.showError || row.run.stack_trace"
          class="space-y-2"
        >
          <p
            v-if="row.showError"
            class="break-words rounded-xl bg-danger-bg px-3.5 py-3 font-mono text-xs tracking-mono text-fg shadow-[inset_0_0_0_1px_var(--danger-border)]"
          >
            {{ row.run.error_message }}
          </p>
          <pre
            v-if="row.run.stack_trace"
            class="max-h-[320px] overflow-auto whitespace-pre-wrap break-words rounded-xl bg-sunken p-3.5 font-mono text-xs leading-[18px] tracking-mono text-fg-muted"
          >{{ row.run.stack_trace }}</pre>
        </div>

        <div v-if="row.outcomes.length">
          <h3 class="mb-1.5 text-xs font-medium text-fg-subtle">
            What it did
          </h3>
          <ul class="space-y-1.5 text-sm">
            <li
              v-for="(outcome, i) in row.outcomes"
              :key="i"
            >
              <span class="text-fg">{{ outcome.title }}</span>
              <span :class="outcome.ok === false ? 'text-danger' : 'text-fg-subtle'">: {{ outcome.words }}</span>
              <span
                v-if="outcome.message"
                class="mt-0.5 block break-words font-mono text-xs tracking-mono text-fg-muted"
              >{{ outcome.message }}</span>
            </li>
          </ul>
        </div>

        <div>
          <h3 class="mb-1.5 text-xs font-medium text-fg-subtle">
            The event
          </h3>
          <dl
            v-if="row.facts.length"
            class="grid grid-cols-[80px_minmax(0,1fr)] gap-x-3 gap-y-1.5 text-sm"
          >
            <template
              v-for="fact in row.facts"
              :key="fact.label"
            >
              <dt class="text-fg-subtle">
                {{ fact.label }}
              </dt>
              <dd class="min-w-0 break-words text-fg-muted">
                <NuxtLink
                  v-if="fact.to"
                  :to="fact.to"
                  class="text-fg underline decoration-line underline-offset-[3px]"
                ><template
                  v-for="(part, i) in fact.parts ?? [fact.value]"
                  :key="i"
                >{{ part }}<wbr></template></NuxtLink>
                <span
                  v-else
                  :class="fact.mono && 'font-mono text-xs tracking-mono'"
                >{{ fact.value }}</span>
              </dd>
            </template>
          </dl>
          <details class="mt-2">
            <summary class="cursor-pointer text-sm text-fg-muted hover:text-fg">
              Whole event
            </summary>
            <pre class="mt-2 max-h-[320px] overflow-auto rounded-xl bg-sunken p-3.5 font-mono text-xs tracking-mono text-fg-muted">{{ JSON.stringify(row.run.trigger_event, null, 2) }}</pre>
          </details>
        </div>
      </div>
    </li>
  </ol>
</template>
