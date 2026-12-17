<template>
  <div
    class="h-dvh overflow-hidden bg-sunken text-fg"
    :class="chrome ? (wide ? 'grid grid-cols-[228px_minmax(0,1fr)]' : 'flex flex-col') : ''"
  >
    <template v-if="chrome">
      <AppSidebar v-if="wide" />
      <AppTopBar v-else />
    </template>

    <!-- The page's panel: a raised surface beside the sidebar, scrolling on its own. -->
    <main
      ref="scroller"
      class="min-h-0 overflow-y-auto overscroll-contain [scrollbar-gutter:stable]"
      :class="chrome
        ? 'flex-1 rounded-t-2xl bg-surface shadow-raised sm:mx-2 sm:mb-2 sm:rounded-2xl lg:my-2 lg:ml-0 lg:mr-2'
        : 'h-full'"
    >
      <div class="mx-auto w-full max-w-screen-2xl px-3 py-6 sm:px-5">
        <slot />
      </div>
    </main>

    <AppNotifications />
    <CommandPalette />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useMediaQuery } from '@vueuse/core'
import { storeToRefs } from 'pinia'
import AppSidebar from '~/components/shell/AppSidebar.vue'
import AppTopBar from '~/components/shell/AppTopBar.vue'
import AppNotifications from '~/components/AppNotifications.vue'
import CommandPalette from '~/components/CommandPalette.vue'
import { useEnvironmentStore } from '~/stores/environment'
import { useAuthStore } from '~/stores/auth'

const environmentStore = useEnvironmentStore()
const healthStore = useHealthStore()
const wsStore = useWebSocketStore()
const route = useRoute()
const { authEnabled, isAuthenticated } = storeToRefs(useAuthStore())

// One of the two is rendered, not both hidden by CSS, so the live line exists once.
const wide = useMediaQuery('(min-width: 1024px)')
// The sign-in page, and a signed-out visitor, get the page alone.
const chrome = computed(() => route.path !== '/login' && (!authEnabled.value || isAuthenticated.value))

// The panel scrolls, not the window, so a new page starts at its top here.
const scroller = ref<HTMLElement | null>(null)
watch(() => route.path, () => {
  scroller.value?.scrollTo({ top: 0 })
})

// The sidebar counts the queues with messages waiting and no consumer, so it reads the queues
// every 30 s (the pages that show queues read them more often, into the same store).
const queuesStore = useQueuesStore()
function readQueues() {
  if (chrome.value) queuesStore.fetchQueues().catch(() => {})
}
let queueTimer: ReturnType<typeof setInterval> | null = null
watch(chrome, (on) => {
  if (on) readQueues()
})

// The connection status in the sidebar needs the backend's view as well as the socket's.
const stopHealthOnConnect = wsStore.onLoad(() => {
  void healthStore.refresh()
  readQueues()
})

onMounted(async () => {
  healthStore.startPolling()
  readQueues()
  queueTimer = setInterval(readQueues, 30_000)
  await environmentStore.initialize()
})

onUnmounted(() => {
  stopHealthOnConnect()
  healthStore.stopPolling()
  if (queueTimer) clearInterval(queueTimer)
})
</script>
