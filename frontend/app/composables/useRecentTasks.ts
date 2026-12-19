import { onUnmounted, ref, shallowRef } from 'vue'
import { useApiService, type TaskEvent } from '~/services/apiClient'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'
import { latestPerTask } from '~/stores/tasks'

/**
 * The latest runs, newest first, for the dashboard: one request, then live events on top. A run
 * already listed takes its latest state in place; a new one comes in at the top. Holding the
 * list still while someone reads it is the list's job (useStillList).
 */
export function useRecentTasks(limit = 8) {
  const apiService = useApiService()
  const wsStore = useWebSocketStore()
  const rows = shallowRef<TaskEvent[]>([])
  const total = ref<number | null>(null)
  const loadedAt = ref<Date | null>(null)
  const error = ref<RequestErrorInfo | null>(null)
  let request = 0

  async function load() {
    const mine = ++request
    try {
      const response = await apiService.getRecentEvents({
        page: 0,
        limit,
        sort_by: 'timestamp',
        sort_order: 'desc',
        aggregate: true,
      })
      if (mine !== request) return
      rows.value = response.data
      total.value = response.pagination.total
      loadedAt.value = new Date()
      error.value = null
    } catch (err) {
      if (mine !== request) return
      error.value = describeRequestError(err)
    }
  }

  const stopEvents = wsStore.onTaskEvents((events) => {
    if (!loadedAt.value) return
    let next = rows.value
    let added = 0
    for (const event of latestPerTask(events)) {
      const index = next.findIndex(row => row.task_id === event.task_id)
      if (index >= 0) {
        next = next.map((row, i) => (i === index ? event : row))
      } else {
        next = [event, ...next]
        added++
      }
    }
    if (next === rows.value) return
    rows.value = next.slice(0, limit)
    if (added && total.value !== null) total.value += added
  })

  onUnmounted(stopEvents)

  return { rows, total, loadedAt, error, load }
}
