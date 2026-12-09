import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, taskEvent } from './support/kanchi'

const ID = 'c0ffee00-1111-4222-8333-944455556666'
const noProgress = { task_id: ID, latest: null, steps: [], history: [] }

test('an unknown task says not found', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    [`/api/events/${ID}`]: route => route.fulfill({ status: 404, json: { detail: 'Task not found' } }),
    [`/api/tasks/${ID}/progress`]: noProgress,
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/tasks/${ID}`)
  await expect(page.getByTestId('task-load-error')).toHaveAttribute('data-kind', 'not-found')
  await expect(page.getByText('Task not found')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Try again' })).toHaveCount(0)
})

test('a network failure is not called "Task not found"', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, {
    [`/api/events/${ID}`]: route => route.abort('connectionrefused'),
    [`/api/tasks/${ID}/progress`]: noProgress,
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/tasks/${ID}`)
  const error = page.getByTestId('task-load-error')
  await expect(error).toHaveAttribute('data-kind', 'unreachable')
  await expect(error).toContainText('Could not reach the Kanchi backend')
  await expect(page.getByText('Task not found')).toHaveCount(0)

  api.set(`/api/events/${ID}`, [taskEvent(ID, { task_name: 'billing.capture' })])
  await page.getByRole('button', { name: 'Try again' }).click()
  await expect(page.getByRole('heading', { name: 'billing.capture' })).toBeVisible()
})

test('a rejected request says so', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    [`/api/events/${ID}`]: route => route.fulfill({ status: 403, json: { detail: 'Forbidden' } }),
    [`/api/tasks/${ID}/progress`]: noProgress,
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/tasks/${ID}`)
  await expect(page.getByTestId('task-load-error')).toHaveAttribute('data-kind', 'rejected')
})

test('the page follows live events for its task', async ({ page, baseURL }) => {
  const started = new Date(Date.now() - 5000).toISOString()
  await mockKanchi(page, baseURL!, {
    [`/api/events/${ID}`]: [taskEvent(ID, { task_name: 'billing.capture', event_type: 'task-started', timestamp: started, runtime: null })],
    [`/api/tasks/${ID}/progress`]: noProgress,
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/tasks/${ID}`)
  await socket.connected()
  await expect(page.getByRole('heading', { name: 'billing.capture' })).toBeVisible()
  await expect(page.getByText('Running').first()).toBeVisible()

  socket.send(taskEvent('someone-else', { event_type: 'task-failed' }))
  socket.send(taskEvent(ID, { task_name: 'billing.capture', event_type: 'task-failed', timestamp: new Date().toISOString(), exception: 'GatewayTimeout()' }))
  await expect(page.getByText('Failed').first()).toBeVisible()
  await page.getByRole('tab', { name: 'Timeline' }).click()
  const timeline = page.getByRole('tabpanel')
  await expect(timeline.getByText('FAILED', { exact: true })).toBeVisible()
  await expect(timeline.getByText('STARTED', { exact: true })).toBeVisible()
})

test('a failed task without progress events shows no Progress card', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    [`/api/events/${ID}`]: [taskEvent(ID, { event_type: 'task-failed', exception: 'GatewayTimeout()' })],
    [`/api/tasks/${ID}/progress`]: noProgress,
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/tasks/${ID}`)
  await expect(page.getByText('Task Information')).toBeVisible()
  await expect(page.getByTestId('task-progress')).toHaveCount(0)
  await expect(page.getByText('Awaiting first progress update')).toHaveCount(0)
})

test('a task that reports progress shows the Progress card', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    [`/api/events/${ID}`]: [taskEvent(ID, { event_type: 'task-started' })],
    [`/api/tasks/${ID}/progress`]: {
      task_id: ID,
      latest: { task_id: ID, task_name: 't', progress: 40, timestamp: new Date().toISOString(), message: 'Importing rows', event_type: 'kanchi-task-progress' },
      steps: [],
      history: [],
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/tasks/${ID}`)
  await expect(page.getByTestId('task-progress')).toContainText('40%')
  await expect(page.getByTestId('task-progress')).toContainText('Importing rows')
})
