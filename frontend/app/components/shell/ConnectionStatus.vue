<script setup lang="ts">
/**
 * The connection line at the bottom of the sidebar (and in the compact bar), shown only when
 * the connection needs a look: live is the normal state, so it says nothing (the details are in
 * Settings, Connection), and neither does the first moment of checking. Opens the connection
 * details.
 *
 * Colour follows rule 7: a state where events stopped arriving (error) is red, with a dot and
 * words; a degraded or quiet install (warn) gets contrast, no hue.
 */
import { computed } from 'vue'
import { statusDot } from '~/composables/useSystemStatus'
import { Popover, PopoverContent, PopoverTrigger } from '~/components/ui/popover'
import StatusDot from '~/components/StatusDot.vue'
import AgentConnectionDetails from '~/components/AgentConnectionDetails.vue'

// The root is the popover, which renders nothing; classes from the parent go on the button.
defineOptions({ inheritAttrs: false })

withDefaults(defineProps<{
  /** In the compact bar: the popover opens downwards. */
  compact?: boolean
}>(), { compact: false })

const { status } = useSystemStatus()

/** Live, and the first check before anything answered, are not worth a line. */
const shown = computed(() => status.value.level !== 'ok' && status.value.key !== 'checking')

const tone = computed(() => status.value.level === 'error'
  ? 'text-danger'
  : status.value.level === 'warn' ? 'text-fg' : 'text-fg-muted')
</script>

<template>
  <Popover v-if="shown">
    <PopoverTrigger as-child>
      <button
        v-bind="$attrs"
        type="button"
        class="flex h-control-sm min-w-0 items-center gap-2 rounded-lg pl-2 pr-1 text-xs transition-colors duration-fast hover:bg-hover"
        :class="tone"
        :aria-label="`Connection: ${status.label}. ${status.detail}`"
        :title="status.detail"
        data-testid="connection-status"
        :data-status="status.key"
      >
        <StatusDot
          :status="statusDot[status.level]"
          class="mx-[5px]"
        />
        <span class="truncate">{{ status.label }}</span>
      </button>
    </PopoverTrigger>
    <PopoverContent
      :side="compact ? 'bottom' : 'top'"
      align="start"
      class="w-[min(420px,calc(100vw-16px))]"
    >
      <div class="mb-3 space-y-1">
        <h3 class="text-sm font-semibold text-fg">
          Connection
        </h3>
        <p class="text-sm text-fg-muted">
          {{ status.detail }}
        </p>
      </div>
      <AgentConnectionDetails />
    </PopoverContent>
  </Popover>
</template>
