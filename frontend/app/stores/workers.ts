import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useApiService } from '../services/apiClient'
import type { TaskEventResponse, WorkerInfo } from '../services/apiClient'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'

/** A worker event as the backend broadcasts it (agent/models.py WorkerEvent). */
export interface WorkerEventMessage {
  event_type: string
  hostname: string
  timestamp?: string
  active?: number | null
  processed?: number | null
  loadavg?: number[] | null
  freq?: number | null
  sw_ident?: string | null
  sw_ver?: string | null
  sw_sys?: string | null
}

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
  const recentWorkerEvents = ref<any[]>([])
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

  async function fetchRecentWorkerEvents(limit = 50) {
    try {
      isLoading.value = true
      error.value = null
      recentWorkerEvents.value = await apiService.getRecentWorkerEvents(limit)
    } catch (err) {
      error.value = err instanceof Error ? err.message : 'Failed to fetch worker events'
      throw err
    } finally {
      isLoading.value = false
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
   * Apply a worker event from the socket (agent/models.py WorkerEvent):
   * worker-online and worker-heartbeat mean online, worker-offline means
   * offline; active/processed become active_tasks/processed_tasks. A worker the
   * store has not loaded yet is added. Events older than what the store already
   * has for that worker are ignored.
   */
  function updateFromLiveEvent(event: WorkerEventMessage) {
    if (!event.hostname) return

    const environmentStore = useEnvironmentStore()
    const { matchesEnvironment } = useEnvironmentMatcher()
    const taskEventForMatching = { hostname: event.hostname, queue: null } as unknown as TaskEventResponse
    if (!matchesEnvironment(taskEventForMatching, environmentStore.activeEnvironment)) {
      return
    }

    const index = workers.value.findIndex(w => w.hostname === event.hostname)
    const existing = index === -1 ? undefined : workers.value[index]!
    if (existing && isOlder(event.timestamp, existing.timestamp)) return

    const status = statusForEvent(event.event_type) ?? existing?.status ?? 'online'
    const next: WorkerInfo = {
      ...(existing ?? { hostname: event.hostname, active_tasks: 0, processed_tasks: 0 }),
      hostname: event.hostname,
      status,
      timestamp: event.timestamp ?? existing?.timestamp ?? new Date().toISOString(),
    }
    if (typeof event.active === 'number') next.active_tasks = event.active
    if (typeof event.processed === 'number') next.processed_tasks = event.processed
    if (status === 'offline') next.active_tasks = 0
    if (event.loadavg) next.loadavg = event.loadavg
    if (typeof event.freq === 'number') next.freq = event.freq
    if (event.sw_ident) next.sw_ident = event.sw_ident
    if (event.sw_ver) next.sw_ver = event.sw_ver
    if (event.sw_sys) next.sw_sys = event.sw_sys

    if (index === -1) {
      workers.value = [...workers.value, next]
    } else {
      const copy = [...workers.value]
      copy[index] = next
      workers.value = copy
    }
  }

  return {
    workers,
    recentWorkerEvents,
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
    fetchRecentWorkerEvents,
    getWorkerByHostname,
    updateWorker,
    updateWorkers,
    updateFromLiveEvent,
  }
})
