import { test, expect, type Route } from '@playwright/test'
import { healthy, mockKanchi, mockSocket, taskEvent } from './support/kanchi'

const withRows = {
  data: [taskEvent('a', { task_name: 'jobs.a' })],
  pagination: { page: 0, limit: 10, total: 1, total_pages: 1, has_next: false, has_prev: false },
}

test('before the first answer the dashboard shows loading, not zero', async ({ page, baseURL }) => {
  const held: Route[] = []
  const hold = (route: Route) => {
    held.push(route)
  }
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': hold,
    '/api/tasks/failed/recent': hold,
    '/api/workers': hold,
    '/api/health': hold,
  })
  await mockSocket(page, { accept: false })
  await page.goto(`${baseURL}/`)

  await expect(page.getByText('Loading the latest tasks…')).toBeVisible()
  await expect(page.getByTestId('issue-summary-counts').first()).toHaveAttribute('data-state', 'loading')
  await expect(page.getByTestId('workers-status')).toHaveText('Checking workers…')
  await expect(page.getByText('0 unresolved')).toHaveCount(0)
  await expect(page.getByText('No results.')).toHaveCount(0)
  await expect(page.getByText('No task events recorded yet.')).toHaveCount(0)
  await expect(page.getByTestId('connection-status')).toHaveAttribute('data-status', 'checking')

  // The task list says the same while its first answer is outstanding.
  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: 'Tasks' }).click()
  await expect(page.getByText('Loading tasks…')).toBeVisible()
  await expect(page.getByText('No task events recorded yet.')).toHaveCount(0)
  await Promise.all(held.map(route => route.fulfill({ json: [] }).catch(() => {})))
})

test('with the backend unreachable the page says so instead of showing an empty install', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!)
  await page.route(`${baseURL}/api/**`, route => route.abort('connectionrefused'))
  await mockSocket(page, { accept: false })
  await page.goto(`${baseURL}/`)

  const banner = page.getByTestId('freshness-banner')
  await expect(banner).toHaveAttribute('data-kind', 'unreachable')
  await expect(banner).toContainText('nothing has loaded yet')
  await expect(page.getByText('Kanchi could not load the latest tasks.')).toBeVisible()
  await expect(page.getByTestId('issue-summary-counts').first()).toHaveAttribute('data-state', 'error')
  await expect(page.getByTestId('workers-status')).toContainText('Workers unavailable')
  await expect(page.getByTestId('connection-status')).toHaveAttribute('data-status', 'kanchi-unreachable')
  await expect(page.getByText('0 unresolved')).toHaveCount(0)
})

test('when a refresh fails the last data stays, with the time it was fetched', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, { '/api/events/recent': withRows, '/api/health': healthy() })
  await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await expect(page.getByRole('cell', { name: 'jobs.a', exact: true })).toBeVisible()
  await expect(page.getByTestId('table-freshness')).toContainText('Updated')

  api.set('/api/events/recent', route => route.abort('connectionrefused'))
  api.set('/api/health', route => route.abort('connectionrefused'))
  // Pausing the table refetches it.
  await page.getByTestId('live-toggle').click()
  await expect(page.getByTestId('table-freshness')).toContainText('Could not refresh')
  await expect(page.getByTestId('table-freshness')).toContainText('Showing data from')
  await expect(page.getByRole('cell', { name: 'jobs.a', exact: true })).toBeVisible()
  await expect(page.getByTestId('freshness-banner')).toContainText('Showing data from')
  // The navbar does not wait for its next health poll to agree.
  await expect(page.getByTestId('connection-status')).toHaveAttribute('data-status', 'kanchi-unreachable', { timeout: 3000 })
})

test('a rejected request is told apart from an unreachable backend', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': route => route.fulfill({ status: 403, json: { detail: 'Forbidden' } }),
    '/api/health': healthy(),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)
  const banner = page.getByTestId('freshness-banner')
  await expect(banner).toHaveAttribute('data-kind', 'rejected')
  await expect(banner).toContainText('rejected the request')
  await expect(page.getByTestId('connection-status')).not.toHaveAttribute('data-status', 'kanchi-unreachable')
})

test('with only the live connection down the page says live updates are down, and since when', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/events/recent': withRows, '/api/health': healthy() })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()
  await expect(page.getByTestId('freshness-banner')).toHaveCount(0)
  socket.accept(false)
  await socket.closeAll()
  const banner = page.getByTestId('freshness-banner')
  await expect(banner).toHaveAttribute('data-kind', 'live-down')
  await expect(banner).toContainText(/Live updates are down since \d/)
  await expect(page.getByRole('cell', { name: 'jobs.a', exact: true })).toBeVisible()
})
