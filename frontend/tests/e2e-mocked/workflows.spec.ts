import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket } from './support/kanchi'

// The workflow list (one sentence, a row per workflow with its latest runs) and one workflow's
// page (what it does, its runs). What the list says comes from GET /api/workflows' recent_runs.

const minutesAgo = (n: number) => new Date(Date.now() - n * 60_000).toISOString()
const mark = (id: number, status: string, ago: number, error: string | null = null) => ({ id, status, triggered_at: minutesAgo(ago), error_message: error })
const SLACK_ERROR = 'Action slack.notify failed: Slack returned HTTP 500'

function workflow(id: string, name: string, overrides: Record<string, unknown> = {}) {
  return {
    id,
    name,
    enabled: true,
    trigger: { type: 'task.failed' },
    conditions: { operator: 'AND', conditions: [{ field: 'task_name', operator: 'equals', value: 'billing.tasks.charge_subscription' }] },
    actions: [{ type: 'slack.notify', params: { config_id: 'c1', template: '{{task_name}} failed' } }],
    priority: 100,
    cooldown_seconds: 0,
    execution_count: 2,
    success_count: 1,
    failure_count: 1,
    created_at: minutesAgo(600),
    updated_at: minutesAgo(600),
    recent_runs: [],
    ...overrides,
  }
}

function execution(id: number, status: string, ago: number) {
  const failed = status === 'failed'
  return {
    id,
    workflow_id: 'w1',
    triggered_at: minutesAgo(ago),
    trigger_type: 'task.failed',
    trigger_event: { task_id: `t-${id}`, task_name: 'billing.tasks.charge_subscription', hostname: 'worker-1@host', queue: 'billing' },
    status,
    actions_executed: [failed
      ? { action_type: 'slack.notify', status: 'failed', error_message: 'Slack returned HTTP 500', duration_ms: 3 }
      : { action_type: 'slack.notify', status: 'success', result: { message: 'charge_subscription failed' }, duration_ms: 2 }],
    error_message: failed ? SLACK_ERROR : null,
    duration_ms: 5,
  }
}

const configs = [{ id: 'c1', name: '#payments', action_type: 'slack.notify', config: {} }]

test('a workflow that failed on its last run is named, and Show the run opens that run', async ({ page, baseURL }) => {
  const failing = workflow('w1', 'Alert on failed charges', { recent_runs: [mark(12, 'failed', 1, SLACK_ERROR), mark(11, 'completed', 5)] })
  const off = workflow('w2', 'Nightly export check', { enabled: false, recent_runs: [mark(3, 'failed', 90, SLACK_ERROR)] })
  await mockKanchi(page, baseURL!, {
    '/api/workflows': [failing, off],
    '/api/action-configs': configs,
    '/api/workflows/w1': { ...failing, recent_runs: undefined },
    '/api/workflows/w1/executions': [execution(12, 'failed', 1), execution(11, 'completed', 5)],
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workflows`)

  const headline = page.getByTestId('workflows-headline')
  await expect(headline).toContainText('“Alert on failed charges” failed on its last run')
  await expect(headline).toContainText(SLACK_ERROR)
  await expect(headline).toContainText('It failed 1 of its last 2 runs.')

  const rows = page.getByTestId('workflow-row')
  await expect(rows.nth(0)).toHaveAttribute('data-state', 'failed')
  await expect(rows.nth(0)).toContainText('name is charge_subscription')
  await expect(rows.nth(0)).toContainText('Slack #payments')
  // Off is a decision: its old failure is not red, and it is not named.
  await expect(rows.nth(1)).toHaveAttribute('data-state', 'off')

  await headline.getByRole('link', { name: 'Show the run' }).click()
  await expect(page).toHaveURL(/\/workflows\/w1\?run=12$/)
  await expect(page.getByTestId('workflow-state').getByRole('heading', { name: 'Its last run failed' })).toBeVisible()
  const opened = page.locator('#run-12')
  await expect(opened.getByRole('button')).toHaveAttribute('aria-expanded', 'true')
  await expect(opened).toContainText('Slack #payments: HTTP 500')
  await expect(opened.getByRole('link', { name: 'charge_subscription' })).toHaveAttribute('href', /\/tasks\/t-12$/)
  await expect(page.locator('#run-11').getByRole('button')).toHaveAttribute('aria-expanded', 'false')
})

test('calm says what proves it, and the switch turns a workflow off', async ({ page, baseURL }) => {
  const one = workflow('w1', 'Alert on failed charges', { recent_runs: [mark(3, 'completed', 2)] })
  let sent: unknown = null
  await mockKanchi(page, baseURL!, {
    '/api/workflows': [one],
    '/api/workflows/w1': async (route) => {
      sent = route.request().postDataJSON()
      await route.fulfill({ json: { ...one, recent_runs: undefined, enabled: false } })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workflows`)

  const headline = page.getByTestId('workflows-headline')
  await expect(headline).toContainText('No workflow failed on its last run')
  await expect(headline).toContainText('The only workflow is on. The last one ran at')

  await page.getByRole('switch', { name: 'Alert on failed charges' }).click()
  await expect.poll(() => sent).toEqual({ enabled: false })
  await expect(page.getByRole('switch', { name: 'Alert on failed charges' })).not.toBeChecked()
  await expect(headline).toContainText('The only workflow is off')
  // The answer has no runs in it; the row keeps the ones it had.
  await expect(page.getByRole('img', { name: /Latest runs, oldest first/ })).toBeAttached()
})

test('with no workflow the page says what one does and how to make one', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/workflows': [] })
  await mockSocket(page)
  await page.goto(`${baseURL}/workflows`)
  await expect(page.getByRole('heading', { name: 'No workflows yet' })).toBeVisible()
  await expect(page.getByTestId('workflows-headline')).toHaveCount(0)
  await expect(page.getByRole('link', { name: 'New workflow' })).toHaveAttribute('href', /\/workflows\/new$/)
})

test('a workflow is deleted from its page', async ({ page, baseURL }) => {
  const one = workflow('w1', 'Alert on failed charges', { conditions: null, max_executions_per_hour: 6 })
  let deleted = false
  const mock = await mockKanchi(page, baseURL!, {
    '/api/workflows': [one],
    '/api/workflows/w1/executions': [],
    '/api/workflows/w1': async (route) => {
      if (route.request().method() === 'DELETE') {
        deleted = true
        mock.set('/api/workflows', [])
        await route.fulfill({ status: 204, body: '' })
        return
      }
      await route.fulfill({ json: one })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workflows/w1`)

  await expect(page.getByTestId('workflow-state').getByRole('heading', { name: 'It has not run yet' })).toBeVisible()
  const definition = page.getByRole('region', { name: 'What it does' })
  await expect(definition).toContainText('Task failed')
  await expect(definition).toContainText('At most 6 runs an hour.')

  await page.getByRole('button', { name: 'Delete', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Delete Alert on failed charges?' })
  await expect(dialog).toContainText('cannot be brought back')
  await dialog.getByRole('button', { name: 'Delete workflow' }).click()
  await expect(page).toHaveURL(/\/workflows$/)
  expect(deleted).toBe(true)
  await expect(page.getByRole('heading', { name: 'No workflows yet' })).toBeVisible()
})
