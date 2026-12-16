<script setup lang="ts">
import { computed } from 'vue'
import { X } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import BulkActionCombobox from '~/components/common/BulkActionCombobox.vue'
import type { BulkTaskAction } from '~/components/common/BulkActionCombobox.vue'

const props = withDefaults(defineProps<{
  selectedCount: number
  maxSelectionSize: number
  action: BulkTaskAction
  isLoading?: boolean
}>(), {
  isLoading: false,
})

const emit = defineEmits<{
  'update:action': [action: BulkTaskAction]
  'execute': []
  'clear': []
}>()

const isOverLimit = computed(() => props.selectedCount > props.maxSelectionSize)
const executeLabel = computed(() => {
  if (props.action === 'rerun') return 'Review'
  return 'Apply'
})
</script>

<template>
  <div
    v-if="selectedCount > 0"
    class="sticky top-0 z-20 mb-2 flex flex-wrap items-center justify-between gap-3 rounded-xl bg-raised px-3 py-2 shadow-raised"
  >
    <div class="flex min-w-0 items-center gap-3">
      <p class="text-sm font-medium tabular-nums text-fg">
        {{ selectedCount }} selected
      </p>
      <p class="text-xs text-fg-subtle">
        Limit {{ maxSelectionSize }} per action
      </p>
    </div>

    <div class="flex flex-wrap items-center gap-2">
      <p
        v-if="isOverLimit"
        class="text-xs text-danger"
      >
        Remove {{ selectedCount - maxSelectionSize }} task{{ selectedCount - maxSelectionSize === 1 ? '' : 's' }}.
      </p>
      <BulkActionCombobox
        :model-value="action"
        :disabled="selectedCount === 0 || isLoading"
        @update:model-value="emit('update:action', $event)"
      />
      <Button
        variant="primary"
        :disabled="selectedCount === 0 || isOverLimit || isLoading"
        @click="emit('execute')"
      >
        {{ executeLabel }}
      </Button>
      <Button
        variant="ghost"
        size="icon"
        :disabled="selectedCount === 0 || isLoading"
        @click="emit('clear')"
      >
        <X class="h-4 w-4" />
      </Button>
    </div>
  </div>
</template>
