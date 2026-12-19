import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket } from './support/kanchi'

// Workflow runs arrive on the WebSocket as they are recorded (`kanchi-workflow-run`,
// docs/websocket-protocol.md). The pages add them as they come; after a reconnect they fetch
// again, since runs recorded while the socket was down never arrive.

const minutesAgo = (n: number) => new Date(Date.now() - n * 60_000).toISOString()
const SLACK_ERROR = 'Action slack.notify failed: Slack returned HTTP 500'

function workflow(overrides: Record<string, unknown> = {}) {
  return {
    id: 'w1',
    name: 'Alert on failed charges',
    enabled: true,
    trigger: { type: 'task.failed' },
    conditions: { operator: 'AND', conditions: [{ field: 'task_name', operator: 'equals', value: 'billing.tasks.charge_subscription' }] },
    actions: [{ type: 'slack.notify', params: { config_id: 'c1', template: '{{task_name}} failed' } }],
    priority: 100,
    cooldown_seconds: 0,
    execution_count: 1,
    success_count: 1,
    failure_count: 0,
    created_at: minutesAgo(600),
    updated_at: minutesAgo(600),
    recent_runs: [],
    ...overrides,
  }
}

function run(id: number, status: string, ago: number) {
  const failed = status === 'failed'
  return {
    id,
    workflow_id: 'w1',
    triggered_at: minutesAgo(ago),
    trigger_type: 'task.failed',
    trigger_event: { task_id: `t-${id}`, task_name: 'billing.tasks.charge_subscription', hostname: 'worker-1@host', queue: 'billing' },
    status,
    actions_executed: status === 'running'
      ? []
      : [failed
          ? { action_type: 'slack.notify', status: 'failed', error_message: 'Slack returned HTTP 500', duration_ms: 3 }
          : { action_type: 'slack.notify', status: 'success', result: { message: 'charge_subscription failed' }, duration_ms: 2 }],
    error_message: failed ? SLACK_ERROR : null,
    duration_ms: status === 'running' ? null : 5,
  }
}

const live = (record: ReturnType<typeof run>) => ({ ...record, event_type: 'kanchi-workflow-run' })
const configs = [{ id: 'c1', name: '#payments', action_type: 'slack.notify', config: {} }]

test('a run shows on the workflow page as it starts and as it ends; a reconnect fetches again', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, {
    '/api/workflows/w1': workflow(),
    '/api/workflows/w1/executions': [run(11, 'completed', 5)],
    '/api/action-configs': configs,
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/workflows/w1`)
  await socket.negotiated()

  const state = page.getByTestId('workflow-state')
  await expect(state.getByRole('heading', { name: 'Its last run went through' })).toBeVisible()
  const runs = page.locator('[id^="run-"]')
  await expect(runs).toHaveCount(1)

  // It starts: on top, and the sentence waits for its outcome.
  socket.send(live(run(12, 'running', 0)))
  await expect(runs).toHaveCount(2)
  await expect(runs.first()).toHaveAttribute('id', 'run-12')
  await expect(runs.first()).toContainText('Running its actions now.')
  await expect(runs.first()).toHaveAttribute('data-state', 'running')
  await expect(state.getByRole('heading', { name: 'Its last run went through' })).toBeVisible()

  // It ends: the same run, replaced, and the sentence says it failed. The workflow is read
  // again for its counts; the runs are not.
  api.set('/api/workflows/w1', workflow({ execution_count: 2, failure_count: 1 }))
  socket.send(live(run(12, 'failed', 0)))
  await expect(state.getByRole('heading', { name: 'Its last run failed' })).toBeVisible()
  await expect(state).toContainText(SLACK_ERROR)
  await expect(runs).toHaveCount(2)
  await expect(runs.first()).toContainText('Slack #payments: HTTP 500')
  await expect.poll(() => api.count('/api/workflows/w1')).toBe(2)
  expect(api.count('/api/workflows/w1/executions')).toBe(1)

  // A run another workflow recorded is not this page's.
  socket.send({ ...live(run(13, 'completed', 0)), workflow_id: 'w2' })
  await page.waitForTimeout(300)
  await expect(runs).toHaveCount(2)

  // The socket drops; a run is recorded meanwhile. The reconnect fetches the runs again.
  api.set('/api/workflows/w1/executions', [run(14, 'completed', 0), run(12, 'failed', 1), run(11, 'completed', 6)])
  await socket.closeAll(1012)
  await socket.negotiated(2)
  await expect.poll(() => api.count('/api/workflows/w1/executions')).toBe(2)
  await expect(runs).toHaveCount(3)
  await expect(state.getByRole('heading', { name: 'Its last run went through' })).toBeVisible()
})

test('the list turns red when a run fails, without fetching it again', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, {
    '/api/workflows': [workflow({ recent_runs: [{ id: 11, status: 'completed', triggered_at: minutesAgo(5), error_message: null }] })],
    '/api/action-configs': configs,
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/workflows`)
  await socket.negotiated()

  const headline = page.getByTestId('workflows-headline')
  const row = page.getByTestId('workflow-row')
  await expect(headline).toContainText('No workflow failed on its last run')
  await expect(row).toHaveAttribute('data-state', 'on')

  // Still going: no outcome yet, so nothing changes colour.
  socket.send(live(run(12, 'running', 0)))
  await expect(page.getByRole('img', { name: /Latest runs, oldest first/ })).toHaveAttribute('aria-label', /running/)
  await expect(row).toHaveAttribute('data-state', 'on')

  socket.send(live(run(12, 'failed', 0)))
  await expect(headline).toContainText('“Alert on failed charges” failed on its last run')
  await expect(headline).toContainText(SLACK_ERROR)
  await expect(headline).toContainText('It failed 1 of its last 2 runs.')
  await expect(row).toHaveAttribute('data-state', 'failed')
  await expect(headline.getByRole('link', { name: 'Show the run' })).toHaveAttribute('href', /\/workflows\/w1\?run=12$/)
  expect(api.count('/api/workflows')).toBe(1)

  // After a reconnect the list is read again, so a run recorded meanwhile is not missed.
  await socket.closeAll(1012)
  await socket.negotiated(2)
  await expect.poll(() => api.count('/api/workflows')).toBe(2)
})
