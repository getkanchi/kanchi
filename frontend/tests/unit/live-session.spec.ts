import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { DEFAULT_LIVENESS, LiveConnection, type SocketLike } from '~/utils/liveConnection'
import { LiveSession, type ApplyContext, type LoadReason } from '~/utils/liveSession'
import type { LiveEnvironment, LiveEvent } from '~/types/live'

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  // The auth plugin runs when the Nuxt test app starts.
  useApiService: () => ({ getAuthConfig: async () => ({ auth_enabled: false }) }),
}))

class FakeSocket implements SocketLike {
  static all: FakeSocket[] = []
  readyState = 0
  sent: Array<Record<string, unknown>> = []
  closedWith: number | null = null
  onopen: SocketLike['onopen'] = null
  onclose: SocketLike['onclose'] = null
  onmessage: SocketLike['onmessage'] = null
  onerror: SocketLike['onerror'] = null

  constructor(public url: string) {
    FakeSocket.all.push(this)
  }

  send(data: string) {
    this.sent.push(JSON.parse(data))
  }

  close(code = 1000) {
    this.closedWith = code
    this.readyState = 3
    this.onclose?.({ code })
  }

  // Server side
  serverOpen() {
    this.readyState = 1
    this.onopen?.({})
  }

  serverSend(message: unknown) {
    this.onmessage?.({ data: JSON.stringify(message) })
  }

  batch(...messages: unknown[]) {
    this.serverSend({ type: 'batch', messages })
  }

  helloOk(heartbeatMs = 15_000, environment: LiveEnvironment | null = null) {
    this.serverSend({ type: 'hello_ok', protocol: 2, environment, batch_interval_ms: 100, heartbeat_interval_ms: heartbeatMs })
  }

  serverClose(code = 1006) {
    this.readyState = 3
    this.onclose?.({ code })
  }

  types() {
    return this.sent.map(message => message.type)
  }
}

const latest = () => FakeSocket.all[FakeSocket.all.length - 1]!

const task = (id: string, eventType = 'task-received', extra: Record<string, unknown> = {}) => ({
  task_id: id,
  task_name: 'jobs.add',
  event_type: eventType,
  timestamp: '2026-12-01T10:00:00Z',
  routing_key: 'prod-q',
  hostname: 'celery@prod-1',
  ...extra,
})

interface PendingLoad {
  reason: LoadReason
  resolve: () => void
  reject: (error: Error) => void
}

function harness({ authRequired = false, environment = null as LiveEnvironment | null, helloTimeoutMs = 4_000 } = {}) {
  const applied: Array<{ ids: string[], context: ApplyContext }> = []
  const loads: PendingLoad[] = []
  const warnings: string[] = []
  const state = { environment }

  const idOf = (event: LiveEvent) => ('task_id' in event.event ? event.event.task_id : 'hostname' in event.event ? event.event.hostname : event.event.id)

  const session: LiveSession = new LiveSession({
    send: message => connection.send(message),
    setLiveness: liveness => connection.setLiveness(liveness),
    environment: () => state.environment,
    load: reason => new Promise<void>((resolve, reject) => loads.push({ reason, resolve, reject })),
    apply: (events, context) => applied.push({ ids: events.map(idOf), context }),
    v1Liveness: DEFAULT_LIVENESS,
    helloTimeoutMs,
    warn: message => warnings.push(message),
  })
  const connection: LiveConnection = new LiveConnection({
    url: () => 'ws://kanchi.test/ws',
    authRequired: () => authRequired,
    token: () => 'token-1',
    createSocket: url => new FakeSocket(url),
    onMessage: message => session.receive(message),
    onStatus: (status) => {
      if (status !== 'open') session.disconnected()
    },
    onConnected: info => session.connected(info),
    random: () => 1,
  })

  /** Let the load's promise chain run. */
  const settle = () => vi.advanceTimersByTimeAsync(0)
  async function finishLoad() {
    await settle()
    const load = loads.shift()
    expect(load, 'a load to be running').toBeDefined()
    load!.resolve()
    await settle()
    return load!.reason
  }

  return { session, connection, applied, loads, warnings, state, settle, finishLoad }
}

