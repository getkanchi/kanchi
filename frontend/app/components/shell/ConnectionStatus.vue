<script setup lang="ts">
/**
 * The live line at the bottom of the sidebar (and in the compact bar): whether this page is
 * live, and how many task events reach it. Opens the connection details.
 *
 * Colour follows rule 7: a state where events stopped arriving (error) is red, with a dot and
 * words; a degraded or quiet install (warn) gets contrast, no hue; live gets neither colour nor
 * motion, only the line in its band.
 */
import { computed } from 'vue'
import { statusDot } from '~/composables/useSystemStatus'
import { formatEventRate, useEventRate } from '~/composables/useEventRate'
import { Popover, PopoverContent, PopoverTrigger } from '~/components/ui/popover'
import LiveIndicator from '~/components/LiveIndicator.vue'
import StatusDot from '~/components/StatusDot.vue'
import AgentConnectionDetails from '~/components/AgentConnectionDetails.vue'

// The root is the popover, which renders nothing; classes from the parent go on the button.
defineOptions({ inheritAttrs: false })

const props = withDefaults(defineProps<{
  /** In the compact bar: no event rate, and the popover opens downwards. */
  compact?: boolean
}>(), { compact: false })

const { status } = useSystemStatus()
const { perSecond } = useEventRate()

const text = computed(() => {
  if (status.value.level !== 'ok') return status.value.label
  return props.compact ? status.value.label : `${status.value.label}, ${formatEventRate(perSecond.value)}`
})

const tone = computed(() => ({
  ok: 'text-fg-muted',
  warn: 'text-fg',
  error: 'text-danger',
  unknown: 'text-fg-muted',
})[status.value.level])
</script>

<template>
  <Popover>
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
        <LiveIndicator v-if="status.level === 'ok'" />
        <StatusDot
          v-else
          :status="statusDot[status.level]"
          class="mx-[5px]"
        />
        <!-- On a phone the bar holds six pages: when all is well the live mark says it alone
             (the button's label says it to a screen reader). -->
        <span
          class="truncate"
          :class="compact && status.level === 'ok' ? 'hidden min-[440px]:inline' : ''"
        >{{ text }}</span>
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
