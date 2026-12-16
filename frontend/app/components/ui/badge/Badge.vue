<script setup lang="ts">
import { computed, type HTMLAttributes } from 'vue'
import type { BadgeVariants } from '.'
import { cn } from '@/lib/utils'
import { badgeVariants, TASK_STATUS_VARIANTS } from '.'
import StatusIcon from '~/components/StatusIcon.vue'
import type { TaskStatusKey } from '~/composables/useTaskStatus'

const props = defineProps<{
  variant?: BadgeVariants['variant']
  class?: HTMLAttributes['class']
}>()

const statusKey = computed(() =>
  (TASK_STATUS_VARIANTS as readonly string[]).includes(props.variant ?? '') ? props.variant as TaskStatusKey : null,
)
</script>

<template>
  <div
    :class="cn(badgeVariants({ variant }), props.class)"
    :data-status="statusKey ?? undefined"
  >
    <StatusIcon
      v-if="statusKey"
      :status="statusKey"
    />
    <slot />
  </div>
</template>
