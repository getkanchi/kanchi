/**
 * Live workflow runs (`kanchi-workflow-run`, docs/websocket-protocol.md): each message is a run's
 * full current state, so a run is replaced by id, never counted. Both helpers keep runs newest
 * first, as the REST API returns them, and keep the same number the page fetched.
 */
import type { WorkflowExecutionRecord } from '~/types/workflow'
import type { WorkflowRunMark } from '~/src/types/api'

/** How the REST API orders runs: by start, then by id. */
function newestFirst(a: { triggered_at: string, id: number }, b: { triggered_at: string, id: number }): number {
  const byTime = Date.parse(b.triggered_at) - Date.parse(a.triggered_at)
  return byTime !== 0 ? byTime : b.id - a.id
}

/** A workflow's runs with `incoming` merged in: replaced by id, newest first, at most `limit`. */
export function mergeRuns(
  current: WorkflowExecutionRecord[],
  incoming: WorkflowExecutionRecord[],
  limit: number,
): WorkflowExecutionRecord[] {
  if (!incoming.length) return current
  const byId = new Map(current.map(run => [run.id, run]))
  for (const run of incoming) byId.set(run.id, run)
  return [...byId.values()].sort(newestFirst).slice(0, limit)
}

/** The list's run marks (GET /api/workflows `recent_runs`) with live runs merged in. */
export function mergeRunMarks(
  current: WorkflowRunMark[],
  incoming: WorkflowExecutionRecord[],
  limit = 16,
): WorkflowRunMark[] {
  if (!incoming.length) return current
  const byId = new Map(current.map(mark => [mark.id, mark]))
  for (const run of incoming) {
    byId.set(run.id, {
      id: run.id,
      status: run.status,
      triggered_at: run.triggered_at,
      // As the list endpoint does: the first 300 characters of the error.
      error_message: run.error_message ? run.error_message.slice(0, 300) : null,
    })
  }
  return [...byId.values()].sort(newestFirst).slice(0, limit)
}

/** Whether a run has its final state; the workflow's counts change only then. */
export function runIsFinished(run: { status: string }): boolean {
  return run.status !== 'running' && run.status !== 'pending'
}
