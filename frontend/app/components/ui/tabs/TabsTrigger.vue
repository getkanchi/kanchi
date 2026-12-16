<script setup lang="ts">
import type { TabsTriggerProps } from 'reka-ui'
import type { HTMLAttributes } from 'vue'
import { reactiveOmit } from '@vueuse/core'
import { TabsTrigger, useForwardProps } from 'reka-ui'
import { cn } from '@/lib/utils'

const props = defineProps<TabsTriggerProps & { class?: HTMLAttributes['class'] }>()

const delegatedProps = reactiveOmit(props, 'class')

const forwardedProps = useForwardProps(delegatedProps)
</script>

<template>
  <TabsTrigger
    v-bind="forwardedProps"
    :class="cn(
      'inline-flex h-control-sm items-center justify-center whitespace-nowrap rounded-lg px-2.5 text-sm font-medium text-fg-muted transition-colors duration-fast hover:text-fg disabled:pointer-events-none disabled:opacity-45 data-[state=active]:bg-[var(--segment-selected)] data-[state=active]:text-fg data-[state=active]:shadow-raised',
      props.class,
    )"
  >
    <span class="flex min-w-0 items-center gap-1 truncate">
      <slot />
    </span>
  </TabsTrigger>
</template>
