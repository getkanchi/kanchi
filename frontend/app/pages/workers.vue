<script setup lang="ts">
/**
 * Workers: the ones online now, and the ones that went offline in the last hour (Kanchi
 * forgets an offline worker an hour after it last heard from it). Opens with one sentence
 * (workerRules.workersHeadline); a worker opens beside the list.
 *
 * Going offline is a fact, not a fault: pods are replaced on every deploy. Only its
 * consequences are red: runs it left orphaned, a queue it took from that messages wait in
 * with no online worker taking from it, or no worker online at all.
 *
 * State in the URL: view=offline, worker=<hostname>. Worker status arrives live; the list
 * is fetched again every 10 s for what only the API knows (queues, rate, late heartbeats).
 */
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import DataFreshnessBanner from '~/components/DataFreshnessBanner.vue'
import SearchField from '~/components/common/SearchField.vue'
import SegmentedControl from '~/components/common/SegmentedControl.vue'
import StatusIcon from '~/components/StatusIcon.vue'
import WorkerIcon from '~/components/workers/WorkerIcon.vue'
import WorkerPanel from '~/components/workers/WorkerPanel.vue'
import WorkersHeadline from '~/components/workers/WorkersHeadline.vue'
import { Sheet, SheetContent, SheetTitle } from '~/components/ui/sheet'
import type { WorkerInfo } from '~/services/apiClient'
import {
  offlineWorkers,
  onlineWorkers,
  perMinute,
  plural,
  seconds,
  unresolved,
  usualVersion,
  wentAtWords,
  workerInEnvironment,
  type WorkerFacts,
} from '~/utils/workerRules'

const REFRESH_MS = 10_000
const ORPHANS_EVERY = 3

const workersStore = useWorkersStore()
const orphanStore = useOrphanTasksStore()
const queuesStore = useQueuesStore()
const environmentStore = useEnvironmentStore()
const wsStore = useWebSocketStore()
const route = useRoute()
const router = useRouter()

/* ---------- state in the URL ---------- */

type View = 'online' | 'offline'

function setQuery(patch: Record<string, string | undefined>) {
  const query = Object.fromEntries(
    Object.entries({ ...route.query, ...patch }).filter(([, value]) => value !== undefined),
  )
  router.replace({ query })
}

const view = computed<View>({
  get: () => (route.query.view === 'offline' ? 'offline' : 'online'),
  set: value => setQuery({ view: value === 'offline' ? 'offline' : undefined }),
})
const selectedName = computed<string | null>({
  get: () => (typeof route.query.worker === 'string' ? route.query.worker : null),
  set: value => setQuery({ worker: value ?? undefined }),
})
const search = ref('')

function selectWorker(hostname: string) {
  const worker = facts.value.workers.find(w => w.hostname === hostname)
  setQuery({
    worker: hostname,
    view: worker?.status === 'offline' ? 'offline' : undefined,
  })
}

/* ---------- data ---------- */

const loaded = ref(false)
const now = ref(new Date())

const facts = computed<WorkerFacts>(() => ({
  workers: workersStore.workers.filter(worker => workerInEnvironment(worker, environmentStore.activeEnvironment)),
  orphans: unresolved(orphanStore.orphanedTasks),
  queues: queuesStore.loadedAt && !queuesStore.fetchError ? queuesStore.queues : null,
}))

async function load() {
  await Promise.allSettled([
    workersStore.fetchWorkers(),
    orphanStore.fetchOrphanedTasks(),
    queuesStore.fetchQueues(),
  ])
  loaded.value = true
}

let rounds = 0
async function refresh() {
  rounds += 1
  await Promise.allSettled([
    workersStore.fetchWorkers(),
    queuesStore.fetchQueues(),
    rounds % ORPHANS_EVERY === 0 ? orphanStore.fetchOrphanedTasks() : Promise.resolve(),
  ])
}

