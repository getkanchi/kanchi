<script setup lang="ts">
/**
 * One filter as a compact token inside the filter field: the key in subtle text, an operator
 * only when it is not "is" ("Task ≠ x", "Worker contains prod"), the value, then ✕. A task name
 * shows its short name; the title has the whole filter. Clicking the token edits the filter.
 */
import { computed } from 'vue'
import { X } from 'lucide-vue-next'
import type { ParsedFilter } from '~/composables/useFilterParser'
import { describeFilter } from '~/utils/filterWords'

const props = defineProps<{ filter: ParsedFilter }>()
defineEmits<{ edit: [], remove: [] }>()

const words = computed(() => describeFilter(props.filter))
</script>

<template>
  <span
    class="inline-flex h-[22px] max-w-[260px] shrink-0 items-center rounded-sm bg-[var(--segment-selected)] text-sm shadow-raised"
    data-testid="filter-token"
  >
    <button
      type="button"
      class="flex h-full min-w-0 items-center gap-1 rounded-l-sm pl-1.5 pr-0.5 transition-colors duration-fast hover:bg-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
      :title="words.full"
      :aria-label="`Edit filter: ${words.full}`"
      @click="$emit('edit')"
    >
      <span class="shrink-0 text-fg-subtle">{{ words.key }}</span>
      <span
        v-if="words.operator"
        class="shrink-0 text-fg-subtle"
      >{{ words.operator }}</span>
      <span class="truncate text-fg">{{ words.value }}</span>
    </button>
    <button
      type="button"
      class="grid h-full w-5 shrink-0 place-items-center rounded-r-sm text-fg-subtle transition-colors duration-fast hover:bg-hover hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
      :aria-label="`Remove filter: ${words.full}`"
      @click.stop="$emit('remove')"
    >
      <X
        class="size-3"
        aria-hidden="true"
      />
    </button>
  </span>
</template>
