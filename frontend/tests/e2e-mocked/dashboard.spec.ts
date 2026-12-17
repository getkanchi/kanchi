import { test, expect, type Route } from '@playwright/test'
import { band, failingTask, healthy, mockKanchi, mockSocket, NOW, overview, taskEvent, worker } from './support/kanchi'

// The dashboard: one opening sentence, the metric boxes over a chart with the usual range shaded,
// and the failing tasks. What counts as usual comes from GET /api/tasks/overview.

const oneRun = {
  data: [taskEvent('r-1', { task_name: 'jobs.a' })],
  pagination: { page: 0, limit: 8, total: 1, total_pages: 1, has_next: false, has_prev: false },
}

test('a calm day says so, with what proves it, and shades the usual range', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/health': healthy(),
    '/api/workers': [worker('celery@a'), worker('celery@b')],
    '/api/events/recent': oneRun,
    '/api/tasks/overview': overview({
      failed: { values: Array.from({ length: 72 }, (_, i) => (i === 70 ? 4 : 0)), total: 4, history_days: 7, band: band(0, 2), usual: { low: 3, high: 9, median: 5 } },
      processed: { total: 900, history_days: 7, band: band(10, 20), usual: { low: 800, high: 1000, median: 950 } },
      tasks: [failingTask('billing.capture', { count: 4, record: 6 })],
    }),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)

  const headline = page.getByTestId('dashboard-headline')
  await expect(headline.getByRole('heading', { name: 'Everything is running as usual' })).toBeVisible()
  await expect(headline).toContainText('Both workers are online.')
  await expect(page.getByTestId('overview-band')).toBeVisible()
  await expect(page.getByText('Shaded: where it was around this time of day on the last 7 days')).toBeVisible()

  const failures = page.getByTestId('failing-tasks')
  await expect(failures.getByRole('heading', { name: 'Failures' })).toBeVisible()
  const row = failures.getByTestId('failing-task')
  await expect(row).toHaveAttribute('data-state', 'quiet')
  await expect(row).toContainText('as usual')
  await expect(failures.getByRole('button', { name: /Rerun one/ })).toHaveCount(0)
  // No failure is named, so none is red and nothing is marked.
  await expect(page.getByTestId('overview-since')).toHaveCount(0)
  await expect(page.locator('rect[data-red]')).toHaveCount(0)
})

