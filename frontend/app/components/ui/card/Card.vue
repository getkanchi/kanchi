<script setup lang="ts">
import type { HTMLAttributes } from 'vue'
import { cn } from '@/lib/utils'

const props = defineProps<{
  class?: HTMLAttributes['class']
}>()
</script>

<template>
  <div
    :class="
      cn(
        'rounded-2xl bg-raised text-fg shadow-raised',
        props.class,
      )
    "
  >
    <slot />
  </div>
</template>
