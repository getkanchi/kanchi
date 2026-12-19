<script setup lang="ts">
import { computed } from 'vue'
import { AlertTriangle, CheckCircle, Info, XCircle } from 'lucide-vue-next'
import type { AlertVariants } from './index'

interface Props {
  variant?: NonNullable<AlertVariants['variant']>
  size?: NonNullable<AlertVariants['size']>
  showIcon?: boolean
  dismissible?: boolean
  title?: string
}

const props = withDefaults(defineProps<Props>(), {
  variant: 'info',
  size: 'default',
  showIcon: true,
  dismissible: false,
})

const emit = defineEmits<{
  dismiss: []
}>()

// Icon mapping for each variant
const iconMap = {
  success: CheckCircle,
  warning: AlertTriangle,
  error: XCircle,
  destructive: XCircle,
  info: Info,
}

// A callout. Red only when something failed and needs a person (an error); every other kind is
// a grey edge with a strong title, so a hint never competes with a failure (design rule 7).
const variantClasses = computed(() => {
  const neutral = {
    container: 'shadow-ring',
    icon: 'text-fg-subtle',
    title: 'text-fg',
    content: 'text-fg-muted',
  }
  const danger = {
    container: 'bg-danger-bg shadow-[inset_0_0_0_1px_var(--danger-border)]',
    icon: 'text-danger',
    title: 'text-danger',
    content: 'text-fg',
  }
  const variants = {
    success: neutral,
    warning: { ...neutral, icon: 'text-fg' },
    error: danger,
    destructive: danger,
    info: neutral,
  }
  return variants[props.variant]
})

const sizeClasses = computed(() => {
  const sizes = {
    sm: 'px-3 py-2 text-xs',
    default: 'px-3.5 py-3 text-sm',
    lg: 'px-4 py-3.5 text-sm',
  }
  return sizes[props.size]
})

const iconSizeClasses = computed(() => {
  const sizes = {
    sm: 'h-3 w-3',
    default: 'h-4 w-4',
    lg: 'h-5 w-5',
  }
  return sizes[props.size]
})

const IconComponent = computed(() => iconMap[props.variant])
</script>

<template>
  <div
    :class="[
      'relative rounded-xl',
      variantClasses.container,
      sizeClasses,
    ]"
  >
    <!-- Dismiss button -->
    <button
      v-if="dismissible"
      class="absolute right-2 top-2 rounded-sm text-fg-subtle transition-colors duration-fast hover:text-fg"
      @click="emit('dismiss')"
    >
      <XCircle :class="['w-3 h-3', variantClasses.icon]" />
      <span class="sr-only">Dismiss</span>
    </button>

    <div class="flex items-start gap-2.5">
      <!-- Icon -->
      <component
        :is="IconComponent"
        v-if="showIcon"
        :class="[
          iconSizeClasses,
          variantClasses.icon,
          'mt-0.5 flex-shrink-0',
        ]"
      />

      <!-- Content -->
      <div class="flex-1 min-w-0">
        <!-- Title -->
        <div
          v-if="title || $slots.title"
          :class="[
            'mb-0.5 font-semibold',
            variantClasses.title,
          ]"
        >
          <slot name="title">
            {{ title }}
          </slot>
        </div>

        <!-- Content -->
        <div :class="variantClasses.content">
          <slot />
        </div>
      </div>
    </div>
  </div>
</template>
