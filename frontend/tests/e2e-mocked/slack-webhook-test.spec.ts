import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket } from './support/kanchi'

const retention = { task_successful_days: 14, task_unsuccessful_days: 30, worker_events_days: 30, workflow_executions_days: 30, task_daily_stats_days: 365, inactive_sessions_days: 30 }
const schedule = { enabled: true, preset: 'daily', hour: 3, minute: 0, weekday: 0, month_day: 1, timezone: 'UTC' }
const never = { status: 'never', started_at: null, finished_at: null, total_deleted: 0, dry_run: false, error: null, results: [] }

function snapshot() {
  return { data_retention: retention, retention_schedule: schedule, retention_last_run: never }
}

const storedWebhook = {
  id: 'slack-1',
  name: 'Pager Alerts',
  action_type: 'slack.notify',
  usage_count: 0,
  config: { webhook_url: 'https://hooks.slack.com/…ab9z', webhook_url_set: true },
}

function success() {
  return {
    action_type: 'slack.notify',
    status: 'success',
    result: { message: 'Hello I am Kanchi', webhook_url: 'https://hooks.slack.com/…new' },
    error_message: null,
    duration_ms: 5,
  }
}

test('a new Slack webhook can be tested before it is saved', async ({ page, baseURL }) => {
  const tested: unknown[] = []
  await mockKanchi(page, baseURL!, {
    '/api/config': snapshot(),
    '/api/action-configs': [],
    '/api/workflows': [],
    '/api/action-configs/test': (route) => {
      tested.push(route.request().postDataJSON())
      return route.fulfill({ json: success() })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/settings/workspace`)
  await page.getByRole('button', { name: 'New webhook' }).click()

  const form = page.getByTestId('slack-webhook-form')
  const testButton = form.getByRole('button', { name: 'Test', exact: true })
  await expect(testButton).toBeDisabled()
  await form.getByLabel('Name', { exact: true }).fill('#payments')
  await expect(testButton).toBeDisabled()

  await form.getByLabel('Webhook URL').fill('https://hooks.slack.com/services/T/B/new')
  await expect(testButton).toBeEnabled()
  await testButton.click()

  await expect(form.getByRole('status')).toHaveText('Delivered')
  expect(tested).toEqual([{ webhook_url: 'https://hooks.slack.com/services/T/B/new' }])
})

test('a stored Slack webhook is tested through its config id when the URL is left empty', async ({ page, baseURL }) => {
  const tested: unknown[] = []
  await mockKanchi(page, baseURL!, {
    '/api/config': snapshot(),
    '/api/action-configs': [storedWebhook],
    '/api/workflows': [],
    '/api/action-configs/test': (route) => {
      tested.push(route.request().postDataJSON())
      return route.fulfill({ json: success() })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/settings/workspace`)
  await page.getByRole('button', { name: 'Edit', exact: true }).click()

  const form = page.getByTestId('slack-webhook-form')
  await form.getByRole('button', { name: 'Test', exact: true }).click()

  await expect(form.getByRole('status')).toHaveText('Delivered')
  expect(tested).toEqual([{ config_id: 'slack-1' }])
})

test('a failed Test says why the webhook was not delivered', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/config': snapshot(),
    '/api/action-configs': [],
    '/api/workflows': [],
    '/api/action-configs/test': route => route.fulfill({ json: {
      action_type: 'slack.notify',
      status: 'failed',
      result: null,
      error_message: 'Slack returned HTTP 500',
      duration_ms: 8,
    } }),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/settings/workspace`)
  await page.getByRole('button', { name: 'New webhook' }).click()

  const form = page.getByTestId('slack-webhook-form')
  await form.getByLabel('Name', { exact: true }).fill('#payments')
  await form.getByLabel('Webhook URL').fill('https://hooks.slack.com/services/T/B/new')
  await form.getByRole('button', { name: 'Test', exact: true }).click()

  await expect(form.getByRole('status')).toHaveText('Slack returned HTTP 500')
})
