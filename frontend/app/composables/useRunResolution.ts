import { reactive, ref } from 'vue'
import { useApiService, type TaskEvent } from '~/services/apiClient'
import { describeRequestError } from '~/utils/requestError'

interface Resolution {
  resolved: boolean
  resolved_by: string | null
  resolved_at: string | null
}

/** Resolutions changed in this tab, by task id, until the task's own data catches up. */
const changed = reactive<Record<string, Resolution>>({})

/**
 * Resolve a failed or orphaned run, or take the resolution back, from wherever the run is shown
 * (main did this only from the dashboard's failed and orphaned lists). `view(task)` is the run
 * with any change made here applied.
 */
export function useRunResolution() {
  const apiService = useApiService()
  const busy = ref(false)
  const error = ref<string | null>(null)

  function view<T extends TaskEvent>(task: T): T {
    const local = changed[task.task_id]
    return local ? { ...task, ...local } : task
  }

  /** A run someone may resolve: it failed or was orphaned. */
  function resolvable(task: TaskEvent) {
    return task.event_type === 'task-failed' || Boolean(task.is_orphan)
  }

  async function toggle(task: TaskEvent) {
    if (busy.value) return
    busy.value = true
    error.value = null
    try {
      if (view(task).resolved) {
        await apiService.clearTaskResolution(task.task_id)
        changed[task.task_id] = { resolved: false, resolved_by: null, resolved_at: null }
      } else {
        const response = await apiService.resolveTask(task.task_id)
        changed[task.task_id] = {
          resolved: true,
          resolved_by: response.resolved_by ?? null,
          resolved_at: response.resolved_at ?? new Date().toISOString(),
        }
      }
    } catch (err) {
      error.value = `Kanchi could not change the resolution. ${describeRequestError(err).summary}`
    } finally {
      busy.value = false
    }
  }

  return { view, resolvable, toggle, busy, error }
}
