import { test, expect, type Route } from '@playwright/test'
import { band, failingTask, healthy, mockKanchi, mockSocket, NOW, overview, queue, queues, taskEvent, worker } from './support/kanchi'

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
  // The band is drawn, not explained: no words in or under the chart.
  await expect(page.getByText(/Shaded:|No shaded usual range/)).toHaveCount(0)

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
  const reruns: unknown[] = []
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
    '/api/events/o-1': [taskEvent('o-1', { task_name: 'sync.push', event_type: 'task-started', is_orphan: true, args: [7], kwargs: {} })],
    '/api/task-actions': async (route: Route) => {
      if (route.request().method() !== 'POST') return route.fulfill({ json: { data: [], max_selection_size: 100 } })
      reruns.push(route.request().postDataJSON())
      await route.fulfill({ json: {
        id: 'a-1', action_type: 'rerun', status: 'completed', initiated_by_current_session: true, created_at: NOW, original_task_ids: ['o-1'],
        items: [{ id: 1, original_task_id: 'o-1', outcome: 'created', rerun_task_id: 'o-1-rerun', rerun_task: null }], rerun_lifecycle_counts: {},
      } })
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

  // Rerun one, as the design does it: the latest orphaned run opens in the task list and reruns.
  await page.getByRole('button', { name: 'Rerun one sync.push' }).click()
  await expect(page).toHaveURL(/\/runs\?.*task=o-1/)
  await expect(page.getByTestId('task-run-panel').getByTestId('rerun-line')).toContainText(/by you, running\./)
  await expect.poll(() => reruns).toEqual([{ action_type: 'rerun', task_ids: ['o-1'] }])
})

test('without enough earlier days there is no band, but the named failure is red from when it began', async ({ page, baseURL }) => {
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
  await expect(page.getByText(/No shaded usual range|Shaded:/)).toHaveCount(0)
  // A new install has no band, and the failure the headline names is still red on the chart.
  await expect(page.locator('rect[data-red]')).toHaveCount(1)
})

