<script setup lang="ts">
/**
 * One argument in the argument tree: a value on one row (read, or an input when editing), or a
 * list or dict that opens. Rows keep their place between reading and editing.
 */
import { computed, inject, nextTick, onMounted, ref, watch } from 'vue'
import { Check, ChevronRight, Copy, Plus, RotateCw, X } from 'lucide-vue-next'
import { argTreeKey } from '~/components/tasks/argTreeContext'
import {
  EDIT_LIST_SHOWN, LIST_SHOWN, countMarkers, cutFragment, entries, getAt, inputText, isBranch, isCut, isMarker, leafKind,
  parseInput, preview, same, startsOpen, type Path,
} from '~/utils/argTree'
import { pyLine } from '~/utils/pyRepr'
import { getPlaceholderOriginal, isRestEntry, isTypedValue, typedValueHint } from '~/utils/payload'

defineOptions({ name: 'ArgNode' })

const props = defineProps<{
  value: unknown
  path: Path
  label: string
}>()

const ctx = inject(argTreeKey)!
const key = computed(() => JSON.stringify(props.path))
const branch = computed(() => isBranch(props.value))
const baseValue = computed(() => (ctx.base.value ? getAt(ctx.base.value, props.path) : undefined))
const changed = computed(() => ctx.editing.value && ctx.base.value !== null && !same(baseValue.value, props.value))
const inList = computed(() => props.path.length > 2 && Array.isArray(getAt(ctx.current.value, props.path.slice(0, -1))))
/**
 * A dict's `...` entry: Celery cut there, and what followed is missing. It is no argument, so it
 * takes no value; for a rerun it is removed (sent without what followed) or replaced as JSON.
 */
const rest = computed(() => !Array.isArray(getAt(ctx.current.value, props.path.slice(0, -1)))
  && isRestEntry(props.path[props.path.length - 1], props.value))

/* ---- a list or dict ---- */

const open = computed(() => {
  const set = ctx.toggled.value
  if (set.has(key.value)) return !startsOpen(props.path, props.value, ctx.current.value, ctx.base.value ?? undefined)
  return startsOpen(props.path, props.value, ctx.current.value, ctx.base.value ?? undefined)
})
const items = computed(() => (branch.value ? entries(props.value as unknown[] | Record<string, unknown>) : []))
const holdsWork = (i: string | number, item: unknown) => countMarkers(item) > 0
  || (ctx.base.value !== null && !same(getAt(ctx.base.value, [...props.path, i]), item))
const shown = computed(() => {
  if (!Array.isArray(props.value) || ctx.allShown.value.has(key.value)) return items.value
  const n = items.value.length
  // Editing: the last three, where new items go, and every item with a cut-off part or a
  // change; the earlier ones fold above them. Reading: the first ten, and any later item
  // that holds a cut-off part.
  if (ctx.editing.value) {
    if (n <= EDIT_LIST_SHOWN) return items.value
    return items.value.filter(([i, item], at) => at >= n - 3 || holdsWork(i, item))
  }
  if (n <= LIST_SHOWN) return items.value
  return items.value.filter(([i, item], at) => at < LIST_SHOWN || holdsWork(i, item))
})
const hidden = computed(() => items.value.length - shown.value.length)
const childLabel = (k: string | number) => (Array.isArray(props.value) ? `[${k}]` : String(k))

/* ---- a value ---- */

const kind = computed(() => leafKind(props.value))
const text = computed(() => {
  if (rest.value) return ''
  if (isCut(props.value)) return `${cutFragment(props.value)}…`
  if (isMarker(props.value)) return getPlaceholderOriginal(props.value) ?? '…'
  return pyLine(props.value)
})
const draft = ref(inputText(props.value))
watch(() => props.value, (value) => {
  // Keep what someone typed into a number that is not one yet.
  if (!ctx.invalid.value.has(key.value)) draft.value = inputText(value)
})
function typed(event: Event) {
  const el = event.target as HTMLInputElement | HTMLSelectElement
  draft.value = el.value
  const parsed = parseInput(kind.value === 'marker' ? 'marker' : leafKindOf(baseValue.value ?? props.value), el.value, props.value)
  ctx.setInvalid(key.value, Boolean(parsed.invalid))
  if (!parsed.invalid) ctx.set(props.path, parsed.value)
}
/** A filled-in marker keeps a text input; everything else keeps the input it started with. */
function leafKindOf(value: unknown) {
  return isMarker(value) ? 'string' : leafKind(value)
}
const inputKind = computed(() => (isMarker(baseValue.value) ? 'marker' : leafKindOf(baseValue.value === undefined ? props.value : baseValue.value)))
/** A datetime, uuid or decimal whose text does not look like one: said, not refused (the backend checks). */
const typedHint = computed(() => (inputKind.value === 'typed' && isTypedValue(props.value) ? typedValueHint(props.value.__type__, draft.value) : null))

