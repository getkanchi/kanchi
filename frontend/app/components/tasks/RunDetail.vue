<script setup lang="ts">
/**
 * One run, the same beside the task list and on its own page (the design's run panel, no tabs):
 * its state, task, time and worker, its ID; Rerun and Resolve with what happened already under
 * them; then in a developer's order its traceback (when it failed), its arguments, its attempts,
 * and what every run of the task shares. Kanchi shows what happened; whether to rerun is the
 * developer's call (plans/run-page.md in the design repository).
 */
import { computed, ref, toRef, watch } from 'vue'
import { ArrowRight, Check, ChevronDown, Copy, RotateCw, X } from 'lucide-vue-next'
import type { TaskEvent } from '~/services/apiClient'
import { Button } from '~/components/ui/button'
import TaskStatus from '~/components/TaskStatus.vue'
import RunTraceback from '~/components/tasks/RunTraceback.vue'
import { taskListPath } from '~/components/shell/navigation'
import { useCopy } from '~/composables/useCopy'
import { formatRowTime, formatRuntime, formatShortTime, splitModule } from '~/utils/taskFormat'
import { parseTraceback } from '~/utils/traceback'
import { cutText, hasCut, pyBlock } from '~/utils/pyRepr'
import { runTimeline } from '~/utils/runTimeline'

const props = withDefaults(defineProps<{
  task: TaskEvent
  /** The run's events when the host already read them (the run page). */
  events?: TaskEvent[]
  /** Beside the list (with Close) or on its own page. */
  mode?: 'panel' | 'page'
}>(), {
  events: undefined,
  mode: 'panel',
})

const emit = defineEmits<{
  close: []
  rerun: [task: TaskEvent]
  /** Show another run (a rerun, or the run this one reran). */
  open: [taskId: string]
}>()

const context = useRunContext(toRef(props, 'task'), toRef(props, 'events'))
const resolution = useRunResolution()
/** The run with a resolution made here applied. */
const shown = computed(() => resolution.view(props.task))
const name = computed(() => splitModule(props.task.task_name))
const bad = computed(() => props.task.event_type === 'task-failed' || Boolean(props.task.is_orphan))

const { copyToClipboard, isCopied } = useCopy()
const idCopied = computed(() => isCopied(`run-id-${props.task.task_id}`))

/* ---- what happened already ---- */

const hms = (t: string | null | undefined) => formatRowTime(t)
const lastRerun = computed(() => {
  const reruns = props.task.rerun_by || []
  return reruns.length ? reruns[reruns.length - 1]! : null
})
function outcome(run: TaskEvent): string {
  if (run.event_type === 'task-succeeded') return 'worked'
  if (run.event_type === 'task-failed' || run.is_orphan) return bad.value ? 'failed again' : 'failed'
  if (run.event_type === 'task-revoked') return 'revoked'
  return 'running'
}

/* ---- traceback ---- */

const trace = computed(() => props.task.event_type === 'task-failed' ? parseTraceback(props.task.traceback, props.task.exception) : null)
const raisedAt = computed(() => trace.value?.own[0] ?? trace.value?.library[0] ?? null)
const traceOpen = ref(false)
watch(() => props.task.task_id, () => {
  traceOpen.value = false
})
const orphanLine = computed(() => {
  const t = props.task
  if (!t.is_orphan) return ''
  const who = t.hostname ? `Worker ${t.hostname}` : 'Its worker'
  return `${who} went offline while the task was running. Kanchi marked it orphaned${t.orphaned_at ? ` at ${hms(t.orphaned_at)}` : ''}.`
})

/*
 * One of many: the task failed (or was orphaned) more than once in the last 6 hours, by the
 * dashboard's count over its default range, so the card and the task list's sentence give the
 * same number and time; since it became unusual when it did. Kanchi does not group failures
 * by their error yet, so the card counts the task's failures, not this error's.
 */
const many = computed(() => {
  const f = bad.value ? context.failing.value : null
  if (!f) return null
  const count = f.unusual_since ? (f.count_since ?? f.count) : f.count
  return count >= 2 ? { count, since: f.unusual_since ?? f.first_at } : null
})
const manyLink = computed(() => ({
  path: taskListPath,
  query: { filters: `state:${props.task.is_orphan ? 'ORPHANED' : 'FAILED'};task:${props.task.task_name}` },
}))
const errorText = computed(() => {
  if (trace.value) return trace.value.type ? `${trace.value.type}: ${trace.value.message}` : trace.value.message
  return orphanLine.value
})

/* ---- arguments ---- */

