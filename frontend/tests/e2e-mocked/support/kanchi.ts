import type { Page, Route, WebSocketRoute } from '@playwright/test'

/**
 * A fake Kanchi backend for the mocked browser tests: every /api route the
 * dashboard reads answers with an empty install by default, and `/ws` is a
 * scripted WebSocket the test drives.
 */

type Json = unknown
type Handler = Json | ((route: Route) => Promise<void> | void)

export interface KanchiMock {
  /** Replace the answer for one path (exact pathname, e.g. '/api/workers'). */
  set: (path: string, handler: Handler) => void
  /** Number of requests seen for a pathname. */
  count: (path: string) => number
}

export const NOW = '2026-12-01T11:42:10Z'

export function emptyPage(limit = 10) {
  return { data: [], pagination: { page: 0, limit, total: 0, total_pages: 0, has_next: false, has_prev: false } }
}

export function healthy(overrides: Record<string, Json> = {}) {
  return {
    status: 'healthy',
    monitor_running: true,
    broker_connected: true,
    last_event_at: NOW,
    workers_online: 1,
    ...overrides,
  }
}

export function taskEvent(taskId: string, overrides: Record<string, Json> = {}) {
  return {
    id: Math.floor(Math.random() * 1e6),
    task_id: taskId,
    task_name: 'billing.invoices.capture_payment',
    event_type: 'task-succeeded',
    timestamp: NOW,
    hostname: 'celery@worker-1',
    routing_key: 'default',
    args: [],
    kwargs: {},
    retries: 0,
    runtime: 1.2,
    ...overrides,
  }
}

export function worker(hostname: string, overrides: Record<string, Json> = {}) {
  return {
    hostname,
    status: 'online',
    timestamp: NOW,
    active_tasks: 0,
    processed_tasks: 10,
    sw_ident: 'py-celery',
    sw_ver: '5.4.0',
    sw_sys: 'Linux',
    loadavg: [0.1, 0.2, 0.3],
    freq: 2,
    queues: ['default'],
    tasks_per_minute: 0,
    online_since: null,
    offline_since: null,
    offline_reason: null,
    heartbeat_interval_seconds: 2,
    late_after_seconds: 15,
    offline_after_seconds: 30,
    heartbeat_late: overrides.status === 'offline' ? null : false,
    ...overrides,
  }
}

/** One row of GET /api/queues. `waiting` with no consumer is the server's "bad" verdict. */
export function queue(name: string, depth: number, overrides: Record<string, Json> = {}) {
  const consumers = (overrides.consumers as number | undefined) ?? 1
  const bad = depth > 0 && consumers === 0
  return {
    name,
    sources: ['worker'],
    depth,
    consumers,
    consumers_from: 'workers',
    workers: [],
    by_priority: {},
    measured_at: NOW,
    attention: bad
      ? { level: 'bad', label: 'No consumers', detail: `${depth} waiting, no worker consumes this queue.`, needs_attention: true }
      : { level: depth ? 'ok' : 'quiet', label: depth ? 'Waiting' : 'Empty', detail: '', needs_attention: false },
    ...overrides,
  }
}

export function broker(overrides: Record<string, Json> = {}) {
  return {
    role: 'leader',
    transport: 'redis',
    available: true,
    reason: null,
    polled_at: NOW,
    poll_interval_seconds: 10,
    unacked_total: 0,
    depth_meaning: 'The messages on Redis that no worker has taken yet, across every priority.',
    ...overrides,
  }
}

/** GET /api/queues/{name}: a row of the list with its depth history and task names. */
export function queueDetail(row: Record<string, Json>, depths: Array<number | null> = [], taskNames: string[] = []) {
  const end = Date.parse(NOW)
  return {
    ...row,
    history: depths.map((depth, i) => ({ at: new Date(end - (depths.length - 1 - i) * 10_000).toISOString(), depth, unacked: 0, consumers: 0 })),
    task_names: taskNames.map(name => ({ name, count: 3, last_seen: NOW })),
    broker: broker(),
  }
}

export function queues(rows: Json[] = []) {
  return {
    broker: broker(),
    queues: rows,
    untracked_queues: 0,
  }
}

interface SeriesOptions {
  values?: Array<number | null>
  total?: number | null
  history_days?: number
  band?: Array<{ low: number, high: number, median: number } | null> | null
  usual?: { low: number, high: number, median: number } | null
}

