import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

const api = vi.hoisted(() => ({
  getWorkers: vi.fn(async () => []),
  getEnvironments: vi.fn(async () => []),
  getAuthConfig: vi.fn(async () => ({ auth_enabled: false })),
  refreshAuthToken: vi.fn(async (): Promise<never> => {
    throw new Error('401: Refresh token mismatch')
  }),
  setAuthContext: vi.fn(),
  registerUnauthorizedHandler: vi.fn(),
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

  it('says hello, follows batches, and keeps worker and failure updates flowing while the table is paused', async () => {
    const store = useWebSocketStore()
    latest().open()
    expect(latest().sent).toEqual([{ type: 'hello', protocol: 2, environment: null }])
    latest().emit({ type: 'hello_ok', protocol: 2, environment: null, batch_interval_ms: 100, heartbeat_interval_ms: 15000 })
    await vi.advanceTimersByTimeAsync(0)
    expect(store.protocol).toBe(2)
    expect(store.phase).toBe('live')

    const tasks = useTasksStore()
    const workers = useWorkersStore()
    const failed = useFailedTasksStore()
    tasks.setLiveMode(false)
    workers.workers = [{ hostname: 'celery@a', status: 'online', timestamp: '2026-12-01T10:00:00Z' } as never]

    latest().emit({ type: 'batch', messages: [
      { event_type: 'worker-heartbeat', hostname: 'celery@a', timestamp: '2026-12-01T10:01:00Z' },
      { event_type: 'task-failed', task_id: 'f1', task_name: 't', timestamp: new Date().toISOString(), hostname: 'celery@a' },
    ] })

    expect(workers.getWorkerByHostname('celery@a')?.timestamp).toBe('2026-12-01T10:01:00Z')
    expect(failed.failedTasks.map(t => t.task_id)).toEqual(['f1'])
    expect(tasks.events).toEqual([])
    expect(latest().sent.map(m => (m as { type: string }).type)).toEqual(['hello'])
    expect(store.status).toBe('open')
  })

  it('runs the loaders after every connect, holding events back until they finish', async () => {
    const store = useWebSocketStore()
    let finish: () => void = () => {}
    const loader = vi.fn(() => new Promise<void>((resolve) => {
      finish = resolve
    }))
    const stop = store.onLoad(loader)
    latest().open()
    latest().emit({ type: 'hello_ok', protocol: 2, environment: null, heartbeat_interval_ms: 15000 })
    await vi.advanceTimersByTimeAsync(0)
    expect(loader).toHaveBeenLastCalledWith({ reason: 'connect' })

    const workers = useWorkersStore()
    latest().emit({ type: 'batch', messages: [{ event_type: 'worker-online', hostname: 'celery@new', timestamp: '2026-12-01T10:00:00Z' }] })
    expect(workers.workers).toEqual([])
    finish()
    await vi.advanceTimersByTimeAsync(0)
    expect(workers.workers.map(w => w.hostname)).toEqual(['celery@new'])

    latest().drop()
    await vi.advanceTimersByTimeAsync(1000)
    latest().open()
    latest().emit({ type: 'hello_ok', protocol: 2, environment: null, heartbeat_interval_ms: 15000 })
    await vi.advanceTimersByTimeAsync(0)
    expect(loader).toHaveBeenLastCalledWith({ reason: 'reconnect' })
    expect(loader).toHaveBeenCalledTimes(2)

    stop()
    finish()
    latest().drop()
    await vi.advanceTimersByTimeAsync(2000)
    latest().open()
    latest().emit({ type: 'hello_ok', protocol: 2, environment: null, heartbeat_interval_ms: 15000 })
    await vi.advanceTimersByTimeAsync(0)
    expect(loader).toHaveBeenCalledTimes(2)
  })

  it('sends a new active environment to the server and refetches once it has switched', async () => {
    const store = useWebSocketStore()
    const loader = vi.fn()
    store.onLoad(loader)
    latest().open()
    latest().emit({ type: 'hello_ok', protocol: 2, environment: null, heartbeat_interval_ms: 15000 })
    await vi.advanceTimersByTimeAsync(0)

    useEnvironmentStore().activeEnvironment = { id: 'prod', name: 'Production', queue_patterns: ['prod-*'], worker_patterns: [] } as never
    await vi.advanceTimersByTimeAsync(0)
    expect(latest().sent.at(-1)).toEqual({ type: 'set_environment', environment: { queue_patterns: ['prod-*'], worker_patterns: [] } })
    expect(loader).toHaveBeenCalledTimes(1)
    latest().emit({ type: 'batch', messages: [{ type: 'environment_set', environment: { queue_patterns: ['prod-*'], worker_patterns: [] } }] })
    await vi.advanceTimersByTimeAsync(0)
    expect(loader).toHaveBeenLastCalledWith({ reason: 'environment' })
  })

  it('filters task and worker events by the active environment itself on protocol 1', async () => {
    useWebSocketStore()
    useEnvironmentStore().activeEnvironment = { id: 'prod', name: 'Production', queue_patterns: [], worker_patterns: ['celery@prod-*'] } as never
    latest().open()
    latest().emit({ type: 'error', error: 'unsupported_protocol' })
    await vi.advanceTimersByTimeAsync(0)

    const workers = useWorkersStore()
    latest().emit({ event_type: 'worker-online', hostname: 'celery@dev-1', timestamp: '2026-12-01T10:00:00Z' })
    latest().emit({ event_type: 'worker-online', hostname: 'celery@prod-1', timestamp: '2026-12-01T10:00:00Z' })
    expect(workers.workers.map(w => w.hostname)).toEqual(['celery@prod-1'])
  })

  it('reconnects at once when the browser comes back online', async () => {
    useWebSocketStore()
    latest().drop()
    expect(FakeSocket.all).toHaveLength(1)
    window.dispatchEvent(new Event('online'))
    expect(FakeSocket.all).toHaveLength(2)
  })

  it('signs out and stops when the server ends the session and the refresh fails', async () => {
    // The server closes a socket with 4401 when its session is signed out elsewhere,
    // expires or reaches its maximum lifetime; the refresh then fails too.
    const auth = useAuthStore()
    auth.config = { auth_enabled: true } as never
    auth.user = { id: 'u1', email: 'a@example.test' } as never
    auth.accessToken = 'access'
    auth.refreshToken = 'refresh'
    const store = useWebSocketStore()
    await vi.advanceTimersByTimeAsync(0)
    latest().open()
    expect(latest().sent[0]).toEqual({ type: 'auth', token: 'access' })
    latest().emit({ type: 'auth_ok' })
    expect(store.isConnected).toBe(true)

    latest().drop(4401)
    await vi.advanceTimersByTimeAsync(0)
    expect(api.refreshAuthToken).toHaveBeenCalledWith('refresh')
    expect(auth.isAuthenticated).toBe(false)
    expect(auth.refreshToken).toBeNull()
    expect(store.status).toBe('idle')
    const sockets = FakeSocket.all.length
    await vi.advanceTimersByTimeAsync(120_000)
    expect(FakeSocket.all).toHaveLength(sockets)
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
