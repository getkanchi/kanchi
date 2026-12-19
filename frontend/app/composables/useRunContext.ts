import { ref, shallowRef, watch, type Ref } from 'vue'
import { useApiService, type DashboardOverview, type FailingTaskOverview, type TaskEvent, type TaskRegistryStats } from '~/services/apiClient'

/**
 * What the run page says around one run, beyond the run itself:
 * - the task's usual runtime: the p95 of its runs that succeeded in the last 7 days;
 * - the run's events, for its timeline (unless the page already has them);
 * - for a failed or orphaned run, how often its task failed that way in the last 6 hours (the
 *   dashboard's default range, so the run says what the task list's sentence says), read at
 *   most every 30 seconds however many runs are opened.
 */
let overview: { at: number, request: Promise<DashboardOverview | null> } | null = null

function recentOverview(api: ReturnType<typeof useApiService>): Promise<DashboardOverview | null> {
  if (!overview || Date.now() - overview.at > 30_000) {
    overview = { at: Date.now(), request: api.getTaskOverview('6h').catch(() => null) }
  }
  return overview.request
}

export function useRunContext(task: Ref<TaskEvent>, given?: Ref<TaskEvent[] | undefined>) {
  const api = useApiService()
  const events = shallowRef<TaskEvent[]>([])
  const stats = ref<TaskRegistryStats | null>(null)
  const failing = ref<FailingTaskOverview | null>(null)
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
    failing.value = null
    events.value = given?.value ?? []
    void loadEvents(t.task_id)
    const bad = t.event_type === 'task-failed' || t.is_orphan
    const [s, o] = await Promise.all([
      api.getRegistryTaskStats(t.task_name, 168).catch(() => null),
      bad ? recentOverview(api) : Promise.resolve(null),
    ])
    if (mine !== request) return
    stats.value = s
    const kind = t.is_orphan ? 'orphaned' : 'failed'
    failing.value = o?.tasks?.find(f => f.task_name === t.task_name && f.kind === kind) ?? null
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

  return { events, stats, failing }
}
