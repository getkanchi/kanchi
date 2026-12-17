import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, taskEvent, worker } from './support/kanchi'

// Workers reach the dashboard through its opening sentence: calm says they are all online, and
// an offline worker is named.

const oneRun = {
  data: [taskEvent('r-1', { task_name: 'jobs.a' })],
  pagination: { page: 0, limit: 8, total: 1, total_pages: 1, has_next: false, has_prev: false },
}

test('a worker that goes offline is named without a reload', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/workers': [worker('celery@a')], '/api/events/recent': oneRun })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await socket.connected()
  const headline = page.getByTestId('dashboard-headline')
  await expect(headline).toContainText('The only worker is online.')

  socket.send({ event_type: 'worker-offline', hostname: 'celery@a', timestamp: new Date().toISOString() })
  await expect(headline.getByRole('heading', { name: 'celery@a is offline' })).toBeVisible()

  socket.send({ event_type: 'worker-online', hostname: 'celery@b', timestamp: new Date().toISOString() })
  await expect(headline.getByRole('heading', { name: 'celery@a is offline' })).toBeVisible()

  socket.send({ event_type: 'worker-online', hostname: 'celery@a', timestamp: new Date().toISOString() })
  await expect(headline).toContainText('Both workers are online.')
})

test('workers are refreshed by polling even while the socket is connected', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, { '/api/workers': [worker('celery@a')], '/api/events/recent': oneRun })
  const socket = await mockSocket(page)
  await page.clock.install()
  await page.goto(`${baseURL}/`)
  await socket.connected()
  const headline = page.getByTestId('dashboard-headline')
  await expect(headline).toContainText('The only worker is online.')
  api.set('/api/workers', [worker('celery@a', { status: 'offline' })])
  await page.clock.runFor(31_000)
  await expect(headline.getByRole('heading', { name: 'celery@a is offline' })).toBeVisible()
})
