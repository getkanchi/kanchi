import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, NOW, taskEvent } from './support/kanchi'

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
  await expect(page.getByRole('heading', { name: 'capture' })).toBeVisible()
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
  await expect(page.getByRole('heading', { name: 'capture' })).toBeVisible()
  await expect(page.getByText('Running').first()).toBeVisible()

  socket.send(taskEvent('someone-else', { event_type: 'task-failed' }))
  socket.send(taskEvent(ID, { task_name: 'billing.capture', event_type: 'task-failed', timestamp: new Date().toISOString(), exception: 'GatewayTimeout()' }))
  await expect(page.getByText('Failed').first()).toBeVisible()
  await expect(page.getByTestId('run-error')).toContainText('GatewayTimeout')
  // Its timeline is drawn from the events it has now: started, then failed.
  const timeline = page.getByTestId('run-timeline')
  await expect(timeline).toContainText('Run')
  await expect(timeline).toContainText('1.20 s')
})

test('a failed task without progress events shows no Progress card', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    [`/api/events/${ID}`]: [taskEvent(ID, { event_type: 'task-failed', exception: 'GatewayTimeout()' })],
    [`/api/tasks/${ID}/progress`]: noProgress,
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/tasks/${ID}`)
  await expect(page.getByText('Every run of this task')).toBeVisible()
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

test('typed arguments read as the Python that builds them; one Kanchi could not read is filled in before a rerun', async ({ page, baseURL }) => {
  const args = [
    { __type__: 'datetime', __value__: '2024-01-02T03:04:05+00:00' },
    { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'unreadable', original: '<Order object at 0x10>', message: 'Kanchi could not rebuild this value.' },
  ]
  const failed = taskEvent(ID, { task_name: 'billing.capture', event_type: 'task-failed', exception: 'GatewayTimeout()', args, kwargs: {} })
  const submitted: unknown[] = []
  await mockKanchi(page, baseURL!, {
    [`/api/events/${ID}`]: [failed],
    [`/api/tasks/${ID}/progress`]: noProgress,
    '/api/task-actions/rerun/preflight': {
      total: 1, ready_count: 0, unavailable_count: 0, replayable_count: 0, repairable_count: 1, blocked_count: 0, max_selection_size: 100,
      items: [{
        task_id: ID, task_name: 'billing.capture', ready: true, review_state: 'repairable', reason_code: null, reason: null, task: failed,
        baseline: { args, kwargs: {}, source: 'observed_task_inputs', source_version: null },
        target: { task_name: 'billing.capture', queue: null, routing_key: null, exchange: null, queue_source: 'unknown', note: null },
        required_replacements: [{ path: '$.args[1]', reason_code: 'unreadable', message: 'Replace it.' }],
        fingerprint: 'fp-1',
      }],
    },
    '/api/task-actions/rerun': async (route) => {
      submitted.push(route.request().postDataJSON())
      await route.fulfill({ json: {
        id: 'a-1', action_type: 'rerun', status: 'completed', initiated_by_current_session: true, created_at: NOW, original_task_ids: [ID],
        items: [{ id: 1, original_task_id: ID, outcome: 'created', rerun_task_id: 'r-1', rerun_task: null }], rerun_lifecycle_counts: {},
      } })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/tasks/${ID}`)

  // Kanchi could not read one value: the arguments stay the text Celery reported.
  const argsCard = page.getByTestId('run-arguments')
  await expect(argsCard).toContainText('[0] datetime.datetime.fromisoformat(\'2024-01-02T03:04:05+00:00\')')
  await expect(argsCard).toContainText('[1] <Order object at 0x10>')
  await expect(argsCard).not.toContainText('__type__')

  await page.getByRole('button', { name: 'Rerun', exact: true }).click()
  const editor = page.getByTestId('rerun-editor')
  await expect(editor).toContainText('Fill in what Kanchi could not read')
  await expect(editor.getByRole('textbox', { name: '[0]' })).toHaveValue('2024-01-02T03:04:05+00:00')
  await expect(editor.getByRole('button', { name: '1 missing value left' })).toBeDisabled()
  await editor.getByRole('textbox', { name: '[1], not readable' }).fill('ord_10')
  await editor.getByRole('button', { name: 'Rerun with these arguments' }).click()
  // The typed value goes back in the backend's two-key shape.
  await expect.poll(() => submitted).toEqual([{ items: [{ task_id: ID, decision: 'submit', fingerprint: 'fp-1', args: [args[0], 'ord_10'], kwargs: {} }] }])
  await expect(page.getByTestId('rerun-line')).toContainText('with the missing values filled in, running.')
})
