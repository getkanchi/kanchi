<template>
  <div
    class="inline-flex items-center gap-1.5 px-2 py-1 rounded-full transition-all duration-200 group relative overflow-hidden"
    :class="[pillClass, { 'ring-offset-1 ring-offset-background-base': isCurrent }]"
  >
    <!-- Status indicator dot -->
    <div class="relative flex items-center">
      <div :class="['w-1.5 h-1.5 rounded-full', dotClass]" />
    </div>

    <!-- Label (optional) -->
    <span
      v-if="label"
      class="text-[10px] font-medium uppercase tracking-wider opacity-70"
    >
      {{ label }}
    </span>

    <!-- Task ID -->
    <code class="text-[11px] font-mono relative">
      {{ displayId }}
    </code>

    <!-- Timestamp -->
    <span
      v-if="timestamp"
      class="text-[10px] opacity-60 ml-0.5"
    >
      {{ formatTimestamp(timestamp) }}
    </span>

    <!-- Copy button (shows on hover) -->
    <button
      class="opacity-0 group-hover:opacity-100 transition-opacity duration-150 ml-0.5"
      :title="`Copy task ID: ${taskId}`"
      @click.stop="copyToClipboard"
    >
      <Copy
        v-if="!copied"
        class="h-3 w-3"
      />
      <Check
        v-else
        class="h-3 w-3 text-fg-muted"
      />
    </button>
  </div>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'
import { Copy, Check } from 'lucide-vue-next'

const { getStatusColor } = useTaskStatus()

const props = defineProps<{
  status: string
  taskId: string
  timestamp?: string
  label?: string
  isCurrent?: boolean
}>()

const copied = ref(false)

const displayId = computed(() => {
  return props.taskId.substring(0, 8)
})

const pillClass = computed(() => {
  const config = getStatusColor(props.status || 'pending')
  const base = `border border-line`
  return props.isCurrent && config.ring ? `${base} ${config.ring}` : base
})

const dotClass = computed(() => {
  const config = getStatusColor(props.status || 'pending')
  return config.dot
})

const formatTimestamp = (timestamp: string) => {
  const date = new Date(timestamp)
  const now = new Date()
  const diff = now.getTime() - date.getTime()

  const seconds = Math.floor(diff / 1000)
  const minutes = Math.floor(seconds / 60)
  const hours = Math.floor(minutes / 60)
  const days = Math.floor(hours / 24)

  if (days > 0) return `${days}d ago`
  if (hours > 0) return `${hours}h ago`
  if (minutes > 0) return `${minutes}m ago`
  if (seconds > 0) return `${seconds}s ago`
  return 'just now'
}

const copyToClipboard = async () => {
  try {
    await navigator.clipboard.writeText(props.taskId)
    copied.value = true
    setTimeout(() => {
      copied.value = false
    }, 2000)
  } catch (err) {
    console.error('Failed to copy:', err)
  }
}
</script>
