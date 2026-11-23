import { test, expect } from '@playwright/test'
import metadata from './fixtures/workflow-metadata.json' with { type: 'json' }

test('adding an action opens its configuration, including after an existing action', async ({ page, baseURL }) => {
  await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
  await page.route('**/api/workflows/metadata', route => route.fulfill({ json: metadata }))
  const loaded = page.waitForResponse('**/api/workflows/metadata')
  await page.goto(`${baseURL}/workflows/new`)
  await loaded

  await page.getByRole('button', { name: 'Add Action', exact: true }).click()
  await page.getByRole('button', { name: /^Retry Task/ }).click()
  const retry = page.getByRole('dialog', { name: 'Configure Retry Task' })
  await expect(retry).toBeVisible()
  await retry.getByLabel('Delay (seconds)').fill('30')
  await retry.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByText('Delay (seconds): 30', { exact: true })).toBeVisible()

  // A new action closed without its required parameters is removed again.
  await page.getByRole('button', { name: 'Add Action', exact: true }).click()
  await page.getByRole('button', { name: /^Slack Notification/ }).click()
  const slack = page.getByRole('dialog', { name: 'Configure Slack Notification' })
  await expect(slack).toBeVisible()
  await expect(slack.getByRole('button', { name: 'Save', exact: true })).toBeDisabled()
  await slack.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(slack).not.toBeVisible()
  await expect(page.getByText('Delay (seconds): 30', { exact: true })).toBeVisible()
  await expect(page.getByText('Slack Notification', { exact: true })).not.toBeVisible()
})
