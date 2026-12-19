<script setup lang="ts">
/**
 * Several reruns, followed to the end (the design's problem page): how many finished while they
 * run, that they continue when someone leaves, and how they went. Resolving says nothing ran.
 */
import { computed } from 'vue'
import { X } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import TaskStatus from '~/components/TaskStatus.vue'

const reruns = useRerunsStore()
const b = computed(() => reruns.batch)
const p = computed(() => reruns.batchProgress)
const n = (value: number) => value.toLocaleString('en-US')

const view = computed(() => {
  const batch = b.value
  const progress = p.value
  if (!batch || !progress) return null
  const left = batch.leftOut ? `${n(batch.leftOut)} ${batch.leftOut === 1 ? 'has' : 'have'} cut-off arguments and ${batch.leftOut === 1 ? 'was' : 'were'} left out.` : ''
  const skipped = batch.skipped ? `${n(batch.skipped)} ${batch.skipped === 1 ? 'was' : 'were'} not sent${batch.skipReason ? `: ${batch.skipReason}` : '.'}` : ''
  const notes = [left, skipped].filter(Boolean).join(' ')
  if (batch.kind === 'resolve') {
    if (batch.state === 'sending') return { status: 'task-started', title: 'Resolving', text: '' }
    if (batch.state === 'not-sent') return { status: 'task-failed', title: 'Kanchi did not resolve them', text: batch.reason ?? '' }
    return { status: 'task-succeeded', title: `${n(batch.resolved)} ${batch.resolved === 1 ? 'failure' : 'failures'} resolved`, text: 'Nothing was run.' }
  }
  if (batch.state === 'sending') return { status: 'task-started', title: 'Rerunning', text: '' }
  if (batch.state === 'not-sent') return { status: 'task-failed', title: 'Kanchi did not rerun them', text: [batch.reason, notes].filter(Boolean).join(' ') }
  if (batch.state === 'running') {
    return { status: 'task-started', title: `${n(progress.finished)} of ${n(progress.of)} finished`, text: 'You can leave this page. The reruns continue.', bar: progress.finished / progress.of }
  }
  if (!progress.failed) return { status: 'task-succeeded', title: progress.of === 1 ? 'It worked' : `All ${n(progress.of)} reruns succeeded`, text: notes }
  if (!progress.worked) return { status: 'task-failed', title: progress.of === 1 ? 'It failed again' : `All ${n(progress.of)} reruns failed`, text: notes }
  return { status: 'task-failed', title: `${n(progress.failed)} of ${n(progress.of)} reruns failed`, text: [`${n(progress.worked)} worked.`, notes].filter(Boolean).join(' ') }
})
</script>

<template>
  <section
    v-if="view"
    class="relative mb-2.5 flex flex-wrap items-center gap-3 overflow-hidden rounded-2xl bg-raised py-3.5 pl-[18px] pr-4 shadow-raised"
    role="status"
    data-testid="rerun-strip"
  >
    <div class="min-w-0 flex-[1_1_220px]">
      <b class="flex items-center gap-2 text-base font-semibold">
        <TaskStatus
          :status="view.status"
          icon-only
        />
        {{ view.title }}
      </b>
      <p
        v-if="view.text"
        class="mt-px max-w-[74ch] text-fg-muted"
      >
        {{ view.text }}
      </p>
    </div>
    <Button
      v-if="b && b.state !== 'running' && b.state !== 'sending'"
      variant="ghost"
      size="icon"
      aria-label="Dismiss"
      @click="reruns.dismissBatch()"
    >
      <X />
    </Button>
    <i
      v-if="view.bar !== undefined"
      class="absolute bottom-0 left-0 h-0.5 bg-fg-muted transition-[width] duration-base ease-linear"
      :style="{ width: `${view.bar * 100}%` }"
    />
  </section>
</template>
