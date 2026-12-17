import { test, expect } from '@playwright/test'
import { healthy, mockKanchi, mockSocket, taskEvent, worker } from './support/kanchi'

test('a new install shows the first-run checklist instead of a green zero', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, {
    '/api/health': healthy({ broker_connected: true, last_event_at: null, workers_online: 0, broker_url: 'redis://redis:6379/0' }),
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/`)

  const checklist = page.getByTestId('first-run-checklist')
  await expect(checklist).toBeVisible()
  await expect(page.getByTestId('dashboard-headline')).toHaveCount(0)
  await expect(page.getByTestId('step-broker')).toHaveAttribute('data-state', 'done')
  await expect(page.getByTestId('step-events')).toHaveAttribute('data-state', 'pending')
  await expect(page.getByTestId('step-workers')).toHaveAttribute('data-state', 'pending')
  await expect(checklist).toContainText('celery -A your_app worker -E')
  await expect(checklist).toContainText('worker_send_task_events = True')

  // Events get enabled: the checklist ticks over on its own.
  api.set('/api/health', healthy({ last_event_at: new Date().toISOString(), workers_online: 1 }))
  api.set('/api/workers', [worker('celery@a')])
  await expect(page.getByTestId('step-events')).toHaveAttribute('data-state', 'done', { timeout: 15_000 })
  await expect(page.getByTestId('step-workers')).toHaveAttribute('data-state', 'done', { timeout: 15_000 })

  // The first task arrives live and the dashboard takes over.
  await socket.connected()
  socket.send(taskEvent('first', { task_name: 'jobs.first', event_type: 'task-received' }))
  await expect(page.getByTestId('recent-tasks').getByRole('link', { name: /first/ })).toHaveAttribute('href', /\/tasks\/first$/)
  await expect(checklist).toHaveCount(0)
})

test('a backend that does not report broker or events shows those steps as not known', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/health': { status: 'healthy', monitor_running: true } })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await expect(page.getByTestId('step-broker')).toHaveAttribute('data-state', 'unknown')
  await expect(page.getByTestId('step-events')).toHaveAttribute('data-state', 'unknown')
})

test('a filtered view with no matches is not mistaken for a new install', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/health': healthy() })
  await mockSocket(page)
  await page.goto(`${baseURL}/?search=nothing-matches`)
  await expect(page.getByText('No tasks match these filters.')).toBeVisible()
  await expect(page.getByTestId('first-run-checklist')).toHaveCount(0)
})
