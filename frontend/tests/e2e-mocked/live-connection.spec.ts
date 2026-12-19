import { test, expect } from '@playwright/test'
import { NOW, mockKanchi, mockSocket, taskEvent } from './support/kanchi'

const page1 = (ids: string[]) => ({
  data: ids.map(id => taskEvent(id, { task_name: `jobs.${id}` })),
  pagination: { page: 0, limit: 10, total: ids.length, total_pages: 1, has_next: false, has_prev: false },
})

test('after the socket drops it reconnects, refetches the gap and delivers each event once', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, { '/api/events/recent': page1(['first']) })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected(1)
  await expect(page.getByRole('cell', { name: 'jobs.first', exact: true })).toBeVisible()

  // The backend restarts; a task ran while the socket was down.
  api.set('/api/events/recent', page1(['during-gap', 'first']))
  await socket.closeAll(1012)
  await socket.connected(2)
  await expect(page.getByRole('cell', { name: 'jobs.during-gap', exact: true })).toBeVisible()

  // Exactly one socket is live: a new task shows up once.
  socket.send(taskEvent('after', { task_name: 'jobs.after', event_type: 'task-received' }))
  await expect(page.getByRole('cell', { name: 'jobs.after', exact: true })).toHaveCount(1)
  await page.waitForTimeout(1500)
  expect(socket.opened()).toBe(2)
  await expect(page.getByRole('cell', { name: 'jobs.after', exact: true })).toHaveCount(1)
})

test('a server without protocol 2 still gets live updates over protocol 1, filtered in the browser', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, {
    '/api/events/recent': page1(['first']),
    '/api/environments': [{ id: 'prod', name: 'Production', queue_patterns: ['prod-*'], worker_patterns: [], is_active: true, is_default: false, created_at: NOW, updated_at: NOW }],
  })
  const socket = await mockSocket(page, { protocol: 1 })
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated(1)
  await expect(page.getByRole('cell', { name: 'jobs.first', exact: true })).toBeVisible()
  // The active environment arrives on its own and reloads the table from REST, which
  // replaces rows that came live. Send only once that reload is over.
  await expect(page.getByRole('button', { name: 'Production' })).toBeVisible()
  await expect.poll(async () => {
    const before = api.count('/api/events/recent')
    await page.waitForTimeout(500)
    return api.count('/api/events/recent') === before
  }).toBe(true)

  socket.send(
    taskEvent('dev-task', { task_name: 'jobs.dev-task', routing_key: 'dev-q', event_type: 'task-received' }),
    taskEvent('prod-task', { task_name: 'jobs.prod-task', routing_key: 'prod-q', event_type: 'task-received' }),
  )
  await expect(page.getByRole('cell', { name: 'jobs.prod-task', exact: true })).toBeVisible()
  await expect(page.getByRole('cell', { name: 'jobs.dev-task', exact: true })).toHaveCount(0)
  expect(socket.received).toContainEqual(expect.objectContaining({ type: 'hello', protocol: 2 }))
  expect(socket.received).not.toContainEqual(expect.objectContaining({ type: 'set_mode' }))
})

test('it keeps retrying while the backend stays away and recovers when it returns', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!)
  const socket = await mockSocket(page, { accept: false })
  await page.clock.install()
  await page.goto(`${baseURL}/runs`)
  await expect(page.locator('main').first()).toBeVisible()
  await expect.poll(() => socket.attempts()).toBeGreaterThan(0)
  // Well past the old limit of five attempts in about 31 seconds.
  for (let i = 0; i < 20; i++) {
    await page.clock.runFor(15_000)
    await page.waitForTimeout(20)
  }
  expect(socket.attempts()).toBeGreaterThan(8)
  socket.accept(true)
  await page.clock.runFor(31_000)
  await socket.connected(1)
})
