/**
 * Messages on the live WebSocket (docs/websocket-protocol.md). The REST schema
 * does not describe them, so they are declared here, built from the generated
 * types where the backend models are shared.
 */
import type { StepDefinition, TaskActionDetail, TaskEvent, TaskProgressEvent } from '~/services/apiClient'
import type { WorkflowExecutionRecord } from '~/types/workflow'

/** A worker event as the backend broadcasts it (agent/models.py WorkerEvent). */
export interface WorkerEvent {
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

/** agent/models.py TaskStepsEvent. */
export interface TaskStepsEvent {
  task_id: string
  task_name: string
  steps: StepDefinition[]
  timestamp: string
  event_type: 'kanchi-task-steps'
}

/** A task action's full current state (TaskActionWebSocketEvent). */
export type TaskActionEvent = TaskActionDetail & { event_type: 'kanchi-task-action' }

/** A workflow run's full current state (WorkflowRunWebSocketEvent). */
export type WorkflowRunEvent = WorkflowExecutionRecord & { event_type: 'kanchi-workflow-run' }

/** The event messages, recognised by `event_type`. */
export type LiveEvent
  = | { kind: 'task', event: TaskEvent }
    | { kind: 'worker', event: WorkerEvent }
    | { kind: 'progress', event: TaskProgressEvent }
    | { kind: 'steps', event: TaskStepsEvent }
    | { kind: 'action', event: TaskActionEvent }
    | { kind: 'workflowRun', event: WorkflowRunEvent }

/** The environment the server filters by (null: no filtering). */
export interface LiveEnvironment {
  queue_patterns: string[]
  worker_patterns: string[]
}

/** Sort a raw event message by its event_type; null for anything else. */
export function classifyEvent(message: unknown): LiveEvent | null {
  if (typeof message !== 'object' || message === null) return null
  const eventType = (message as { event_type?: unknown }).event_type
  if (typeof eventType !== 'string') return null
  if (eventType.startsWith('task-')) return { kind: 'task', event: message as TaskEvent }
  if (eventType.startsWith('worker-')) return { kind: 'worker', event: message as WorkerEvent }
  if (eventType === 'kanchi-task-progress') return { kind: 'progress', event: message as TaskProgressEvent }
  if (eventType === 'kanchi-task-steps') return { kind: 'steps', event: message as TaskStepsEvent }
  if (eventType === 'kanchi-task-action') return { kind: 'action', event: message as TaskActionEvent }
  if (eventType === 'kanchi-workflow-run') return { kind: 'workflowRun', event: message as WorkflowRunEvent }
  return null
}
