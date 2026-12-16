<template>
  <div class="space-y-3">
    <!-- What the browser and the backend can see; "Not known" is never shown as fine. -->
    <div>
      <h4 class="mb-1.5 text-xs font-medium text-fg-subtle">
        Connection health
      </h4>
      <div class="space-y-1.5">
        <div
          v-for="check in checks"
          :key="check.label"
          class="flex items-center justify-between gap-4 text-sm"
          :data-testid="`check-${check.label}`"
        >
          <span class="text-fg-muted">{{ check.label }}</span>
          <div class="flex items-center gap-1.5">
            <StatusDot :status="statusDot[check.level]" />
            <span class="text-fg">{{ check.value }}</span>
          </div>
        </div>
        <div class="flex items-center justify-between gap-4 text-sm">
          <span class="text-fg-muted">Workers online</span>
          <span class="tabular-nums text-fg">{{ healthStore.workersOnline ?? healthData?.workers ?? 'Not known' }}</span>
        </div>
        <div
          v-if="healthData?.connections !== undefined"
          class="flex items-center justify-between gap-4 text-sm"
        >
          <span class="text-fg-muted">Browser connections</span>
          <span class="tabular-nums text-fg">{{ healthData.connections }}</span>
        </div>
      </div>
    </div>

    <Separator class="bg-line-subtle" />

    <!-- System Information Section -->
    <div>
      <h4 class="mb-1.5 text-xs font-medium text-fg-subtle">
        System
      </h4>
      <div class="space-y-1.5">
        <div class="flex items-center justify-between gap-4 text-sm">
          <span class="text-fg-muted">Uptime</span>
          <span class="tabular-nums text-fg">{{ formattedUptime }}</span>
        </div>
        <div class="flex items-center justify-between gap-4 text-sm">
          <span class="text-fg-muted">Python</span>
          <span class="tabular-nums text-fg">{{ healthData?.python_version ?? 'N/A' }}</span>
        </div>
        <div class="flex items-center justify-between gap-4 text-sm">
          <span class="text-fg-muted">Platform</span>
          <span
            class="max-w-[200px] truncate text-fg"
            :title="healthData?.platform"
          >{{ healthData?.system ?? 'N/A' }}</span>
        </div>
        <div class="flex items-center justify-between gap-4 text-sm">
          <span class="text-fg-muted">API version</span>
          <span class="tabular-nums text-fg">{{ healthData?.api_version ?? 'N/A' }}</span>
        </div>
      </div>
    </div>

    <Separator class="bg-line-subtle" />

    <!-- Configuration Section -->
    <div>
      <h4 class="mb-1.5 text-xs font-medium text-fg-subtle">
        Configuration
      </h4>
      <div class="space-y-2">
        <div class="text-sm">
          <div class="mb-1 flex items-center gap-1.5">
            <Database class="h-3.5 w-3.5 text-fg-subtle" />
            <span class="text-fg-muted">Database</span>
          </div>
          <SecretField
            :value="healthData?.database_url_full ?? 'N/A'"
            :masked-value="healthData?.database_url ?? 'N/A'"
          />
        </div>
        <div class="text-sm">
          <div class="mb-1 flex items-center gap-1.5">
            <Server class="h-3.5 w-3.5 text-fg-subtle" />
            <span class="text-fg-muted">Broker</span>
          </div>
          <SecretField
            :value="healthData?.broker_url_full ?? 'N/A'"
            :masked-value="healthData?.broker_url ?? 'N/A'"
          />
        </div>
        <div class="flex items-center justify-between gap-4 text-sm">
          <span class="text-fg-muted">Log level</span>
          <span class="text-fg">{{ healthData?.log_level ?? 'N/A' }}</span>
        </div>
      </div>
    </div>

    <Separator class="bg-line-subtle" />

    <!-- Statistics Section -->
    <div>
      <h4 class="mb-1.5 text-xs font-medium text-fg-subtle">
        Statistics
      </h4>
      <div class="space-y-1.5">
        <div class="flex items-center justify-between gap-4 text-sm">
          <span class="text-fg-muted">Tasks processed</span>
          <span class="tabular-nums text-fg">{{ healthData?.total_tasks_processed?.toLocaleString() ?? 0 }}</span>
        </div>
        <div class="flex items-center justify-between gap-4 text-sm">
          <span class="text-fg-muted">First task</span>
          <span
            class="text-fg"
            :title="healthData?.first_task_at ?? undefined"
          >
            {{ formattedFirstTask }}
          </span>
        </div>
      </div>
    </div>

    <div class="flex items-center justify-between border-t border-line-subtle pt-2 text-xs text-fg-subtle">
      <span>Last updated</span>
      <span class="tabular-nums">{{ lastUpdated }}</span>
    </div>
  </div>
</template>

<script setup lang="ts">
import { formatClock } from '~/composables/useDateTimeFormatters'
import { computed, onMounted } from 'vue'
import { Database, Server } from 'lucide-vue-next'
import { statusDot } from '~/composables/useSystemStatus'
import StatusDot from '~/components/StatusDot.vue'
import SecretField from '~/components/SecretField.vue'
import { Separator } from '@/components/ui/separator'
import type { HealthData } from '~/stores/health'

const healthStore = useHealthStore()
const { checks } = useSystemStatus()

const authStore = useAuthStore()
const { isAuthenticated } = storeToRefs(authStore)

const healthData = computed<HealthData | null>(() => healthStore.health)
const lastUpdated = computed(() => healthStore.fetchedAt ? formatClock(healthStore.fetchedAt) : 'never')

onMounted(async () => {
  await fetchHealthData()
})

const fetchHealthData = async () => {
  try {
    if (!isAuthenticated.value) {
      await healthStore.fetchHealth()
    } else {
      await healthStore.fetchHealthDetails()
    }
  } catch {
    // Recorded in healthStore.fetchError; the checks above show it.
  }
}

const formattedUptime = computed(() => {
  if (!healthData.value?.uptime_seconds) return 'N/A'

  const seconds = healthData.value.uptime_seconds
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)

  if (days > 0) {
    return `${days}d ${hours}h ${minutes}m`
  } else if (hours > 0) {
    return `${hours}h ${minutes}m`
  } else {
    return `${minutes}m`
  }
})

const formattedFirstTask = computed(() => {
  if (!healthData.value?.first_task_at) return 'No tasks yet'

  try {
    const date = new Date(healthData.value.first_task_at)
    const now = new Date()
    const diffMs = now.getTime() - date.getTime()
    const diffDays = Math.floor(diffMs / (1000 * 60 * 60 * 24))

    if (diffDays > 7) {
      return date.toLocaleDateString()
    } else if (diffDays > 0) {
      return `${diffDays}d ago`
    } else {
      return 'Today'
    }
  } catch {
    return 'Invalid date'
  }
})

// Expose refresh function for parent
defineExpose({
  refresh: fetchHealthData,
})
</script>
