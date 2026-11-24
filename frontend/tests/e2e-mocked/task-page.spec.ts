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

test('typed arguments read as values, and a rerun with an unknown queue says what will route it', async ({ page, baseURL }) => {
  const args = [
    { __type__: 'datetime', __value__: '2024-01-02T03:04:05+00:00' },
    { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'unreadable', original: '<Order object at 0x10>', message: 'Kanchi could not rebuild this value.' },
  ]
  const failed = taskEvent(ID, { task_name: 'billing.capture', event_type: 'task-failed', exception: 'GatewayTimeout()', args, kwargs: {} })
  const note = 'Kanchi has not seen which queue this task was sent to: Celery reports the queue only in task-sent events.'
  await mockKanchi(page, baseURL!, {
    [`/api/events/${ID}`]: [failed],
    [`/api/tasks/${ID}/progress`]: noProgress,
    '/api/task-actions/rerun/preflight': {
      total: 1, ready_count: 0, unavailable_count: 0, replayable_count: 0, repairable_count: 1, blocked_count: 0, max_selection_size: 100,
      items: [{
        task_id: ID, task_name: 'billing.capture', ready: true, review_state: 'repairable', reason_code: null, reason: null, task: failed,
        baseline: { args, kwargs: {}, source: 'observed_task_inputs', source_version: null },
        target: { task_name: 'billing.capture', queue: null, routing_key: null, exchange: null, queue_source: 'unknown', note },
        required_replacements: [{ path: '$.args[1]', reason_code: 'unreadable', message: 'Replace it.' }],
        fingerprint: 'fp-1',
      }],
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/tasks/${ID}`)
  await page.getByRole('tab', { name: 'Data' }).click()

  await expect(page.getByText('2024-01-02T03:04:05+00:00').first()).toBeVisible()
  await expect(page.getByTestId('typed-value-type').first()).toHaveText('datetime')
  await expect(page.getByTestId('payload-placeholder').first()).toHaveText('not readable')
  const argsCard = page.locator('div.border', { has: page.getByRole('heading', { name: 'Observed positional arguments' }) })
  await expect(argsCard).not.toContainText('__type__')

  await page.getByRole('button', { name: 'Rerun' }).first().click()
  const target = page.getByTestId('rerun-target')
  await expect(target).toContainText('not known')
  await expect(target).not.toContainText('default')
  await expect(page.getByTestId('rerun-target-note')).toHaveText(note)
})