// A worker that just went offline may have left runs orphaned: Kanchi marks them as it
// learns the worker is gone, so ask once it has had a moment.
const offlineNames = computed(() => facts.value.workers.filter(w => w.status === 'offline').map(w => w.hostname).sort().join(','))
let orphanTimer: ReturnType<typeof setTimeout> | null = null
watch(offlineNames, (next, previous) => {
  if (!loaded.value || next === previous) return
  if (orphanTimer) clearTimeout(orphanTimer)
  orphanTimer = setTimeout(() => {
    orphanStore.fetchOrphanedTasks().catch(() => {})
    workersStore.fetchWorkers().catch(() => {})
  }, 2000)
})

let refreshTimer: ReturnType<typeof setInterval> | null = null
let clockTimer: ReturnType<typeof setInterval> | null = null
onMounted(() => {
  load()
  refreshTimer = setInterval(refresh, REFRESH_MS)
  clockTimer = setInterval(() => {
    now.value = new Date()
  }, 1000)
})
// After a reconnect, a resync or an environment change, fetch everything again.
const stopLoad = wsStore.onLoad(() => {
  if (loaded.value) return load()
})
onUnmounted(() => {
  stopLoad()
  if (refreshTimer) clearInterval(refreshTimer)
  if (clockTimer) clearInterval(clockTimer)
  if (orphanTimer) clearTimeout(orphanTimer)
})

/* ---------- the list ---------- */

const online = computed(() => onlineWorkers(facts.value.workers))
const offline = computed(() => offlineWorkers(facts.value))
const orphansLeft = computed(() => offline.value.reduce((sum, o) => sum + o.orphans.length, 0))
const usual = computed(() => usualVersion(facts.value.workers))

function matches(worker: WorkerInfo, text: string) {
  if (!text) return true
  return worker.hostname.toLowerCase().includes(text) || (worker.queues ?? []).some(queue => queue.toLowerCase().includes(text))
}

interface Row {
  worker: WorkerInfo
  late: boolean
  version: string | null
  orphans: number
  red: boolean
}

const rows = computed<Row[]>(() => {
  const text = search.value.trim().toLowerCase()
  if (view.value === 'online') {
    return online.value.filter(w => matches(w, text)).map(worker => ({
      worker,
      late: worker.heartbeat_late === true,
      version: worker.sw_ver && usual.value && worker.sw_ver !== usual.value ? worker.sw_ver : null,
      orphans: 0,
      red: false,
    }))
  }
  return offline.value.filter(o => matches(o.worker, text)).map(o => ({
    worker: o.worker,
    late: false,
    version: null,
    orphans: o.orphans.length,
    red: o.needsPerson,
  }))
})

const selected = computed(() => facts.value.workers.find(w => w.hostname === selectedName.value) ?? null)

function toggle(worker: WorkerInfo) {
  selectedName.value = selectedName.value === worker.hostname ? null : worker.hostname
}

const listEl = ref<HTMLElement | null>(null)
function onRowKeydown(event: KeyboardEvent, row: Row, index: number) {
  if (event.key === 'Enter' || event.key === ' ') {
    event.preventDefault()
    toggle(row.worker)
    return
  }
  if (event.key === 'Escape' && selectedName.value) {
    selectedName.value = null
    return
  }
  if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return
  event.preventDefault()
  const next = index + (event.key === 'ArrowDown' ? 1 : -1)
  const rowsEls = listEl.value?.querySelectorAll<HTMLElement>('tbody tr[tabindex]')
  rowsEls?.[next]?.focus()
}

/* The note under the list: rules over what the list shows. */
const note = computed(() => {
  if (view.value === 'offline') {
    return 'Went silent: its heartbeats stopped and it said nothing. Shut down: it sent a goodbye. Kanchi forgets an offline worker an hour after it last heard from it.'
  }
  const list = online.value
  if (!list.length) return ''
  const after = seconds(list[0]!.offline_after_seconds ?? 30)
  const rule = `Kanchi marks a worker offline after ${after} without a heartbeat.`
  const v = usual.value
  if (!v || list.some(w => !w.sw_ver)) return rule
  const odd = list.filter(w => w.sw_ver !== v)
  if (!odd.length) return `${list.length === 1 ? 'It runs' : 'All run'} Celery ${v}. ${rule}`
  if (odd.length <= 2) return `All but ${odd.map(w => w.hostname).join(' and ')} run Celery ${v}. ${rule}`
  return `${odd.length} workers run another Celery version than ${v}; it shows beside their name. ${rule}`
})

