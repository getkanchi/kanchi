<script setup lang="ts">
import type { NuxtError } from '#app'
import { Button } from '~/components/ui/button'

const props = defineProps<{ error: NuxtError }>()

const notFound = computed(() => props.error.statusCode === 404)
const title = computed(() => notFound.value ? 'This page does not exist' : 'Kanchi hit an error it could not recover from')

function goHome() {
  clearError({ redirect: '/' })
}

function reload() {
  window.location.reload()
}
</script>

<template>
  <div class="flex min-h-screen items-center justify-center bg-sunken px-4 text-fg">
    <div class="w-full max-w-lg">
      <h1 class="text-xl font-semibold tracking-heading text-fg">
        {{ title }}
      </h1>
      <p
        v-if="!notFound"
        class="mt-1.5 text-sm text-fg-muted"
      >
        The page stopped because of the error below. Reloading usually helps; if it keeps happening,
        the message is worth including in a bug report.
      </p>
      <pre
        v-if="error.message && !notFound"
        class="mt-4 max-h-48 overflow-auto whitespace-pre-wrap break-words rounded-xl bg-raised px-3.5 py-3 font-mono text-xs tracking-mono text-fg-muted shadow-raised"
      >{{ error.message }}</pre>
      <div class="mt-5 flex gap-2">
        <Button
          variant="outline"
          @click="goHome"
        >
          Back to the dashboard
        </Button>
        <Button
          v-if="!notFound"
          variant="ghost"
          @click="reload"
        >
          Reload
        </Button>
      </div>
    </div>
  </div>
</template>
