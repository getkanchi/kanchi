<script setup lang="ts">
/**
 * A field of name patterns: each pattern a token on the line of the text, as in the task filter
 * field, and the input after them. Enter, a comma or leaving the field adds what was typed; a
 * pasted list ("prod-*, staging-*") adds every entry; Backspace in an empty input takes the last
 * one back into the input to edit.
 */
import { ref } from 'vue'
import { X } from 'lucide-vue-next'
import { splitPatterns } from '~/utils/environmentRules'

defineProps<{
  id: string
  placeholder?: string
  describedby?: string
  disabled?: boolean
}>()

const model = defineModel<string[]>({ required: true })
const text = ref('')
const input = ref<HTMLInputElement | null>(null)

function commit() {
  const added = splitPatterns(text.value, model.value)
  if (added.length) model.value = [...model.value, ...added]
  text.value = ''
}

function onKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter' || event.key === ',') {
    // Enter with nothing typed is left alone, so it can still submit the form.
    if (text.value.trim() || event.key === ',') event.preventDefault()
    commit()
    return
  }
  if (event.key === 'Backspace' && !text.value && model.value.length) {
    event.preventDefault()
    text.value = model.value[model.value.length - 1]!
    model.value = model.value.slice(0, -1)
  }
}

function onPaste(event: ClipboardEvent) {
  const pasted = event.clipboardData?.getData('text') ?? ''
  if (!/[\s,]/.test(pasted.trim())) return
  event.preventDefault()
  text.value += pasted
  commit()
}

function remove(index: number) {
  model.value = model.value.filter((_, i) => i !== index)
  input.value?.focus()
}
</script>

<template>
  <div
    class="flex min-h-control-md w-full cursor-text flex-wrap items-center gap-1 rounded-lg border border-line-control bg-sunken px-1 py-[4px] transition-colors duration-fast focus-within:outline focus-within:outline-2 focus-within:-outline-offset-1 focus-within:outline-accent"
    :class="disabled ? 'pointer-events-none opacity-45' : ''"
    data-testid="pattern-field"
    @click="input?.focus()"
  >
    <span
      v-for="(pattern, index) in model"
      :key="pattern"
      class="inline-flex h-[22px] max-w-full shrink-0 items-center rounded-sm bg-[var(--segment-selected)] text-sm shadow-raised"
      data-testid="pattern-token"
    >
      <span class="truncate pl-1.5 pr-0.5 text-fg">{{ pattern }}</span>
      <button
        type="button"
        class="grid h-full w-5 shrink-0 place-items-center rounded-r-sm text-fg-subtle transition-colors duration-fast hover:bg-hover hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
        :aria-label="`Remove ${pattern}`"
        @click.stop="remove(index)"
      >
        <X
          class="size-3"
          aria-hidden="true"
        />
      </button>
    </span>
    <input
      :id="id"
      ref="input"
      v-model="text"
      type="text"
      autocomplete="off"
      spellcheck="false"
      class="h-[22px] min-w-[8rem] flex-1 bg-transparent px-1 text-sm text-fg outline-none placeholder:text-fg-subtle"
      :placeholder="model.length ? '' : placeholder"
      :aria-describedby="describedby"
      :disabled="disabled"
      @keydown="onKeydown"
      @blur="commit"
      @paste="onPaste"
    >
  </div>
</template>
