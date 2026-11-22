import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { TaskEventResponse } from '~/services/apiClient'
import { FAILED_TASKS_LIMIT } from '~/stores/failedTasks'

const api = vi.hoisted(() => ({
  getRecentFailedTasks: vi.fn(),
  getEnvironments: vi.fn(),
  getAuthConfig: vi.fn(async () => ({ auth_enabled: false })),
}))

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => api,
}))

function failure(taskId: string, minutesAgo: number): TaskEventResponse {
  return {
    task_id: taskId,
    task_name: 'billing.capture',
    event_type: 'task-failed',
    timestamp: new Date(Date.now() - minutesAgo * 60_000).toISOString(),
    hostname: 'celery@a',
  } as TaskEventResponse
}

describe('failed tasks store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('asks the server for as many failures as it will hold', async () => {
    api.getRecentFailedTasks.mockResolvedValueOnce([])
    await useFailedTasksStore().fetchFailedTasks({ hours: 24 })
    expect(api.getRecentFailedTasks).toHaveBeenCalledWith(expect.objectContaining({ hours: 24, limit: FAILED_TASKS_LIMIT }))
  })

  it('keeps the count steady between live failures and the next poll', async () => {
    const store = useFailedTasksStore()
    const page = Array.from({ length: FAILED_TASKS_LIMIT }, (_, i) => failure(`f${i}`, i + 10))
    api.getRecentFailedTasks.mockResolvedValueOnce(page)
    await store.fetchFailedTasks({ hours: 24 })
    expect(store.totalFailedTasks).toBe(FAILED_TASKS_LIMIT)
    expect(store.isTruncated).toBe(true)

    for (let i = 0; i < 3; i++) store.updateFromLiveEvent(failure(`live${i}`, 0))
    expect(store.totalFailedTasks).toBe(FAILED_TASKS_LIMIT)
    expect(store.failedTasks[0]!.task_id).toMatch(/^live/)

    // The next poll returns the newest LIMIT failures: same count, no jump.
    api.getRecentFailedTasks.mockResolvedValueOnce([
      ...[0, 1, 2].map(i => failure(`live${i}`, 0)),
      ...page.slice(0, FAILED_TASKS_LIMIT - 3),
    ])
    await store.fetchFailedTasks({ hours: 24 })
    expect(store.totalFailedTasks).toBe(FAILED_TASKS_LIMIT)
  })

  it('is not truncated while it holds fewer than the limit', async () => {
    const store = useFailedTasksStore()
    api.getRecentFailedTasks.mockResolvedValueOnce([failure('a', 5)])
    await store.fetchFailedTasks({ hours: 24 })
    store.updateFromLiveEvent(failure('b', 0))
    expect(store.totalFailedTasks).toBe(2)
    expect(store.isTruncated).toBe(false)
  })
})
