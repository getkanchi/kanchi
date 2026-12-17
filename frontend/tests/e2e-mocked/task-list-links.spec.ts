import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, taskEvent } from './support/kanchi'

// The task list was the dashboard, and main wrote its state into the dashboard's address.
// Those links keep landing on the list, now at /runs, with the same parameters.

test('a dashboard link with the task list\'s parameters forwards to the list with the same query', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': {
      data: [],
      pagination: { page: 2, limit: 25, total: 100, total_pages: 4, has_next: true, has_prev: true },
    },
  })
  await mockSocket(page)
  const query = {
    search: 'charge',
    filters: 'state:in:FAILED,ORPHANED',
    sortBy: 'task_name',
    sortOrder: 'asc',
    page: '2',
    pageSize: '25',
    startTime: '2026-12-15T08:00:00.000Z',
    endTime: '2026-12-15T09:00:00.000Z',
  }
  await page.goto(`${baseURL}/?${new URLSearchParams(query)}`)

  await expect(page).toHaveURL(/\/runs\?/)
  const params = new URL(page.url()).searchParams
  for (const [key, value] of Object.entries(query)) expect(params.get(key), key).toBe(value)
  await expect(page.getByRole('heading', { name: 'Tasks', level: 1 })).toBeVisible()
  await expect(page.getByTestId('live-toggle')).toBeVisible()
})

test('one parameter is enough to forward; task opens that run, even when it is not on the page', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await mockKanchi(page, baseURL!, {
    '/api/events/t-1': [taskEvent('t-1', { task_name: 'billing.tasks.charge', event_type: 'task-failed', exception: 'GatewayTimeout()' })],
    '/api/workflows': [],
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workflows`)
  await page.goto(`${baseURL}/?task=t-1`)
  await expect(page).toHaveURL(/\/runs\?(.*&)?task=t-1(&|$)/)
  const panel = page.getByTestId('task-run-panel')
  await expect(panel.getByRole('heading', { name: 'charge' })).toBeVisible()

  // Closing the run takes it out of the address; the browser's back skips the forwarded one.
  await panel.getByRole('button', { name: 'Close' }).click()
  await expect(page).not.toHaveURL(/task=/)
  await page.goBack()
  await expect(page).toHaveURL(/\/workflows$/)
})

test('the dashboard without them stays the dashboard, and keeps its address clean', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!)
  await mockSocket(page)
  await page.goto(`${baseURL}/?environment=env-1`)
  await expect(page.getByRole('heading', { name: 'Recent tasks' })).toBeVisible()
  await expect(page).toHaveURL(/\/\?environment=env-1$/)

  await page.goto(`${baseURL}/`)
  await expect(page.getByRole('heading', { name: 'Recent tasks' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'View all' })).toHaveAttribute('href', /\/runs$/)
  expect(new URL(page.url()).search).toBe('')
})
