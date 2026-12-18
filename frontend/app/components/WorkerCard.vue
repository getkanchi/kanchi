<template>
  <div
    class="border border-border-subtle rounded-lg overflow-hidden transition-all duration-300 bg-background-surface"
    :class="{ 'opacity-75': worker.status === 'offline' }"
  >
    <button
      type="button"
      class="block w-full p-4 text-left hover:bg-background-surface/10 transition-colors"
      :aria-expanded="isExpanded"
      @click="isExpanded = !isExpanded"
    >
      <div class="flex items-center justify-between mb-3">
        <div class="flex items-center gap-2 min-w-0">
          <StatusDot
            :status="getWorkerStatusType(worker.status)"
            :pulse="worker.status === 'online'"
          />
          <span class="font-mono text-xs truncate">{{ worker.hostname }}</span>
        </div>
        <div class="flex items-center gap-2">
          <span
            class="text-xs text-text-muted"
            :title="`Last event from this worker: ${worker.timestamp}`"
          >{{ formatTimestamp(worker.timestamp) }}</span>
          <ChevronDown
            class="w-4 h-4 text-text-muted transition-transform"
            :class="{ 'rotate-180': isExpanded }"
          />
        </div>
      </div>

      <div class="grid grid-cols-2 gap-4 text-xs">
        <div>
          <div class="text-text-muted mb-0.5">
            Active
          </div>
          <div class="font-mono font-medium">
            {{ worker.active_tasks ?? 0 }}
          </div>
        </div>
        <div>
          <div class="text-text-muted mb-0.5">
            Processed
          </div>
          <div
            class="font-mono"
            data-testid="worker-processed"
          >
            {{ worker.processed_tasks ?? 0 }}
          </div>
        </div>
      </div>
    </button>

    <!-- Only what the backend reports for a worker (WorkerInfo); rows without a value are left out. -->
    <div
      v-if="isExpanded"
      class="border-t border-border p-4"
    >
      <dl
        v-if="details.length"
        class="grid grid-cols-2 gap-x-8 gap-y-2 text-xs"
      >
        <div
          v-for="row in details"
          :key="row.label"
          class="flex justify-between gap-2"
        >
          <dt class="text-text-muted">
            {{ row.label }}
          </dt>
          <dd class="font-mono truncate">
            {{ row.value }}
          </dd>
        </div>
      </dl>
      <p
        v-else
        class="text-xs text-text-muted"
      >
        This worker has not reported its software or load yet.
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { ChevronDown } from 'lucide-vue-next'
import StatusDot from '~/components/StatusDot.vue'
import { formatTimestamp } from '~/composables/useDateTimeFormatters'
import type { WorkerInfo } from '~/services/apiClient'

const { getWorkerStatusType } = useWorkerStatus()

const props = defineProps<{
  worker: WorkerInfo
}>()

const isExpanded = ref(false)

const details = computed(() => {
  const w = props.worker
  const rows: Array<{ label: string, value: string }> = []
  if (w.sw_ident) rows.push({ label: 'Software', value: w.sw_ident })
  if (w.sw_ver) rows.push({ label: 'Version', value: w.sw_ver })
  if (w.sw_sys) rows.push({ label: 'System', value: w.sw_sys })
  if (w.loadavg?.length) rows.push({ label: 'Load avg', value: w.loadavg.map(l => l.toFixed(2)).join(', ') })
  if (typeof w.freq === 'number') rows.push({ label: 'Heartbeat', value: `every ${w.freq}s` })
  return rows
})
</script>
