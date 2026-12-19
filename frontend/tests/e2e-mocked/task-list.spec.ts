import { test, expect } from '@playwright/test'
import { failingTask, mockKanchi, mockSocket, NOW, overview, taskEvent } from './support/kanchi'

const page1 = (ids: string[]) => ({
  data: ids.map(id => taskEvent(id, { task_name: `jobs.${id}` })),
  pagination: { page: 0, limit: 10, total: ids.length, total_pages: 1, has_next: false, has_prev: false },
})

test('while the pointer is on the rows, a new task waits above them and comes in when it leaves', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await mockKanchi(page, baseURL!, { '/api/events/recent': page1(['b', 'a']) })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()
  const first = page.getByRole('cell', { name: 'jobs.b', exact: true })
  await expect(first).toBeVisible()

  await first.hover()
  const before = await first.boundingBox()
  socket.send(taskEvent('c', { task_name: 'jobs.c', event_type: 'task-received' }))
  const waiting = page.getByTestId('waiting-new-tasks')
  await expect(waiting).toHaveText('1 new task')
  // The row under the pointer did not move, and the new task is not in the list yet.
  expect(await first.boundingBox()).toEqual(before)
  await expect(page.getByRole('cell', { name: 'jobs.c', exact: true })).toHaveCount(0)

  // A task already on the page changes in place, even while held.
  socket.send(taskEvent('b', { task_name: 'jobs.b', event_type: 'task-failed' }))
  await expect(page.locator('tr', { has: first }).locator('[data-status]').first()).toHaveAttribute('data-status', 'failed')
  expect(await first.boundingBox()).toEqual(before)

  await page.mouse.move(5, 5)
  await expect(page.getByRole('cell', { name: 'jobs.c', exact: true })).toBeVisible()
  await expect(waiting).toHaveCount(0)
})
test('the list asks for 50 rows unless the address names another page size', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/events/recent': page1(['a']) })
  await mockSocket(page)
  const fifty = page.waitForRequest(request => /\/api\/events\/recent\?.*limit=50\b/.test(request.url()))
  await page.goto(`${baseURL}/runs`)
  await fifty
  await expect(page).toHaveURL(/pageSize=50/)

  const twenty = page.waitForRequest(request => /\/api\/events\/recent\?.*limit=20\b/.test(request.url()))
  await page.goto(`${baseURL}/runs?pageSize=20`)
  await twenty
})

test('a row opens its run beside the list; Escape closes it', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': {
      data: [taskEvent('t-1', { task_name: 'billing.tasks.charge', event_type: 'task-failed', exception: 'GatewayTimeout: upstream took 30 s', traceback: 'Traceback (most recent call last):\n  ...' })],
      pagination: { page: 0, limit: 10, total: 1, total_pages: 1, has_next: false, has_prev: false },
    },
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()

  await page.getByRole('cell', { name: 'billing.tasks.charge', exact: true }).click()
  const panel = page.getByTestId('task-run-panel')
  await expect(panel.getByRole('heading', { name: 'charge' })).toBeVisible()
  await expect(panel.getByTestId('run-error')).toContainText('GatewayTimeout')
  await expect(panel.getByTestId('run-error')).toContainText('upstream took 30 s')
  await expect(panel.getByRole('button', { name: 'Rerun', exact: true })).toBeVisible()
  // The design's run panel: no tabs, no Details list, no link out.
  await expect(panel.getByRole('tab')).toHaveCount(0)
  await expect(panel.getByText('Details', { exact: true })).toHaveCount(0)
  await expect(panel.getByText('Every run of this task')).toBeVisible()

  await expect(page).toHaveURL(/[?&]task=t-1(&|$)/)

  await page.keyboard.press('Escape')
  await expect(panel).toHaveCount(0)
  await expect(page).not.toHaveURL(/task=/)
})

