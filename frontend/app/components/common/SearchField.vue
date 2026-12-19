<script setup lang="ts">
/**
 * A field to filter or search with: a grey fill with a magnifier, a blue ring when focused.
 * Fields in forms use Input (a sunken well with an edge); this one sits in toolbars.
 */
import { ref } from 'vue'

withDefaults(defineProps<{
  placeholder?: string
  /** The accessible name; defaults to the placeholder. */
  label?: string
}>(), {
  placeholder: 'Filter',
  label: undefined,
})

const model = defineModel<string>({ default: '' })
const input = ref<HTMLInputElement | null>(null)

defineExpose({ focus: () => input.value?.focus() })
</script>

<template>
  <label class="flex h-control-md min-w-[120px] items-center gap-2 rounded-lg bg-fill px-2.5 text-fg-subtle transition-shadow duration-fast focus-within:shadow-[0_0_0_2px_var(--accent)]">
    <svg
      width="16"
      height="16"
      viewBox="0 0 16 16"
      fill="none"
      stroke="currentColor"
      stroke-width="1.5"
      stroke-linecap="round"
      aria-hidden="true"
      class="flex-none"
    >
      <circle
        cx="7"
        cy="7"
        r="4.3"
      />
      <path d="m10.3 10.3 3.2 3.2" />
    </svg>
    <input
      ref="input"
      v-model="model"
      type="search"
      class="h-full w-full min-w-0 border-0 bg-transparent text-sm text-fg outline-none placeholder:text-fg-subtle [&::-webkit-search-cancel-button]:hidden"
      :placeholder="placeholder"
      :aria-label="label ?? placeholder"
      autocomplete="off"
      spellcheck="false"
    >
    <slot />
  </label>
</template>
