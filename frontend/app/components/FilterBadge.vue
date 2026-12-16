<template>
  <div
    class="inline-flex h-6 items-center overflow-hidden whitespace-nowrap rounded-md bg-fill-hover text-xs"
  >
    <!-- Field segment -->
    <div class="px-2.5 py-1 text-fg-subtle border-r border-line-subtle">
      {{ filter.field }}
    </div>

    <!-- Operator segment -->
    <div class="px-2 py-1 text-fg-subtle text-[10px] border-r border-line-subtle">
      {{ formattedOperator }}
    </div>

    <!-- Values segment -->
    <div class="px-2.5 py-1 flex items-center gap-1 border-r border-line-subtle">
      <template v-if="filter.field === 'state'">
        <!-- State values with colored badges -->
        <Badge
          v-for="(value, index) in filter.values"
          :key="index"
          :variant="getStatusVariant(value)"
          class="text-xs px-1 py-0 h-4 normal-case"
        >
          {{ formatStatus(value) }}
        </Badge>
      </template>
      <template v-else-if="filter.field === 'id'">
        <!-- UUID values - truncated -->
        <span
          v-for="(value, index) in filter.values"
          :key="index"
          class="font-mono text-[10px] text-fg bg-fill px-1 py-0.5 rounded"
          :title="value"
        >
          {{ truncateUUID(value) }}
        </span>
      </template>
      <template v-else>
        <!-- Regular text values -->
        <span
          v-for="(value, index) in filter.values"
          :key="index"
          class="text-fg"
        >
          {{ value }}<span
            v-if="index < filter.values.length - 1"
            class="text-fg-subtle"
          >,</span>
        </span>
      </template>
    </div>

    <!-- Remove button segment -->
    <IconButton
      :icon="X"
      size="xs"
      variant="ghost"
      class="hover:bg-hover hover:text-fg"
      @click.stop="$emit('remove')"
    />
  </div>
</template>

<script setup lang="ts">
import { Badge } from '@/components/ui/badge'
import { IconButton } from '~/components/common'
import { X } from 'lucide-vue-next'
import { computed } from 'vue'
import type { ParsedFilter } from '~/composables/useFilterParser'

const props = defineProps<{
  filter: ParsedFilter
}>()

defineEmits<{
  remove: []
}>()

const { getStatusVariant, formatStatus } = useTaskStatus()
const { formatOperator } = useFilterParser()

const formattedOperator = computed(() => formatOperator(props.filter.operator))

function truncateUUID(uuid: string): string {
  if (uuid.length <= 8) return uuid
  return `${uuid.substring(0, 8)}...`
}
</script>