test('the status buttons filter the list and keep the filter in the URL', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/events/recent': page1(['a']) })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()

  const status = page.getByRole('group', { name: 'Status' })
  await expect(status.getByRole('button', { name: 'All' })).toHaveAttribute('aria-pressed', 'true')
  await status.getByRole('button', { name: 'Failed' }).click()
  await expect(page).toHaveURL(/filters=state:in:FAILED,ORPHANED/)
  await expect(status.getByRole('button', { name: 'Failed' })).toHaveAttribute('aria-pressed', 'true')
  await status.getByRole('button', { name: 'All' }).click()
  await expect(page).not.toHaveURL(/filters=/)
})

test('a failed run is resolved from its panel, and says who resolved it', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const calls: string[] = []
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': {
      data: [taskEvent('t-1', { task_name: 'billing.tasks.charge', event_type: 'task-failed', exception: 'GatewayTimeout()' })],
      pagination: { page: 0, limit: 10, total: 1, total_pages: 1, has_next: false, has_prev: false },
    },
    '/api/tasks/t-1/resolve': async (route) => {
      calls.push(route.request().method())
      const resolved = route.request().method() === 'POST'
      await route.fulfill({ json: { task_id: 't-1', resolved, resolved_by: resolved ? 'ops' : null, resolved_at: resolved ? new Date().toISOString() : null } })
    },
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()

  await page.getByRole('cell', { name: 'billing.tasks.charge', exact: true }).click()
  const panel = page.getByTestId('task-run-panel')
  await panel.getByRole('button', { name: 'Resolve' }).click()
  await expect(panel.getByTestId('run-history')).toContainText(/Resolved by ops at \d\d:\d\d:\d\d\./)
  await expect(panel.getByRole('button', { name: 'Resolve' })).toHaveCount(0)
  expect(calls).toEqual(['POST'])

  // Undo on the line takes the resolution back.
  await panel.getByTestId('run-history').getByRole('button', { name: 'Undo' }).click()
  await expect(panel.getByTestId('run-history')).toHaveCount(0)
  await expect(panel.getByRole('button', { name: 'Resolve' })).toBeVisible()
  expect(calls).toEqual(['POST', 'DELETE'])
})

test('a task that reports progress shows it beside the list too', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': {
      data: [
        taskEvent('t-1', { task_name: 'imports.tasks.load_rows', event_type: 'task-started' }),
        taskEvent('t-2', { task_name: 'mailer.tasks.notify', event_type: 'task-succeeded' }),
      ],
      pagination: { page: 0, limit: 10, total: 2, total_pages: 1, has_next: false, has_prev: false },
    },
    '/api/tasks/t-1/progress': {
      task_id: 't-1',
      latest: { task_id: 't-1', task_name: 't', progress: 40, timestamp: NOW, message: 'Importing rows', event_type: 'kanchi-task-progress' },
      steps: [],
      history: [],
    },
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()

  await page.getByRole('cell', { name: 'imports.tasks.load_rows', exact: true }).click()
  const panel = page.getByTestId('task-run-panel')
  await expect(panel.getByTestId('task-progress')).toContainText('40%')
  await expect(panel.getByTestId('task-progress')).toContainText('Importing rows')

  // A task that reports none shows no card.
  await page.getByRole('cell', { name: 'mailer.tasks.notify', exact: true }).click()
  await expect(panel.getByRole('heading', { name: 'notify' })).toBeVisible()
  await expect(panel.getByTestId('task-progress')).toHaveCount(0)
})

test('a run that succeeded shows what it returned, wrapped as Python prints it', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': {
      data: [
        taskEvent('t-1', { task_name: 'media.tasks.render_thumbnail', event_type: 'task-succeeded', result: '{\'path\': \'uploads/6350f5bb.jpg\', \'sizes\': [160, 320, 640]}' }),
        taskEvent('t-2', { task_name: 'mailer.tasks.notify', event_type: 'task-succeeded', result: 'None' }),
      ],
      pagination: { page: 0, limit: 10, total: 2, total_pages: 1, has_next: false, has_prev: false },
    },
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()

  await page.getByRole('cell', { name: 'media.tasks.render_thumbnail', exact: true }).click()
  const panel = page.getByTestId('task-run-panel')
  const result = panel.getByTestId('run-result')
  expect(await result.textContent()).toBe('{\'path\': \'uploads/6350f5bb.jpg\',\n \'sizes\': [160, 320, 640]}')

  // A task that returned None has nothing to show.
  await page.getByRole('cell', { name: 'mailer.tasks.notify', exact: true }).click()
  await expect(panel.getByRole('heading', { name: 'notify' })).toBeVisible()
  await expect(panel.getByTestId('run-result')).toHaveCount(0)
})

