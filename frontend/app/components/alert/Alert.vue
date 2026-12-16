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

// Color schemes for each variant
const variantClasses = computed(() => {
  const variants = {
    success: {
      container: 'bg-status-success-bg border-status-success-border',
      icon: 'text-status-success',
      title: 'text-status-success',
      content: 'text-status-success',
    },
    warning: {
      container: 'bg-status-warning-bg border-status-warning-border',
      icon: 'text-status-warning',
      title: 'text-status-warning',
      content: 'text-status-warning',
    },
    error: {
      container: 'bg-status-error-bg border-status-error-border',
      icon: 'text-status-error',
      title: 'text-status-error',
      content: 'text-status-error',
    },
    destructive: {
      container: 'bg-status-error-bg border-status-error-border',
      icon: 'text-status-error',
      title: 'text-status-error',
      content: 'text-status-error',
    },
    info: {
      container: 'bg-status-info-bg border-status-info-border',
      icon: 'text-status-info',
      title: 'text-status-info',
      content: 'text-status-info',
    },
  }
  return variants[props.variant]
})

const sizeClasses = computed(() => {
  const sizes = {
    sm: 'p-2 text-xs',
    default: 'p-3 text-sm',
    lg: 'p-4 text-base',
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
      'border rounded-lg relative',
      variantClasses.container,
      sizeClasses,
    ]"
  >
    <!-- Dismiss button -->
    <button
      v-if="dismissible"
      class="absolute right-2 top-2 rounded-sm opacity-70 hover:opacity-100 transition-opacity focus:outline-none focus:ring-2 focus:ring-primary/30 focus:ring-offset-2"
      @click="emit('dismiss')"
    >
      <XCircle :class="['w-3 h-3', variantClasses.icon]" />
      <span class="sr-only">Dismiss</span>
    </button>

    <div class="flex items-start gap-2">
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
            'font-medium mb-1',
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
