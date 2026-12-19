<script setup lang="ts">
/**
 * What the selected runs can do, counted before anything runs (the design's problem page):
 * "Resolve 3" marks failures handled and runs nothing; "Rerun 12" reruns those whose arguments
 * Kanchi has whole. Runs with cut-off arguments are left out and counted.
 */
import { computed } from 'vue'
import { X } from 'lucide-vue-next'
import type { TaskEvent } from '~/services/apiClient'
import { Button } from '~/components/ui/button'
import { countMarkers, isCut } from '~/utils/argTree'

const props = defineProps<{
  selected: TaskEvent[]
  /** Selected ids the page does not show any more (still counted). */
  selectedCount: number
  maxSelectionSize: number
}>()

const emit = defineEmits<{ clear: [] }>()

const reruns = useRerunsStore()
const resolution = useRunResolution()

const needsInput = (t: TaskEvent) => countMarkers([t.args || [], t.kwargs || {}]) > 0
const ready = computed(() => props.selected.filter(t => !needsInput(t)))
const leftOut = computed(() => props.selected.length - ready.value.length)
const allCut = computed(() => props.selected.filter(needsInput).every(t => [...(t.args || []), ...Object.values(t.kwargs || {})].some(function cutIn(v: unknown): boolean {
  return isCut(v) || (Boolean(v) && typeof v === 'object' && Object.values(v as object).some(cutIn))
})))
const leftOutSentence = computed(() => {
  const one = leftOut.value === 1
  const why = allCut.value
    ? (one ? 'has cut-off arguments' : 'have cut-off arguments')
    : (one ? 'needs arguments filled in' : 'need arguments filled in')
  return `${leftOut.value} ${why} and ${one ? 'is' : 'are'} left out of a rerun.`
})
const resolvable = computed(() => props.selected.filter(t => resolution.resolvable(t) && !resolution.view(t).resolved))
const overLimit = computed(() => props.selectedCount > props.maxSelectionSize)
const busy = computed(() => reruns.batch?.state === 'sending')

async function rerunAll() {
  const ids = ready.value.map(t => t.task_id)
  const left = leftOut.value
  emit('clear')
  await reruns.rerunMany(ids, left)
}
async function resolveAll() {
  const ids = resolvable.value.map(t => t.task_id)
  emit('clear')
  await reruns.resolveMany(ids)
}
</script>

<template>
  <div
    v-if="selectedCount > 0"
    class="sticky top-0 z-20 mb-2 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-raised px-3 py-2 shadow-raised"
    data-testid="selection-bar"
  >
    <div class="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-0.5">
      <p class="font-medium tabular-nums text-fg">
        {{ selectedCount }} selected
      </p>
      <p
        v-if="overLimit"
        class="text-danger"
      >
        Kanchi reruns or resolves up to {{ maxSelectionSize }} at once. Remove {{ selectedCount - maxSelectionSize }}.
      </p>
      <p
        v-else-if="leftOut"
        class="text-fg-subtle"
      >
        {{ leftOutSentence }}
      </p>
    </div>

    <div class="flex flex-wrap items-center gap-1.5">
      <Button
        v-if="resolvable.length"
        :disabled="overLimit || busy"
        @click="resolveAll"
      >
        Resolve {{ resolvable.length }}
      </Button>
      <Button
        v-if="ready.length"
        variant="primary"
        :disabled="overLimit || busy"
        @click="rerunAll"
      >
        Rerun {{ ready.length }}
      </Button>
      <Button
        variant="ghost"
        size="icon"
        aria-label="Clear selection"
        @click="emit('clear')"
      >
        <X />
      </Button>
    </div>
  </div>
</template>
