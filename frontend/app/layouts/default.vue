<template>
  <div class="min-h-screen bg-background-base text-text-primary relative">
    <!-- Top Navigation Bar -->
    <AppNavbar />

    <!-- Main Content -->
    <main class="w-full max-w-screen-2xl mx-auto relative z-10 px-4 sm:px-6 lg:px-8 py-6">
      <slot />
    </main>

    <AppNotifications />
    <CommandPalette />
  </div>
</template>

<script setup lang="ts">
import { onMounted, onUnmounted } from 'vue'
import AppNavbar from '~/components/AppNavbar.vue'
import AppNotifications from '~/components/AppNotifications.vue'
import CommandPalette from '~/components/CommandPalette.vue'
import { useEnvironmentStore } from '~/stores/environment'

const environmentStore = useEnvironmentStore()
const healthStore = useHealthStore()
const wsStore = useWebSocketStore()

// The connection status in the navbar needs the backend's view as well as the socket's.
const stopHealthOnConnect = wsStore.onLoad(() => {
  void healthStore.refresh()
})

onMounted(async () => {
  healthStore.startPolling()
  await environmentStore.initialize()
})

onUnmounted(() => {
  stopHealthOnConnect()
  healthStore.stopPolling()
})
</script>
