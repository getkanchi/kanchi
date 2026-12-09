import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

const api = vi.hoisted(() => ({
  getWorkers: vi.fn(async () => []),
  getEnvironments: vi.fn(async () => []),
  getAuthConfig: vi.fn(async () => ({ auth_enabled: false })),
}))

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => api,
}))

class FakeSocket {
  static all: FakeSocket[] = []
  readyState = 0
  sent: unknown[] = []
  onopen: ((e: unknown) => void) | null = null
  onclose: ((e: { code: number }) => void) | null = null
  onmessage: ((e: { data: unknown }) => void) | null = null
  onerror: ((e: unknown) => void) | null = null
  constructor(public url: string) {
    FakeSocket.all.push(this)
  }

  send(data: string) {
    this.sent.push(JSON.parse(data))
  }

  close() {
    this.readyState = 3
  }

  open() {
    this.readyState = 1
    this.onopen?.({})
  }

  emit(message: unknown) {
    this.onmessage?.({ data: JSON.stringify(message) })
  }

  drop(code = 1006) {
    this.readyState = 3
    this.onclose?.({ code })
  }
}

const latest = () => FakeSocket.all[FakeSocket.all.length - 1]!

describe('websocket store', () => {
  beforeEach(() => {
    FakeSocket.all = []
    vi.stubGlobal('WebSocket', FakeSocket)
    vi.useFakeTimers()
    setActivePinia(createPinia())
  })

  afterEach(() => {
    useWebSocketStore().disconnect()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('connects once auth is known and reports the socket state', () => {
    const store = useWebSocketStore()
    expect(FakeSocket.all).toHaveLength(1)
    expect(store.status).toBe('connecting')
    expect(store.isConnected).toBe(false)
    latest().open()
    expect(store.isConnected).toBe(true)
    expect(store.connectedAt).toBeInstanceOf(Date)
    latest().drop()
    expect(store.isConnected).toBe(false)
    expect(store.disconnectedAt).toBeInstanceOf(Date)
  })

  it('never asks the server for static mode, and keeps worker and failure updates flowing while the table is paused', () => {
    const store = useWebSocketStore()
    latest().open()
    const tasks = useTasksStore()
    const workers = useWorkersStore()
    const failed = useFailedTasksStore()
    tasks.setLiveMode(false)
    workers.workers = [{ hostname: 'celery@a', status: 'online', timestamp: '2026-12-01T10:00:00Z' }]

    latest().emit({ event_type: 'worker-heartbeat', hostname: 'celery@a', timestamp: '2026-12-01T10:01:00Z' })
    latest().emit({ event_type: 'task-failed', task_id: 'f1', task_name: 't', timestamp: new Date().toISOString(), hostname: 'celery@a' })

    expect(workers.getWorkerByHostname('celery@a')?.timestamp).toBe('2026-12-01T10:01:00Z')
    expect(failed.failedTasks.map(t => t.task_id)).toEqual(['f1'])
    expect(tasks.events).toEqual([])
    expect(latest().sent).not.toContainEqual(expect.objectContaining({ type: 'set_mode', mode: 'static' }))
    expect(store.status).toBe('open')
  })

  it('runs the resync hooks after every successful connect, including reconnects', async () => {
    const store = useWebSocketStore()
    const resync = vi.fn()
    const stop = store.onConnected(resync)
    latest().open()
    expect(resync).toHaveBeenLastCalledWith({ reconnect: false })

    latest().drop()
    await vi.advanceTimersByTimeAsync(1000)
    latest().open()
    expect(resync).toHaveBeenLastCalledWith({ reconnect: true })
    expect(resync).toHaveBeenCalledTimes(2)

    stop()
    latest().drop()
    await vi.advanceTimersByTimeAsync(2000)
    latest().open()
    expect(resync).toHaveBeenCalledTimes(2)
  })

  it('reconnects at once when the browser comes back online', async () => {
    useWebSocketStore()
    latest().drop()
    expect(FakeSocket.all).toHaveLength(1)
    window.dispatchEvent(new Event('online'))
    expect(FakeSocket.all).toHaveLength(2)
  })

  it('keeps retrying long after the old five-attempt limit', async () => {
    const store = useWebSocketStore()
    for (let i = 0; i < 10; i++) {
      latest().drop()
      await vi.advanceTimersByTimeAsync(30_000)
    }
    expect(FakeSocket.all.length).toBeGreaterThanOrEqual(11)
    latest().open()
    expect(store.isConnected).toBe(true)
  })
})
