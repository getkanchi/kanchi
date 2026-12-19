<template>
  <ol
    v-if="stepItems.length"
    class="space-y-2.5"
  >
    <li
      v-for="item in stepItems"
      :key="item.step.key"
      class="flex items-start gap-3 text-sm"
      :data-status="item.status"
    >
      <!-- Still icons: a finished step is checked, the current one half drawn, the rest dashed. -->
      <span class="mt-0.5 flex shrink-0"><StatusIcon :status="ICON[item.status]" /></span>

      <div class="min-w-0 flex-1">
        <p :class="item.status === 'pending' ? 'text-fg-muted' : 'text-fg'">
          {{ item.step.label }}
        </p>
        <p
          v-if="item.step.description"
          class="text-fg-muted"
        >
          {{ item.step.description }}
        </p>
      </div>

      <p class="whitespace-nowrap tabular-nums text-fg-subtle">
        <template v-if="item.status === 'completed'">
          Done
        </template>
        <template v-else-if="item.status === 'active'">
          {{ item.progress }}%
        </template>
        <template v-else>
          Pending
        </template>
      </p>
    </li>
  </ol>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import StatusIcon from '~/components/StatusIcon.vue'
import type { TaskStatusKey } from '~/composables/useTaskStatus'
import type { TaskProgressSnapshot, TaskProgressEvent } from '~/services/apiClient'

type StepStatus = 'completed' | 'active' | 'pending'

const ICON: Record<StepStatus, TaskStatusKey> = { completed: 'success', active: 'running', pending: 'pending' }

const props = defineProps<{
  snapshot?: TaskProgressSnapshot | null
}>()

const orderedSteps = computed(() => {
  const steps = props.snapshot?.steps || []
  return [...steps].sort((a, b) => {
    const orderA = a.order ?? Number.MAX_SAFE_INTEGER
    const orderB = b.order ?? Number.MAX_SAFE_INTEGER
    return orderA - orderB
  })
})

const latestByStep = computed(() => {
  const history = props.snapshot?.history || []
  const map = new Map<string, TaskProgressEvent>()

  for (const entry of history) {
    if (!entry.step_key) continue
    const existing = map.get(entry.step_key)
    if (!existing) {
      map.set(entry.step_key, entry)
      continue
    }
    const existingTs = new Date(existing.timestamp).getTime()
    const incomingTs = new Date(entry.timestamp).getTime()
    if (incomingTs >= existingTs) {
      map.set(entry.step_key, entry)
    }
  }

  return map
})

const latestStepEvent = computed(() => {
  const history = props.snapshot?.history || []
  let latest: TaskProgressEvent | null = null
  let latestTs = -1

  for (const entry of history) {
    if (!entry.step_key) continue
    const ts = new Date(entry.timestamp).getTime()
    if (ts > latestTs) {
      latest = entry
      latestTs = ts
    }
  }

  return latest
})

const latestStepIndex = computed(() => {
  if (!latestStepEvent.value?.step_key) return -1
  return orderedSteps.value.findIndex(step => step.key === latestStepEvent.value?.step_key)
})

const overallCompleted = computed(() => {
  return (props.snapshot?.latest?.progress ?? 0) >= 100
})

const activeStepKey = computed(() => {
  if (overallCompleted.value) return null
  if (!latestStepEvent.value) return null
  if ((latestStepEvent.value.progress ?? 0) >= 100) return null
  return latestStepEvent.value.step_key ?? null
})

const stepItems = computed(() => {
  return orderedSteps.value.map((step, index) => {
    const event = latestByStep.value.get(step.key)
    const progress = overallCompleted.value ? 100 : event ? Math.round(event.progress ?? 0) : 0
    const completed = overallCompleted.value
      || (event?.progress ?? 0) >= 100
      || (latestStepIndex.value >= 0 && index < latestStepIndex.value)
      || (latestStepIndex.value === index && activeStepKey.value === null && (latestStepEvent.value?.progress ?? 0) >= 100)
    const status: StepStatus = completed
      ? 'completed'
      : step.key === activeStepKey.value
        ? 'active'
        : 'pending'

    return {
      step,
      progress,
      status,
    }
  })
})
</script>
