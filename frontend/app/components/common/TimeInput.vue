<template>
  <input
    :value="modelValue"
    type="time"
    :disabled="disabled"
    :class="cn(timeInputVariants({ size }), props.class)"
    @input="handleInput"
  >
</template>

<script lang="ts">
import { cva } from 'class-variance-authority'
import type { VariantProps } from 'class-variance-authority'

export const timeInputVariants = cva(
  // Matches ui/input: a sunken well with a visible edge; digits are tabular, not mono.
  'rounded-lg border border-line-control bg-sunken text-fg tabular-nums transition-colors duration-fast focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-accent disabled:cursor-not-allowed disabled:opacity-45',
  {
    variants: {
      size: {
        sm: 'h-control-sm px-2 text-sm',
        default: 'h-control-md px-[9px] text-sm',
        lg: 'h-control-lg px-3 text-sm',
      },
    },
    defaultVariants: {
      size: 'default',
    },
  },
)

export type TimeInputVariants = VariantProps<typeof timeInputVariants>
</script>

<script setup lang="ts">
import type { HTMLAttributes } from 'vue'
import { cn } from '@/lib/utils'

const props = defineProps<{
  modelValue?: string
  size?: TimeInputVariants['size']
  disabled?: boolean
  class?: HTMLAttributes['class']
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
}>()

function handleInput(event: Event) {
  const target = event.target as HTMLInputElement
  emit('update:modelValue', target.value)
}
</script>

<style scoped>
/* Hide time input controls (clock icons) */
input[type="time"]::-webkit-calendar-picker-indicator {
  display: none;
}

input[type="time"]::-webkit-inner-spin-button,
input[type="time"]::-webkit-outer-spin-button {
  -webkit-appearance: none;
  margin: 0;
}

input[type="time"] {
  -moz-appearance: textfield;
}
</style>
