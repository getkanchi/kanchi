<template>
  <select
    ref="selectRef"
    :value="normalizedValue"
    :disabled="disabled"
    :class="cn(selectVariants({ variant, size }), props.class)"
    @change="handleChange"
  >
    <slot />
  </select>
</template>

<script lang="ts">
import { cva } from 'class-variance-authority'
import type { VariantProps } from 'class-variance-authority'

/** A native select in the button's shape: a grey fill, 8 px corners, its own chevron. */
export const selectVariants = cva(
  'cursor-pointer appearance-none rounded-lg bg-no-repeat [background-position:right_8px_center] [background-size:14px] pr-7 font-medium text-fg transition-colors duration-fast [background-image:var(--select-chevron)] disabled:cursor-default disabled:opacity-45',
  {
    variants: {
      variant: {
        default: 'bg-fill hover:bg-fill-hover',
        outline: 'bg-transparent shadow-ring hover:bg-hover',
      },
      size: {
        sm: 'h-control-sm pl-2.5 text-xs',
        default: 'h-control-md pl-3 text-sm',
        lg: 'h-control-lg pl-3 text-sm',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
)

export type SelectVariants = VariantProps<typeof selectVariants>
</script>

<script setup lang="ts">
import { computed, onMounted, ref, watch, type HTMLAttributes } from 'vue'
import { cn } from '@/lib/utils'

const props = defineProps<{
  modelValue?: string | number
  variant?: SelectVariants['variant']
  size?: SelectVariants['size']
  disabled?: boolean
  class?: HTMLAttributes['class']
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string | number]
}>()

const selectRef = ref<HTMLSelectElement | null>(null)

const normalizedValue = computed(() => {
  if (props.modelValue === undefined || props.modelValue === null) {
    return ''
  }
  return String(props.modelValue)
})

function handleChange(event: Event) {
  const target = event.target as HTMLSelectElement
  emit('update:modelValue', target.value)
}

function syncSelectValue() {
  const target = selectRef.value
  if (!target) return

  const value = normalizedValue.value
  if (target.value !== value) {
    target.value = value
  }
}

onMounted(() => {
  syncSelectValue()
})

watch(normalizedValue, () => {
  syncSelectValue()
})
</script>
