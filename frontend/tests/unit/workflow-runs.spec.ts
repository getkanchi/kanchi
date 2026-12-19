import { describe, expect, it } from 'vitest'
import type { WorkflowExecutionRecord } from '~/types/workflow'
import { mergeRunMarks, mergeRuns, runIsFinished } from '~/utils/workflowRuns'

const run = (id: number, at: string, status: WorkflowExecutionRecord['status'] = 'completed', extra: Partial<WorkflowExecutionRecord> = {}): WorkflowExecutionRecord => ({
  id, workflow_id: 'wf-1', triggered_at: at, trigger_type: 'task.failed', trigger_event: {}, status, ...extra,
})

describe('mergeRuns', () => {
  it('adds a new run on top and replaces a known one by id', () => {
    const shown = [run(2, '2026-12-18T10:02:00Z', 'running'), run(1, '2026-12-18T10:01:00Z')]
    const merged = mergeRuns(shown, [run(3, '2026-12-18T10:03:00Z', 'running'), run(2, '2026-12-18T10:02:00Z', 'failed')], 50)
    expect(merged.map(r => [r.id, r.status])).toEqual([[3, 'running'], [2, 'failed'], [1, 'completed']])
  })

  it('keeps the newest ones when the page holds a fixed number, and orders ties by id', () => {
    const shown = [run(2, '2026-12-18T10:00:00Z'), run(1, '2026-12-18T10:00:00Z')]
    expect(mergeRuns(shown, [run(3, '2026-12-18T10:00:00Z')], 2).map(r => r.id)).toEqual([3, 2])
  })

  it('a late message about an old run does not move it to the top', () => {
    const shown = [run(5, '2026-12-18T10:05:00Z'), run(4, '2026-12-18T10:04:00Z', 'running')]
    expect(mergeRuns(shown, [run(4, '2026-12-18T10:04:00Z', 'completed')], 50).map(r => r.id)).toEqual([5, 4])
  })
})

describe('mergeRunMarks', () => {
  it('turns runs into marks, cuts the error at 300 characters and keeps 16', () => {
    const marks = Array.from({ length: 16 }, (_, i) => ({ id: i + 1, status: 'completed' as const, triggered_at: `2026-12-18T09:${String(i).padStart(2, '0')}:00Z`, error_message: null }))
    const merged = mergeRunMarks(marks.slice().reverse(), [run(17, '2026-12-18T10:00:00Z', 'failed', { error_message: 'x'.repeat(400) })])
    expect(merged).toHaveLength(16)
    expect(merged[0]).toEqual({ id: 17, status: 'failed', triggered_at: '2026-12-18T10:00:00Z', error_message: 'x'.repeat(300) })
    expect(merged.at(-1)!.id).toBe(2)
  })
})

describe('runIsFinished', () => {
  it('is false while a run is running', () => {
    expect(runIsFinished(run(1, '2026-12-18T10:00:00Z', 'running'))).toBe(false)
    expect(runIsFinished(run(1, '2026-12-18T10:00:00Z', 'circuit_open'))).toBe(true)
  })
})
