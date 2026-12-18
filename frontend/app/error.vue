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
  <div class="min-h-screen bg-background-base text-text-primary flex items-center justify-center px-4">
    <div class="max-w-lg w-full space-y-4">
      <p class="text-xs font-mono text-text-muted">
        {{ error.statusCode || 'Error' }}
      </p>
      <h1 class="text-xl font-semibold">
        {{ title }}
      </h1>
      <p
        v-if="!notFound"
        class="text-sm text-text-secondary"
      >
        The page stopped because of the error below. Reloading usually helps; if it keeps happening,
        the message is worth including in a bug report.
      </p>
      <pre
        v-if="error.message && !notFound"
        class="max-h-48 overflow-auto rounded border border-border-subtle bg-background-surface p-3 text-xs text-text-secondary whitespace-pre-wrap"
      >{{ error.message }}</pre>
      <div class="flex gap-2">
        <Button
          variant="outline"
          size="sm"
          @click="goHome"
        >
          Back to the dashboard
        </Button>
        <Button
          v-if="!notFound"
          variant="ghost"
          size="sm"
          @click="reload"
        >
          Reload
        </Button>
      </div>
    </div>
  </div>
</template>