const cut = computed(() => hasCut(props.task.args) || hasCut(props.task.kwargs))
const cutArgs = computed(() => cut.value ? cutText(props.task.args || [], props.task.kwargs || {}) : '')
const positional = computed(() => (props.task.args || []).map((v, i) => ({ key: `[${i}] `, text: pyBlock(v) })))
const keywords = computed(() => Object.entries(props.task.kwargs || {}).map(([k, v]) => ({ key: `${k}=`, text: pyBlock(v, k.length + 1) })))

/* ---- timeline ---- */

const timeline = computed(() => {
  if (props.task.event_type === 'task-sent' || props.task.event_type === 'task-received') return null
  const list = context.events.value.length ? context.events.value : [props.task]
  return runTimeline(list, { orphanedAt: props.task.is_orphan ? props.task.orphaned_at : null, runtime: props.task.runtime })
})
const waterfall = computed(() => {
  const t = timeline.value
  if (!t || t.total <= 0) return []
  // One colour for the run: red when it failed, blue while it runs, grey otherwise.
  const colour = bad.value ? 'var(--danger)' : props.task.event_type === 'task-started' ? 'var(--accent)' : 'var(--fg-muted)'
  let x = 0
  return t.attempts.map((a, i) => {
    const left = (x / t.total) * 100
    const wait = (a.wait / t.total) * 100
    const run = ((a.run ?? 0) / t.total) * 100
    x += a.wait + (a.run ?? 0)
    const end = left + wait + run
    return {
      label: t.attempts.length > 1 ? `Attempt ${i + 1}` : 'Run',
      left,
      wait,
      run,
      hasRun: a.run !== null,
      colour,
      text: a.run === null ? 'waiting' : formatRuntime(a.run),
      labelStyle: end > 80 ? { right: `${100 - left - wait}%` } : { left: `${end}%` },
    }
  })
})

/* ---- every run of the task ---- */

const usual = computed(() => {
  const s = context.stats.value
  // Five runs or more, or "usual" says nothing.
  return s && s.runtime_p95 !== null && s.runtime_p95 !== undefined && (s.runtime_runs ?? 0) >= 5 ? s.runtime_p95 : null
})
const queue = computed(() => props.task.queue || props.task.routing_key || '')
</script>

