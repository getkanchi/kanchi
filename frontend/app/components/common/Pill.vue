<template>
  <span
    :class="cn(pillVariants({ variant, size }), props.class)"
  >
    <slot />
  </span>
</template>

<script lang="ts">
import { cva } from 'class-variance-authority'
import type { VariantProps } from 'class-variance-authority'

export const pillVariants = cva(
  'inline-flex items-center justify-center font-mono transition-colors',
  {
    variants: {
      variant: {
        default: 'bg-fill text-fg-muted',
        shortcut: 'font-sans font-medium text-fg-subtle',
        accent: 'bg-fill text-fg',
        subtle: 'bg-fill text-fg-subtle',
      },
      size: {
        sm: 'h-5 max-w-16 rounded-md px-1.5 text-2xs',
        default: 'h-[22px] rounded-md px-2 text-xs',
        lg: 'h-6 rounded-md px-2.5 text-xs',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
)

export type PillVariants = VariantProps<typeof pillVariants>
</script>

<script setup lang="ts">
import type { HTMLAttributes } from 'vue'
import { cn } from '@/lib/utils'

const props = defineProps<{
  variant?: PillVariants['variant']
  size?: PillVariants['size']
  class?: HTMLAttributes['class']
}>()
</script>
