import { test, expect } from '@playwright/test'
import type { Page } from '@playwright/test'
import metadata from './fixtures/workflow-metadata.json' with { type: 'json' }

// An action's parameters open in its row of the list, never in a dialog: Add an action is a
// menu, the new action's row opens at once, and one row is open at a time.

async function openNewWorkflow(page: Page, baseURL: string | undefined) {
  await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
  await page.route('**/api/workflows/metadata', route => route.fulfill({ json: metadata }))
  const loaded = page.waitForResponse('**/api/workflows/metadata')
  await page.goto(`${baseURL}/workflows/new`)
  await loaded
}

async function add(page: Page, kind: RegExp) {
  await page.getByRole('button', { name: 'Add an action', exact: true }).click()
  await page.getByRole('menuitem', { name: kind }).click()
}

test('adding an action opens its parameters in its row, including after an existing action', async ({ page, baseURL }) => {
  await openNewWorkflow(page, baseURL)

  const actions = page.getByTestId('workflow-action')
  await page.getByRole('button', { name: 'Add an action', exact: true }).click()
  // Each kind says what it does.
  await expect(page.getByRole('menuitem', { name: /^Slack notification/ })).toContainText('Send a templated message to Slack')
  await page.getByRole('menuitem', { name: /^Retry task/ }).click()
  const retry = page.getByRole('group', { name: 'Retry task' })
  await expect(retry).toBeVisible()
  await expect(retry.getByLabel('Delay (seconds)')).toBeFocused()
  await retry.getByLabel('Delay (seconds)').fill('30')
  // What it will do follows the row as it is edited.
  await expect(page.getByTestId('workflow-editor-summary')).toContainText('Retry after 30 s')
  await retry.getByRole('button', { name: 'Add action', exact: true }).click()
  await expect(retry).toHaveCount(0)
  await expect(actions).toHaveCount(1)
  await expect(actions.first()).toContainText('Retry after 30 s')
  await expect(page.getByRole('button', { name: 'Change action 1', exact: true })).toBeFocused()

  // A new action closed without its required parameters is removed again.
  await add(page, /^Slack notification/)
  const slack = page.getByRole('group', { name: 'Slack notification' })
  await expect(slack).toBeVisible()
  await expect(slack.getByRole('button', { name: 'Add action', exact: true })).toBeDisabled()
  // The page stays usable while the row is open, so the summary says what Save would lack.
  await expect(page.getByTestId('workflow-editor-missing')).toContainText('Action 2: its Slack webhook and message')
  await expect(page.getByRole('button', { name: 'Create workflow', exact: true })).toBeDisabled()
  await slack.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(slack).toHaveCount(0)
  await expect(actions).toHaveCount(1)
  await expect(actions.first()).toContainText('Retry after 30 s')
  await expect(page.getByRole('dialog')).toHaveCount(0)
})

test('one row is open at a time, and Esc closes it', async ({ page, baseURL }) => {
  await openNewWorkflow(page, baseURL)
  const actions = page.getByTestId('workflow-action')

  await add(page, /^Retry task/)
  await page.getByRole('group', { name: 'Retry task' }).getByLabel('Delay (seconds)').fill('45')

  // Opening another closes the first one as it is.
  await add(page, /^Slack notification/)
  await expect(page.getByTestId('workflow-action-form')).toHaveCount(1)
  await expect(page.getByRole('group', { name: 'Slack notification' })).toBeVisible()
  await expect(actions.first()).toContainText('Retry after 45 s')

  // The Slack row lacks its webhook and message: changing the retry closes it and drops it.
  await page.getByRole('button', { name: 'Change action 1', exact: true }).click()
  await expect(actions).toHaveCount(1)
  const retry = page.getByRole('group', { name: 'Retry task' })
  await retry.getByLabel('Delay (seconds)').fill('90')
  // Esc puts it back as it was when the row opened.
  await page.keyboard.press('Escape')
  await expect(retry).toHaveCount(0)
  await expect(actions.first()).toContainText('Retry after 45 s')
})

test('the Slack action picks a saved webhook or adds one in place; Settings changes them', async ({ page, baseURL }) => {
  const configs = [
    { id: 'slack-1', name: '#ops', action_type: 'slack.notify', config: { webhook_url: 'https://hooks.slack.com/…ab9z', webhook_url_set: true } },
  ]
  const created: unknown[] = []
  await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
  await page.route('**/api/workflows/metadata', route => route.fulfill({ json: metadata }))
  await page.route('**/api/action-configs**', async (route) => {
    if (route.request().method() === 'POST') {
      const body = route.request().postDataJSON()
      created.push(body)
      const config = { id: 'slack-2', ...body, config: { webhook_url: 'https://hooks.slack.com/…new1', webhook_url_set: true } }
      configs.push(config)
      return route.fulfill({ status: 201, json: config })
    }
    return route.fulfill({ json: configs })
  })
  await page.goto(`${baseURL}/workflows/new`)
  await add(page, /^Slack notification/)
  const slack = page.getByRole('group', { name: 'Slack notification' })
  const webhook = slack.getByLabel('Slack webhook')

  await expect(slack.getByRole('link', { name: 'Manage webhooks in Settings' })).toHaveAttribute('href', /\/settings\/workspace#slack$/)
  await webhook.selectOption({ label: 'New webhook…' })
  const form = slack.getByRole('form', { name: 'New Slack webhook' })
  await expect(form.getByLabel('Name', { exact: true })).toBeFocused()
  // Name and URL only; nothing opens over the page.
  await expect(form.getByRole('textbox')).toHaveCount(2)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(form.getByRole('button', { name: 'Add webhook', exact: true })).toBeDisabled()

  // Esc closes the new webhook's form, not the action's row.
  await page.keyboard.press('Escape')
  await expect(form).toHaveCount(0)
  await expect(slack).toBeVisible()
  await expect(webhook).toHaveValue('')

  await webhook.selectOption({ label: 'New webhook…' })
  await form.getByLabel('Name', { exact: true }).fill('#payments')
  await form.getByLabel('Webhook URL').fill('https://hooks.slack.com/services/T/B/new1')
  await form.getByRole('button', { name: 'Add webhook', exact: true }).click()
  await expect(form).toHaveCount(0)
  expect(created).toEqual([{ name: '#payments', config: { webhook_url: 'https://hooks.slack.com/services/T/B/new1' }, action_type: 'slack.notify' }])
  // Saving selects the new webhook for this action.
  await expect(webhook).toHaveValue('slack-2')
  await slack.getByLabel('Message').fill('{{task_name}} failed')
  await slack.getByRole('button', { name: 'Add action', exact: true }).click()
  await expect(page.getByTestId('workflow-action')).toHaveText([/Slack #payments/])
})
