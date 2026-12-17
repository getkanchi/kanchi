/**
 * Helpers for the full-stack specs: sign in through the local OAuth fixture,
 * submit tasks to the sandbox's Celery worker (scripts/local/tasks.py) and
 * read the real API as the signed-in page does.
 */
import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'
import { expect, type Page, type WebSocket } from '@playwright/test'

const ROOT = resolve(process.cwd(), '..')

/** Sign in with the OAuth fixture and land on the dashboard. */
export async function signIn(page: Page) {
  await page.goto('/ui/login')
  const opened = page.waitForEvent('popup')
  await page.getByRole('button', { name: 'Continue with Google' }).click()
  const provider = await opened
  await provider.getByRole('link', { name: 'Sign in', exact: true }).click()
  await expect(page).toHaveURL(/\/ui\/(\?.*)?$/)
  await expect.poll(() => page.evaluate(() => Boolean(localStorage.getItem('kanchi_access_token')))).toBe(true)
}

/** Open the task list from the navigation, without a page load. */
export async function openTaskList(page: Page) {
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Tasks' }).click()
  await expect(page).toHaveURL(/\/ui\/runs(\?.*)?$/)
  await expect(page.getByTestId('task-table')).toBeVisible()
}

/**
 * Collect the frames the page receives on Kanchi's WebSocket. `negotiated()`
 * resolves once a socket has received hello_ok (protocol 2 is live).
 */
export function watchLiveSocket(page: Page) {
  const frames: string[] = []
  const sockets: WebSocket[] = []
  page.on('websocket', (socket) => {
    if (!/\/ws(\?.*)?$/.test(socket.url())) return
    sockets.push(socket)
    socket.on('framereceived', frame => frames.push(String(frame.payload)))
  })
  return {
    frames,
    sockets,
    negotiated: (count = 1) => expect.poll(
      () => frames.filter(frame => frame.includes('"type":"hello_ok"')).length,
      { timeout: 20_000 },
    ).toBeGreaterThanOrEqual(count),
  }
}

/**
 * Send a task through the sandbox's sample task module and return its id.
 * `call` is a Python expression on the `tasks` module, e.g. `add.delay(2, 3)`.
 */
export function submitTask(call: string): string {
  const redisPort = process.env.KANCHI_LOCAL_REDIS_PORT || '16389'
  return execFileSync(resolve(ROOT, '.local/venv/bin/python'), ['-c', `import tasks; print(tasks.${call}.id)`], {
    cwd: resolve(ROOT, 'scripts/local'),
    env: { ...process.env, CELERY_BROKER_URL: `redis://127.0.0.1:${redisPort}/0` },
    encoding: 'utf8',
  }).trim()
}

/** GET a path of the real API with the page's session. */
export async function apiGet<T = unknown>(page: Page, path: string): Promise<T> {
  return page.evaluate(async (url) => {
    const response = await fetch(url, {
      headers: {
        'Authorization': `Bearer ${localStorage.getItem('kanchi_access_token')}`,
        'X-Session-ID': localStorage.getItem('kanchi_session_id') || '',
      },
    })
    return response.json()
  }, path)
}

/** Wait until the backend has stored an event of one of `eventTypes` for the task. */
export async function waitForTaskEvent(page: Page, taskId: string, eventTypes: string[]) {
  await expect.poll(async () => {
    const events = await apiGet<Array<{ event_type: string }>>(page, `/api/events/${taskId}`)
    return Array.isArray(events) && events.some(event => eventTypes.includes(event.event_type))
  }, { timeout: 30_000 }).toBe(true)
}

/** Remove every message from a queue on the sandbox's Redis; returns how many there were. */
export function purgeQueue(name: string): number {
  const redisPort = process.env.KANCHI_LOCAL_REDIS_PORT || '16389'
  const code = [
    'import tasks',
    'with tasks.app.connection_for_write() as connection:',
    `    print(connection.default_channel.queue_purge(${JSON.stringify(name)}))`,
  ].join('\n')
  return Number(execFileSync(resolve(ROOT, '.local/venv/bin/python'), ['-c', code], {
    cwd: resolve(ROOT, 'scripts/local'),
    env: { ...process.env, CELERY_BROKER_URL: `redis://127.0.0.1:${redisPort}/0` },
    encoding: 'utf8',
  }).trim())
}
