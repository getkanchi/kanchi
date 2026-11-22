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
    '/api/workers': [],
    '/api/task-actions/config': { max_selection_size: 100 },
    '/api/task-actions': { data: [], max_selection_size: 100 },
    '/api/health': healthy({ last_event_at: null, workers_online: 0 }),
    '/api/logs/frontend': {},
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
  /** Sockets opened so far. */
  opened: () => number
  /** Send a message to every open socket. */
  send: (message: Json) => void
  /** Close every open socket (the server going away). */
  closeAll: (code?: number) => Promise<void>
  /** When false, new sockets are refused (closed right away). */
  accept: (value: boolean) => void
  /** Connection attempts, accepted or refused. */
  attempts: () => number
  /** Messages the page sent. */
  received: Json[]
}

export async function mockSocket(page: Page, { accept = true } = {}): Promise<SocketMock> {
  let accepting = accept
  const open = new Set<WebSocketRoute>()
  const received: Json[] = []
  const all: WebSocketRoute[] = []
  let attempts = 0
  let waiters: Array<() => void> = []

  await page.routeWebSocket(/\/ws(\?.*)?$/, (ws) => {
    attempts++
    if (!accepting) {
      void ws.close({ code: 1006 })
      return
    }
    open.add(ws)
    ws.onMessage((message) => {
      try {
        received.push(JSON.parse(String(message)))
      } catch {
        received.push(message)
      }
    })
    ws.onClose(() => {
      open.delete(ws)
    })
    ws.send(JSON.stringify({ type: 'connection', status: 'connected', timestamp: NOW, message: 'Connected', total_connections: 1 }))
    all.push(ws)
    const pending = waiters
    waiters = []
    pending.forEach(check => check())
  })

  return {
    connected: (count = 1) => new Promise((resolve) => {
      const check = () => {
        if (all.length >= count) resolve(all[count - 1]!)
        else waiters.push(check)
      }
      check()
    }),
    opened: () => all.length,
    attempts: () => attempts,
    send: (message) => {
      for (const ws of open) ws.send(JSON.stringify(message))
    },
    closeAll: async (code = 1012) => {
      await Promise.all([...open].map(ws => ws.close({ code })))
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
