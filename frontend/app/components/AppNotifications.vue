<script setup lang="ts">
import { AlertTriangle, CheckCircle2, Info, X, XCircle } from 'lucide-vue-next'

const notifications = useNotificationsStore()

const icons = { error: XCircle, warning: AlertTriangle, success: CheckCircle2, info: Info }
const tone = {
  error: 'border-status-error-border text-status-error',
  warning: 'border-status-warning-border text-status-warning',
  success: 'border-status-success-border text-status-success',
  info: 'border-border text-text-secondary',
}
</script>

<template>
  <div
    class="pointer-events-none fixed bottom-4 right-4 z-[100] flex w-[min(24rem,calc(100vw-2rem))] flex-col gap-2"
    aria-live="polite"
    data-testid="notifications"
  >
    <div
      v-for="item in notifications.items"
      :key="item.id"
      :role="item.kind === 'error' ? 'alert' : 'status'"
      class="pointer-events-auto flex items-start gap-3 rounded-md border bg-background-raised p-3 shadow-lg"
      :class="tone[item.kind]"
    >
      <component
        :is="icons[item.kind]"
        class="mt-0.5 h-4 w-4 shrink-0"
        aria-hidden="true"
      />
      <div class="min-w-0 flex-1">
        <p class="text-sm font-medium text-text-primary [overflow-wrap:anywhere]">
          {{ item.title }}
          <span
            v-if="item.count > 1"
            class="text-xs font-normal text-text-muted"
          >({{ item.count }}×)</span>
        </p>
        <p
          v-if="item.message"
          class="mt-0.5 text-xs text-text-secondary [overflow-wrap:anywhere]"
        >
          {{ item.message }}
        </p>
      </div>
      <button
        type="button"
        class="shrink-0 rounded p-0.5 text-text-muted hover:text-text-primary focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
        aria-label="Dismiss"
        @click="notifications.dismiss(item.id)"
      >
        <X class="h-3.5 w-3.5" />
      </button>
    </div>
  </div>
</template>
