<script setup lang="ts">
/**
 * The connection in detail: what the browser and the backend can see (live, from the status the
 * whole app shares), then what this Kanchi runs on and stores (GET /api/health/details, read when
 * shown and every 30 s after). A row Kanchi does not know is left out, never shown as "N/A" or as
 * a zero; "Not known" is never shown as fine. URLs arrive masked from the server and stay so.
 *
 * In the connection popover the groups stack; in Settings (wide) they sit two by two.
 */
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { formatClock } from '~/composables/useDateTimeFormatters'
import { statusDot } from '~/composables/useSystemStatus'
import StatusDot from '~/components/StatusDot.vue'
import { useApiService } from '~/services/apiClient'
import type { HealthData } from '~/stores/health'
import { formatShortTime } from '~/utils/taskFormat'
import { formatCount } from '~/utils/overviewRules'

withDefaults(defineProps<{
  /** In Settings: the groups two by two. */
  wide?: boolean
}>(), { wide: false })

const api = useApiService()
const healthStore = useHealthStore()
const { checks } = useSystemStatus()

const details = ref<HealthData | null>(null)
const detailsAt = ref<Date | null>(null)
const detailsFailed = ref(false)

async function readDetails() {
  try {
    details.value = await api.healthDetailsCheck()
    detailsAt.value = new Date()
    detailsFailed.value = false
  } catch {
    detailsFailed.value = true
  }
}

let timer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  void readDetails()
  timer = setInterval(readDetails, 30_000)
})
onUnmounted(() => {
  if (timer) clearInterval(timer)
})

function uptimeWords(seconds: number) {
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  if (days > 0) return `${days} d ${hours} h`
  if (hours > 0) return `${hours} h ${minutes} min`
  return `${minutes} min`
}

type Row = { label: string, value: string, mono?: boolean }
const known = (rows: Array<Row | null>) => rows.filter((row): row is Row => row !== null)

const workers = computed(() => healthStore.workersOnline ?? healthStore.health?.workers ?? null)

const live = computed(() => known([
  workers.value === null ? null : { label: 'Workers online', value: String(workers.value) },
  healthStore.health?.connections === undefined ? null : { label: 'Browser connections', value: String(healthStore.health.connections) },
]))

const runsOn = computed(() => {
  const d = details.value
  if (!d) return []
  return known([
    d.uptime_seconds === undefined ? null : { label: 'Up for', value: uptimeWords(d.uptime_seconds) },
    d.python_version ? { label: 'Python', value: d.python_version } : null,
    d.system ? { label: 'System', value: d.system } : null,
    d.log_level ? { label: 'Log level', value: d.log_level } : null,
  ])
})

const stores = computed(() => {
  const d = details.value
  if (!d) return []
  return known([
    d.broker_url ? { label: 'Broker', value: d.broker_url, mono: true } : null,
    d.database_url ? { label: 'Database', value: d.database_url, mono: true } : null,
    d.total_tasks_processed === undefined ? null : { label: 'Finished tasks kept', value: formatCount(d.total_tasks_processed) },
    d.first_task_at ? { label: 'Oldest event kept', value: formatShortTime(d.first_task_at) } : null,
  ])
})
</script>

<template>
  <div :class="wide ? 'grid grid-cols-1 gap-x-10 gap-y-5 sm:grid-cols-2' : 'space-y-4'">
    <div>
      <h4 class="mb-1.5 text-xs font-medium text-fg-subtle">
        Health
      </h4>
      <dl class="space-y-1.5 text-sm">
        <div
          v-for="check in checks"
          :key="check.label"
          class="flex items-center justify-between gap-4"
          :data-testid="`check-${check.label}`"
        >
          <dt class="text-fg-muted">
            {{ check.label }}
          </dt>
          <dd class="flex items-center gap-1.5 text-fg">
            <StatusDot :status="statusDot[check.level]" />
            {{ check.value }}
          </dd>
        </div>
        <div
          v-for="row in live"
          :key="row.label"
          class="flex items-center justify-between gap-4"
        >
          <dt class="text-fg-muted">
            {{ row.label }}
          </dt>
          <dd class="tabular-nums text-fg">
            {{ row.value }}
          </dd>
        </div>
      </dl>
    </div>

    <div
      v-if="runsOn.length || stores.length"
      class="space-y-4"
    >
      <div v-if="stores.length">
        <h4 class="mb-1.5 text-xs font-medium text-fg-subtle">
          Reads and stores
        </h4>
        <dl class="space-y-1.5 text-sm">
          <div
            v-for="row in stores"
            :key="row.label"
            class="flex items-baseline justify-between gap-4"
          >
            <dt class="shrink-0 text-fg-muted">
              {{ row.label }}
            </dt>
            <dd
              class="min-w-0 truncate text-right tabular-nums text-fg"
              :class="row.mono ? 'font-mono text-xs tracking-mono' : ''"
              :title="row.value"
            >
              {{ row.value }}
            </dd>
          </div>
        </dl>
      </div>
      <div v-if="runsOn.length">
        <h4 class="mb-1.5 text-xs font-medium text-fg-subtle">
          Runs on
        </h4>
        <dl class="space-y-1.5 text-sm">
          <div
            v-for="row in runsOn"
            :key="row.label"
            class="flex items-center justify-between gap-4"
          >
            <dt class="text-fg-muted">
              {{ row.label }}
            </dt>
            <dd class="tabular-nums text-fg">
              {{ row.value }}
            </dd>
          </div>
        </dl>
      </div>
    </div>
    <p
      v-else-if="detailsFailed"
      class="text-sm text-fg-muted"
    >
      Kanchi could not read what it runs on and stores.
    </p>

    <p
      v-if="detailsAt"
      class="flex items-center justify-between border-t border-line-subtle pt-2 text-xs text-fg-subtle"
      :class="wide ? 'sm:col-span-2' : ''"
    >
      <span>Read at</span>
      <span class="tabular-nums">{{ formatClock(detailsAt) }}</span>
    </p>
  </div>
</template>
