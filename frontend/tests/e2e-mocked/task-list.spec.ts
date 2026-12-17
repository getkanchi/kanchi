import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, taskEvent } from './support/kanchi'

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
  await expect(panel.getByRole('button', { name: 'Rerun' })).toBeVisible()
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
})
