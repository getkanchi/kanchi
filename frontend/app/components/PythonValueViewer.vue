<script setup lang="ts">
import { computed, ref } from 'vue'
import PythonValueNode from './PythonValueNode.vue'
import CopyButton from './CopyButton.vue'
import PayloadTruncationNotice from '~/components/PayloadTruncationNotice.vue'
import { COLLAPSE_COLLECTIONS_OVER, isPayloadPlaceholder } from '~/utils/payload'

interface Props {
  value: any // Can be object (from API/WebSocket) or string (legacy)
  title: string
  copyKey: string
  emptyMessage?: string
}

const props = withDefaults(defineProps<Props>(), {
  emptyMessage: 'No data',
})

// Parse the value (can be object or JSON string)
const parsedValue = computed(() => {
  if (!props.value) return null

  // If already an object, use it directly
  if (typeof props.value === 'object') {
    return props.value
  }

  // If string, try to parse as JSON
  if (typeof props.value === 'string') {
    try {
      return JSON.parse(props.value)
    } catch {
      // If it's not valid JSON, return as string
      return props.value
    }
  }

  return props.value
})

const isEmpty = computed(() => {
  if (!parsedValue.value) return true
  if (Array.isArray(parsedValue.value) && parsedValue.value.length === 0) return true
  if (typeof parsedValue.value === 'object' && Object.keys(parsedValue.value).length === 0) return true
  return false
})

const itemCount = computed(() => {
  if (!parsedValue.value) return 0
  if (Array.isArray(parsedValue.value)) return parsedValue.value.length
  if (typeof parsedValue.value === 'object') return Object.keys(parsedValue.value).length
  return 0
})

// Determine display type
const displayType = computed(() => {
  if (!parsedValue.value) return null
  if (Array.isArray(parsedValue.value)) return 'tuple'
  if (isPayloadPlaceholder(parsedValue.value)) return 'placeholder'
  if (typeof parsedValue.value === 'object') return 'dict'
  return 'value'
})

// The top level of a large collection shows its first entries and a button for
// the rest; nested collections collapse themselves (PythonValueNode).
const showAll = ref(false)
const entries = computed<Array<{ key: string | number, value: unknown }>>(() => {
  const value = parsedValue.value
  if (Array.isArray(value)) return value.map((item, index) => ({ key: index, value: item }))
  if (value && typeof value === 'object') return Object.entries(value).map(([key, item]) => ({ key, value: item }))
  return []
})
const visibleEntries = computed(() => showAll.value ? entries.value : entries.value.slice(0, COLLAPSE_COLLECTIONS_OVER))
const hiddenEntryCount = computed(() => entries.value.length - visibleEntries.value.length)

// Computed value for copying (always stringify if object)
const copyValue = computed(() => {
  if (!props.value) return ''
  if (typeof props.value === 'object') {
    return JSON.stringify(props.value, null, 2)
  }
  return props.value
})
</script>

<template>
  <div class="space-y-2 w-full min-w-0">
    <!-- Header -->
    <div class="flex items-center justify-between">
      <div class="flex items-baseline gap-2">
        <h4 class="text-xs font-medium text-text-muted uppercase tracking-wide">
          {{ title }}
        </h4>
        <span
          v-if="!isEmpty && displayType !== 'value'"
          class="text-xs text-text-muted font-mono"
        >
          ({{ itemCount }})
        </span>
      </div>
      <CopyButton
        v-if="value"
        :text="copyValue"
        :copy-key="copyKey"
        :title="`Copy ${title.toLowerCase()}`"
        :show-text="false"
      />
    </div>

    <PayloadTruncationNotice
      :value="parsedValue"
      :subject="title"
      dense
    />

    <!-- Empty state -->
    <div
      v-if="isEmpty"
      class="py-4 text-center text-text-muted text-xs"
    >
      {{ emptyMessage }}
    </div>

    <!-- Content -->
    <div
      v-else
      class="bg-background-base border border-border-subtle rounded-md p-3 overflow-x-auto"
    >
      <!-- One value standing for the whole payload (unreadable kwargs) -->
      <PythonValueNode
        v-if="displayType === 'placeholder'"
        :value="parsedValue"
      />

      <!-- Simple value (single string/number) -->
      <div
        v-else-if="displayType === 'value'"
        class="font-mono text-xs text-text-primary"
      >
        {{ parsedValue }}
      </div>

      <!-- Complex structure -->
      <div
        v-else
        class="space-y-0"
      >
        <PythonValueNode
          v-for="(entry, idx) in visibleEntries"
          :key="entry.key"
          :value="entry.value"
          :key-name="entry.key"
          :depth="0"
          :index="idx"
        />
        <button
          v-if="hiddenEntryCount > 0"
          type="button"
          class="py-1.5 text-xs text-text-secondary hover:text-text-primary underline-offset-2 hover:underline"
          @click="showAll = true"
        >
          Show {{ hiddenEntryCount }} more
        </button>
      </div>
    </div>
  </div>
</template>
