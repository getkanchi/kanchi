import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, taskEvent, worker } from './support/kanchi'

// Workers reach the dashboard through its opening sentence: calm says they are online, and a
// worker's going is red only when it needs a person (no worker online here).

const oneRun = {
  data: [taskEvent('r-1', { task_name: 'jobs.a' })],
  pagination: { page: 0, limit: 8, total: 1, total_pages: 1, has_next: false, has_prev: false },
}

test('a worker that goes offline is named without a reload', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, { '/api/workers': [worker('celery@a')], '/api/events/recent': oneRun })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await socket.connected()
  const headline = page.getByTestId('dashboard-headline')
  await expect(headline).toContainText('The only worker is online.')

  api.set('/api/workers', [worker('celery@a', { status: 'offline' })])
  socket.send({ event_type: 'worker-offline', hostname: 'celery@a', timestamp: new Date().toISOString() })
  await expect(headline.getByRole('heading', { name: 'No worker is online' })).toBeVisible()

  // A replacement comes up: celery@a's going left nothing to look at.
  api.set('/api/workers', [worker('celery@a', { status: 'offline' }), worker('celery@b')])
  socket.send({ event_type: 'worker-online', hostname: 'celery@b', timestamp: new Date().toISOString() })
  await expect(headline).toContainText('The only worker is online. One went offline in the last hour without leaving a run behind.')

  api.set('/api/workers', [worker('celery@a'), worker('celery@b')])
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
  await expect(headline.getByRole('heading', { name: 'No worker is online' })).toBeVisible()
})