/**
 * GET /api/tasks/overview for the 24h range (72 buckets of 20 minutes ending at NOW): nothing
 * ran unless overridden. `band(low, high)` gives every bucket the same usual range. The 30d
 * range has 30 day buckets, the last one NOW's date.
 */
export function overview(overrides: {
  succeeded?: number[]
  failed?: SeriesOptions
  processed?: SeriesOptions
  runtime_p95?: SeriesOptions
  tasks?: Json[]
  tasks_total?: number
  range?: string
} = {}) {
  const days = overrides.range === '30d'
  const n = days ? 30 : 72
  const series = (options: SeriesOptions = {}) => ({
    values: options.values ?? Array(n).fill(0),
    total: options.total ?? 0,
    history_days: options.history_days ?? 0,
    band: options.band ?? null,
    usual: options.usual ?? null,
  })
  return {
    range: overrides.range ?? '24h',
    start: days
      ? new Date(Date.parse(NOW.slice(0, 10)) - 29 * 86_400_000).toISOString()
      : new Date(Date.parse(NOW) - 71 * 20 * 60_000).toISOString(),
    end: NOW,
    bucket_minutes: days ? 1440 : 20,
    timezone: 'UTC',
    bucket_dates: days
      ? Array.from({ length: n }, (_, i) => new Date(Date.parse(NOW.slice(0, 10)) - (29 - i) * 86_400_000).toISOString().slice(0, 10))
      : null,
    min_history_days: 3,
    succeeded: overrides.succeeded ?? Array(n).fill(0),
    failed: series(overrides.failed),
    processed: series(overrides.processed),
    runtime_p95: series({ values: Array(n).fill(null), total: null, ...overrides.runtime_p95 }),
    tasks: overrides.tasks ?? [],
    tasks_total: overrides.tasks_total ?? overrides.tasks?.length ?? 0,
  }
}

export function band(low: number, high: number, median = (low + high) / 2) {
  return Array(72).fill({ low, high, median })
}

/** One row of the overview's failing tasks. */
export function failingTask(name: string, overrides: Record<string, Json> = {}) {
  return {
    task_name: name,
    kind: 'failed',
    count: 1,
    unresolved: 1,
    record: null,
    first_at: NOW,
    last_at: NOW,
    latest_task_id: `${name}-latest`,
    exception: 'ValueError(\'boom\')',
    buckets: Array(72).fill(0),
    unusual_since: null,
    count_since: null,
    ...overrides,
  }
}

export async function mockKanchi(page: Page, baseURL: string, overrides: Record<string, Handler> = {}): Promise<KanchiMock> {
  const handlers = new Map<string, Handler>(Object.entries({
    '/api/auth/config': { auth_enabled: false, basic_enabled: false, oauth_providers: [], allowed_email_patterns: [] },
    '/api/sessions/init': { session_id: 'session-1', active_environment_id: null, preferences: {}, created_at: NOW, last_active: NOW },
    '/api/sessions/me': { session_id: 'session-1', active_environment_id: null, preferences: {}, created_at: NOW, last_active: NOW },
    '/api/environments': [],
    '/api/config': {},
    '/api/config/settings': [],
    '/api/events/recent': emptyPage(),
    '/api/tasks/failed/recent': [],
    '/api/tasks/orphaned': [],
    '/api/tasks/overview': overview(),
    '/api/workers': [],
    '/api/queues': queues(),
    '/api/task-actions/config': { max_selection_size: 100 },
    '/api/task-actions': { data: [], max_selection_size: 100 },
    '/api/health': healthy({ last_event_at: null, workers_online: 0 }),
    '/api/logs/frontend': {},
    '/api/action-configs': [],
    ...overrides,
  }))
  const counts = new Map<string, number>()

  await page.route(`${baseURL}/api/**`, async (route) => {
    const path = new URL(route.request().url()).pathname
    counts.set(path, (counts.get(path) ?? 0) + 1)
    const handler = handlers.get(path)
    if (typeof handler === 'function') {
      await (handler as (route: Route) => Promise<void> | void)(route)
      return
    }
    await route.fulfill({ json: handler ?? {} })
  })

  return {
    set: (path, handler) => { handlers.set(path, handler) },
    count: path => counts.get(path) ?? 0,
  }
}

