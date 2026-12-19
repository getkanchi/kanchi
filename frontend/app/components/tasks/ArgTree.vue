<script setup lang="ts">
/**
 * A run's arguments as a tree: `[0]`, `[1]` and keyword names, lists and dicts that fold to one
 * line. Everything is open when the arguments have at most 12 values; otherwise the arguments
 * themselves and whatever holds a cut-off part. Long strings show three lines, long lists ten
 * items. Reading and editing a rerun use the same rows, so nothing moves when editing starts.
 */
import { computed, provide, ref, toRef, watch } from 'vue'
import ArgNode from '~/components/tasks/ArgNode.vue'
import { argTreeKey } from '~/components/tasks/argTreeContext'
import { getAt, removeAt, setAt, type ArgPair, type Path } from '~/utils/argTree'
import { isRestEntry } from '~/utils/payload'
import { useCopy } from '~/composables/useCopy'

const props = withDefaults(defineProps<{
  value: ArgPair
  /** The arguments before any change; set while editing. */
  base?: ArgPair | null
  editing?: boolean
}>(), {
  base: null,
  editing: false,
})

const emit = defineEmits<{
  'update:value': [value: ArgPair]
  /** How many inputs hold something that is not a number yet. */
  'invalid': [count: number]
}>()

const toggled = ref(new Set<string>())
const allShown = ref(new Set<string>())
const invalid = ref(new Set<string>())
const { copyToClipboard } = useCopy()

watch(() => props.editing, () => {
  invalid.value = new Set()
  emit('invalid', 0)
})

function flip(set: typeof toggled, key: string) {
  const next = new Set(set.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  set.value = next
}

provide(argTreeKey, {
  current: toRef(props, 'value'),
  base: toRef(props, 'base'),
  editing: toRef(props, 'editing'),
  toggled,
  allShown,
  invalid,
  toggle: key => flip(toggled, key),
  showAll: (key) => {
    allShown.value = new Set([...allShown.value, key])
  },
  set: (path: Path, value: unknown) => emit('update:value', setAt(props.value, path, value)),
  remove: (path: Path) => emit('update:value', removeAt(props.value, path)),
  add: (path: Path) => {
    const list = getAt(props.value, path)
    if (Array.isArray(list)) emit('update:value', setAt(props.value, path, [...list, '']))
  },
  setInvalid: (key, bad) => {
    if (bad === invalid.value.has(key)) return
    const next = new Set(invalid.value)
    if (bad) next.add(key)
    else next.delete(key)
    invalid.value = next
    emit('invalid', next.size)
  },
  copy: text => copyToClipboard(text),
})

const empty = computed(() => !props.value[0].length && !Object.keys(props.value[1]).length)
</script>

<template>
  <p
    v-if="empty"
    class="text-fg-subtle"
  >
    No arguments
  </p>
  <div
    v-else
    class="grid min-w-0 gap-1"
    data-testid="arg-tree"
  >
    <ArgNode
      v-for="(item, i) in value[0]"
      :key="`a${i}`"
      :value="item"
      :path="[0, i]"
      :label="`[${i}]`"
    />
    <ArgNode
      v-for="(item, k) in value[1]"
      :key="`k${k}`"
      :value="item"
      :path="[1, k]"
      :label="isRestEntry(k, item) ? '...' : `${k}=`"
    />
  </div>
</template>
