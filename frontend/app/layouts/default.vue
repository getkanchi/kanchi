<template>
  <div class="min-h-screen bg-background-base text-text-primary relative">
    <!-- Top Navigation Bar -->
    <AppNavbar />

    <!-- Main Content -->
    <main class="w-full max-w-screen-2xl mx-auto relative z-10 px-4 sm:px-6 lg:px-8 py-6">
      <slot />
    </main>

    <AppNotifications />
  </div>
</template>

<script setup lang="ts">
import { onMounted } from 'vue'
import AppNavbar from '~/components/AppNavbar.vue'
import AppNotifications from '~/components/AppNotifications.vue'
import { useEnvironmentStore } from '~/stores/environment'

const environmentStore = useEnvironmentStore()

onMounted(async () => {
  await environmentStore.initialize()
})
</script>
