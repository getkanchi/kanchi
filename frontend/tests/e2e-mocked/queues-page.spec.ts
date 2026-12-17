import { test, expect } from '@playwright/test'
import { NOW, mockKanchi, mockSocket, queue, queueDetail, queues, worker } from './support/kanchi'

// The Queues page: one sentence first, red only for messages that wait with no online consumer,
// the sidebar counting only those, and a queue's depth and consumers beside the list.

const minutesAgo = (minutes: number) => new Date(Date.parse(NOW) - minutes * 60_000).toISOString()
const goneSync = worker('sync-worker-58d7c4-k8p3v@pod', { status: 'offline', queues: ['sync', 'reports'], offline_reason: 'silent', offline_since: minutesAgo(6), timestamp: minutesAgo(7) })

test('a queue with messages and no consumer is red, counted in the sidebar, and opens with who took from it', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const sync = queue('sync', 186, { consumers: 0, oldest_age_seconds: 420 })
  await mockKanchi(page, baseURL!, {
    '/api/queues': queues([queue('media', 40, { depth_change: 40, consumers: 2, workers: ['media-1', 'media-2'] }), queue('reports', 0, { consumers: 0 }), sync]),
    '/api/queues/sync': queueDetail(sync, [0, 20, 60, 120, 186], ['sync.tasks.push_order_updates']),
    '/api/workers': [worker('media-worker-6f4d8b-x7q2m@pod', { queues: ['media', 'search'] }), goneSync],
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/queues`)

  const headline = page.getByTestId('queues-headline')
  await expect(headline).toHaveAttribute('data-kind', 'stranded')
  await expect(headline).toHaveText(/^sync has no consumer\.\s+Open sync$/)
  // An empty queue without a consumer is not red, nor is a growing one.
  await expect(page.getByTestId('queues-count')).toHaveText(/^1/)

  const list = page.getByTestId('queues-list')
  await expect(list.locator('tbody tr').first()).toHaveAttribute('data-queue', 'sync')
  await expect(list.locator('[data-queue="media"]')).toContainText('+40')
  await expect(list.locator('[data-queue="media"] .text-danger')).toHaveCount(0)
  await expect(page.getByTestId('queues-source')).toContainText('Redis')

  await headline.getByRole('button', { name: 'Open sync' }).click()
  await expect(page).toHaveURL(/queue=sync/)
  const panel = page.getByTestId('queue-panel')
  await expect(panel.getByRole('heading', { name: 'sync' })).toBeVisible()
  await expect(panel).toContainText('186 waiting, the oldest for 7 min')
  await expect(panel.getByTestId('queue-say').getByRole('link', { name: 'Show sync-worker-58d7c4-k8p3v@pod' }))
    .toHaveAttribute('href', /\/workers\?view=offline&worker=sync-worker-58d7c4-k8p3v(@|%40)pod/)
  await expect(panel.getByRole('img', { name: /Messages waiting in sync/ })).toBeVisible()
  await expect(panel.getByTestId('queue-task-names')).toContainText('push_order_updates')
  await expect(headline.getByRole('button', { name: 'Open sync' })).toHaveCount(0)

  await page.keyboard.press('Escape')
  await list.locator('[data-queue="media"]').focus()
  await page.keyboard.press('Escape')
})

test('calm says every queue with messages has a consumer, and a consumer coming back takes the red away', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const api = await mockKanchi(page, baseURL!, {
    '/api/queues': queues([queue('billing', 12, { consumers: 0 }), queue('default', 0)]),
    '/api/workers': [worker('celery@a')],
  })
  await mockSocket(page)
  await page.clock.install()
  await page.goto(`${baseURL}/queues`)
  const headline = page.getByTestId('queues-headline')
  await expect(headline).toHaveAttribute('data-kind', 'stranded')

  api.set('/api/queues', queues([queue('billing', 12, { consumers: 1 }), queue('default', 0)]))
  await page.clock.runFor(11_000)
  await expect(headline).toHaveAttribute('data-kind', 'calm')
  await expect(headline).toHaveText('Every queue with messages waiting has a consumer.')
  await expect(page.getByTestId('queues-count')).toHaveCount(0)
})

test('the list filters by name and a queue opens as a sheet on a phone', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const mailer = queue('mailer', 24)
  await mockKanchi(page, baseURL!, {
    '/api/queues': queues([mailer, queue('media', 0), queue('search', 0)]),
    '/api/queues/mailer': queueDetail(mailer, [24]),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/queues`)
  await page.getByPlaceholder('Filter by name').fill('me')
  const list = page.getByTestId('queues-list')
  await expect(list.locator('tbody tr[data-queue]')).toHaveCount(1)
  await list.locator('[data-queue="media"]').click()
  await expect(page.getByRole('dialog').getByRole('heading', { name: 'media' })).toBeVisible()

  await page.goto(`${baseURL}/queues?queue=mailer`)
  await expect(page.getByRole('dialog')).toContainText('Kanchi has read this queue once since it started')
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  expect(overflow).toBeLessThanOrEqual(0)
})

test('a worker\'s queue opens on the Queues page', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await mockKanchi(page, baseURL!, {
    '/api/queues': queues([queue('billing', 3)]),
    '/api/workers': [worker('celery@a', { queues: ['billing'] })],
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workers?worker=celery%40a`)
  await page.getByTestId('worker-queues').getByRole('link', { name: 'billing' }).click()
  await expect(page).toHaveURL(/\/queues\?queue=billing/)
  await expect(page.getByTestId('queue-panel').getByRole('heading', { name: 'billing' })).toBeVisible()
})
