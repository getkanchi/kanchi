import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'
import metadata from './fixtures/workflow-metadata.json' with { type: 'json' }

type Config = { id: string, name: string, action_type: string, usage_count: number, config: Record<string, unknown> }

async function mockApi(page: Page, baseURL: string | undefined) {
  const configs: Config[] = [
    { id: 'slack-1', name: 'Ops Slack', action_type: 'slack.notify', usage_count: 0, config: { webhook_url: 'https://hooks.slack.com/…ab9z', webhook_url_set: true } },
  ]
  const requests: { actionTests: unknown[], saved: unknown[] } = { actionTests: [], saved: [] }
  await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
  await page.route('**/api/workflows/metadata', route => route.fulfill({ json: metadata }))
  await page.route('**/api/action-configs**', async (route) => {
    const type = new URL(route.request().url()).searchParams.get('action_type')
    return route.fulfill({ json: configs.filter(c => !type || c.action_type === type) })
  })
  await page.route('**/api/workflows/actions/test', (route) => {
    requests.actionTests.push(route.request().postDataJSON())
    return route.fulfill({ json: {
      action_type: 'slack.notify', status: 'success', error_message: null, duration_ms: 12,
      result: { message: 'sample', webhook_url: 'https://hooks.slack.com/…ab9z', channel: null },
    } })
  })
  await page.route('**/api/workflows', (route) => {
    if (route.request().method() !== 'POST') return route.fulfill({ json: [] })
    requests.saved.push(route.request().postDataJSON())
    return route.fulfill({ status: 201, json: { id: 'new-wf', ...route.request().postDataJSON() } })
  })
  return requests
}

test('a workflow can be built with each action, and a Slack action tested', async ({ page, baseURL }) => {
  const requests = await mockApi(page, baseURL)
  const loaded = page.waitForResponse('**/api/workflows/metadata')
  await page.goto(`${baseURL}/workflows/new`)
  await loaded

  await page.getByPlaceholder('e.g., Alert on Critical Failures').fill('Payment failures')
  await page.getByText('Select a trigger event', { exact: true }).click()
  await page.getByRole('button', { name: /^Task Failed/ }).click()

  // Conditions offer only the fields task-failed events provide.
  await page.getByRole('button', { name: 'Add Condition', exact: true }).click()
  const field = page.getByRole('combobox', { name: 'Condition field' })
  await expect(field.locator('option', { hasText: 'Exception type' })).toHaveCount(1)
  await expect(field.locator('option', { hasText: 'Runtime (seconds)' })).toHaveCount(0)
  await expect(field.locator('option', { hasText: 'State' })).toHaveCount(0)
  await field.selectOption('queue')
  await page.getByRole('combobox', { name: 'Condition operator' }).selectOption('in')
  await page.getByLabel('Value for Queue').fill('billing, payments')
  await expect(page.getByText(/task_send_sent_event = True/)).toBeVisible()

  // Retry
  await page.getByRole('button', { name: 'Add Action', exact: true }).click()
  await page.getByRole('button', { name: /^Retry Task/ }).click()
  const retry = page.getByRole('dialog', { name: 'Configure Retry Task' })
  await expect(retry.getByRole('button', { name: /Send test/ })).toHaveCount(0)
  await retry.getByLabel('Delay (seconds)').fill('60')
  await retry.getByRole('button', { name: 'Save', exact: true }).click()

  // Slack
  await page.getByRole('button', { name: 'Add Action', exact: true }).click()
  await page.getByRole('button', { name: /^Slack Notification/ }).click()
  const slack = page.getByRole('dialog', { name: 'Configure Slack Notification' })
  await slack.getByLabel('Slack webhook *').selectOption('slack-1')
  await slack.getByLabel('Message *').fill('{{task_name}} failed: {{exception}}')
  await slack.getByRole('button', { name: 'Send test', exact: true }).click()
  await expect(slack.getByRole('status')).toHaveText('Delivered')
  expect(requests.actionTests[0]).toEqual({
    type: 'slack.notify',
    params: { config_id: 'slack-1', template: '{{task_name}} failed: {{exception}}', include_context: true },
    trigger_type: 'task.failed',
  })
  await slack.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByText('Slack webhook: Ops Slack', { exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect.poll(() => requests.saved.length).toBe(1)
  const saved = requests.saved[0] as { trigger: { type: string }, conditions: unknown, actions: { type: string, params: unknown }[] }
  expect(saved.trigger.type).toBe('task.failed')
  expect(saved.conditions).toEqual({
    operator: 'AND',
    conditions: [{ field: 'queue', operator: 'in', value: 'billing, payments' }],
  })
  expect(saved.actions.map(a => [a.type, a.params])).toEqual([
    ['task.retry', { delay_seconds: 60, max_retries: 10 }],
    ['slack.notify', { config_id: 'slack-1', template: '{{task_name}} failed: {{exception}}', include_context: true }],
  ])
})

test('the reason a save was refused is shown', async ({ page, baseURL }) => {
  await mockApi(page, baseURL)
  await page.route('**/api/workflows', route => route.fulfill({
    status: 400, json: { detail: 'Action 1: Retry Task: Delay (seconds) must be at least 0' },
  }))
  await page.goto(`${baseURL}/workflows/new`)
  await page.getByPlaceholder('e.g., Alert on Critical Failures').fill('Bad')
  await page.getByText('Select a trigger event', { exact: true }).click()
  await page.getByRole('button', { name: /^Task Failed/ }).click()
  await page.getByRole('button', { name: 'Add Action', exact: true }).click()
  await page.getByRole('button', { name: /^Retry Task/ }).click()
  await page.getByRole('dialog').getByRole('button', { name: 'Save', exact: true }).click()
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByText('Action 1: Retry Task: Delay (seconds) must be at least 0')).toBeVisible()
})
