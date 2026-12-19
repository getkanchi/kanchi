<script setup lang="ts">
/**
 * Queues: every queue Kanchi knows (from workers, task-sent events, KANCHI_QUEUES and, on
 * Redis, the broker), with what waits in it. Opens with one sentence (queueRules.queuesHeadline);
 * a queue opens beside the list.
 *
 * Red only for a queue with messages waiting and no online worker taking from it. Growing and
 * old messages are said as counts: Kanchi keeps no usual depth to call them unusual.
 *
 * Depth comes from the ingesting process, which reads the broker every
 * broker.poll_interval_seconds; the page reads the list at that interval. State in the URL:
 * queue=<name>.
 */
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import DataFreshnessBanner from '~/components/DataFreshnessBanner.vue'
import SearchField from '~/components/common/SearchField.vue'
import QueueIcon from '~/components/queues/QueueIcon.vue'
import QueuePanel from '~/components/queues/QueuePanel.vue'
import QueuesHeadline from '~/components/queues/QueuesHeadline.vue'
import { Sheet, SheetContent, SheetTitle } from '~/components/ui/sheet'
import type { QueueSummary } from '~/services/apiClient'
import { ageWords, brokerName, changeWords, isStranded, queueIcon, sortQueues } from '~/utils/queueRules'
import { workerInEnvironment } from '~/utils/workerRules'

const queuesStore = useQueuesStore()
const workersStore = useWorkersStore()
const environmentStore = useEnvironmentStore()
const wsStore = useWebSocketStore()
const route = useRoute()
const router = useRouter()

/* ---------- state in the URL ---------- */

const selectedName = computed<string | null>({
  get: () => (typeof route.query.queue === 'string' ? route.query.queue : null),
  set: (value) => {
    const query = Object.fromEntries(
      Object.entries({ ...route.query, queue: value ?? undefined }).filter(([, v]) => v !== undefined),
    )
    router.replace({ query })
  },
})
const search = ref('')

/* ---------- data ---------- */

const loaded = ref(false)
const now = ref(new Date())
const workers = computed(() => workersStore.workers.filter(w => workerInEnvironment(w, environmentStore.activeEnvironment)))
const pollSeconds = computed(() => Math.round(queuesStore.broker?.poll_interval_seconds || 10))

async function load() {
  await Promise.allSettled([queuesStore.fetchQueues(), workersStore.fetchWorkers()])
  loaded.value = true
}

let refreshTimer: ReturnType<typeof setTimeout> | null = null
function scheduleRefresh() {
  refreshTimer = setTimeout(async () => {
    await Promise.allSettled([queuesStore.fetchQueues(), workersStore.fetchWorkers()])
    scheduleRefresh()
  }, Math.max(5, pollSeconds.value) * 1000)
}
let clockTimer: ReturnType<typeof setInterval> | null = null
onMounted(async () => {
  clockTimer = setInterval(() => {
    now.value = new Date()
  }, 1000)
  await load()
  scheduleRefresh()
})
// After a reconnect, a resync or an environment change, read again.
const stopLoad = wsStore.onLoad(() => {
  if (loaded.value) return load()
})
onUnmounted(() => {
  stopLoad()
  if (refreshTimer) clearTimeout(refreshTimer)
  if (clockTimer) clearInterval(clockTimer)
})

/* ---------- the list ---------- */

const rows = computed(() => {
  const text = search.value.trim()
  return sortQueues(queuesStore.queues).filter(q => !text || q.name.includes(text))
})
const selected = computed(() => queuesStore.queues.find(q => q.name === selectedName.value) ?? null)

function toggle(queue: QueueSummary) {
  selectedName.value = selectedName.value === queue.name ? null : queue.name
}

const listEl = ref<HTMLElement | null>(null)
function onRowKeydown(event: KeyboardEvent, queue: QueueSummary, index: number) {
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    toggle(queue)
    return
  }
  if (event.key === 'Escape' && selectedName.value) {
    selectedName.value = null
    return
  }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
  event.preventDefault()
  const next = index + (event.key === 'ArrowDown' ? 1 : -1)
  listEl.value?.querySelectorAll<HTMLElement>('tbody tr[tabindex]')?.[next]?.focus()
}

/** "Redis, read 4 s ago, every 10 s", or why depth is not read here. */
const source = computed(() => {
  const b = queuesStore.broker
  if (!b) return ''
  if (!b.available || b.role !== 'leader') return ''
  const at = b.polled_at ? Date.parse(b.polled_at) : NaN
  const ago = Number.isFinite(at) ? `, read ${ageWords((now.value.getTime() - at) / 1000)} ago` : ''
  return `${brokerName(b)}${ago}, every ${pollSeconds.value} s`
})

