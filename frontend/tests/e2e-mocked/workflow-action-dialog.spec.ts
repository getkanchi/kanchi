import { test, expect } from '@playwright/test'
import metadata from './fixtures/workflow-metadata.json' with { type: 'json' }

test('adding an action opens its configuration, including after an existing action', async ({ page, baseURL }) => {
  await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
  await page.route('**/api/workflows/metadata', route => route.fulfill({ json: metadata }))
  const loaded = page.waitForResponse('**/api/workflows/metadata')
  await page.goto(`${baseURL}/workflows/new`)
  await loaded

  const actions = page.getByTestId('workflow-action')
  await page.getByRole('button', { name: 'Add an action', exact: true }).click()
  await page.getByRole('button', { name: /^Retry task/ }).click()
  const retry = page.getByRole('dialog', { name: 'Retry task' })
  await expect(retry).toBeVisible()
  await retry.getByLabel('Delay (seconds)').fill('30')
  await retry.getByRole('button', { name: 'Add action', exact: true }).click()
  await expect(actions).toHaveCount(1)
  await expect(actions.first()).toContainText('Retry after 30 s')

  // A new action closed without its required parameters is removed again.
  await page.getByRole('button', { name: 'Add an action', exact: true }).click()
  await page.getByRole('button', { name: /^Slack notification/ }).click()
  const slack = page.getByRole('dialog', { name: 'Slack notification' })
  await expect(slack).toBeVisible()
  await expect(slack.getByRole('button', { name: 'Add action', exact: true })).toBeDisabled()
  await slack.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(slack).not.toBeVisible()
  await expect(actions).toHaveCount(1)
  await expect(actions.first()).toContainText('Retry after 30 s')
})
