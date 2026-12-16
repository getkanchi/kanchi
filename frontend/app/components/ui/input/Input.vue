<template>
  <input
    :value="model"
    :class="cn(
      // A field you type in: a sunken well with a visible edge, so it reads as an input in both themes.
      'flex h-control-md w-full rounded-lg border border-line-control bg-sunken px-[9px] text-sm text-fg transition-colors duration-fast file:border-0 file:bg-transparent file:text-sm file:font-medium placeholder:text-fg-subtle focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-45',
      props.class,
    )"
    v-bind="$attrs"
    @input="handleInput"
  >
</template>

<script setup lang="ts">
import { cn } from '@/lib/utils'

interface Props {
  class?: string
}

const props = withDefaults(defineProps<Props>(), {
  class: '',
})

const [model, modifiers] = defineModel<string | number>({
  set(value) {
    if (modifiers.number) {
      if (value === '') {
        return ''
      }
      const parsedValue = Number.parseFloat(String(value))
      return Number.isNaN(parsedValue) ? value : parsedValue
    }
    return value
  },
})

function handleInput(event: Event) {
  model.value = (event.target as HTMLInputElement).value
}
</script>
