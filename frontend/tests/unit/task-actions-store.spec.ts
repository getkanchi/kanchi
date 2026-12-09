import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { TaskActionDetail, TaskEvent } from '~/services/apiClient'

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => ({ getAuthConfig: async () => ({ auth_enabled: false }) }),
}))

const rerunEvent = (eventType: string, timestamp: string) => ({
  task_id: 'rerun-1',
  task_name: 'local.add',
  event_type: eventType,
  timestamp,
}) as TaskEvent

function action(overrides: Partial<TaskActionDetail> = {}): TaskActionDetail {
  return {
    id: 'action-1',
    action_type: 'rerun',
    status: 'completed',
    initiated_by_current_session: true,
    created_at: '2026-12-01T10:00:00Z',
    original_task_ids: ['original-1'],
    items: [{
      id: 1,
      action_id: 'action-1',
      original_task_id: 'original-1',
      outcome: 'created',
      rerun_task_id: 'rerun-1',
      rerun_task: null,
      created_at: '2026-12-01T10:00:00Z',
      updated_at: '2026-12-01T10:00:00Z',
    }],
    rerun_lifecycle_counts: {},
    ...overrides,
  } as unknown as TaskActionDetail
}

describe('task actions store: rerun progress', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('keeps rerun events that arrive before the action they belong to', () => {
    const store = useTaskActionsStore()
    // The worker ran the rerun before the request that sent it returned.
    store.applyTaskLifecycleEvents([rerunEvent('task-received', '2026-12-01T10:00:01Z'), rerunEvent('task-succeeded', '2026-12-01T10:00:02Z')])
    store.handleLiveEvent(action())

    expect(store.isDrawerOpen).toBe(true)
    expect(store.focusedAction?.items[0]?.rerun_task?.event_type).toBe('task-succeeded')
    expect(store.focusedAction?.rerun_lifecycle_counts).toEqual({ 'task-succeeded': 1 })
  })

  it('follows rerun events after the action is shown, and never goes back to an older state', () => {
    const store = useTaskActionsStore()
    store.focusAction('action-1', { detail: action(), autoOpen: true })
    store.applyTaskLifecycleEvents([rerunEvent('task-succeeded', '2026-12-01T10:00:02Z')])
    expect(store.focusedAction?.items[0]?.rerun_task?.event_type).toBe('task-succeeded')

    // A later copy of the action from the server that predates the event.
    store.handleLiveEvent(action({ items: [{ ...action().items[0]!, rerun_task: rerunEvent('task-received', '2026-12-01T10:00:01Z') }] }))
    expect(store.focusedAction?.items[0]?.rerun_task?.event_type).toBe('task-succeeded')
  })
})
