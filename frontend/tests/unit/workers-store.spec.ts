import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import type { WorkerInfo } from '~/services/apiClient'

const api = vi.hoisted(() => ({
  getWorkers: vi.fn(),
  getEnvironments: vi.fn(),
  // The auth plugin runs when the Nuxt test app starts.
  getAuthConfig: vi.fn(async () => ({ auth_enabled: false })),
}))

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => api,
}))

function worker(hostname: string, overrides: Partial<WorkerInfo> = {}): WorkerInfo {
  return {
    hostname,
    status: 'online',
    timestamp: '2026-11-28T10:00:00Z',
    active_tasks: 0,
    processed_tasks: 0,
    ...overrides,
  }
}

/** A worker event as the backend broadcasts it (agent/models.py WorkerEvent). */
function workerEvent(eventType: string, hostname: string, extra: Record<string, unknown> = {}) {
  return { event_type: eventType, hostname, timestamp: '2026-11-28T10:05:00Z', ...extra }
}

async function loadWorkers(list: WorkerInfo[]) {
  const store = useWorkersStore()
  api.getWorkers.mockResolvedValueOnce(list)
  await store.fetchWorkers()
  return store
}

describe('workers store: live events', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('loads workers through the API client', async () => {
    const store = await loadWorkers([worker('celery@a'), worker('celery@b', { status: 'offline' })])
    expect(api.getWorkers).toHaveBeenCalledOnce()
    expect(store.activeWorkersCount).toBe(1)
    expect(store.offlineWorkersCount).toBe(1)
  })

  it('marks a known worker online on worker-online', async () => {
    const store = await loadWorkers([worker('celery@a', { status: 'offline' })])
    store.updateFromLiveEvent(workerEvent('worker-online', 'celery@a'))
    expect(store.getWorkerByHostname('celery@a')?.status).toBe('online')
    expect(store.getWorkerByHostname('celery@a')?.timestamp).toBe('2026-11-28T10:05:00Z')
  })

  it('keeps a worker online and refreshes its timestamp on worker-heartbeat', async () => {
    const store = await loadWorkers([worker('celery@a')])
    store.updateFromLiveEvent(workerEvent('worker-heartbeat', 'celery@a', { active: 2, processed: 40 }))
    expect(store.getWorkerByHostname('celery@a')?.status).toBe('online')
    expect(store.getWorkerByHostname('celery@a')?.timestamp).toBe('2026-11-28T10:05:00Z')
  })

  // TODO(overhaul step 2): the handler writes `active`/`processed`, but
  // WorkerInfo calls them active_tasks/processed_tasks, so live counts never change.
  it.fails('updates active and processed counts on worker-heartbeat', async () => {
    const store = await loadWorkers([worker('celery@a')])
    store.updateFromLiveEvent(workerEvent('worker-heartbeat', 'celery@a', { active: 2, processed: 40 }))
    expect(store.getWorkerByHostname('celery@a')).toMatchObject({ active_tasks: 2, processed_tasks: 40 })
  })

  // TODO(overhaul step 2): every worker-* event sets status 'online', including
  // worker-offline, so a worker that goes away is shown online until reload.
  it.fails('marks the worker offline on worker-offline', async () => {
    const store = await loadWorkers([worker('celery@a')])
    store.updateFromLiveEvent(workerEvent('worker-offline', 'celery@a'))
    expect(store.getWorkerByHostname('celery@a')?.status).toBe('offline')
    expect(store.activeWorkersCount).toBe(0)
  })

  // TODO(overhaul step 2): events for workers the store has not loaded yet are
  // dropped, so a worker that starts after the page loaded never appears.
  it.fails('adds a worker it has not seen before on worker-online', async () => {
    const store = await loadWorkers([])
    store.updateFromLiveEvent(workerEvent('worker-online', 'celery@new'))
    expect(store.getWorkerByHostname('celery@new')?.status).toBe('online')
  })

  it('ignores workers outside the active environment', async () => {
    const store = await loadWorkers([worker('celery@a', { status: 'offline' })])
    useEnvironmentStore().activeEnvironment = {
      id: 'prod',
      name: 'Production',
      worker_patterns: ['prod-*'],
      queue_patterns: [],
    } as never
    store.updateFromLiveEvent(workerEvent('worker-online', 'celery@a'))
    expect(store.getWorkerByHostname('celery@a')?.status).toBe('offline')
  })
})
