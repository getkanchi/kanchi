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

  it('updates active and processed counts on worker-heartbeat', async () => {
    const store = await loadWorkers([worker('celery@a')])
    store.updateFromLiveEvent(workerEvent('worker-heartbeat', 'celery@a', { active: 2, processed: 40 }))
    expect(store.getWorkerByHostname('celery@a')).toMatchObject({ active_tasks: 2, processed_tasks: 40 })
  })

  it('marks the worker offline on worker-offline', async () => {
    const store = await loadWorkers([worker('celery@a')])
    store.updateFromLiveEvent(workerEvent('worker-offline', 'celery@a'))
    expect(store.getWorkerByHostname('celery@a')?.status).toBe('offline')
    expect(store.activeWorkersCount).toBe(0)
  })

  it('notes when a worker went offline, and forgets it when the worker is heard again', async () => {
    const store = await loadWorkers([worker('celery@a', { heartbeat_late: true })])
    store.updateFromLiveEvent(workerEvent('worker-offline', 'celery@a'))
    expect(store.getWorkerByHostname('celery@a')).toMatchObject({
      offline_since: '2026-11-28T10:05:00Z',
      // How it went comes with the next fetch.
      offline_reason: null,
      heartbeat_late: null,
    })

    store.updateFromLiveEvent({ ...workerEvent('worker-heartbeat', 'celery@a'), timestamp: '2026-11-28T10:06:00Z' })
    expect(store.getWorkerByHostname('celery@a')).toMatchObject({
      status: 'online',
      online_since: '2026-11-28T10:06:00Z',
      offline_since: null,
      heartbeat_late: false,
    })
  })

  it('adds a worker it has not seen before on worker-online', async () => {
    const store = await loadWorkers([])
    store.updateFromLiveEvent(workerEvent('worker-online', 'celery@new'))
    expect(store.getWorkerByHostname('celery@new')?.status).toBe('online')
  })

  it('ignores an event older than what it already knows about the worker', async () => {
    const store = await loadWorkers([worker('celery@a', { status: 'offline', timestamp: '2026-11-28T10:10:00Z' })])
    store.updateFromLiveEvent(workerEvent('worker-heartbeat', 'celery@a'))
    expect(store.getWorkerByHostname('celery@a')?.status).toBe('offline')
  })

  it('records software and load reported by the event', async () => {
    const store = await loadWorkers([worker('celery@a')])
    store.updateFromLiveEvent(workerEvent('worker-heartbeat', 'celery@a', { loadavg: [1, 2, 3], freq: 2, sw_ver: '5.4.0' }))
    expect(store.getWorkerByHostname('celery@a')).toMatchObject({ loadavg: [1, 2, 3], freq: 2, sw_ver: '5.4.0' })
  })
})
