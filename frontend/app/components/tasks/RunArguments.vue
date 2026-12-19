<script setup lang="ts">
/**
 * A run's arguments, read as a tree, and edited in place for a rerun (the design's "Edit and
 * rerun" and "Fill in the cut-off part"): the same rows become inputs, what changed is listed,
 * and the button says what will be sent. Arguments Kanchi could not read as values stay the
 * monospace text Celery reported.
 */
import { computed, ref, watch } from 'vue'
import type { TaskEvent } from '~/services/apiClient'
import { Button } from '~/components/ui/button'
import ArgTree from '~/components/tasks/ArgTree.vue'
import { useCopy } from '~/composables/useCopy'
import { countMarkers, diffArgs, isUnreadable, type ArgPair } from '~/utils/argTree'
import { isRestEntry } from '~/utils/payload'
import { pyBlock, hasCut } from '~/utils/pyRepr'
import { describeRequestError } from '~/utils/requestError'

export interface RerunReview {
  mode: 'edit' | 'fix'
  fingerprint: string
  base: ArgPair
}

const props = defineProps<{
  task: TaskEvent
  /** Set while someone edits the arguments for a rerun. */
  review: RerunReview | null
}>()

const emit = defineEmits<{ cancel: [], sent: [] }>()

const reruns = useRerunsStore()
const { copyToClipboard, isCopied } = useCopy()

const given = computed<ArgPair>(() => [props.task.args || [], props.task.kwargs || {}])
const cut = computed(() => hasCut(props.task.args) || hasCut(props.task.kwargs))
/** Kanchi could not read some value: the text Celery reported, as before. */
const unreadable = computed(() => [...given.value[0], ...Object.values(given.value[1])].some(isUnreadable))
const block = computed(() => [
  ...given.value[0].map((v, i) => ({ key: `[${i}] `, text: pyBlock(v) })),
  ...Object.entries(given.value[1]).map(([k, v]) => (isRestEntry(k, v) ? { key: '', text: '...' } : { key: `${k}=`, text: pyBlock(v, k.length + 1) })),
])

/* ---- editing ---- */

const current = ref<ArgPair>([[], {}])
const raw = ref(false)
const rawArgs = ref('')
const rawKwargs = ref('')
const rawError = ref('')
const invalid = ref(0)
const sendError = ref('')
const sending = ref(false)

watch(() => props.review, (review) => {
  if (!review) return
  // Arguments are JSON (typed values and markers too); a copy to edit, not the review's.
  current.value = JSON.parse(JSON.stringify(review.base))
  raw.value = false
  rawError.value = ''
  invalid.value = 0
  sendError.value = ''
}, { immediate: true })

function toggleRaw() {
  if (!raw.value) {
    rawArgs.value = JSON.stringify(current.value[0], null, 2)
    rawKwargs.value = JSON.stringify(current.value[1], null, 2)
    rawError.value = ''
    raw.value = true
  } else if (!rawError.value) {
    raw.value = false
  }
}
function readRaw() {
  try {
    const args = JSON.parse(rawArgs.value)
    if (!Array.isArray(args)) throw new Error('Positional arguments must be a list.')
    let kwargs: unknown
    try {
      kwargs = JSON.parse(rawKwargs.value || '{}')
    } catch (err) {
      throw new Error(`Keyword arguments: ${(err as Error).message}`, { cause: err })
    }
    if (!kwargs || typeof kwargs !== 'object' || Array.isArray(kwargs)) throw new Error('Keyword arguments must be an object.')
    current.value = [args, kwargs as Record<string, unknown>]
    rawError.value = ''
  } catch (err) {
    rawError.value = (err as Error).message
  }
}

const changes = computed(() => (props.review ? diffArgs(props.review.base, current.value) : []))
const left = computed(() => countMarkers(current.value))
const problem = computed(() => {
  if (raw.value && rawError.value) return rawError.value
  if (!raw.value && invalid.value) return `Fix the ${invalid.value > 1 ? `${invalid.value} values` : 'value'} marked above to rerun.`
  return ''
})
const sendLabel = computed(() => {
  const n = changes.value.length
  if (props.review?.mode === 'fix') {
    return left.value && !problem.value ? `${left.value} ${cut.value ? 'cut-off' : 'missing'} value${left.value > 1 ? 's' : ''} left` : 'Rerun with these arguments'
  }
  return n ? `Rerun with ${n} change${n === 1 ? '' : 's'}` : 'Rerun with changes'
})
const canSend = computed(() => !problem.value && !sending.value
  && (props.review?.mode === 'edit' ? changes.value.length > 0 : left.value === 0))

async function send() {
  if (!props.review || !canSend.value) return
  sending.value = true
  sendError.value = ''
  try {
    await reruns.rerunWith(props.task, props.review, current.value, props.review.mode === 'fix' ? 'repaired' : 'edited')
    emit('sent')
  } catch (err) {
    sendError.value = describeRequestError(err).summary
  } finally {
    sending.value = false
  }
}

function copyJson() {
  void copyToClipboard(JSON.stringify({ args: given.value[0], kwargs: given.value[1] }, null, 2), `args-${props.task.task_id}`)
}
</script>

