import { test, expect } from '@playwright/test'
import { NOW, mockKanchi, mockSocket, queue, queues, taskEvent, worker } from './support/kanchi'

// The Workers page: one sentence first, red only for what needs a person, and a worker's
// details beside the list.

const minutesAgo = (minutes: number) => new Date(Date.parse(NOW) - minutes * 60_000).toISOString()

test('calm: every worker online is one sentence, and a worker opens beside the list', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await mockKanchi(page, baseURL!, {
    '/api/workers': [
      worker('billing-worker-7c9f-2xkqp@pod', { queues: ['billing', 'mailer'], processed_tasks: 18_204, tasks_per_minute: 42.4, active_tasks: 3, loadavg: [1.2, 0.9, 0.7] }),
      worker('celery@reports-1', { queues: ['reports'], sw_ver: '5.3.6' }),
      worker('celery@reports-2', { queues: ['reports'] }),
    ],
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workers`)

  const headline = page.getByTestId('workers-headline')
  await expect(headline).toHaveAttribute('data-kind', 'calm')
  await expect(headline).toHaveText('All 3 workers are online.')
  await expect(headline.locator('.text-danger')).toHaveCount(0)

  const list = page.getByTestId('workers-list')
  await expect(list.getByRole('row')).toHaveCount(4)
  // The version is said only where a worker runs another one than most.
  await expect(list.locator('[data-worker="celery@reports-1"]')).toContainText('Celery 5.3.6')
  await expect(list.locator('[data-worker="celery@reports-2"]')).not.toContainText('Celery')

  await list.locator('[data-worker="billing-worker-7c9f-2xkqp@pod"]').click()
  await expect(page).toHaveURL(/worker=billing-worker-7c9f-2xkqp(@|%40)pod/)
  const panel = page.getByTestId('worker-panel')
  await expect(panel.getByRole('heading', { name: 'billing-worker-7c9f-2xkqp@pod' })).toBeVisible()
  await expect(panel).toContainText('18,204')
  await expect(panel).toContainText('42')
  await expect(panel).toContainText('1.20')
  await expect(panel).toContainText('Celery 5.4.0')
  await expect(panel.getByTestId('worker-queues')).toContainText('billing')
  await expect(panel.getByTestId('worker-queues')).toContainText('mailer')

  await page.keyboard.press('Escape')
  await expect(panel).toHaveCount(0)
})

test('a pod replaced on a deploy is not red: its queues have another consumer', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/workers': [
      worker('media-worker-6f4d8b-p2k9s@pod', { queues: ['media', 'search'] }),
      worker('media-worker-6f4d8b-w8j3n@pod', { status: 'offline', queues: ['media', 'search'], offline_since: minutesAgo(4), offline_reason: 'shut_down', timestamp: minutesAgo(4) }),
    ],
    '/api/queues': queues([queue('media', 40), queue('search', 0)]),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workers`)

  const headline = page.getByTestId('workers-headline')
  await expect(headline).toHaveAttribute('data-kind', 'calm')
  await expect(headline).toHaveText('The only worker is online. One went offline in the last hour without leaving a run behind.')

  await page.getByRole('group', { name: 'Show' }).getByRole('button', { name: /Offline/ }).click()
  const row = page.getByTestId('workers-list').locator('[data-worker="media-worker-6f4d8b-w8j3n@pod"]')
  await expect(row).toContainText(/Shut down at/)
  await expect(row.locator('.text-danger')).toHaveCount(0)
})