<template>
  <section
    class="flex min-h-0 min-w-0 flex-col"
    :class="mode === 'panel' ? 'h-full' : ''"
    aria-label="Task run"
    data-testid="task-run-panel"
  >
    <header
      class="flex-none"
      :class="mode === 'panel' ? 'pl-5 pr-3 pt-3.5' : ''"
    >
      <div class="flex items-center gap-1.5">
        <TaskStatus
          :status="task.event_type"
          :orphaned="task.is_orphan"
          class="mr-auto"
        />
        <Button
          v-if="mode === 'panel'"
          variant="ghost"
          size="icon"
          aria-label="Close"
          @click="emit('close')"
        >
          <X />
        </Button>
      </div>
      <h2
        class="mt-2 break-words font-semibold tracking-heading text-fg"
        :class="mode === 'page' ? 'text-2xl' : 'text-lg'"
        :title="task.task_name"
      >
        {{ name.short }}
      </h2>
      <p class="mt-0.5 text-fg-muted">
        <span class="tabular-nums">{{ hms(task.timestamp) }}</span>{{ task.hostname ? ` on ${task.hostname}` : ', not picked up yet' }}
      </p>
      <button
        type="button"
        class="mt-0.5 flex max-w-full items-center gap-1.5 font-mono text-xs leading-5 tracking-mono text-fg-subtle transition-colors duration-fast hover:text-fg-muted"
        aria-label="Copy task ID"
        @click="copyToClipboard(task.task_id, `run-id-${task.task_id}`)"
      >
        <span class="truncate">{{ task.task_id }}</span>
        <Check
          v-if="idCopied"
          class="size-[13px] shrink-0"
        />
        <Copy
          v-else
          class="size-[13px] shrink-0"
        />
      </button>

      <!-- One of many failures of this task: what they share is on the list of them. -->
      <NuxtLink
        v-if="many"
        :to="manyLink"
        class="mr-2 mt-3.5 grid grid-cols-[minmax(0,1fr)_16px] items-center gap-x-2.5 gap-y-1 rounded-xl px-3 py-2.5 text-fg shadow-ring transition-colors duration-fast hover:bg-hover"
        data-testid="run-many"
      >
        <span class="line-clamp-2 break-words">{{ errorText }}</span>
        <ArrowRight class="row-span-2 size-3.5 text-fg-subtle" />
        <span class="text-fg-subtle">One of {{ many.count.toLocaleString('en-US') }} failures since <span class="tabular-nums">{{ formatShortTime(many.since) }}</span></span>
      </NuxtLink>

      <div class="mt-3.5 flex flex-wrap gap-1.5">
        <Button
          variant="primary"
          @click="emit('rerun', task)"
        >
          <RotateCw />
          Rerun
        </Button>
        <Button
          v-if="bad && !shown.resolved"
          :disabled="resolution.busy.value"
          @click="resolution.toggle(task)"
        >
          <Check />
          Resolve
        </Button>
      </div>

      <!-- What happened already, before anyone reruns it again. -->
      <div
        v-if="lastRerun || task.rerun_of || shown.resolved"
        class="mr-2 mt-2.5 grid gap-1.5 text-fg-muted"
        data-testid="run-history"
      >
        <p
          v-if="lastRerun"
          class="flex items-start gap-2"
        >
          <RotateCw class="mt-0.5 size-4 shrink-0" />
          <span>{{ (task.rerun_count ?? 0) > 1 ? `Rerun ${task.rerun_count} times, last at` : 'Rerun at' }} <span class="tabular-nums">{{ hms(lastRerun.timestamp) }}</span>, {{ outcome(lastRerun) }}.
            <button
              type="button"
              class="text-fg underline decoration-line underline-offset-[3px]"
              @click="emit('open', lastRerun.task_id)"
            >Open</button></span>
        </p>
        <p
          v-if="task.rerun_of"
          class="flex items-start gap-2"
        >
          <RotateCw class="mt-0.5 size-4 shrink-0" />
          <span>A rerun of the run from <span class="tabular-nums">{{ hms(task.rerun_of.timestamp) }}</span>.
            <button
              type="button"
              class="text-fg underline decoration-line underline-offset-[3px]"
              @click="emit('open', task.rerun_of.task_id)"
            >Open</button></span>
        </p>
        <p
          v-if="shown.resolved"
          class="flex items-start gap-2"
        >
          <Check class="mt-0.5 size-4 shrink-0" />
          <span>Resolved{{ shown.resolved_by ? ` by ${shown.resolved_by}` : '' }}<template v-if="shown.resolved_at"> at <span class="tabular-nums">{{ hms(shown.resolved_at) }}</span></template>.</span>
        </p>
      </div>
      <p
        v-if="resolution.error.value"
        class="mt-2 text-danger"
        role="alert"
      >
        {{ resolution.error.value }}
      </p>
    </header>

    <div
      class="min-h-0 flex-1"
      :class="mode === 'panel' ? 'overflow-y-auto px-5 pb-7 pt-[18px]' : 'pt-[18px]'"
    >
      <!-- Why it stopped: the traceback when it failed, Kanchi's reason when it was orphaned. One
           of many failures folds its traceback below; the card above says what they share. -->
      <template v-if="trace && !many">
        <div class="mb-2.5 flex items-baseline justify-between gap-3 font-semibold text-fg">
          Traceback
          <span
            v-if="raisedAt"
            class="min-w-0 truncate font-mono text-xs font-normal tracking-mono text-fg-subtle"
          >{{ raisedAt.file }}:{{ raisedAt.line }} in {{ raisedAt.func }}</span>
        </div>
        <RunTraceback :trace="trace" />
      </template>
      <div
        v-else-if="orphanLine && !many"
        class="rounded-xl bg-danger-bg px-3.5 py-3 shadow-[inset_0_0_0_1px_var(--danger-border)]"
        data-testid="run-error"
      >
        <b class="font-semibold text-danger">Orphaned</b>
        <p class="mt-0.5 break-words">
          {{ orphanLine }}
        </p>
      </div>

      <!-- Its arguments -->
      <div
        class="mb-2.5 flex justify-between font-semibold text-fg"
        :class="(trace || orphanLine) && !many ? 'mt-[22px]' : ''"
      >
        Arguments
      </div>
      <template v-if="cut">
        <div class="overflow-auto rounded-xl bg-sunken px-3.5 py-3 font-mono text-xs leading-5 tracking-mono shadow-[inset_0_0_0_1px_var(--border-subtle)]">
          <pre class="m-0 whitespace-pre-wrap break-all font-[inherit]">{{ cutArgs }}…</pre>
        </div>
        <p class="mt-2 text-fg-subtle">
          Celery cut the arguments at <span class="font-mono text-xs tracking-mono">app.amqp.argsrepr_maxsize</span> characters (1,024 unless the app changed it). Kanchi has only this part.
        </p>
      </template>
      <div
        v-else-if="positional.length || keywords.length"
        class="grid gap-y-1.5 overflow-auto rounded-xl bg-sunken px-3.5 py-3 font-mono text-xs leading-5 tracking-mono shadow-[inset_0_0_0_1px_var(--border-subtle)]"
        data-testid="run-arguments"
      >
        <div
          v-for="row in [...positional, ...keywords]"
          :key="row.key"
          class="grid grid-cols-[max-content_minmax(0,1fr)]"
        >
          <span class="whitespace-pre text-fg-subtle">{{ row.key }}</span>
          <pre class="m-0 whitespace-pre-wrap break-all font-[inherit]">{{ row.text }}</pre>
        </div>
      </div>
      <p
        v-else
        class="text-fg-subtle"
      >
        No arguments
      </p>

      <!-- Its attempts -->
      <template v-if="waterfall.length">
        <div class="mb-2.5 mt-[22px] flex justify-between font-semibold text-fg">
          {{ waterfall.length > 1 ? 'Attempts' : 'Timeline' }}
          <span class="font-normal text-fg-subtle">{{ formatRuntime(timeline!.total) }} in total</span>
        </div>
        <div data-testid="run-timeline">
          <div class="ml-[92px] flex justify-between pb-1 text-2xs text-fg-subtle">
            <span>0 s</span><span>{{ formatRuntime(timeline!.total / 2) }}</span><span>{{ formatRuntime(timeline!.total) }}</span>
          </div>
          <div
            v-for="row in waterfall"
            :key="row.label"
            class="grid h-control-md grid-cols-[80px_1fr] items-center gap-3"
          >
            <span class="text-fg-muted">{{ row.label }}</span>
            <div class="run-track relative h-full">
              <i
                class="absolute top-[15px] h-0.5 rounded-xs bg-[repeating-linear-gradient(90deg,var(--fg-subtle)_0_3px,transparent_3px_6px)]"
                :style="{ left: `${row.left}%`, width: `${row.wait}%` }"
              />
              <i
                v-if="row.hasRun"
                class="absolute top-[9px] h-3.5 min-w-[3px] rounded-sm opacity-90"
                :style="{ left: `${row.left + row.wait}%`, width: `${row.run}%`, background: row.colour }"
              />
              <em
                class="absolute top-1.5 whitespace-nowrap bg-surface px-1.5 text-2xs not-italic text-fg-muted"
                :style="row.labelStyle"
              >{{ row.text }}</em>
            </div>
          </div>
        </div>
      </template>

      <!-- One of many: its traceback, folded -->
      <template v-if="trace && many">
        <button
          type="button"
          class="mb-2.5 mt-[22px] flex w-full items-baseline gap-3 text-left"
          :aria-expanded="traceOpen"
          @click="traceOpen = !traceOpen"
        >
          <span class="font-semibold text-fg">Traceback</span>
          <span class="ml-auto inline-flex min-w-0 items-center gap-2 text-fg-subtle hover:text-fg-muted">
            <span
              v-if="raisedAt"
              class="truncate font-mono text-xs tracking-mono"
            >{{ raisedAt.file }}:{{ raisedAt.line }}</span>
            <ChevronDown
              class="size-3 shrink-0 transition-transform duration-base"
              :class="traceOpen ? 'rotate-180' : ''"
            />
          </span>
        </button>
        <RunTraceback
          v-if="traceOpen"
          :trace="trace"
        />
      </template>

      <!-- Progress, on the run page, for a task that reports it -->
      <slot name="after-timeline" />

      <!-- What every run of this task shares -->
      <div class="mb-2.5 mt-[22px] font-semibold text-fg">
        Every run of this task
      </div>
      <dl class="grid grid-cols-[104px_minmax(0,1fr)] gap-y-2">
        <template v-if="name.module">
          <dt class="text-fg-subtle">
            Module
          </dt>
          <dd class="break-words">
            {{ name.module }}
          </dd>
        </template>
        <template v-if="queue">
          <dt class="text-fg-subtle">
            Queue
          </dt>
          <dd class="break-words">
            {{ queue }}
          </dd>
        </template>
        <template v-if="usual !== null">
          <dt class="text-fg-subtle">
            Usual runtime
          </dt>
          <dd class="tabular-nums">
            up to {{ formatRuntime(usual) }}
          </dd>
        </template>
      </dl>
    </div>
  </section>
</template>

<style scoped>
/* The waterfall's track: lines at its start, middle and end. */
.run-track {
  background:
    linear-gradient(var(--border-subtle), var(--border-subtle)) 0 0 / 1px 100% no-repeat,
    linear-gradient(var(--border-subtle), var(--border-subtle)) 50% 0 / 1px 100% no-repeat,
    linear-gradient(var(--border-subtle), var(--border-subtle)) 100% 0 / 1px 100% no-repeat;
}
</style>
