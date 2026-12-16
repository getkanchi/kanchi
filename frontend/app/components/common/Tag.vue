<template>
  <span
    :class="cn(tagVariants({ variant, size, interactive }), props.class)"
    @click="handleClick"
  >
    <slot name="icon">
      <span
        v-if="icon"
        class="text-current"
      >{{ icon }}</span>
    </slot>
    <slot />
    <button
      v-if="removable"
      type="button"
      class="ml-0.5 -mr-0.5 hover:opacity-80 transition-opacity"
      @click.stop="$emit('remove')"
    >
      <svg
        xmlns="http://www.w3.org/2000/svg"
        width="12"
        height="12"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
      >
        <line
          x1="18"
          y1="6"
          x2="6"
          y2="18"
        />
        <line
          x1="6"
          y1="6"
          x2="18"
          y2="18"
        />
      </svg>
    </button>
  </span>
</template>

<script lang="ts">
import { cva } from 'class-variance-authority'
import type { VariantProps } from 'class-variance-authority'

/** A chip for a name (a tag, a trigger, a condition): grey, never a hue (design rule 7). */
export const tagVariants = cva(
  'inline-flex items-center whitespace-nowrap rounded-md font-normal transition-colors duration-fast',
  {
    variants: {
      variant: {
        default: 'bg-fill text-fg-muted',
        primary: 'bg-fill text-fg',
        subtle: 'bg-fill text-fg-subtle',
        outlined: 'text-fg-muted shadow-ring',
        solid: 'bg-fill-hover text-fg',
      },
      size: {
        xs: 'h-5 px-1.5 text-2xs gap-1',
        sm: 'h-[22px] px-2 text-xs gap-1.5',
        default: 'h-[22px] px-2 text-xs gap-1.5',
        md: 'h-6 px-2.5 text-xs gap-1.5',
      },
      interactive: {
        true: 'cursor-pointer hover:bg-fill-hover hover:text-fg active:scale-[.97]',
        false: 'cursor-default',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'sm',
      interactive: false,
    },
  },
)

export type TagVariants = VariantProps<typeof tagVariants>
</script>

<script setup lang="ts">
import type { HTMLAttributes } from 'vue'
import { cn } from '~/lib/utils'

const props = defineProps<{
  variant?: TagVariants['variant']
  size?: TagVariants['size']
  interactive?: TagVariants['interactive']
  icon?: string
  removable?: boolean
  /** Kept for callers; tags are grey (a hue would claim attention the tag does not need). */
  colored?: boolean
  text?: string
  class?: HTMLAttributes['class']
}>()

const emit = defineEmits<{
  click: []
  remove: []
}>()

function handleClick() {
  if (props.interactive) {
    emit('click')
  }
}
</script>
