import { ref, shallowRef, watch, type Ref } from 'vue'
import { useApiService, type TaskEvent, type TaskRegistryStats } from '~/services/apiClient'

/**
 * What the run page says around one run, beyond the run itself:
 * - the task's usual runtime: the p95 of its runs that succeeded in the last 7 days;
 * - the run's events, for its timeline (unless the page already has them).
 */
export function useRunContext(task: Ref<TaskEvent>, given?: Ref<TaskEvent[] | undefined>) {
  const api = useApiService()
  const events = shallowRef<TaskEvent[]>([])
  const stats = ref<TaskRegistryStats | null>(null)
  let request = 0

  async function loadEvents(id: string) {
    if (given?.value) return
    const mine = request
    try {
      const list = await api.getTaskEvents(id)
      if (mine === request) events.value = Array.isArray(list) ? list : []
    } catch {
      if (mine === request) events.value = []
    }
  }

  async function load() {
    const t = task.value
    const mine = ++request
    stats.value = null
    events.value = given?.value ?? []
    void loadEvents(t.task_id)
    const s = await api.getRegistryTaskStats(t.task_name, 168).catch(() => null)
    if (mine !== request) return
    stats.value = s
  }

  watch(() => task.value.task_id, load, { immediate: true })
  // A run that moves on (started, finished) gets its events read again.
  watch(() => task.value.event_type, () => {
    void loadEvents(task.value.task_id)
  })
  if (given) {
    watch(given, (list) => {
      if (list) events.value = list
    }, { immediate: true })
  }

  return { events, stats }
}