test('a worker that went offline is red only when its going needs a person', async ({ page, baseURL }) => {
  const gone = worker('sync-worker-58d7c4-k8p3v@pod', { status: 'offline', queues: ['sync'], offline_reason: 'silent', offline_since: NOW })
  const api = await mockKanchi(page, baseURL!, {
    '/api/health': healthy(),
    '/api/workers': [worker('celery@a'), gone],
    '/api/queues': queues([queue('sync', 40, { consumers: 0 })]),
    '/api/events/recent': oneRun,
  })
  await mockSocket(page)
  await page.clock.install()
  await page.goto(`${baseURL}/`)

  const headline = page.getByTestId('dashboard-headline')
  await expect(headline.getByRole('heading', { name: 'No online worker takes from sync' })).toBeVisible()
  await expect(headline).toContainText('40 messages wait in it. sync-worker-58d7c4-k8p3v@pod took from it until it went silent at')
  await expect(headline.getByRole('link', { name: 'Show sync-worker-58d7c4-k8p3v@pod' }))
    .toHaveAttribute('href', /\/workers\?view=offline&worker=sync-worker-58d7c4-k8p3v(@|%40)pod/)

  // Its replacement takes from sync: the same offline worker is no longer red.
  api.set('/api/workers', [worker('celery@a'), worker('sync-worker-58d7c4-zt6mw@pod', { queues: ['sync'] }), gone])
  api.set('/api/queues', queues([queue('sync', 40)]))
  await page.clock.runFor(31_000)
  await expect(headline).toContainText('Both workers are online. One went offline in the last hour without leaving a run behind.')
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
  await expect.poll(() => ranges).toEqual(['6h'])
  await segment.getByRole('button', { name: '24h' }).click()
  await expect.poll(() => ranges.at(-1)).toBe('24h')
  await expect(page.getByTestId('failing-tasks')).toContainText('last 24 hours')
  // The last 6 hours are what Kanchi judges by, whatever range is shown: they were fetched
  // already, and going back asks for nothing.
  await segment.getByRole('button', { name: '6h' }).click()
  await expect(page.getByTestId('failing-tasks')).toContainText('last 6 hours')
  expect(ranges).toEqual(['6h', '24h'])

  await page.reload()
  await expect(segment.getByRole('button', { name: '6h' })).toHaveAttribute('aria-pressed', 'true')
  await expect.poll(() => ranges).toEqual(['6h', '24h', '6h'])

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
  const since = new Date(Date.parse(NOW) - 60 * 60_000).toISOString()
  const failed = Array(30).fill(0)
  failed[3] = 40
  failed[28] = 6
  failed[29] = 5
  // The last 6 hours are what Kanchi judges by: there, task_4 fails as it never did, for an hour.
  const judged = overview({ range: '6h', failed: { total: 5 }, tasks: [failingTask('jobs.task_4', { count: 5, first_at: since, unusual_since: since })] })
  // The month has no earlier month to compare with: on its own, every task in it would be unusual
  // since it began. Only task_4 also failed in the last 6 hours.
  const tasks = Array.from({ length: 10 }, (_, i) => failingTask(`jobs.task_${i}`, {
    count: 10 - i, first_at: days(3 + i), last_at: i === 4 ? NOW : days(2 + i),
  }))
  await mockKanchi(page, baseURL!, {
    '/api/health': healthy(),
    '/api/events/recent': oneRun,
    '/api/tasks/overview': async (route: Route) => {
      const url = new URL(route.request().url())
      requests.push(url)
      const range = url.searchParams.get('range') ?? ''
      await route.fulfill({ json: range === '30d'
        ? overview({ range, failed: { values: failed, total: 51 }, processed: { total: 141 }, succeeded: Array(30).fill(3), tasks, tasks_total: 23 })
        : range === '6h' ? judged : overview({ range }) })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)

  await page.getByRole('group', { name: 'Time range' }).getByRole('button', { name: '30d' }).click()
  await expect.poll(() => requests.map(url => url.searchParams.get('range'))).toEqual(['6h', '30d'])
  // The buckets follow this browser's clock: it says which.
  expect(requests[1]!.searchParams.get('tz')).toBeTruthy()

  const chart = page.getByRole('img', { name: /Processed tasks over the last 30 days: 141 in all/ })
  await expect(chart).toBeVisible()
  // 2 November to 1 December: Mondays are dated, the first bucket is not.
  for (const day of ['9 Nov', '16 Nov', '23 Nov', '30 Nov']) await expect(chart.locator('text', { hasText: day })).toHaveCount(1)
  await expect(chart.locator('text', { hasText: /^2 Nov$/ })).toHaveCount(0)
  // No earlier month to compare with: no band and no "from". The headline names what the last
  // 6 hours judge unusual, as on every range: today's failures are red, the month's grey.
  await expect(page.getByTestId('overview-band')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Failed\s*51/ })).not.toContainText('from')
  await expect(page.getByTestId('dashboard-headline').getByRole('heading', { name: 'task_4 is failing' })).toBeVisible()
  await expect(page.getByTestId('overview-since')).toHaveText('1 Dec')
  await expect(chart.locator('rect[data-red]')).toHaveCount(1)
  // A day's tooltip says which day.
  const box = (await chart.boundingBox())!
  await page.mouse.move(box.x + 46 + 28.5 * (box.width - 46) / 30, box.y + box.height / 2)
  await expect(page.getByText('Mon 30 Nov', { exact: true })).toBeVisible()

  const failures = page.getByTestId('failing-tasks')
  await expect(failures).toContainText('last 30 days')
  // The headline names one, eight are rows; the other 14 of 23 are counted and linked. None of
  // them failed in the last 6 hours: each is grey with its count and when it last failed.
  const rows = failures.getByTestId('failing-task')
  await expect(rows).toHaveCount(8)
  await expect(rows.and(page.locator('[data-state="unusual"]'))).toHaveCount(0)
  await expect(rows.first().getByRole('link')).toHaveAttribute('title', 'jobs.task_0')
  await expect(rows.first()).toContainText(/last 29 Nov/)
  await expect(failures).not.toContainText('since')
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

test('what is unusual is judged on the last 6 hours: every range names the same failure, with the same rows and red', async ({ page, baseURL }) => {
  const minutes = (n: number) => new Date(Date.parse(NOW) - n * 60_000).toISOString()
  const since = minutes(50)
  // Judged on the last 6 hours: invoices fail as never before at this time, receipts as usual.
  const invoices = (count: number, more: Record<string, string | number | null> = {}) =>
    failingTask('billing.sync_invoices', { count, first_at: since, unusual_since: since, count_since: 34, ...more })
  const receipts = (count: number, record: number | null) => failingTask('mail.send_receipt', { count, record, first_at: minutes(300) })
  // Failed earlier in the window, not in the last 6 hours: on its own range each looks unusual.
  const report = failingTask('reports.quarterly_report', { count: 50, first_at: minutes(20 * 60), last_at: minutes(8 * 60) })
  const charge = failingTask('billing.charge_subscription', { count: 194, first_at: minutes(9 * 1440), unusual_since: minutes(9 * 1440), last_at: minutes(3 * 1440) })
  const cleanup = failingTask('jobs.cleanup', { count: 4, unresolved: 0, first_at: minutes(3 * 1440), last_at: minutes(3 * 1440) })
  const buckets = (n: number, red: number[]) => Array.from({ length: n }, (_, i) => (red.includes(i) ? 7 : 0))
  const perRange: Record<string, ReturnType<typeof overview>> = {
    '6h': overview({ range: '6h', failed: { values: buckets(72, [69, 70, 71]), total: 37, history_days: 7, band: band(0, 1) }, tasks: [invoices(34), receipts(3, 5)] }),
    // On their own: the hour without a band, so receipts would be red; the day and the week led
    // by the report; the month by the charge since 10 Dec, every bar of it red.
    '1h': overview({ range: '1h', failed: { values: buckets(72, [60, 70, 71]), total: 12 }, tasks: [invoices(10, { first_at: minutes(50) }), receipts(2, null)] }),
    '24h': overview({ range: '24h', failed: { values: buckets(72, [20, 50, 70, 71]), total: 96 }, tasks: [report, invoices(34), receipts(8, 2)] }),
    '7d': overview({ range: '7d', failed: { values: buckets(72, [10, 40, 70, 71]), total: 140 }, tasks: [report, invoices(34), receipts(30, null), cleanup] }),
    '30d': overview({ range: '30d', failed: { values: buckets(30, [20, 25, 28, 29]), total: 290 }, tasks: [charge, report, invoices(34), receipts(60, null), cleanup] }),
  }
  await mockKanchi(page, baseURL!, {
    '/api/health': healthy(),
    '/api/events/recent': oneRun,
    '/api/tasks/overview': async (route: Route) => {
      const range = new URL(route.request().url()).searchParams.get('range') ?? ''
      await route.fulfill({ json: perRange[range] ?? overview({ range }) })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)

  const headline = page.getByTestId('dashboard-headline')
  const failures = page.getByTestId('failing-tasks')
  const seen: Record<string, { headline: string, since: string, rows: Record<string, [string, string]> }> = {}
  for (const range of ['1h', '6h', '24h', '7d', '30d']) {
    await page.getByRole('group', { name: 'Time range' }).getByRole('button', { name: range }).click()
    await expect(failures).toContainText(`last ${{ '1h': 'hour', '6h': '6 hours', '24h': '24 hours', '7d': '7 days', '30d': '30 days' }[range]}`)
    await expect(headline.getByRole('heading', { name: 'sync_invoices is failing' })).toBeVisible()
    const rows = await failures.getByTestId('failing-task').evaluateAll(els => els.map(el => [
      el.querySelector('a')!.getAttribute('title')!,
      el.getAttribute('data-state')!,
      el.querySelector('span.whitespace-nowrap')!.textContent!.trim(),
    ]))
    seen[range] = {
      headline: (await headline.innerText()).trim(),
      since: (await page.getByTestId('overview-since').textContent())!.trim(),
      rows: Object.fromEntries(rows.map(([name, state, trailing]) => [name!, [state!, trailing!]])),
    }
    // Red only from when the named failure began, 50 minutes ago (in this mock every range but
    // the month has the same 20-minute buckets): never the day's, the week's or the month's.
    const chart = page.getByRole('img', { name: /^Processed tasks over the last/ })
    await expect(chart.locator('rect[data-red]'), range).toHaveCount({ '1h': 2, '6h': 3, '24h': 2, '7d': 2, '30d': 1 }[range]!)
  }

  // The same sentence, the same "since" and the same red rows on every range.
  for (const range of ['1h', '24h', '7d', '30d']) {
    expect(seen[range]!.headline, range).toBe(seen['6h']!.headline)
    expect(seen[range]!.since, range).toBe(seen['6h']!.since)
  }
  expect(seen['6h']!.headline).toContain('34 failures since')
  for (const range of ['1h', '6h', '24h', '7d', '30d']) {
    expect(seen[range]!.rows['mail.send_receipt'], range).toEqual(['quiet', 'as usual'])
    expect(seen[range]!.rows['billing.sync_invoices'], range).toBeUndefined()
    for (const [name, [state]] of Object.entries(seen[range]!.rows)) expect(state, `${range} ${name}`).toBe('quiet')
  }
  // Failed in the window, not in the last 6 hours: grey, with when it last failed.
  for (const range of ['24h', '7d', '30d']) expect(seen[range]!.rows['reports.quarterly_report']![1], range).toMatch(/^last /)
  expect(seen['30d']!.rows['billing.charge_subscription']![1]).toMatch(/^last /)
  expect(seen['7d']!.rows['jobs.cleanup']).toEqual(['quiet', 'resolved'])
})

test('on a wider range a red row counts from its "since", as the headline does', async ({ page, baseURL }) => {
  const minutes = (n: number) => new Date(Date.parse(NOW) - n * 60_000).toISOString()
  // Judged on the last 6 hours: invoices are named; exports fail unusually too, 9 times since
  // 30 minutes ago. Over 7 days exports failed 80 times, mostly before that.
  const invoices = failingTask('billing.sync_invoices', { count: 40, first_at: minutes(50), unusual_since: minutes(50), count_since: 34 })
  const exports = (count: number) => failingTask('reports.build_export', { count, first_at: minutes(300), unusual_since: minutes(30), count_since: 9 })
  const perRange: Record<string, ReturnType<typeof overview>> = {
    '6h': overview({ range: '6h', failed: { total: 52 }, tasks: [invoices, exports(12)] }),
    '7d': overview({ range: '7d', failed: { total: 140 }, tasks: [invoices, exports(80)] }),
  }
  await mockKanchi(page, baseURL!, {
    '/api/health': healthy(),
    '/api/events/recent': oneRun,
    '/api/tasks/overview': async (route: Route) => {
      const range = new URL(route.request().url()).searchParams.get('range') ?? ''
      await route.fulfill({ json: perRange[range] ?? overview({ range }) })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)

  const row = page.getByTestId('failing-tasks').getByTestId('failing-task').filter({ hasText: 'build_export' })
  for (const range of ['6h', '7d']) {
    await page.getByRole('group', { name: 'Time range' }).getByRole('button', { name: range }).click()
    await expect(page.getByTestId('failing-tasks')).toContainText(`last ${range === '6h' ? '6 hours' : '7 days'}`)
    await expect(row).toHaveAttribute('data-state', 'unusual')
    await expect(row).toContainText('9 failures')
    await expect(row).toContainText(/since (\d\d:\d\d|\d+ \w+)/)
  }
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

test('a line runs through the buckets that have values, and an empty bucket shows no tooltip', async ({ page, baseURL }) => {
  const runtimes: Array<number | null> = Array(72).fill(null)
  runtimes[50] = 1.2
  runtimes[51] = 1.4
  runtimes[60] = 0.9
  runtimes[70] = 1.6
  const succeeded = Array(72).fill(0)
  succeeded[50] = 12
  succeeded[51] = 9
  succeeded[60] = 4
  succeeded[70] = 7
  await mockKanchi(page, baseURL!, {
    '/api/health': healthy(),
    '/api/events/recent': oneRun,
    '/api/tasks/overview': overview({ succeeded, runtime_p95: { values: runtimes, total: 1.6 } }),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)

  // The runtime box draws one line from the first value to the last, across the empty buckets.
  const box = page.getByRole('button', { name: /Runtime p95/ })
  const line = box.locator('path[stroke="var(--fg-subtle)"]')
  await expect(line).toHaveAttribute('d', /^M[^M]+$/)

  // Processed: a bucket with runs has a tooltip, an empty one has none.
  await page.getByRole('button', { name: /Processed/ }).click()
  const chart = page.getByRole('img', { name: /Processed tasks over the last/ })
  const rect = (await chart.boundingBox())!
  const at = (i: number) => ({ x: 46 + (i + 0.5) * ((rect.width - 46) / 72), y: rect.height / 2 })
  await chart.hover({ position: at(50) })
  await expect(page.getByText('Succeeded', { exact: true })).toBeVisible()
  await chart.hover({ position: at(20) })
  await expect(page.getByText('Succeeded', { exact: true })).toHaveCount(0)
})
