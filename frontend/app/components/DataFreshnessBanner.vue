<script setup lang="ts">
import { formatClock } from '~/composables/useDateTimeFormatters'
import { computed, watch } from 'vue'
import { AlertTriangle, RefreshCw, WifiOff } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import type { RequestErrorInfo } from '~/utils/requestError'

/**
 * One line at the top of a page that says when the data on it may be out of
 * date and why: the backend is unreachable, it rejected the request, it failed,
 * or only the live connection is down.
 */
const props = defineProps<{
  /** Errors of the requests that feed the page; the first one decides the message. */
  errors: Array<RequestErrorInfo | null | undefined>
  /** When the page's main data last loaded. */
  loadedAt: Date | null
}>()

const emit = defineEmits<{ retry: [] }>()

const health = useHealthStore()
const ws = useWebSocketStore()

// A page request that finds the backend unreachable should not wait for the
// next health poll before the navbar says so too.
watch(() => props.errors.some(error => error?.kind === 'unreachable'), (unreachable) => {
  if (unreachable && health.backendReachable !== false) health.refresh()
})

const since = computed(() => props.loadedAt ? formatClock(props.loadedAt) : null)

const message = computed(() => {
  const requestError = props.errors.find(Boolean) ?? null
  const unreachable = health.backendReachable === false || requestError?.kind === 'unreachable'
  if (unreachable) {
    return {
      tone: 'error' as const,
      key: 'unreachable',
      text: since.value
        ? `The Kanchi backend is unreachable. Showing data from ${since.value}; retrying.`
        : 'The Kanchi backend is unreachable, so nothing has loaded yet; retrying.',
    }
  }
  if (requestError?.kind === 'rejected') {
    return { tone: 'error' as const, key: 'rejected', text: `${requestError.summary}${since.value ? ` Showing data from ${since.value}.` : ''}` }
  }
  if (requestError) {
    return { tone: 'error' as const, key: 'failed', text: `${requestError.summary}${since.value ? ` Showing data from ${since.value}.` : ''}` }
  }
  if (ws.status === 'unauthorized') {
    return { tone: 'warn' as const, key: 'live-refused', text: 'The backend refused the live connection. Sign in again to see new events.' }
  }
  if (!ws.isConnected && (ws.hasEverConnected || ws.status === 'waiting')) {
    const at = ws.disconnectedAt ? formatClock(ws.disconnectedAt) : since.value
    return {
      tone: 'warn' as const,
      key: 'live-down',
      text: `Live updates are down${at ? ` since ${at}` : ''}; reconnecting. New events appear once the connection is back.`,
    }
  }
  return null
})

function retry() {
  ws.reconnect()
  health.refresh()
  emit('retry')
}
</script>

<template>
  <div
    v-if="message"
    :role="message.tone === 'error' ? 'alert' : 'status'"
    data-testid="freshness-banner"
    :data-kind="message.key"
    class="mb-4 flex items-center gap-3 rounded-md border px-3 py-2 text-sm"
    :class="message.tone === 'error'
      ? 'border-status-error-border bg-status-error-bg text-status-error'
      : 'border-status-warning-border bg-status-warning-bg text-status-warning'"
  >
    <WifiOff
      v-if="message.key === 'unreachable' || message.key === 'live-down'"
      class="h-4 w-4 shrink-0"
      aria-hidden="true"
    />
    <AlertTriangle
      v-else
      class="h-4 w-4 shrink-0"
      aria-hidden="true"
    />
    <span class="flex-1">{{ message.text }}</span>
    <Button
      variant="outline"
      size="xs"
      @click="retry"
    >
      <RefreshCw class="h-3.5 w-3.5" />
      Retry now
    </Button>
  </div>
</template>
