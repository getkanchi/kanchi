import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, worker } from './support/kanchi'

test('a worker that goes offline is shown offline without a reload', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/workers': [worker('celery@a')] })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await socket.connected()
  await expect(page.getByText('All 1 worker operational')).toBeVisible()

  socket.send({ event_type: 'worker-offline', hostname: 'celery@a', timestamp: new Date().toISOString() })
  await expect(page.getByText('No workers online - system down')).toBeVisible()

  socket.send({ event_type: 'worker-online', hostname: 'celery@b', timestamp: new Date().toISOString() })
  await expect(page.getByText('System operational - 1 worker active')).toBeVisible()
})

test('worker cards show only what the backend reports', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/workers': [worker('celery@a', { sw_ident: null, sw_sys: null, active_tasks: 3, processed_tasks: 42 })],
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await page.getByText('All 1 worker operational').click()
  const card = page.getByRole('button', { name: /celery@a/ })
  await expect(card).toContainText('42')
  await expect(card).not.toContainText('/min')
  await card.click()
  await expect(page.getByText('Version')).toBeVisible()
  await expect(page.getByText('N/A')).toHaveCount(0)
  await expect(page.getByText('Queue Depth')).toHaveCount(0)
  await expect(page.getByText('Software')).toHaveCount(0)
})

test('workers are refreshed by polling even while the socket is connected', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, { '/api/workers': [worker('celery@a')] })
  const socket = await mockSocket(page)
  await page.clock.install()
  await page.goto(`${baseURL}/`)
  await socket.connected()
  await expect(page.getByText('All 1 worker operational')).toBeVisible()
  api.set('/api/workers', [worker('celery@a', { status: 'offline' })])
  await page.clock.runFor(31_000)
  await expect(page.getByText('No workers online - system down')).toBeVisible()
})
