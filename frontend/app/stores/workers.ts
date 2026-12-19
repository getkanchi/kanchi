import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useApiService } from '../services/apiClient'
import type { WorkerInfo } from '../services/apiClient'
import type { WorkerEvent } from '~/types/live'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'

function statusForEvent(eventType: string): 'online' | 'offline' | null {
  if (eventType === 'worker-offline') return 'offline'
  if (eventType === 'worker-online' || eventType === 'worker-heartbeat') return 'online'
  return null
}

function isOlder(candidate: string | undefined, current: string | undefined): boolean {
  if (!candidate || !current) return false
  const a = Date.parse(candidate)
  const b = Date.parse(current)
  return Number.isFinite(a) && Number.isFinite(b) && a < b
}

export const useWorkersStore = defineStore('workers', () => {
  const apiService = useApiService()

  const workers = ref<WorkerInfo[]>([])
  const isLoading = ref(false)
  const error = ref<string | null>(null)
  /** Why the last fetch of the list failed; null after a successful fetch. */
  const fetchError = ref<RequestErrorInfo | null>(null)
  /** When the list last came from the backend; null until the first success. */
  const loadedAt = ref<Date | null>(null)

  const activeWorkers = computed(() =>
    workers.value.filter(worker => worker.status === 'online'),
  )

  const offlineWorkers = computed(() =>
    workers.value.filter(worker => worker.status === 'offline'),
  )

  const totalWorkers = computed(() => workers.value.length)
  const activeWorkersCount = computed(() => activeWorkers.value.length)
  const offlineWorkersCount = computed(() => offlineWorkers.value.length)

  const workersByHostname = computed(() => {
    const map = new Map<string, WorkerInfo>()
    workers.value.forEach((worker) => {
      map.set(worker.hostname, worker)
    })
    return map
  })

  async function fetchWorkers() {
    try {
      isLoading.value = true
      error.value = null
      workers.value = await apiService.getWorkers()
      loadedAt.value = new Date()
      fetchError.value = null
    } catch (err) {
      fetchError.value = describeRequestError(err)
      error.value = err instanceof Error ? err.message : 'Failed to fetch workers'
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function fetchWorker(hostname: string): Promise<WorkerInfo> {
    try {
      error.value = null
      const worker = await apiService.getWorker(hostname)

      const index = workers.value.findIndex(w => w.hostname === hostname)
      if (index !== -1) {
        workers.value[index] = worker
      } else {
        workers.value.push(worker)
      }

      return worker
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to fetch worker'
      throw err
    }
  }

  function getWorkerByHostname(hostname: string): WorkerInfo | undefined {
    return workersByHostname.value.get(hostname)
  }

  function updateWorker(hostname: string, updates: Partial<WorkerInfo>) {
    const index = workers.value.findIndex(w => w.hostname === hostname)
    if (index !== -1) {
      workers.value[index] = { ...workers.value[index]!, ...updates }
    }
  }

  function updateWorkers(newWorkers: WorkerInfo[]) {
    workers.value = newWorkers
  }

  /**
   * Apply worker events from the socket (agent/models.py WorkerEvent), one
   * update of the list per batch: worker-online and worker-heartbeat mean
   * online, worker-offline means offline; active/processed become
   * active_tasks/processed_tasks. A worker the store has not loaded yet is
   * added. Events older than what the store already has for that worker are
   * ignored. The server filters by environment (version 2), or the caller does.
   *
   * A worker heard from is online and its heartbeat not late; it is online
   * since a worker-online event, or since the first event after it was offline.
   * One that goes offline gets the event's time as offline_since; how it went
   * (offline_reason) only comes with the next fetch, so it is null until then.
   */
  function applyLiveEvents(batch: WorkerEvent[]) {
    let list = workers.value
    let changed = false
    for (const event of batch) {
      if (!event.hostname) continue
      const index = list.findIndex(w => w.hostname === event.hostname)
      const existing = index === -1 ? undefined : list[index]!
      if (existing && isOlder(event.timestamp, existing.timestamp)) continue

      const status = statusForEvent(event.event_type) ?? existing?.status ?? 'online'
      const next: WorkerInfo = {
        ...(existing ?? {
          hostname: event.hostname,
          active_tasks: 0,
          processed_tasks: 0,
          sw_ident: null,
          sw_ver: null,
          sw_sys: null,
          loadavg: null,
          freq: null,
          queues: null,
          tasks_per_minute: null,
          online_since: null,
          offline_since: null,
          offline_reason: null,
          heartbeat_interval_seconds: 2,
          late_after_seconds: 15,
          offline_after_seconds: 30,
          heartbeat_late: null,
        }),
        hostname: event.hostname,
        status,
        timestamp: event.timestamp ?? existing?.timestamp ?? new Date().toISOString(),
      }
      if (typeof event.active === 'number') next.active_tasks = event.active
      if (typeof event.processed === 'number') next.processed_tasks = event.processed
      if (status === 'offline') {
        next.active_tasks = 0
        next.heartbeat_late = null
        if (existing?.status !== 'offline') {
          next.offline_since = next.timestamp
          next.offline_reason = null
        }
        next.online_since = null
      } else {
        // Coming online, or heard again after going offline, as the backend counts it.
        if (event.event_type === 'worker-online' || existing?.status === 'offline') {
          next.online_since = next.timestamp
        }
        next.offline_since = null
        next.offline_reason = null
        next.heartbeat_late = false
      }
      if (event.loadavg) next.loadavg = event.loadavg
      if (typeof event.freq === 'number') next.freq = event.freq
      if (event.sw_ident) next.sw_ident = event.sw_ident
      if (event.sw_ver) next.sw_ver = event.sw_ver
      if (event.sw_sys) next.sw_sys = event.sw_sys

      list = index === -1 ? [...list, next] : list.map((w, i) => (i === index ? next : w))
      changed = true
    }
    if (changed) workers.value = list
  }

  function updateFromLiveEvent(event: WorkerEvent) {
    applyLiveEvents([event])
  }

  return {
    workers,
    isLoading,
    error,
    fetchError,
    loadedAt,

    activeWorkers,
    offlineWorkers,
    totalWorkers,
    activeWorkersCount,
    offlineWorkersCount,
    workersByHostname,

    fetchWorkers,
    fetchWorker,
    getWorkerByHostname,
    updateWorker,
    updateWorkers,
    applyLiveEvents,
    updateFromLiveEvent,
  }
})