/* The note under the list: what the numbers mean on this broker. */
const note = computed(() => {
  const b = queuesStore.broker
  const parts: string[] = []
  if (b?.depth_meaning && b.available) parts.push(`Waiting counts ${b.depth_meaning.charAt(0).toLowerCase()}${b.depth_meaning.slice(1)}`)
  const from = new Set(queuesStore.queues.map(q => q.consumers_from).filter(Boolean))
  if (from.has('workers')) parts.push('Consumers are the online workers that say they take from the queue.')
  if (from.has('broker')) parts.push('Consumers is the broker\'s own count.')
  if (showOldest.value && rows.value.some(q => q.oldest_age_seconds !== null && q.oldest_age_seconds !== undefined)) {
    parts.push('Oldest is how long the oldest message has waited, when Kanchi saw it sent.')
  }
  if (queuesStore.untracked) {
    parts.push(`${queuesStore.untracked.toLocaleString('en-US')} more ${queuesStore.untracked === 1 ? 'queue was' : 'queues were'} seen and not listed: Kanchi tracks at most KANCHI_QUEUE_MAX.`)
  }
  return parts.join(' ')
})

/* ---------- size ---------- */

const rootEl = ref<HTMLElement | null>(null)
const width = ref(1200)
useResizeObserver(rootEl, (entries) => {
  width.value = entries[0]?.contentRect.width ?? width.value
})
const split = computed(() => width.value >= 1040)
const listWidth = computed(() => (split.value && selected.value ? width.value - 452 : width.value))
const showLabel = computed(() => listWidth.value >= 520)
const showChange = computed(() => listWidth.value >= 460)
const showOldest = computed(() => listWidth.value >= 620)
/** The change column covers the monitor's change window (5 minutes unless set otherwise). */
const changeHeader = computed(() => {
  const window = queuesStore.queues.find(q => q.change_window_seconds)?.change_window_seconds ?? 300
  return `${Math.max(1, Math.round(window / 60))} min`
})
const columns = computed(() => 4 + (showChange.value ? 1 : 0) + (showOldest.value ? 1 : 0))
const sheetOpen = computed({
  get: () => !split.value && Boolean(selected.value),
  set: (open) => {
    if (!open) selectedName.value = null
  },
})
</script>