<template>
  <!-- Editing for a rerun -->
  <div
    v-if="review"
    data-testid="rerun-editor"
  >
    <div class="mb-2.5 flex items-baseline justify-between gap-3 font-semibold text-fg">
      {{ review.mode === 'fix' ? (cut ? 'Fill in the cut-off part' : 'Fill in what Kanchi could not read') : 'Edit and rerun' }}
      <button
        type="button"
        class="font-normal text-fg underline decoration-line underline-offset-[3px] disabled:opacity-50"
        :disabled="raw && Boolean(rawError)"
        @click="toggleRaw"
      >
        {{ raw ? 'Edit as fields' : 'Edit as JSON' }}
      </button>
    </div>
    <p
      v-if="review.mode === 'fix' && cut"
      class="-mt-1 mb-3 text-fg-subtle"
    >
      Everything after the cut is missing, including any values that came after it.
    </p>
    <div
      v-if="raw"
      class="grid gap-1.5"
    >
      <label
        class="mt-1 text-fg-subtle"
        for="rerun-args"
      >Positional arguments</label>
      <textarea
        id="rerun-args"
        v-model="rawArgs"
        spellcheck="false"
        :rows="Math.min(14, rawArgs.split('\n').length + 1)"
        class="w-full resize-y rounded-lg border border-line-control bg-sunken p-[9px] font-mono text-xs leading-5 tracking-mono text-fg"
        @input="readRaw"
      />
      <label
        class="mt-1 text-fg-subtle"
        for="rerun-kwargs"
      >Keyword arguments</label>
      <textarea
        id="rerun-kwargs"
        v-model="rawKwargs"
        spellcheck="false"
        :rows="Math.min(8, rawKwargs.split('\n').length + 1)"
        class="w-full resize-y rounded-lg border border-line-control bg-sunken p-[9px] font-mono text-xs leading-5 tracking-mono text-fg"
        @input="readRaw"
      />
    </div>
    <ArgTree
      v-else
      v-model:value="current"
      :base="review.base"
      editing
      @invalid="invalid = $event"
    />

    <p
      v-if="problem || sendError"
      class="mt-2.5 text-danger"
      role="alert"
    >
      {{ problem || sendError }}
    </p>
    <template v-if="changes.length && !(raw && rawError)">
      <div class="mb-2.5 mt-[22px] flex justify-between font-semibold text-fg">
        What you changed
        <span class="font-normal text-fg-subtle">{{ changes.length }}</span>
      </div>
      <div class="grid grid-cols-[max-content_minmax(0,1fr)] gap-x-3.5 gap-y-1.5">
        <template
          v-for="change in changes.slice(0, 8)"
          :key="change.path"
        >
          <span class="font-mono text-xs tracking-mono text-fg-muted">{{ change.path }}</span>
          <span class="break-words font-mono text-xs tracking-mono">{{ change.before === 'nothing' ? `added ${change.after}` : change.after === 'nothing' ? `${change.before} removed` : `${change.before} → ${change.after}` }}</span>
        </template>
        <template v-if="changes.length > 8">
          <span />
          <span class="text-fg-subtle">and {{ changes.length - 8 }} more</span>
        </template>
      </div>
    </template>
    <div class="mt-3.5 flex flex-wrap gap-1.5">
      <Button
        variant="primary"
        :disabled="!canSend"
        @click="send"
      >
        {{ sendLabel }}
      </Button>
      <Button @click="emit('cancel')">
        Cancel
      </Button>
    </div>
  </div>

  <!-- Reading -->
  <template v-else>
    <div class="mb-2.5 flex items-baseline justify-between gap-3 font-semibold text-fg">
      Arguments
      <button
        v-if="!unreadable && (given[0].length || Object.keys(given[1]).length)"
        type="button"
        class="font-normal text-fg-subtle hover:text-fg-muted"
        @click="copyJson"
      >
        {{ isCopied(`args-${task.task_id}`) ? 'Copied' : 'Copy as JSON' }}
      </button>
    </div>
    <div
      v-if="unreadable"
      class="grid gap-y-1.5 overflow-auto rounded-xl bg-sunken px-3.5 py-3 font-mono text-xs leading-5 tracking-mono shadow-[inset_0_0_0_1px_var(--border-subtle)]"
      data-testid="run-arguments"
    >
      <div
        v-for="row in block"
        :key="row.key"
        class="grid grid-cols-[max-content_minmax(0,1fr)]"
      >
        <span class="whitespace-pre text-fg-subtle">{{ row.key }}</span>
        <pre class="m-0 whitespace-pre-wrap break-all font-[inherit]">{{ row.text }}</pre>
      </div>
    </div>
    <div
      v-else
      data-testid="run-arguments"
    >
      <ArgTree :value="given" />
    </div>
    <p
      v-if="cut"
      class="mt-2.5 text-fg-subtle"
    >
      Celery cut the arguments at <span class="font-mono text-xs tracking-mono">app.amqp.argsrepr_maxsize</span> characters (1,024 unless the app changed it). Kanchi has only this part.
    </p>
  </template>
</template>
