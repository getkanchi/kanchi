<script setup lang="ts">
/**
 * A task's runs per hour as bars: grey for the runs, red for the part that failed (red means a
 * person may have to act, design rule 7). An hour without runs is a hairline, so a quiet hour
 * reads as quiet and not as missing data. Each bar says its hour and counts to a screen reader.
 */
import { computed } from 'vue'
import type { TimelineBucket } from '~/services/apiClient'

const props = withDefaults(defineProps<{
  buckets: TimelineBucket[]
  /** A row's small version: no labels, 24 px high. */
  compact?: boolean
}>(), { compact: false })

const peak = computed(() => Math.max(0, ...props.buckets.map(b => b.total_executions)))

function height(count: number) {
  if (!peak.value || !count) return '0%'
  return `${Math.max((count / peak.value) * 100, 8)}%`
}

function hourLabel(timestamp: string) {
  const t = new Date(timestamp)
  return `${String(t.getHours()).padStart(2, '0')}:00`
}

function describe(bucket: TimelineBucket) {
  const parts = [`${hourLabel(bucket.timestamp)}: ${bucket.total_executions} run${bucket.total_executions === 1 ? '' : 's'}`]
  if (bucket.failed) parts.push(`${bucket.failed} failed`)
  if (bucket.retried) parts.push(`${bucket.retried} retried`)
  return parts.join(', ')
}

const summary = computed(() => {
  const runs = props.buckets.reduce((sum, b) => sum + b.total_executions, 0)
  const failed = props.buckets.reduce((sum, b) => sum + b.failed, 0)
  return `${runs} runs in ${props.buckets.length} hours${failed ? `, ${failed} failed` : ''}`
})
</script>

<template>
  <div>
    <div
      class="flex items-end gap-px"
      :class="compact ? 'h-6' : 'h-16'"
      role="img"
      :aria-label="summary"
    >
      <div
        v-for="(bucket, index) in buckets"
        :key="index"
        class="relative flex h-full min-w-0 flex-1 flex-col justify-end"
        :title="describe(bucket)"
      >
        <div
          v-if="!bucket.total_executions"
          class="h-px w-full bg-line"
        />
        <div
          v-else
          class="flex w-full flex-col overflow-hidden rounded-[2px]"
          :style="{ height: height(bucket.total_executions) }"
        >
          <div
            v-if="bucket.failed"
            class="w-full bg-danger"
            :style="{ height: `${(bucket.failed / bucket.total_executions) * 100}%` }"
          />
          <div class="w-full flex-1 bg-fg-subtle/60" />
        </div>
      </div>
    </div>
    <div
      v-if="!compact"
      class="mt-1.5 flex justify-between text-2xs tabular-nums text-fg-subtle"
    >
      <span>24 h ago</span>
      <span>12 h</span>
      <span>now</span>
    </div>
  </div>
</template>
