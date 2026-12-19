<script setup lang="ts">
/**
 * A failed run's traceback as the design shows it: the error, the app's own frames (the one that
 * raised with its line), and the library frames folded under a button.
 */
import { ref, watch } from 'vue'
import type { Traceback } from '~/utils/traceback'

const props = defineProps<{ trace: Traceback }>()

const libraryOpen = ref(false)
watch(() => props.trace, () => {
  libraryOpen.value = false
})
</script>

<template>
  <div
    class="rounded-xl bg-danger-bg px-3.5 py-3 shadow-[inset_0_0_0_1px_var(--danger-border)]"
    data-testid="run-error"
  >
    <b
      v-if="trace.type"
      class="font-semibold text-danger"
    >{{ trace.type }}</b>
    <p class="mt-0.5 break-words">
      {{ trace.message }}
    </p>
  </div>
  <div
    v-for="(frame, i) in trace.own"
    :key="`${frame.path}:${frame.line}:${i}`"
    class="mb-2 overflow-hidden rounded-xl shadow-ring"
    :class="i === 0 ? 'mt-2' : ''"
  >
    <header class="flex items-baseline gap-2 px-3.5 py-2">
      <b class="font-medium">{{ frame.func }}</b>
      <span class="min-w-0 truncate font-mono text-xs tracking-mono text-fg-subtle">{{ frame.file }}:{{ frame.line }}</span>
    </header>
    <div
      v-if="i === 0 && frame.code"
      class="overflow-auto border-t border-line-subtle bg-sunken py-2 font-mono text-xs leading-5 tracking-mono"
    >
      <div class="whitespace-pre bg-danger-bg px-3.5">
        <span class="text-fg-subtle">{{ `${frame.line}  ` }}</span>{{ frame.code }}
      </div>
    </div>
  </div>
  <template v-if="trace.library.length">
    <button
      type="button"
      class="mb-2 w-full px-3.5 py-2 text-left font-mono text-xs tracking-mono text-fg-subtle hover:text-fg-muted"
      :class="trace.own.length ? '' : 'mt-2'"
      :aria-expanded="libraryOpen"
      @click="libraryOpen = !libraryOpen"
    >
      {{ libraryOpen ? 'Hide' : 'Show' }} {{ trace.library.length }} library frame{{ trace.library.length === 1 ? '' : 's' }}
    </button>
    <div
      v-if="libraryOpen"
      class="overflow-auto rounded-xl bg-sunken py-3 font-mono text-xs leading-5 tracking-mono text-fg-subtle shadow-[inset_0_0_0_1px_var(--border-subtle)]"
    >
      <div
        v-for="(frame, i) in trace.library"
        :key="i"
        class="whitespace-pre px-3.5"
      >
        {{ frame.file }}:{{ frame.line }} in {{ frame.func }}
      </div>
    </div>
  </template>
</template>
