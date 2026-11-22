import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { TaskEventResponse } from '~/services/apiClient'

const api = vi.hoisted(() => ({
  getRecentEvents: vi.fn(),
  getEnvironments: vi.fn(),
  // The auth plugin runs when the Nuxt test app starts.
  getAuthConfig: vi.fn(async () => ({ auth_enabled: false })),
}))

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => api,
}))

function taskEvent(taskId: string, overrides: Partial<TaskEventResponse> = {}): TaskEventResponse {
  return {
    task_id: taskId,
    task_name: 'billing.tasks.SendInvoice',
    event_type: 'task-received',
    timestamp: '2026-11-28T10:00:00Z',
    hostname: 'celery@worker-1',
    routing_key: 'default',
    ...overrides,
  } as TaskEventResponse
}

/** Load a page of events through the mocked API, the way the dashboard does. */
async function loadPage(events: TaskEventResponse[], { page = 0, limit = 3, total = events.length } = {}) {
  const store = useTasksStore()
  store.paginationParams.page = page
  store.paginationParams.limit = limit
  api.getRecentEvents.mockResolvedValueOnce({
    data: events,
    pagination: {
      page,
      limit,
      total,
      total_pages: Math.ceil(total / limit),
      has_next: (page + 1) * limit < total,
      has_prev: page > 0,
    },
  })
  await store.fetchRecentEvents()
  store.isLiveMode = true
  return store
}

const ids = (store: ReturnType<typeof useTasksStore>) => store.events.map(e => e.task_id)

describe('tasks store: loading', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('stays loading until the events request answers, and refreshes nothing else on the way', async () => {
    const store = useTasksStore()
    let answer: (value: unknown) => void = () => {}
    api.getRecentEvents.mockReturnValueOnce(new Promise((resolve) => {
      answer = resolve
    }))

    const request = store.fetchRecentEvents()
    expect(store.isLoading).toBe(true)
    await Promise.resolve()
    expect(store.isLoading).toBe(true)

    answer({ data: [], pagination: { page: 0, limit: 10, total: 0, total_pages: 0, has_next: false, has_prev: false } })
    await request
    expect(store.isLoading).toBe(false)
    expect(Object.keys(store)).not.toContain('fetchStats')
  })
})

describe('tasks store: live events', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('loads the page through the API client', async () => {
    const store = await loadPage([taskEvent('a'), taskEvent('b')], { total: 2 })
    expect(api.getRecentEvents).toHaveBeenCalledWith(expect.objectContaining({ page: 0, limit: 3, aggregate: true }))
    expect(ids(store)).toEqual(['a', 'b'])
    expect(store.pagination.total).toBe(2)
  })

  it('ignores live events while live mode is off', async () => {
    const store = await loadPage([taskEvent('a')], { total: 1 })
    store.isLiveMode = false
    store.handleLiveEvent(taskEvent('new'))
    expect(ids(store)).toEqual(['a'])
  })

  it('puts a new task at the top of page 0, keeps the page size and counts it', async () => {
    const store = await loadPage([taskEvent('a'), taskEvent('b'), taskEvent('c')], { total: 7 })
    store.handleLiveEvent(taskEvent('new'))
    expect(ids(store)).toEqual(['new', 'a', 'b'])
    expect(store.pagination.total).toBe(8)
    expect(store.pagination.total_pages).toBe(3)
  })

  it('replaces the row of a task that is already on the page, in place', async () => {
    const store = await loadPage([taskEvent('a'), taskEvent('b')], { total: 2 })
    store.handleLiveEvent(taskEvent('b', { event_type: 'task-succeeded' }))
    expect(ids(store)).toEqual(['a', 'b'])
    expect(store.events[1]!.event_type).toBe('task-succeeded')
    expect(store.pagination.total).toBe(2)
  })

  it('leaves later pages alone', async () => {
    const store = await loadPage([taskEvent('d'), taskEvent('e')], { page: 1, total: 5 })
    store.handleLiveEvent(taskEvent('new'))
    expect(ids(store)).toEqual(['d', 'e'])
    expect(store.pagination.total).toBe(5)
  })

  it('drops events that do not match the active filters, search or time range', async () => {
    const store = await loadPage([taskEvent('a')], { total: 1 })

    store.filters = { filters: 'state:FAILED' }
    store.handleLiveEvent(taskEvent('ok', { event_type: 'task-succeeded' }))
    store.handleLiveEvent(taskEvent('bad', { event_type: 'task-failed' }))
    expect(ids(store)).toEqual(['bad', 'a'])

    store.filters = { search: 'reports' }
    store.handleLiveEvent(taskEvent('invoice'))
    expect(ids(store)).toEqual(['bad', 'a'])

    store.filters = { start_time: '2026-11-28T11:00:00Z' }
    store.handleLiveEvent(taskEvent('early'))
    expect(ids(store)).toEqual(['bad', 'a'])
  })

  it('does not insert live rows at the top when the table is sorted by another column', async () => {
    const store = await loadPage([taskEvent('a'), taskEvent('b')], { total: 2 })
    store.paginationParams.sort_by = 'task_name'
    store.paginationParams.sort_order = 'asc'
    store.handleLiveEvent(taskEvent('new', { task_name: 'zzz.last' }))
    expect(ids(store)).toEqual(['a', 'b'])
  })

  it('does not count a task again when a later event arrives for a task on another page', async () => {
    const store = await loadPage([taskEvent('a'), taskEvent('b')], { limit: 2, total: 10 })
    store.handleLiveEvent(taskEvent('older-task', { event_type: 'task-succeeded' }))
    expect(store.pagination.total).toBe(10)
  })

  it('counts new tasks it cannot show and clears the count on refresh', async () => {
    const store = await loadPage([taskEvent('a'), taskEvent('b')], { total: 2 })
    store.paginationParams.sort_by = 'task_name'
    store.handleLiveEvent(taskEvent('n1'))
    store.handleLiveEvent(taskEvent('n1', { event_type: 'task-started' }))
    store.handleLiveEvent(taskEvent('n2', { event_type: 'task-sent' }))
    store.handleLiveEvent(taskEvent('old', { event_type: 'task-succeeded' }))
    expect(store.pendingNewCount).toBe(2)
    expect(ids(store)).toEqual(['a', 'b'])

    api.getRecentEvents.mockResolvedValueOnce({ data: [], pagination: { page: 0, limit: 3, total: 4, total_pages: 2, has_next: true, has_prev: false } })
    await store.fetchRecentEvents()
    expect(store.pendingNewCount).toBe(0)
  })

  it('counts new tasks on a later page instead of inserting them', async () => {
    const store = await loadPage([taskEvent('d'), taskEvent('e')], { page: 1, total: 5 })
    store.handleLiveEvent(taskEvent('new'))
    expect(ids(store)).toEqual(['d', 'e'])
    expect(store.pendingNewCount).toBe(1)
  })

  it('moves a known task to the top on page 0 without counting it again', async () => {
    const store = await loadPage([taskEvent('a'), taskEvent('b')], { limit: 2, total: 10 })
    store.handleLiveEvent(taskEvent('older-task', { event_type: 'task-succeeded' }))
    expect(ids(store)).toEqual(['older-task', 'a'])
    expect(store.pagination.total).toBe(10)
  })

  it('still inserts at the top when sorted by time, newest first', async () => {
    const store = await loadPage([taskEvent('a')], { total: 1 })
    store.paginationParams.sort_by = 'timestamp'
    store.paginationParams.sort_order = 'desc'
    store.handleLiveEvent(taskEvent('new'))
    expect(ids(store)).toEqual(['new', 'a'])
  })
})