<template>
  <div ref="rootEl">
    <DataFreshnessBanner
      :errors="[queuesStore.fetchError]"
      :loaded-at="queuesStore.loadedAt"
      @retry="load"
    />

    <header class="flex min-h-[52px] first:-mt-6 flex-wrap items-center gap-x-3 gap-y-1">
      <h1 class="text-base font-semibold tracking-title text-fg">
        Queues
      </h1>
      <span
        v-if="source"
        class="ml-auto text-sm text-fg-subtle"
        data-testid="queues-source"
      >{{ source }}</span>
    </header>

    <p
      v-if="!loaded"
      class="py-6 text-sm text-fg-muted"
    >
      Loading queues…
    </p>

    <template v-else>
      <QueuesHeadline
        :queues="queuesStore.queues"
        :broker="queuesStore.broker"
        :selected="selectedName"
        @open="selectedName = $event"
      />

      <div class="mb-3 flex flex-wrap items-center gap-2">
        <SearchField
          v-model="search"
          placeholder="Filter by name"
          class="w-full max-w-[260px]"
        />
      </div>

      <div
        class="grid items-start border-t border-line-subtle"
        :class="split && selected ? 'grid-cols-[minmax(0,1fr)_452px]' : 'grid-cols-[minmax(0,1fr)]'"
      >
        <div
          ref="listEl"
          class="min-w-0"
        >
          <table
            class="w-full table-fixed border-collapse text-sm"
            aria-label="Queues"
            data-testid="queues-list"
          >
            <colgroup>
              <col :class="showLabel ? 'w-[148px]' : 'w-9'">
              <col>
              <col class="w-[84px]">
              <col
                v-if="showChange"
                class="w-[72px]"
              >
              <col class="w-[96px]">
              <col
                v-if="showOldest"
                class="w-[84px]"
              >
            </colgroup>
            <thead>
              <tr class="h-row-header border-b border-line-subtle text-left text-xs text-fg-subtle">
                <th class="pl-2.5 font-normal">
                  <span :class="showLabel ? '' : 'sr-only'">Status</span>
                </th>
                <th class="px-2 font-normal">
                  Queue
                </th>
                <th class="px-2 text-right font-normal">
                  Waiting
                </th>
                <th
                  v-if="showChange"
                  class="px-2 text-right font-normal"
                  :title="`Change in messages waiting over the last ${changeHeader}`"
                >
                  {{ changeHeader }}
                </th>
                <th class="px-2 text-right font-normal">
                  Consumers
                </th>
                <th
                  v-if="showOldest"
                  class="px-2 pr-3 text-right font-normal"
                >
                  Oldest
                </th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(queue, index) in rows"
                :key="queue.name"
                tabindex="0"
                :aria-selected="selectedName === queue.name"
                :data-queue="queue.name"
                class="group h-row cursor-pointer outline-none transition-colors duration-fast hover:bg-hover focus-visible:bg-hover focus-visible:shadow-[inset_0_0_0_2px_var(--focus-color)]"
                :class="selectedName === queue.name ? 'bg-selected hover:bg-selected' : ''"
                @click="toggle(queue)"
                @keydown="onRowKeydown($event, queue, index)"
              >
                <td class="relative truncate pl-2.5">
                  <span
                    v-if="selectedName === queue.name"
                    class="absolute bottom-2 left-0 top-2 w-0.5 rounded-r-xs bg-fg"
                    aria-hidden="true"
                  />
                  <span
                    class="inline-flex items-center gap-1.5 align-middle"
                    :class="isStranded(queue) ? 'text-danger' : 'text-fg-muted'"
                  >
                    <QueueIcon :name="queueIcon(queue)" />
                    <span :class="showLabel ? '' : 'sr-only'">{{ queue.attention?.label ?? 'Unknown' }}</span>
                  </span>
                </td>
                <td
                  class="truncate px-2 font-medium"
                  :class="queue.depth ? 'text-fg' : 'text-fg-muted'"
                  :title="queue.name"
                >
                  {{ queue.name }}
                </td>
                <td
                  class="px-2 text-right tabular-nums"
                  :class="queue.depth ? 'text-fg' : 'text-fg-subtle'"
                >
                  {{ queue.depth === null || queue.depth === undefined ? '–' : queue.depth.toLocaleString('en-US') }}
                </td>
                <td
                  v-if="showChange"
                  class="px-2 text-right tabular-nums"
                  :class="queue.depth_change ? 'text-fg-muted' : 'text-fg-subtle'"
                >
                  {{ changeWords(queue.depth_change) || '–' }}
                </td>
                <td
                  class="px-2 text-right tabular-nums"
                  :class="queue.consumers === 0 && isStranded(queue) ? 'text-danger' : 'text-fg-muted'"
                >
                  {{ queue.consumers === null || queue.consumers === undefined ? '–' : queue.consumers }}
                </td>
                <td
                  v-if="showOldest"
                  class="px-2 pr-3 text-right tabular-nums text-fg-subtle"
                >
                  {{ queue.depth ? ageWords(queue.oldest_age_seconds) : '' }}
                </td>
              </tr>
              <tr v-if="!rows.length">
                <td
                  :colspan="columns"
                  class="px-2.5 py-8 text-center"
                >
                  <p class="font-medium text-fg">
                    {{ search.trim() ? 'No queue matches' : 'No queue yet' }}
                  </p>
                  <p class="mt-0.5 text-sm text-fg-subtle">
                    {{ search.trim() ? 'Queue names are case-sensitive.' : 'A queue shows here once a worker says it takes from it or a task is sent to it.' }}
                  </p>
                </td>
              </tr>
            </tbody>
          </table>
          <p
            v-if="note && rows.length"
            class="max-w-[84ch] px-2.5 pt-4 text-sm text-fg-subtle"
            data-testid="queues-note"
          >
            {{ note }}
          </p>
        </div>

        <aside
          v-if="split && selected"
          class="sticky top-0 max-h-[calc(100dvh-16px)] min-w-0 self-start overflow-y-auto border-l border-line-subtle"
          aria-label="Queue detail"
        >
          <QueuePanel
            :queue="selected"
            :workers="workers"
            :now="now"
            :poll-seconds="pollSeconds"
            @close="selectedName = null"
          />
        </aside>
      </div>
    </template>

    <Sheet v-model:open="sheetOpen">
      <SheetContent class="w-full max-w-[452px] overflow-y-auto p-0 [&>button.absolute]:hidden">
        <SheetTitle class="sr-only">
          Queue
        </SheetTitle>
        <QueuePanel
          v-if="selected"
          :queue="selected"
          :workers="workers"
          :now="now"
          :poll-seconds="pollSeconds"
          @close="selectedName = null"
        />
      </SheetContent>
    </Sheet>
  </div>
</template>
