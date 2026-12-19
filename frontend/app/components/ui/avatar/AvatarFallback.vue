<template>
  <span
    :class="cn(
      'flex size-full items-center justify-center bg-fill text-xs font-medium text-fg-muted',
      props.class,
    )"
  >
    <slot />
  </span>
</template>

<script setup lang="ts">
import { cn } from '@/lib/utils'

interface Props {
  class?: string
}

const props = withDefaults(defineProps<Props>(), {
  class: '',
})
</script>
