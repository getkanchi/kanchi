import { onUnmounted, ref, shallowRef, watch, type Ref } from 'vue'
import { useApiService, type DashboardOverview } from '~/services/apiClient'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'
import type { OverviewRangeKey } from '~/utils/overviewRules'

/** How often the overview is fetched again; its buckets are a minute or longer. */
export const OVERVIEW_REFRESH_MS = 30_000
/** After a failed or orphaned run arrives live, the overview is fetched again this soon. */
export const OVERVIEW_FAILURE_DELAY_MS = 2_000

/**
 * The dashboard's measurements for the chosen range, fetched again every 30 seconds and when the
 * range changes, and two seconds after a failed or orphaned run arrives live (once per burst).
 * A refetch replaces the numbers in place: the old ones stay on screen until the new ones
 * arrive, so nothing blinks or spins (design rule 21). A range of null fetches nothing.
 */
export function useDashboardOverview(range: Ref<OverviewRangeKey | null>) {
  const apiService = useApiService()
  const wsStore = useWebSocketStore()
  const data = shallowRef<DashboardOverview | null>(null)
  const loadedAt = ref<Date | null>(null)
  const error = ref<RequestErrorInfo | null>(null)
  let request = 0

  async function load() {
    const asked = range.value
    if (!asked) return
    const mine = ++request
    try {
      const overview = await apiService.getTaskOverview(asked)
      if (mine !== request) return
      data.value = overview
      loadedAt.value = new Date()
      error.value = null
    } catch (err) {
      if (mine !== request) return
      error.value = describeRequestError(err)
    }
  }

  watch(range, () => {
    load()
  })

  const timer = setInterval(() => {
    if (typeof document !== 'undefined' && document.visibilityState === 'hidden') return
    load()
  }, OVERVIEW_REFRESH_MS)
  let soon: ReturnType<typeof setTimeout> | null = null
  const stopEvents = wsStore.onTaskEvents((events) => {
    if (soon || !loadedAt.value) return
    if (!events.some(event => event.event_type === 'task-failed' || event.is_orphan)) return
    soon = setTimeout(() => {
      soon = null
      load()
    }, OVERVIEW_FAILURE_DELAY_MS)
  })

  onUnmounted(() => {
    clearInterval(timer)
    if (soon) clearTimeout(soon)
    stopEvents()
  })

  return { data, loadedAt, error, load }
}
