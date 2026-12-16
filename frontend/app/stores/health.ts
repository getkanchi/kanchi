import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { useApiService } from '~/services/apiClient'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'

/**
 * GET /api/health (public). Newer backends add broker_connected, last_event_at
 * and workers_online; older ones send only some fields. Every field is optional
 * here, and a missing field means "not known", never "fine".
 */
export interface HealthData {
  status?: 'healthy' | 'degraded' | string
  /** The backend is really consuming broker events. */
  monitor_running?: boolean
  broker_connected?: boolean
  /** ISO 8601 UTC; null when no event has arrived since the backend started. */
  last_event_at?: string | null
  workers_online?: number
  // Older and detail fields, shown in the connection details.
  connections?: number
  workers?: number
  database_url?: string
  database_url_full?: string
  broker_url?: string
  broker_url_full?: string
  uptime_seconds?: number
  python_version?: string
  platform?: string
  system?: string
  api_version?: string
  development_mode?: boolean
  log_level?: string
  total_tasks_processed?: number
  first_task_at?: string | null
}

/** true, false, or null when not known. */
export type Known<T> = T | null

const DEFAULT_POLL_MS = 15_000
const FAST_POLL_MS = 5_000

export const useHealthStore = defineStore('health', () => {
  const apiService = useApiService()

  /** The last successful answer. */
  const health = ref<HealthData | null>(null)
  const fetchedAt = ref<Date | null>(null)
  const fetchError = ref<RequestErrorInfo | null>(null)
  const isLoading = ref(false)
  /** Kept for callers that read a message. */
  const error = computed(() => fetchError.value?.summary ?? null)

  /** Whether the last health request got an answer; null before the first one finished. */
  const backendReachable = computed<Known<boolean>>(() => {
    if (fetchError.value) return fetchError.value.kind === 'unreachable' ? false : true
    return health.value ? true : null
  })

  /** The rest describe the backend's own view and are only trusted while the last request succeeded. */
  const current = computed(() => (fetchError.value ? null : health.value))

  const monitorRunning = computed<Known<boolean>>(() =>
    typeof current.value?.monitor_running === 'boolean' ? current.value.monitor_running : null)

  const brokerConnected = computed<Known<boolean>>(() =>
    typeof current.value?.broker_connected === 'boolean' ? current.value.broker_connected : null)

  /** Has any event arrived since the backend started? null when the backend does not say. */
  const eventsSeen = computed<Known<boolean>>(() => {
    const value = current.value
    if (!value || !('last_event_at' in value) || value.last_event_at === undefined) return null
    return value.last_event_at !== null
  })

  const lastEventAt = computed<Known<Date>>(() => {
    const raw = current.value?.last_event_at
    if (!raw) return null
    const parsed = new Date(raw)
    return Number.isNaN(parsed.getTime()) ? null : parsed
  })

  const workersOnline = computed<Known<number>>(() =>
    typeof current.value?.workers_online === 'number' ? current.value.workers_online : null)

  const degraded = computed(() => current.value?.status === 'degraded')

  async function fetchHealth() {
    try {
      isLoading.value = true
      health.value = await apiService.healthCheck()
      fetchedAt.value = new Date()
      fetchError.value = null
    } catch (err) {
      fetchError.value = describeRequestError(err)
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function fetchHealthDetails() {
    try {
      isLoading.value = true
      health.value = await apiService.healthDetailsCheck()
      fetchedAt.value = new Date()
      fetchError.value = null
    } catch (err) {
      fetchError.value = describeRequestError(err)
      throw err
    } finally {
      isLoading.value = false
    }
  }

  // Polling: one timer for the whole app. A page that needs fresher answers
  // (the first-run checklist) asks for fast polling while it is shown.
  let timer: ReturnType<typeof setInterval> | null = null
  let fastRequests = 0
  const pollMs = ref(DEFAULT_POLL_MS)

  function poll() {
    fetchHealth().catch(() => {
      // Recorded in fetchError; the status shows it.
    })
  }

  function restartTimer() {
    if (timer !== null) clearInterval(timer)
    timer = setInterval(poll, pollMs.value)
  }

  function startPolling() {
    if (timer !== null) return
    poll()
    restartTimer()
  }

  function stopPolling() {
    if (timer !== null) clearInterval(timer)
    timer = null
  }

  /** Poll every five seconds until the returned function is called. */
  function requestFastPolling() {
    fastRequests++
    pollMs.value = FAST_POLL_MS
    if (timer !== null) restartTimer()
    let released = false
    return () => {
      if (released) return
      released = true
      fastRequests = Math.max(0, fastRequests - 1)
      if (fastRequests === 0) {
        pollMs.value = DEFAULT_POLL_MS
        if (timer !== null) restartTimer()
      }
    }
  }

  return {
    health,
    fetchedAt,
    fetchError,
    error,
    isLoading,

    backendReachable,
    monitorRunning,
    brokerConnected,
    eventsSeen,
    lastEventAt,
    workersOnline,
    degraded,

    fetchHealth,
    fetchHealthDetails,
    startPolling,
    stopPolling,
    requestFastPolling,
    refresh: poll,
  }
})