/* Long strings: three lines, then "Show all". */
const clampEl = ref<HTMLElement | null>(null)
const clamped = ref(false)
const showAll = ref(false)
async function measure() {
  await nextTick()
  const el = clampEl.value
  clamped.value = Boolean(el && el.scrollHeight > el.clientHeight + 1)
}
onMounted(measure)
watch(text, measure)

const copied = ref(false)
function copyValue() {
  const v = props.value
  const out = typeof v === 'string' ? v : isBranch(v) ? JSON.stringify(v) : kind.value === 'typed' ? inputText(v) : pyLine(v)
  void ctx.copy(out).then(() => {
    copied.value = true
    setTimeout(() => {
      copied.value = false
    }, 2000)
  })
}
</script>

<template>
  <!-- A list or dict -->
  <div
    v-if="branch"
    class="grid min-w-0 gap-1"
    :data-path="key"
  >
    <div class="group relative grid min-w-0 grid-cols-[minmax(0,1fr)_24px] items-center gap-x-2.5">
      <span
        v-if="changed && !open"
        class="absolute -left-4 top-1.5 h-4 w-0.5 rounded-xs bg-fg"
        aria-hidden="true"
      />
      <button
        type="button"
        class="flex h-control-sm min-w-0 items-center gap-1.5 text-left"
        :aria-expanded="open"
        @click="ctx.toggle(key)"
      >
        <ChevronRight
          class="size-3 shrink-0 text-fg-subtle transition-transform duration-base group-hover:text-fg"
          :class="open ? 'rotate-90' : ''"
        />
        <span
          class="max-w-[150px] shrink-0 truncate font-mono text-xs tracking-mono text-fg-subtle group-hover:text-fg"
          :title="label"
        >{{ label }}</span>
        <span
          v-if="!open"
          class="ml-1 min-w-0 flex-1 truncate font-mono text-xs tracking-mono text-fg-subtle"
        >{{ preview(value) }}</span>
      </button>
      <button
        v-if="!ctx.editing.value"
        type="button"
        class="grid size-control-xs place-items-center rounded-md text-fg-subtle opacity-0 hover:bg-hover hover:text-fg focus-visible:opacity-100 group-hover:opacity-100"
        :aria-label="`Copy ${label}`"
        @click="copyValue"
      >
        <Check
          v-if="copied"
          class="size-3"
        />
        <Copy
          v-else
          class="size-3"
        />
      </button>
      <span v-else />
    </div>
    <div
      v-if="open"
      class="ml-[5px] grid min-w-0 gap-1 pl-4 shadow-[inset_1px_0_0_var(--border-subtle)]"
    >
      <button
        v-if="hidden && ctx.editing.value"
        type="button"
        class="justify-self-start py-1 text-fg-muted hover:text-fg"
        @click="ctx.showAll(key)"
      >
        Show {{ hidden.toLocaleString('en-US') }} earlier {{ hidden === 1 ? 'item' : 'items' }}
      </button>
      <ArgNode
        v-for="[k, item] in shown"
        :key="String(k)"
        :value="item"
        :path="[...path, k]"
        :label="childLabel(k)"
      />
      <button
        v-if="hidden && !ctx.editing.value"
        type="button"
        class="justify-self-start py-1 text-fg-muted hover:text-fg"
        @click="ctx.showAll(key)"
      >
        Show the other {{ hidden.toLocaleString('en-US') }}
      </button>
      <button
        v-if="ctx.editing.value && Array.isArray(value)"
        type="button"
        class="flex items-center gap-1.5 justify-self-start py-1 text-fg-muted hover:text-fg"
        @click="ctx.add(path)"
      >
        <Plus class="size-3" />
        Add item
      </button>
    </div>
  </div>

  <!-- A value -->
  <div
    v-else
    class="group relative grid min-w-0 grid-cols-[minmax(52px,max-content)_minmax(0,1fr)_24px] items-start gap-x-2.5"
    :data-path="key"
  >
    <span
      v-if="changed"
      class="absolute -left-4 top-1.5 h-4 w-0.5 rounded-xs bg-fg"
      aria-hidden="true"
    />
    <span
      class="flex h-control-sm max-w-[150px] items-center truncate font-mono text-xs tracking-mono text-fg-subtle"
      :title="label"
    >{{ label }}</span>

    <!-- Reading -->
    <div
      v-if="!ctx.editing.value"
      class="min-w-0"
    >
      <div
        ref="clampEl"
        class="min-h-control-sm whitespace-pre-wrap break-words rounded-lg border border-transparent px-[9px] py-1 font-mono text-xs leading-5 tracking-mono"
        :class="[
          showAll ? '' : 'line-clamp-3',
          isMarker(value) ? 'border-dashed !border-fg-subtle text-fg-muted' : 'text-fg',
        ]"
      >
        <span
          v-if="rest"
          class="font-sans"
        >Cut off by Celery</span>
        <template v-else>
          {{ text }}<span
            v-if="isCut(value)"
            class="font-sans text-fg-subtle"
          > cut off by Celery</span>
        </template>
      </div>
      <button
        v-if="clamped || showAll"
        type="button"
        class="px-[9px] pb-1 text-fg-muted hover:text-fg"
        @click="showAll = !showAll; measure()"
      >
        {{ showAll ? 'Show less' : 'Show all' }}
      </button>
    </div>

    <!-- Editing -->
    <div
      v-else
      class="min-w-0"
    >
      <p
        v-if="rest"
        class="flex min-h-control-sm items-center rounded-lg border border-dashed border-fg-subtle px-[9px] py-1 text-fg-muted"
      >
        Cut off by Celery. Remove this to send without what followed.
      </p>
      <select
        v-else-if="inputKind === 'bool'"
        class="h-control-sm w-full rounded-lg border border-line-control bg-sunken px-[9px] font-mono text-xs tracking-mono text-fg"
        :value="value === true ? 'True' : 'False'"
        :aria-label="label"
        @change="typed"
      >
        <option>True</option>
        <option>False</option>
      </select>
      <input
        v-else
        class="h-control-sm w-full rounded-lg border bg-sunken px-[9px] font-mono text-xs tracking-mono text-fg placeholder:text-fg-subtle"
        :class="[
          inputKind === 'number' ? 'text-right' : '',
          ctx.invalid.value.has(key) ? 'border-danger' : inputKind === 'marker' && isMarker(value) ? 'border-dashed border-fg-subtle placeholder:text-fg-muted' : 'border-line-control',
        ]"
        :value="draft"
        :placeholder="inputKind === 'marker' ? (isCut(baseValue ?? value) ? 'Cut off by Celery. Type the value.' : 'Kanchi could not read this. Type the value.') : inputKind === 'none' ? 'None' : ''"
        :aria-label="inputKind === 'marker' && isMarker(value) ? `${label}, ${isCut(baseValue ?? value) ? 'cut off' : 'not readable'}` : label"
        :aria-invalid="ctx.invalid.value.has(key)"
        :data-missing="inputKind === 'marker' && isMarker(value) ? '' : undefined"
        spellcheck="false"
        @input="typed"
      >
      <p
        v-if="ctx.invalid.value.has(key)"
        class="mb-0.5 mt-0.5 text-xs text-danger"
      >
        Not a number
      </p>
      <p
        v-else-if="typedHint"
        class="mb-0.5 mt-0.5 text-xs text-fg-muted"
      >
        {{ typedHint }}
      </p>
    </div>

    <button
      v-if="!ctx.editing.value"
      type="button"
      class="mt-0.5 grid size-control-xs place-items-center rounded-md text-fg-subtle opacity-0 hover:bg-hover hover:text-fg focus-visible:opacity-100 group-hover:opacity-100"
      :aria-label="`Copy ${label}`"
      @click="copyValue"
    >
      <Check
        v-if="copied"
        class="size-3"
      />
      <Copy
        v-else
        class="size-3"
      />
    </button>
    <button
      v-else-if="changed && baseValue !== undefined"
      type="button"
      class="mt-0.5 grid size-control-xs place-items-center rounded-md text-fg-subtle hover:bg-hover hover:text-fg"
      :aria-label="`Undo the change to ${label}`"
      @click="ctx.setInvalid(key, false); ctx.set(path, baseValue)"
    >
      <RotateCw class="size-3" />
    </button>
    <button
      v-else-if="inList || rest"
      type="button"
      class="mt-0.5 grid size-control-xs place-items-center rounded-md text-fg-subtle hover:bg-hover hover:text-fg"
      :aria-label="rest ? 'Remove what Celery cut off' : `Remove ${label}`"
      :data-missing="rest ? '' : undefined"
      @click="ctx.remove(path)"
    >
      <X class="size-3" />
    </button>
    <span v-else />
  </div>
</template>
