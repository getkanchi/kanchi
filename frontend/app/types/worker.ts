import type { WorkerInfo } from '~/services/apiClient'

/**
 * WorkerInfo plus fields that WorkerCard and WorkerStatusSummary read but the
 * backend never sends (nothing in agent/ produces them). The UI branches that
 * depend on them never render.
 * TODO(overhaul step 4): drop these fields and the branches, or add them to the backend.
 */
export type WorkerCardInfo = WorkerInfo & {
  error_count?: number
  tasks_per_minute?: number
  queue_depth?: number
  recent_errors?: Array<{ time: string, task: string, error?: string }>
  active_task_details?: Array<{
    name: string
    progress: number
    duration: number
    task_id?: string
  }>
}