export interface SocketMock {
  /** Resolves once the page has opened `count` sockets in total (default 1). */
  connected: (count?: number) => Promise<WebSocketRoute>
  /** Resolves once socket number `count` (default 1) has finished the hello exchange. */
  negotiated: (count?: number) => Promise<void>
  /** Sockets opened so far. */
  opened: () => number
  /**
   * Send event messages to every open socket: one batch frame on protocol 2,
   * one frame each on protocol 1. Held until the socket's hello is answered,
   * as a real server's queue would.
   */
  send: (...messages: Json[]) => void
  /** Close every open socket (the server going away). */
  closeAll: (code?: number) => Promise<void>
  /** When false, new sockets are refused (closed right away). */
  accept: (value: boolean) => void
  /** Connection attempts, accepted or refused. */
  attempts: () => number
  /** Messages the page sent. */
  received: Json[]
}

interface FakeConnection {
  ws: WebSocketRoute
  /** null until the page's hello has been answered. */
  protocol: 1 | 2 | null
  held: Json[]
}

/**
 * Script /ws. With `protocol: 2` (the default) it answers hello with hello_ok
 * and set_environment with environment_set, and frames messages in batches,
 * like the backend (docs/websocket-protocol.md). With `protocol: 1` it answers
 * hello with an error, as a server that does not speak version 2 would.
 */
export async function mockSocket(page: Page, { accept = true, protocol = 2 as 1 | 2 } = {}): Promise<SocketMock> {
  let accepting = accept
  const open = new Set<FakeConnection>()
  const received: Json[] = []
  const all: FakeConnection[] = []
  let attempts = 0
  let waiters: Array<() => void> = []
  const wake = () => {
    const pending = waiters
    waiters = []
    pending.forEach(check => check())
  }

  const deliver = (connection: FakeConnection, messages: Json[]) => {
    if (!messages.length) return
    if (connection.protocol === 2) {
      connection.ws.send(JSON.stringify({ type: 'batch', messages }))
    } else {
      for (const message of messages) connection.ws.send(JSON.stringify(message))
    }
  }

  await page.routeWebSocket(/\/ws(\?.*)?$/, (ws) => {
    attempts++
    if (!accepting) {
      void ws.close({ code: 1006 })
      return
    }
    const connection: FakeConnection = { ws, protocol: null, held: [] }
    open.add(connection)
    ws.onMessage((raw) => {
      let message: Json
      try {
        message = JSON.parse(String(raw))
      } catch {
        message = raw
      }
      received.push(message)
      const type = (message as { type?: unknown } | null)?.type
      if (type === 'hello' && connection.protocol === null) {
        if (protocol === 2) {
          const environment = (message as { environment?: Json }).environment ?? null
          ws.send(JSON.stringify({ type: 'hello_ok', protocol: 2, environment, batch_interval_ms: 100, heartbeat_interval_ms: 15000 }))
        } else {
          ws.send(JSON.stringify({ type: 'error', error: 'unsupported_protocol', detail: 'hello.protocol must be an integer of at least 2', supported_protocols: [1] }))
        }
        connection.protocol = protocol
        const held = connection.held
        connection.held = []
        deliver(connection, held)
        wake()
      } else if (type === 'set_environment' && connection.protocol === 2) {
        deliver(connection, [{ type: 'environment_set', environment: (message as { environment?: Json }).environment ?? null }])
      }
    })
    ws.onClose(() => {
      open.delete(connection)
    })
    ws.send(JSON.stringify({ status: 'connected', timestamp: NOW, message: 'Connected to Celery Event Monitor', total_connections: 1 }))
    all.push(connection)
    wake()
  })

  return {
    connected: (count = 1) => new Promise((resolve) => {
      const check = () => {
        if (all.length >= count) resolve(all[count - 1]!.ws)
        else waiters.push(check)
      }
      check()
    }),
    negotiated: (count = 1) => new Promise((resolve) => {
      const check = () => {
        if (all.length >= count && all[count - 1]!.protocol !== null) resolve()
        else waiters.push(check)
      }
      check()
    }),
    opened: () => all.length,
    attempts: () => attempts,
    send: (...messages) => {
      for (const connection of open) {
        if (connection.protocol === null) connection.held.push(...messages)
        else deliver(connection, messages)
      }
    },
    closeAll: async (code = 1012) => {
      await Promise.all([...open].map(connection => connection.ws.close({ code })))
      open.clear()
    },
    accept: (value) => { accepting = value },
    received,
  }
}

/** Dark theme, as the screenshots in the audit were taken. */
export async function useDarkTheme(page: Page) {
  await page.addInitScript(() => {
    try {
      localStorage.setItem('kanchi-theme', 'dark')
    } catch {
      // ignore
    }
  })
}
