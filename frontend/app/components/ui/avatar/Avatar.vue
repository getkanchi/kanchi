<template>
  <span
    :class="cn(
      'relative inline-flex size-9 shrink-0 overflow-hidden rounded-full bg-fill text-sm text-fg',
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