test('the most unusual failing task opens the page, and the others follow with their action', async ({ page, baseURL }) => {
  const preflights: unknown[] = []
  await mockKanchi(page, baseURL!, {
    '/api/health': healthy(),
    '/api/workers': [worker('celery@a')],
    '/api/events/recent': oneRun,
    '/api/tasks/overview': overview({
      // Three failures an hour before the named one began (grey), five since (red).
      failed: { values: Array.from({ length: 72 }, (_, i) => (i === 68 ? 3 : i === 71 ? 5 : 0)), total: 97, history_days: 7, band: band(0, 3), usual: { low: 32, high: 52, median: 45 } },
      tasks: [
        failingTask('billing.charge', { count: 55, record: 25, unusual_since: new Date(Date.parse(NOW) - 5 * 60_000).toISOString(), count_since: 37, latest_task_id: 'c-9', exception: 'GatewayTimeout()' }),
        failingTask('sync.push', { kind: 'orphaned', count: 3, exception: null, latest_task_id: 'o-1' }),
        failingTask('mailer.send', { count: 7, record: 9 }),
      ],
    }),
    '/api/task-actions/rerun/preflight': async (route: Route) => {
      preflights.push(route.request().postDataJSON())
      await route.fulfill({ json: { total: 1, ready_count: 1, unavailable_count: 0, replayable_count: 1, repairable_count: 0, blocked_count: 0, max_selection_size: 100, items: [] } })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)

  const headline = page.getByTestId('dashboard-headline')
  await expect(headline.getByRole('heading', { name: 'charge is failing' })).toBeVisible()
  await expect(headline).toContainText('GatewayTimeout')
  await expect(headline).not.toContainText('GatewayTimeout()')
  await expect(headline).toContainText(/37 failures since (\d+ \w+ )?\d\d:\d\dView failures/)
  await expect(headline.getByRole('link', { name: 'View failures' })).toHaveAttribute('href', /\/runs\?.*task=c-9/)

  // Above its record: the Failed box is red and says where it usually is.
  await expect(page.getByRole('button', { name: /Failed\s*97/ })).toContainText('from 45')
  // The chart opens on Processed. Failures are red from when the named one began, where a
  // dotted line and its time (here its date: NOW is not today) mark it, and grey before.
  const metrics = page.getByRole('group', { name: 'Metric' })
  await expect(metrics.getByRole('button', { name: /Processed/ })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('img', { name: /Processed tasks over the last 24 hours/ })).toBeVisible()
  await expect(page.getByTestId('overview-since')).toHaveText(/^(\d\d:\d\d|1 Dec)$/)
  await expect(page.locator('rect[data-red]')).toHaveCount(1)
  await metrics.getByRole('button', { name: /Failed/ }).click()
  await expect(page).toHaveURL(/[?&]metric=failed/)
  await expect(page.getByRole('img', { name: /Failed tasks over the last 24 hours/ })).toBeVisible()
  await expect(page.locator('rect[data-red]')).toHaveCount(1)
  await expect(page.getByTestId('overview-since')).toBeVisible()

  const failures = page.getByTestId('failing-tasks')
  await expect(failures.getByRole('heading', { name: 'Also failing' })).toBeVisible()
  await expect(failures).not.toContainText('charge')
  const rows = failures.getByTestId('failing-task')
  await expect(rows).toHaveCount(2)
  await expect(rows.nth(0)).toHaveAttribute('data-state', 'unusual')
  await expect(rows.nth(0)).toContainText('Its worker went offline while it ran.')
  await expect(rows.nth(1)).toHaveAttribute('data-state', 'quiet')
  await expect(rows.nth(1)).toContainText('as usual')

  // Rerun one: the latest orphaned run, through the review.
  await page.getByRole('button', { name: 'Rerun one sync.push' }).click()
  await expect.poll(() => preflights.length).toBe(1)
  expect(preflights[0]).toMatchObject({ task_ids: ['o-1'] })
})

test('without enough earlier days there is no band, the page says what it needs, and the named failure is red from when it began', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/health': healthy(),
    '/api/events/recent': oneRun,
    '/api/tasks/overview': overview({
      failed: { values: Array.from({ length: 72 }, (_, i) => (i === 71 ? 2 : 0)), total: 2, history_days: 1 },
      tasks: [failingTask('jobs.flaky', { count: 2 })],
    }),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)

  // Nothing to compare with: a failure is not called usual.
  await expect(page.getByTestId('dashboard-headline').getByRole('heading', { name: 'flaky is failing' })).toBeVisible()
  await expect(page.getByTestId('overview-band')).toHaveCount(0)
  await expect(page.getByTestId('band-note')).toHaveText('No shaded usual range yet: it needs 3 earlier days at this time of day, and Kanchi has none.')
  // A new install has no band, and the failure the headline names is still red on the chart.
  await expect(page.locator('rect[data-red]')).toHaveCount(1)
})

test('an offline worker is the opening sentence when no task is failing', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/health': healthy(),
    '/api/workers': [worker('celery@a'), worker('celery@gone', { status: 'offline' })],
    '/api/events/recent': oneRun,
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)

  const headline = page.getByTestId('dashboard-headline')
  await expect(headline.getByRole('heading', { name: 'celery@gone is offline' })).toBeVisible()
  await expect(headline.getByRole('link', { name: 'View its tasks' })).toHaveAttribute('href', /filters=worker/)
})

test('the range is asked for, kept, and a box chooses the chart', async ({ page, baseURL }) => {
  const ranges: string[] = []
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': oneRun,
    '/api/tasks/overview': async (route: Route) => {
      const range = new URL(route.request().url()).searchParams.get('range') ?? ''
      ranges.push(range)
      await route.fulfill({ json: overview({ range }) })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)

  const segment = page.getByRole('group', { name: 'Time range' })
  // The design opens on the last 6 hours.
  await expect(segment.getByRole('button', { name: '6h' })).toHaveAttribute('aria-pressed', 'true')
  await segment.getByRole('button', { name: '24h' }).click()
  await expect.poll(() => ranges.at(-1)).toBe('24h')
  await expect(page.getByTestId('failing-tasks')).toContainText('last 24 hours')
  await segment.getByRole('button', { name: '6h' }).click()
  await expect.poll(() => ranges.at(-1)).toBe('6h')
  await expect(page.getByTestId('failing-tasks')).toContainText('last 6 hours')

  await page.reload()
  await expect(segment.getByRole('button', { name: '6h' })).toHaveAttribute('aria-pressed', 'true')
  expect(ranges.at(-1)).toBe('6h')

  // Processed is the chart until a box chooses another; the address keeps the choice.
  const metrics = page.getByRole('group', { name: 'Metric' })
  await expect(metrics.getByRole('button', { name: /Processed/ })).toHaveAttribute('aria-pressed', 'true')
  await metrics.getByRole('button', { name: /Runtime p95/ }).click()
  await expect(metrics.getByRole('button', { name: /Runtime p95/ })).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('img', { name: /Runtime p95 over the last 6 hours/ })).toBeVisible()
  await expect(page).toHaveURL(/[?&]metric=runtime/)
  await page.reload()
  await expect(metrics.getByRole('button', { name: /Runtime p95/ })).toHaveAttribute('aria-pressed', 'true')
  await metrics.getByRole('button', { name: /Processed/ }).click()
  await expect(page).not.toHaveURL(/metric=/)
  await page.goto(`${baseURL}/`)
  await expect(metrics.getByRole('button', { name: /Processed/ })).toHaveAttribute('aria-pressed', 'true')
})

