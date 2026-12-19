import { test, expect } from '@playwright/test'

// The API returns stored Slack webhook URLs only in masked form, with webhook_url_set.
const stored = {
  id: 'slack-1',
  name: 'Pager Alerts',
  action_type: 'slack.notify',
  usage_count: 0,
  config: { webhook_url: 'https://hooks.slack.com/…ab9z', webhook_url_set: true },
}

test.beforeEach(async ({ page, baseURL }) => {
  await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
  await page.route('**/api/action-configs**', (route) => {
    if (route.request().method() === 'GET') return route.fulfill({ json: [stored] })
    return route.fulfill({ json: { ...stored, ...route.request().postDataJSON() } })
  })
})

test('editing keeps the stored webhook unless a new one is typed', async ({ page, baseURL }) => {
  await page.goto(`${baseURL}/settings/workspace`)
  await expect(page.getByText('https://hooks.slack.com/…ab9z', { exact: true })).toBeVisible()

  await page.getByRole('button', { name: 'Edit', exact: true }).click()
  const url = page.getByPlaceholder('Leave empty to keep the current webhook')
  await expect(url).toHaveValue('')

  const kept = page.waitForRequest(request => request.method() === 'PUT')
  await page.getByRole('button', { name: 'Save webhook', exact: true }).click()
  expect((await kept).postDataJSON()).toEqual({ name: 'Pager Alerts' })

  await page.getByRole('button', { name: 'Edit', exact: true }).click()
  await page.getByPlaceholder('Leave empty to keep the current webhook').fill('https://hooks.slack.com/services/T/B/new')
  const replaced = page.waitForRequest(request => request.method() === 'PUT')
  await page.getByRole('button', { name: 'Save webhook', exact: true }).click()
  expect((await replaced).postDataJSON().config).toEqual({ webhook_url: 'https://hooks.slack.com/services/T/B/new' })
})