test('runs a worker left orphaned come first, with the way to them', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/workers': [
      worker('celery@default-1'),
      worker('sync-worker-58d7c4-k8p3v@pod', { status: 'offline', queues: ['sync'], processed_tasks: 912, offline_since: minutesAgo(3), offline_reason: 'silent', timestamp: minutesAgo(4) }),
    ],
    '/api/tasks/orphaned': [
      taskEvent('orphan-1', { task_name: 'sync.push_order_updates', hostname: 'sync-worker-58d7c4-k8p3v@pod', event_type: 'task-started' }),
    ],
    '/api/queues': queues([queue('sync', 12, { consumers: 0 })]),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workers`)

  const headline = page.getByTestId('workers-headline')
  await expect(headline).toHaveAttribute('data-kind', 'orphaned')
  await expect(headline).toContainText(/sync-worker-58d7c4-k8p3v@pod went silent at .+ while running a task, so Kanchi marked that run orphaned\./)
  await expect(headline.getByRole('link', { name: 'Show the run' })).toHaveAttribute('href', /\/tasks\/orphan-1$/)

  await page.getByRole('group', { name: 'Show' }).getByRole('button', { name: /Offline/ }).click()
  const row = page.getByTestId('workers-list').locator('[data-worker="sync-worker-58d7c4-k8p3v@pod"]')
  await expect(row).toContainText('1 run')
  await row.click()
  const panel = page.getByTestId('worker-panel')
  await expect(panel.getByTestId('worker-callouts')).toContainText('It had not finished push_order_updates when it went silent.')
  await expect(panel).toContainText('912')
})

test('a queue left with waiting messages and no online consumer is red; an empty one is not', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, {
    '/api/workers': [
      worker('celery@default-1'),
      worker('sync-worker-58d7c4-k8p3v@pod', { status: 'offline', queues: ['sync', 'billing'], offline_since: minutesAgo(6), offline_reason: 'silent', timestamp: minutesAgo(7) }),
    ],
    '/api/queues': queues([queue('sync', 186, { consumers: 0 }), queue('billing', 0, { consumers: 0 })]),
  })
  await mockSocket(page)
  await page.clock.install()
  await page.goto(`${baseURL}/workers`)

  const headline = page.getByTestId('workers-headline')
  await expect(headline).toHaveAttribute('data-kind', 'stranded')
  await expect(headline).toContainText(/^186 waiting and no online worker takes from sync\. sync-worker-58d7c4-k8p3v@pod took from it until (\d+ \w+ )?\d\d:\d\d\./)
  await headline.getByRole('button', { name: 'Show sync-worker-58d7c4-k8p3v@pod' }).click()
  const panel = page.getByTestId('worker-panel')
  await expect(panel.getByTestId('worker-queues')).toContainText('No consumer online')
  // One line for the queues it left, not one per queue; an empty one is not among them.
  await expect(panel.getByTestId('worker-callouts')).toHaveText('No online worker takes from sync now; 186 messages wait in it.')

  // A worker on those queues comes up: the next fetch makes it calm again.
  api.set('/api/workers', [
    worker('celery@default-1'),
    worker('sync-worker-58d7c4-zt6mw@pod', { queues: ['sync', 'billing'] }),
    worker('sync-worker-58d7c4-k8p3v@pod', { status: 'offline', queues: ['sync', 'billing'], offline_since: minutesAgo(6), offline_reason: 'silent', timestamp: minutesAgo(7) }),
  ])
  api.set('/api/queues', queues([queue('sync', 186), queue('billing', 0)]))
  await page.clock.runFor(11_000)
  await expect(headline).toHaveAttribute('data-kind', 'calm')
  await expect(headline).toContainText('Both workers are online. One went offline in the last hour without leaving a run behind.')
})

test('no worker online is said, and nothing heard yet is not red', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, {
    '/api/workers': [worker('celery@a', { status: 'offline', offline_since: minutesAgo(2), offline_reason: 'shut_down' })],
  })
  await mockSocket(page)
  await page.clock.install()
  await page.goto(`${baseURL}/workers`)
  const headline = page.getByTestId('workers-headline')
  await expect(headline).toHaveAttribute('data-kind', 'none-online')
  await expect(headline).toHaveText('No worker is online, so nothing is taking tasks. Kanchi sees a worker once it sends a heartbeat.')

  api.set('/api/workers', [])
  await page.clock.runFor(11_000)
  await expect(headline).toHaveAttribute('data-kind', 'empty')
  await expect(headline).toContainText('Kanchi has not heard from a worker yet')
})

test('a late heartbeat is said, not coloured', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/workers': [
      worker('celery@a'),
      worker('search-worker-74c6d9-h5v2k@pod', { heartbeat_late: true, timestamp: new Date(Date.now() - 18_000).toISOString() }),
    ],
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workers`)
  const headline = page.getByTestId('workers-headline')
  await expect(headline).toHaveAttribute('data-kind', 'late')
  await expect(headline).toHaveText('Both workers are online; search-worker-74c6d9-h5v2k@pod is late with its heartbeat.')
  await expect(headline.locator('.text-danger')).toHaveCount(0)
  await expect(page.getByTestId('workers-list').locator('[data-worker="search-worker-74c6d9-h5v2k@pod"]')).toContainText('heartbeat late')
})

test('the sidebar leads to the page', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await mockKanchi(page, baseURL!, { '/api/workers': [worker('celery@a')] })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await page.getByRole('navigation').getByRole('link', { name: 'Workers' }).click()
  await expect(page).toHaveURL(/\/workers$/)
  await expect(page.getByTestId('workers-headline')).toContainText('The only worker is online')
})