test('30 days: a bar per local day, dated on Mondays, red from when the named failure began, and no list cut off silently', async ({ page, baseURL }) => {
  const requests: URL[] = []
  const days = (n: number) => new Date(Date.parse(NOW) - n * 86_400_000).toISOString()
  const failed = Array(30).fill(0)
  failed[3] = 40
  failed[28] = 6
  const tasks = Array.from({ length: 10 }, (_, i) => failingTask(`jobs.task_${i}`, { count: 10 - i, first_at: days(3 + i), unusual_since: null }))
  await mockKanchi(page, baseURL!, {
    '/api/health': healthy(),
    '/api/events/recent': oneRun,
    '/api/tasks/overview': async (route: Route) => {
      const url = new URL(route.request().url())
      requests.push(url)
      const range = url.searchParams.get('range') ?? ''
      await route.fulfill({ json: range === '30d'
        ? overview({ range, failed: { values: failed, total: 46 }, processed: { total: 136 }, succeeded: Array(30).fill(3), tasks, tasks_total: 23 })
        : overview({ range }) })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)

  await page.getByRole('group', { name: 'Time range' }).getByRole('button', { name: '30d' }).click()
  await expect.poll(() => requests.at(-1)?.searchParams.get('range')).toBe('30d')
  // The buckets follow this browser's clock: it says which.
  expect(requests.at(-1)!.searchParams.get('tz')).toBeTruthy()

  const chart = page.getByRole('img', { name: /Processed tasks over the last 30 days: 136 in all/ })
  await expect(chart).toBeVisible()
  // 2 November to 1 December: Mondays are dated, the first bucket is not.
  for (const day of ['9 Nov', '16 Nov', '23 Nov', '30 Nov']) await expect(chart.locator('text', { hasText: day })).toHaveCount(1)
  await expect(chart.locator('text', { hasText: /^2 Nov$/ })).toHaveCount(0)
  // No earlier month to compare with: no band and no "from". The named failure began on
  // 28 November: its day's failures are red, the 40 on 5 November grey.
  await expect(page.getByTestId('overview-band')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Failed\s*46/ })).not.toContainText('from')
  await expect(page.getByTestId('overview-since')).toHaveText('28 Nov')
  await expect(chart.locator('rect[data-red]')).toHaveCount(1)
  // A day's tooltip says which day.
  const box = (await chart.boundingBox())!
  await page.mouse.move(box.x + 46 + 28.5 * (box.width - 46) / 30, box.y + box.height / 2)
  await expect(page.getByText('Mon 30 Nov', { exact: true })).toBeVisible()

  const failures = page.getByTestId('failing-tasks')
  await expect(failures).toContainText('last 30 days')
  // The headline names one, eight are rows; the other 14 of 23 are counted and linked.
  await expect(failures.getByTestId('failing-task')).toHaveCount(8)
  await expect(failures.getByTestId('failing-task').first()).toContainText(/since \d+ Nov/)
  const more = failures.getByTestId('failing-more')
  await expect(more).toContainText('14 more')
  const href = await more.getByRole('link', { name: 'View all' }).getAttribute('href')
  const link = new URL(href!, baseURL)
  expect(link.pathname).toMatch(/\/runs$/)
  expect(link.searchParams.get('filters')).toBe('state:in:FAILED,ORPHANED')
  expect(Date.parse(link.searchParams.get('startTime')!)).toBe(Date.parse(NOW.slice(0, 10)) - 29 * 86_400_000)
  await more.getByRole('link', { name: 'View all' }).click()
  await expect(page).toHaveURL(/\/runs\?.*startTime=/)
})

test('a failure arriving live brings the overview up to date', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, { '/api/health': healthy(), '/api/events/recent': oneRun })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await expect(page.getByTestId('dashboard-headline')).toContainText('No task failed in the last 24 hours')
  const before = api.count('/api/tasks/overview')

  api.set('/api/tasks/overview', overview({
    failed: { total: 1 },
    tasks: [failingTask('jobs.broken', { latest_task_id: 'b-1' })],
  }))
  await socket.connected()
  socket.send(taskEvent('b-1', { task_name: 'jobs.broken', event_type: 'task-failed' }))

  await expect(page.getByTestId('dashboard-headline').getByRole('heading', { name: 'broken is failing' })).toBeVisible()
  expect(api.count('/api/tasks/overview')).toBe(before + 1)
})