const empty = computed(() => {
  if (search.value.trim()) return { title: 'No worker matches', hint: 'Try a worker or queue name.' }
  if (view.value === 'online') return { title: 'No worker is online', hint: '' }
  return { title: 'No worker went offline in the last hour', hint: '' }
})

const viewOptions = computed(() => [
  { value: 'online' as View, label: `Online ${online.value.length}` },
  { value: 'offline' as View, label: `Offline ${offline.value.length}` },
])

/* ---------- size ---------- */

const rootEl = ref<HTMLElement | null>(null)
const width = ref(1200)
useResizeObserver(rootEl, (entries) => {
  width.value = entries[0]?.contentRect.width ?? width.value
})
const SPLIT_FROM = 1040
const split = computed(() => width.value >= SPLIT_FROM)
const listWidth = computed(() => (split.value && selected.value ? width.value - 452 : width.value))
const showQueues = computed(() => listWidth.value >= 560)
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
      :errors="[workersStore.fetchError, orphanStore.fetchError]"
      :loaded-at="workersStore.loadedAt"
      @retry="load"
    />

    <header class="mb-1 flex flex-wrap items-center justify-between gap-3">
      <h1 class="text-2xl font-semibold tracking-heading text-fg">
        Workers
      </h1>
    </header>

    <p
      v-if="!loaded"
      class="py-6 text-sm text-fg-muted"
    >
      Loading workers…
    </p>

    <template v-else>
      <WorkersHeadline
        :facts="facts"
        :now="now"
        @select="selectWorker"
        @show-offline="view = 'offline'"
      />

      <div class="mb-3 flex flex-wrap items-center gap-2">
        <SearchField
          v-model="search"
          placeholder="Filter by name or queue"
          class="w-full max-w-[260px]"
        />
        <SegmentedControl
          v-model="view"
          :options="viewOptions"
          label="Show"
        >
          <template #option="{ option }">
            {{ option.value === 'online' ? 'Online' : 'Offline' }}
            <span class="tabular-nums text-fg-subtle">{{ option.value === 'online' ? online.length : offline.length }}</span>
            <span
              v-if="option.value === 'offline' && orphansLeft"
              :title="`${plural(orphansLeft, 'run')} orphaned`"
            >
              <StatusIcon status="orphaned" />
            </span>
          </template>
        </SegmentedControl>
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
            :aria-label="view === 'online' ? 'Online workers' : 'Offline workers'"
            data-testid="workers-list"
          >
            <colgroup>
              <col class="w-9">
              <col>
              <col
                v-if="showQueues"
                class="w-[32%]"
              >
              <col :class="view === 'online' ? 'w-[84px]' : 'w-[168px]'">
              <col class="w-[96px]">
            </colgroup>
            <thead>
              <tr class="h-row-header border-b border-line-subtle text-left text-xs text-fg-subtle">
                <th class="font-normal">
                  <span class="sr-only">State</span>
                </th>
                <th class="px-2 font-normal">
                  Worker
                </th>
                <th
                  v-if="showQueues"
                  class="px-2 font-normal"
                >
                  Queues
                </th>
                <th
                  class="px-2 font-normal"
                  :class="view === 'online' ? 'text-right' : ''"
                >
                  {{ view === 'online' ? 'Running' : 'Went offline' }}
                </th>
                <th class="px-2 pr-3 text-right font-normal">
                  {{ view === 'online' ? 'Per minute' : 'Orphaned' }}
                </th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="(row, index) in rows"
                :key="row.worker.hostname"
                tabindex="0"
                :aria-selected="selectedName === row.worker.hostname"
                :data-worker="row.worker.hostname"
                class="group h-row cursor-pointer outline-none transition-colors duration-fast hover:bg-hover focus-visible:bg-hover focus-visible:shadow-[inset_0_0_0_2px_var(--focus-color)]"
                :class="selectedName === row.worker.hostname ? 'bg-selected hover:bg-selected' : ''"
                @click="toggle(row.worker)"
                @keydown="onRowKeydown($event, row, index)"
              >
                <td class="relative pl-2.5">
                  <span
                    v-if="selectedName === row.worker.hostname"
                    class="absolute bottom-2 left-0 top-2 w-0.5 rounded-r-xs bg-fg"
                    aria-hidden="true"
                  />
                  <StatusIcon
                    v-if="row.orphans"
                    status="orphaned"
                  />
                  <WorkerIcon
                    v-else-if="row.red"
                    name="stranded"
                  />
                  <WorkerIcon
                    v-else-if="row.late"
                    name="late"
                  />
                </td>
                <td
                  class="truncate px-2"
                  :title="row.worker.hostname"
                >
                  <span class="font-medium text-fg">{{ row.worker.hostname }}</span>
                  <span
                    v-if="row.late"
                    class="ml-1.5 text-fg-subtle"
                  >heartbeat late</span>
                  <span
                    v-if="row.version"
                    class="ml-1.5 text-fg-subtle"
                  >Celery {{ row.version }}</span>
                </td>
                <td
                  v-if="showQueues"
                  class="truncate px-2"
                  :class="row.worker.queues ? 'text-fg-muted' : 'text-fg-subtle'"
                  :title="row.worker.queues?.join(', ')"
                >
                  {{ row.worker.queues ? (row.worker.queues.join(', ') || 'none') : 'not known' }}
                </td>
                <template v-if="view === 'online'">
                  <td class="px-2 text-right tabular-nums text-fg-muted">
                    {{ row.worker.active_tasks }}
                  </td>
                  <td class="px-2 pr-3 text-right tabular-nums text-fg-muted">
                    {{ perMinute(row.worker.tasks_per_minute) }}
                  </td>
                </template>
                <template v-else>
                  <td class="truncate px-2 text-fg-muted">
                    {{ wentAtWords(row.worker, now) }}
                  </td>
                  <td
                    class="px-2 pr-3 text-right tabular-nums"
                    :class="row.orphans ? 'text-danger' : 'text-fg-subtle'"
                  >
                    {{ row.orphans ? plural(row.orphans, 'run') : '' }}
                  </td>
                </template>
              </tr>
              <tr v-if="!rows.length">
                <td
                  :colspan="showQueues ? 5 : 4"
                  class="px-2.5 py-8 text-center"
                >
                  <p class="font-medium text-fg">
                    {{ empty.title }}
                  </p>
                  <p
                    v-if="empty.hint"
                    class="mt-0.5 text-sm text-fg-subtle"
                  >
                    {{ empty.hint }}
                  </p>
                </td>
              </tr>
            </tbody>
          </table>
          <p
            v-if="note && rows.length"
            class="max-w-[84ch] px-2.5 pt-4 text-sm text-fg-subtle"
            data-testid="workers-note"
          >
            {{ note }}
          </p>
        </div>

        <aside
          v-if="split && selected"
          class="sticky top-0 max-h-[calc(100dvh-16px)] min-w-0 self-start overflow-y-auto border-l border-line-subtle"
          aria-label="Worker detail"
        >
          <WorkerPanel
            :worker="selected"
            :facts="facts"
            :now="now"
            @close="selectedName = null"
          />
        </aside>
      </div>
    </template>

    <Sheet v-model:open="sheetOpen">
      <SheetContent class="w-full max-w-[452px] overflow-y-auto p-0 [&>button.absolute]:hidden">
        <SheetTitle class="sr-only">
          Worker
        </SheetTitle>
        <WorkerPanel
          v-if="selected"
          :worker="selected"
          :facts="facts"
          :now="now"
          @close="selectedName = null"
        />
      </SheetContent>
    </Sheet>
  </div>
</template>
