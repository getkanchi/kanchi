import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { nextTick } from 'vue'
import type { TaskActionDetail, TaskEvent } from '~/services/apiClient'

const api = vi.hoisted(() => ({
  createTaskAction: vi.fn(),
  submitRerunReview: vi.fn(),
  preflightTaskActionRerun: vi.fn(),
  // The auth plugin runs when the Nuxt test app starts.
  getAuthConfig: vi.fn(async () => ({ auth_enabled: false })),
}))

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => api,
}))

const event = (taskId: string, eventType: string, timestamp = '2026-12-01T10:00:02Z') => ({
  task_id: taskId,
  task_name: 'local.add',
  event_type: eventType,
  timestamp,
}) as TaskEvent

function action(items: Array<{ original: string, rerun?: string, outcome?: string, reason?: string }>, overrides: Partial<TaskActionDetail> = {}): TaskActionDetail {
  return {
    id: 'action-1',
    action_type: 'rerun',
    status: 'completed',
    initiated_by_current_session: true,
    created_at: '2026-12-01T10:00:00Z',
    original_task_ids: items.map(i => i.original),
    items: items.map((i, n) => ({
      id: n + 1,
      action_id: 'action-1',
      original_task_id: i.original,
      outcome: i.outcome ?? 'created',
      rerun_task_id: i.rerun ?? null,
      rerun_task: null,
      reason: i.reason ?? null,
      created_at: '2026-12-01T10:00:00Z',
      updated_at: '2026-12-01T10:00:00Z',
    })),
    rerun_lifecycle_counts: {},
    ...overrides,
  } as unknown as TaskActionDetail
}

describe('reruns store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('sends a rerun at once and follows it from running to worked', async () => {
    api.createTaskAction.mockResolvedValueOnce(action([{ original: 'orig', rerun: 'rr' }]))
    const reruns = useRerunsStore()
    const sent = reruns.rerun({ task_id: 'orig' })
    expect(reruns.records.orig?.state).toBe('sending')
    await sent
    expect(api.createTaskAction).toHaveBeenCalledWith('rerun', ['orig'])
    expect(reruns.records.orig).toMatchObject({ rerunId: 'rr', state: 'running', kind: 'replay' })
    reruns.applyTaskEvents([event('rr', 'task-started')])
    expect(reruns.records.orig?.state).toBe('running')
    reruns.applyTaskEvents([event('rr', 'task-succeeded')])
    expect(reruns.records.orig?.state).toBe('worked')
  })

  it('keeps the rerun\'s events that arrive before the request returns', async () => {
    api.createTaskAction.mockImplementationOnce(async () => {
      // The worker ran the rerun before the request that sent it returned.
      useRerunsStore().applyTaskEvents([event('rr', 'task-failed')])
      return action([{ original: 'orig', rerun: 'rr' }])
    })
    const reruns = useRerunsStore()
    await reruns.rerun({ task_id: 'orig' })
    expect(reruns.records.orig?.state).toBe('failed')
  })

  it('says why Kanchi did not rerun it, in the check\'s words', async () => {
    api.createTaskAction.mockRejectedValueOnce(Object.assign(new Error('Request failed'), {
      isAxiosError: true,
      response: { status: 400, data: { detail: 'No selected tasks can be rerun.' } },
    }))
    api.preflightTaskActionRerun.mockResolvedValueOnce({
      items: [{ task_id: 'orig', review_state: 'blocked', reason: 'Kanchi never saw this task\'s arguments.' }],
    })
    const reruns = useRerunsStore()
    await reruns.rerun({ task_id: 'orig' })
    expect(reruns.records.orig).toMatchObject({ state: 'not-sent', reason: 'Kanchi never saw this task\'s arguments.' })
  })

  it('reruns several and counts them as they finish', async () => {
    api.createTaskAction.mockResolvedValueOnce(action([
      { original: 'a', rerun: 'ra' },
      { original: 'b', rerun: 'rb' },
      { original: 'c', outcome: 'skipped_unavailable', reason: 'Its arguments were cut off.' },
    ]))
    const reruns = useRerunsStore()
    await reruns.rerunMany(['a', 'b', 'c'], 1)
    expect(reruns.batch).toMatchObject({ state: 'running', skipped: 1, skipReason: 'Its arguments were cut off.', leftOut: 1 })
    expect(reruns.batchProgress).toEqual({ of: 2, finished: 0, worked: 0, failed: 0 })
    reruns.applyTaskEvents([event('ra', 'task-succeeded')])
    expect(reruns.batchProgress).toEqual({ of: 2, finished: 1, worked: 1, failed: 0 })
    reruns.applyTaskEvents([event('rb', 'task-failed')])
    await nextTick()
    expect(reruns.batch?.state).toBe('done')
    expect(reruns.batchProgress).toEqual({ of: 2, finished: 2, worked: 1, failed: 1 })
  })

  it('resolves several and runs nothing', async () => {
    api.createTaskAction.mockResolvedValueOnce(action([{ original: 'a', outcome: 'changed' }, { original: 'b', outcome: 'noop' }], { action_type: 'resolve' }))
    const reruns = useRerunsStore()
    await reruns.resolveMany(['a', 'b'])
    expect(api.createTaskAction).toHaveBeenCalledWith('resolve', ['a', 'b'])
    expect(reruns.batch).toMatchObject({ kind: 'resolve', state: 'done', resolved: 2 })
  })

  it('submits edited arguments with the check\'s fingerprint and records the changes', async () => {
    api.submitRerunReview.mockResolvedValueOnce(action([{ original: 'orig', rerun: 'rr' }]))
    const reruns = useRerunsStore()
    await reruns.rerunWith({ task_id: 'orig' } as TaskEvent, { fingerprint: 'fp', base: [[1], { amount: 49.5 }] }, [[1], { amount: 52 }], 'edited')
    expect(api.submitRerunReview).toHaveBeenCalledWith([{ task_id: 'orig', decision: 'submit', fingerprint: 'fp', args: [1], kwargs: { amount: 52 } }])
    expect(reruns.records.orig).toMatchObject({ kind: 'edited', state: 'running', changes: [{ path: 'amount', before: '49.5', after: '52' }] })
  })

  it('hands a Rerun pressed elsewhere to that run\'s panel once, and forgets it after half a minute', () => {
    vi.useFakeTimers()
    try {
      const reruns = useRerunsStore()
      reruns.request('orig')
      expect(reruns.take('other')).toBe(false)
      expect(reruns.take('orig')).toBe(true)
      expect(reruns.take('orig')).toBe(false)
      reruns.request('late')
      vi.advanceTimersByTime(31_000)
      expect(reruns.take('late')).toBe(false)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('task actions store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('keeps each action\'s newest state, newest action first', () => {
    const store = useTaskActionsStore()
    store.applyLiveEvents([action([{ original: 'a' }], { id: 'old', created_at: '2026-12-01T09:00:00Z', status: 'running' })])
    store.applyLiveEvents([
      action([{ original: 'b' }], { id: 'new', created_at: '2026-12-01T11:00:00Z' }),
      action([{ original: 'a' }], { id: 'old', created_at: '2026-12-01T09:00:00Z', status: 'completed' }),
    ])
    expect(store.actions.map(a => [a.id, a.status])).toEqual([['new', 'completed'], ['old', 'completed']])
  })
})
