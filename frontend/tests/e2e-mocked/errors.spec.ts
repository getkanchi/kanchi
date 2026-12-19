import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket } from './support/kanchi'

test('an unknown page shows the error page with a way back', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!)
  await mockSocket(page)
  await page.goto(`${baseURL}/no-such-page`)
  await expect(page.getByRole('heading', { name: 'This page does not exist' })).toBeVisible()
  await page.getByRole('button', { name: 'Back to the dashboard' }).click()
  await expect(page).toHaveURL(/\/(\?.*)?$/)
})

test('an action the backend rejects is reported, not swallowed', async ({ page, baseURL }) => {
  const failure = {
    task_id: 'f1', task_name: 'billing.capture', event_type: 'task-failed', timestamp: new Date().toISOString(),
    hostname: 'celery@a', routing_key: 'default', args: [], kwargs: {}, retries: 0,
  }
  await mockKanchi(page, baseURL!, {
    '/api/events/f1': [failure],
    '/api/tasks/f1/progress': { task_id: 'f1', latest: null, history: [], steps: [] },
    '/api/tasks/f1/resolve': route => route.fulfill({ status: 403, json: { detail: 'Read-only account' } }),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/tasks/f1`)
  await page.getByRole('button', { name: 'Resolve', exact: true }).click()
  const alert = page.getByRole('alert')
  await expect(alert).toContainText('Kanchi could not change the resolution.')
  await expect(alert).toContainText('may not')
})