/** Open a connection, negotiate version 2 and finish the first load. */
async function liveOnV2(h: ReturnType<typeof harness>) {
  h.connection.start()
  latest().serverOpen()
  latest().helloOk()
  await h.settle()
  await h.finishLoad()
  h.applied.length = 0
  return latest()
}

describe('LiveSession', () => {
  beforeEach(() => {
    FakeSocket.all = []
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  describe('hello', () => {
    it('says hello for version 2 with the active environment and ignores frames until hello_ok', async () => {
      const environment = { queue_patterns: ['prod-*'], worker_patterns: [] }
      const h = harness({ environment })
      h.connection.start()
      const socket = latest()
      socket.serverOpen()
      expect(socket.sent).toEqual([{ type: 'hello', protocol: 2, environment }])
      expect(h.session.phase).toBe('negotiating')

      // Version 1 frames before the switch: the welcome and an early event.
      socket.serverSend({ status: 'connected', timestamp: 'now', message: 'hi', total_connections: 1 })
      socket.serverSend(task('early'))
      expect(h.applied).toEqual([])
      expect(h.loads).toEqual([])

      socket.helloOk()
      await h.settle()
      expect(h.session.protocol).toBe(2)
      expect(h.loads.map(l => l.reason)).toEqual(['connect'])
    })

    it('says hello only after the server accepted the token', async () => {
      const h = harness({ authRequired: true })
      h.connection.start()
      const socket = latest()
      socket.serverOpen()
      expect(socket.types()).toEqual(['auth'])
      socket.serverSend({ type: 'auth_ok' })
      expect(socket.types()).toEqual(['auth', 'hello'])
    })

    it('falls back to version 1 when the server answers hello with an error', async () => {
      const h = harness()
      h.connection.start()
      const socket = latest()
      socket.serverOpen()
      socket.serverSend({ type: 'error', error: 'unsupported_protocol', detail: 'no', supported_protocols: [1] })
      await h.settle()
      expect(h.session.protocol).toBe(1)
      expect(h.loads.map(l => l.reason)).toEqual(['connect'])
      await h.finishLoad()

      // Version 1: one event per frame, not filtered by the server.
      socket.serverSend(task('a'))
      socket.serverSend({ type: 'pong', timestamp: 'now' })
      expect(h.applied).toEqual([{ ids: ['a'], context: { filterLocally: true } }])
    })

    it('falls back to version 1 when a backend from before version 2 does not answer', async () => {
      const h = harness({ helloTimeoutMs: 4_000 })
      h.connection.start()
      latest().serverOpen()
      await vi.advanceTimersByTimeAsync(3_999)
      expect(h.session.phase).toBe('negotiating')
      await vi.advanceTimersByTimeAsync(1)
      expect(h.session.protocol).toBe(1)
      expect(h.loads).toHaveLength(1)
    })

    it('keeps pinging on version 1 and stops on version 2', async () => {
      const v1 = harness()
      v1.connection.start()
      latest().serverOpen()
      latest().serverSend({ type: 'error', error: 'unsupported_protocol' })
      await vi.advanceTimersByTimeAsync(DEFAULT_LIVENESS.pingMs!)
      expect(latest().types()).toContain('ping')

      FakeSocket.all = []
      const v2 = harness()
      const socket = await liveOnV2(v2)
      socket.batch({ type: 'heartbeat' })
      await vi.advanceTimersByTimeAsync(10_000)
      socket.batch({ type: 'heartbeat' })
      await vi.advanceTimersByTimeAsync(10_000)
      socket.batch({ type: 'heartbeat' })
      await vi.advanceTimersByTimeAsync(10_000)
      expect(socket.types()).not.toContain('ping')
      expect(socket.closedWith).toBeNull()
    })

    it('never asks for set_mode, subscribe or get_stored', async () => {
      const h = harness()
      const socket = await liveOnV2(h)
      h.state.environment = { queue_patterns: ['x'], worker_patterns: [] }
      h.session.environmentChanged()
      socket.batch({ type: 'resync', reason: 'client_queue_full' })
      expect(socket.types()).toEqual(['hello', 'set_environment'])
    })
  })

  describe('batches', () => {
    it('applies each frame in one call, in order, and skips control messages', async () => {
      const h = harness()
      const socket = await liveOnV2(h)
      socket.batch(task('a'), { type: 'pong', timestamp: 'now' }, { hostname: 'celery@w', event_type: 'worker-heartbeat' }, task('b', 'task-started'), { type: 'heartbeat' })
      socket.batch({ id: 'action-1', event_type: 'kanchi-task-action', action_type: 'rerun', items: [] })
      expect(h.applied).toEqual([
        { ids: ['a', 'celery@w', 'b'], context: { filterLocally: false } },
        { ids: ['action-1'], context: { filterLocally: false } },
      ])
    })

    it('buffers what arrives during the first load and applies it on top, in order', async () => {
      const h = harness()
      h.connection.start()
      const socket = latest()
      socket.serverOpen()
      socket.helloOk()
      await h.settle()
      socket.batch(task('a'))
      socket.batch(task('b'), task('a', 'task-succeeded'))
      expect(h.applied).toEqual([])

      await h.finishLoad()
      expect(h.applied).toEqual([{ ids: ['a', 'b', 'a'], context: { filterLocally: false } }])
      expect(h.session.phase).toBe('live')

      socket.batch(task('c'))
      expect(h.applied.at(-1)!.ids).toEqual(['c'])
    })

    it('still follows the stream when the load fails', async () => {
      const h = harness()
      h.connection.start()
      latest().serverOpen()
      latest().helloOk()
      await h.settle()
      latest().batch(task('a'))
      // The stores record their own errors; the session goes on.
      h.loads.shift()!.reject(new Error('backend down'))
      await h.settle()
      expect(h.session.phase).toBe('live')
      expect(h.applied).toEqual([{ ids: ['a'], context: { filterLocally: false } }])
    })
  })

  describe('resync', () => {
    it('applies what came before a resync, refetches, then applies only what followed', async () => {
      const h = harness()
      const socket = await liveOnV2(h)
      socket.batch(task('before'), { type: 'resync', reason: 'client_queue_full', timestamp: 'now' }, task('after-1'))
      socket.batch(task('after-2'))
      expect(h.applied).toEqual([{ ids: ['before'], context: { filterLocally: false } }])
      expect(await h.finishLoad()).toBe('resync')
      expect(h.applied.at(-1)!.ids).toEqual(['after-1', 'after-2'])
    })

    it('refetches again when a resync arrives during a load, keeping only what followed it', async () => {
      const h = harness()
      h.connection.start()
      const socket = latest()
      socket.serverOpen()
      socket.helloOk()
      await h.settle()
      socket.batch(task('lost'), { type: 'resync', reason: 'server_backlog' }, task('kept'))
      expect(await h.finishLoad()).toBe('connect')
      expect(h.applied).toEqual([])
      expect(await h.finishLoad()).toBe('resync')
      expect(h.applied).toEqual([{ ids: ['kept'], context: { filterLocally: false } }])
    })
  })

  describe('environment', () => {
    it('switches with set_environment, drops the old environment\'s messages and refetches once confirmed', async () => {
      const h = harness()
      const socket = await liveOnV2(h)
      const staging = { queue_patterns: ['staging-*'], worker_patterns: ['celery@staging-*'] }
      h.state.environment = staging
      expect(h.session.environmentChanged()).toBe(true)
      expect(socket.sent.at(-1)).toEqual({ type: 'set_environment', environment: staging })

      socket.batch(task('old-env'), { type: 'environment_set', environment: staging }, task('new-1'))
      socket.batch(task('new-2'))
      expect(h.applied).toEqual([])
      expect(await h.finishLoad()).toBe('environment')
      expect(h.applied).toEqual([{ ids: ['new-1', 'new-2'], context: { filterLocally: false } }])
    })

    it('waits for the last of several quick switches', async () => {
      const h = harness()
      const socket = await liveOnV2(h)
      h.session.environmentChanged()
      h.session.environmentChanged()
      socket.batch({ type: 'environment_set', environment: null }, task('between'))
      expect(h.loads).toHaveLength(0)
      socket.batch({ type: 'environment_set', environment: null }, task('after'))
      expect(await h.finishLoad()).toBe('environment')
      expect(h.applied).toEqual([{ ids: ['after'], context: { filterLocally: false } }])
    })

    it('sends a change made while negotiating after hello_ok, and loads once', async () => {
      const h = harness()
      h.connection.start()
      const socket = latest()
      socket.serverOpen()
      h.state.environment = { queue_patterns: ['prod-*'], worker_patterns: [] }
      h.session.environmentChanged()
      socket.helloOk()
      await h.settle()
      expect(socket.types()).toEqual(['hello', 'set_environment'])
      expect(h.loads).toHaveLength(0)
      socket.batch({ type: 'environment_set', environment: h.state.environment })
      expect(await h.finishLoad()).toBe('environment')
      expect(h.loads).toHaveLength(0)
    })

    it('filters in the browser when the server refuses the environment', async () => {
      const h = harness()
      const socket = await liveOnV2(h)
      h.session.environmentChanged()
      socket.batch({ type: 'error', error: 'invalid_environment', detail: 'too many patterns' })
      expect(socket.sent.at(-1)).toEqual({ type: 'set_environment', environment: null })
      socket.batch({ type: 'environment_set', environment: null })
      await h.finishLoad()
      socket.batch(task('a'))
      expect(h.applied).toEqual([{ ids: ['a'], context: { filterLocally: true } }])
      expect(h.warnings.length).toBeGreaterThan(0)
    })

    it('refetches through the API without a server switch on version 1', async () => {
      const h = harness()
      h.connection.start()
      latest().serverOpen()
      latest().serverSend({ type: 'error', error: 'unsupported_protocol' })
      await h.finishLoad()
      expect(h.session.environmentChanged()).toBe(true)
      expect(latest().types()).toEqual(['hello'])
      expect(await h.finishLoad()).toBe('environment')
    })

    it('leaves the refetch to the caller when there is no connection', () => {
      const h = harness()
      expect(h.session.environmentChanged()).toBe(false)
    })
  })

  describe('heartbeat and reconnects', () => {
    it('closes a version 2 connection that is silent for twice the heartbeat interval, then reconnects', async () => {
      const h = harness()
      const socket = await liveOnV2(h)
      await vi.advanceTimersByTimeAsync(20_000)
      socket.batch({ type: 'heartbeat', timestamp: 'now' })
      await vi.advanceTimersByTimeAsync(29_000)
      expect(socket.closedWith).toBeNull()
      // Checked every quarter of the limit: closed within 30 s + 7.5 s of the last frame.
      await vi.advanceTimersByTimeAsync(8_500)
      expect(socket.closedWith).toBe(4000)
      expect(h.session.phase).toBe('closed')

      await vi.advanceTimersByTimeAsync(1_000)
      expect(FakeSocket.all).toHaveLength(2)
      latest().serverOpen()
      latest().helloOk()
      await h.settle()
      expect(h.loads.map(l => l.reason)).toEqual(['reconnect'])
    })

    it('uses the interval hello_ok announces', async () => {
      const h = harness()
      h.connection.start()
      const socket = latest()
      socket.serverOpen()
      socket.helloOk(5_000)
      await h.settle()
      await h.finishLoad()
      await vi.advanceTimersByTimeAsync(10_000)
      expect(socket.closedWith).toBe(4000)
    })

    it('drops the buffer and ignores a load still running when the connection goes away', async () => {
      const h = harness()
      h.connection.start()
      latest().serverOpen()
      latest().helloOk()
      await h.settle()
      latest().batch(task('lost'))
      latest().serverClose(1006)
      await h.finishLoad()
      expect(h.applied).toEqual([])
      expect(h.session.phase).toBe('closed')
    })

    it('backs off longer after the server says it has too many connections', async () => {
      const h = harness()
      h.connection.start()
      latest().serverClose(1013)
      await vi.advanceTimersByTimeAsync(15_999)
      expect(FakeSocket.all).toHaveLength(1)
      await vi.advanceTimersByTimeAsync(1)
      expect(FakeSocket.all).toHaveLength(2)
    })
  })
})