test('a run that is one of many failures says so and folds its traceback; a lone one opens with it', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const traceback = 'Traceback (most recent call last):\n  File "/app/billing/gateway.py", line 88, in charge\n    response = session.post(\nGatewayTimeout: No answer after 10.0 s'
  const run = (id: string, name: string) => taskEvent(id, { task_name: name, event_type: 'task-failed', exception: 'GatewayTimeout(\'No answer after 10.0 s\')', traceback })
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': {
      data: [run('t-1', 'billing.tasks.charge'), run('t-2', 'search.tasks.reindex')],
      pagination: { page: 0, limit: 10, total: 2, total_pages: 1, has_next: false, has_prev: false },
    },
    '/api/tasks/overview': overview({ tasks: [
      failingTask('billing.tasks.charge', { count: 40, unusual_since: '2026-12-01T10:25:00Z', count_since: 31 }),
      failingTask('search.tasks.reindex', { count: 1 }),
    ] }),
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()

  await page.getByRole('cell', { name: 'billing.tasks.charge', exact: true }).click()
  const panel = page.getByTestId('task-run-panel')
  const card = panel.getByTestId('run-many')
  await expect(card).toContainText('GatewayTimeout: No answer after 10.0 s')
  await expect(card).toContainText(/One of 31 failures since (\d+ \w+ )?\d\d:\d\d/)
  await expect(card).toHaveAttribute('href', /filters=state(:|%3A)FAILED(;|%3B)task(:|%3A)billing\.tasks\.charge/)
  const fold = panel.getByRole('button', { name: /Traceback/ })
  await expect(fold).toHaveAttribute('aria-expanded', 'false')
  await expect(panel.getByTestId('run-error')).toHaveCount(0)
  await fold.click()
  await expect(panel.getByTestId('run-error')).toContainText('GatewayTimeout')

  await page.getByRole('cell', { name: 'search.tasks.reindex', exact: true }).click()
  await expect(panel.getByRole('heading', { name: 'reindex' })).toBeVisible()
  await expect(panel.getByTestId('run-many')).toHaveCount(0)
  await expect(panel.getByTestId('run-error')).toContainText('No answer after 10.0 s')
})

test('the list opens with the task failing more often than usual, and View failures filters to them', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const api = await mockKanchi(page, baseURL!, {
    '/api/events/recent': page1(['a']),
    '/api/tasks/overview': overview({ tasks: [
      failingTask('billing.tasks.charge', { count: 40, unusual_since: '2026-12-01T10:25:00Z', count_since: 31, latest_task_id: 'c-9' }),
      failingTask('mailer.send', { count: 7, record: 9 }),
    ] }),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/runs`)

  const say = page.getByTestId('tasks-say')
  await expect(say).toContainText(/^charge is failing: 31 failures since (\d+ \w+ )?\d\d:\d\d\.\s*View failures$/)
  await say.getByRole('link', { name: 'View failures' }).click()
  await expect(page).toHaveURL(/filters=state(:|%3A)FAILED(;|%3B)task(:|%3A)billing\.tasks\.charge/)
  await expect(page).toHaveURL(/task=c-9/)

  // Failures inside their usual range are not news.
  api.set('/api/tasks/overview', overview({ tasks: [failingTask('mailer.send', { count: 7, record: 9 })] }))
  await page.goto(`${baseURL}/runs`)
  await expect(say).toHaveText('No task is failing more often than usual.')
})
