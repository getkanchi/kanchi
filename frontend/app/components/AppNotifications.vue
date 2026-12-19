<script setup lang="ts">
/**
 * Transient messages, at the foot of the page as the design's toast: an overlay surface with an
 * icon and words. Red only for an error, which needs a person; the rest stay grey.
 */
import { CircleAlert, Info, X } from 'lucide-vue-next'
import StatusIcon from '~/components/StatusIcon.vue'

const notifications = useNotificationsStore()
</script>

<template>
  <div
    class="pointer-events-none fixed inset-x-0 bottom-5 z-toast flex flex-col items-center gap-2 px-4"
    aria-live="polite"
    data-testid="notifications"
  >
    <div
      v-for="item in notifications.items"
      :key="item.id"
      :role="item.kind === 'error' ? 'alert' : 'status'"
      class="pointer-events-auto flex w-full max-w-md items-start gap-2.5 rounded-xl bg-overlay py-2 pl-3.5 pr-1.5 shadow-overlay"
    >
      <span class="mt-0.5 flex shrink-0">
        <CircleAlert
          v-if="item.kind === 'error' || item.kind === 'warning'"
          class="size-4"
          :class="item.kind === 'error' ? 'text-danger' : 'text-fg'"
          aria-hidden="true"
        />
        <StatusIcon
          v-else-if="item.kind === 'success'"
          status="success"
        />
        <Info
          v-else
          class="size-4 text-fg-subtle"
          aria-hidden="true"
        />
      </span>
      <div class="min-w-0 flex-1">
        <p class="text-sm text-fg [overflow-wrap:anywhere]">
          {{ item.title }}
          <span
            v-if="item.count > 1"
            class="tabular-nums text-fg-subtle"
          >({{ item.count }}×)</span>
        </p>
        <p
          v-if="item.message"
          class="text-sm text-fg-muted [overflow-wrap:anywhere]"
        >
          {{ item.message }}
        </p>
      </div>
      <button
        type="button"
        class="-my-0.5 inline-flex size-6 shrink-0 items-center justify-center rounded-md text-fg-subtle transition-colors duration-fast hover:bg-hover hover:text-fg focus-visible:outline focus-visible:outline-2 focus-visible:outline-accent"
        aria-label="Dismiss"
        @click="notifications.dismiss(item.id)"
      >
        <X class="size-3.5" />
      </button>
    </div>
  </div>
</template>
