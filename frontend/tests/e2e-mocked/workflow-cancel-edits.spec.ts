import { test, expect } from '@playwright/test'
import metadata from './fixtures/workflow-metadata.json' with { type: 'json' }

for (const action of [
  { type: 'task.retry', params: { delay_seconds: 10 }, continue_on_failure: true },
  { type: 'slack.notify', params: { config_id: 'slack', channel: '#original', template: 'Task failed' }, continue_on_failure: true },
]) {
  test(`Cancel discards ${action.type} parameters; Save keeps them`, async ({ page, baseURL }) => {
    const workflow = {
      id: 'test', name: 'Cancel regression', enabled: true, priority: 100, cooldown_seconds: 0,
      trigger: { type: 'task.failed' }, actions: [action],
    }
    await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
    await page.route('**/api/workflows/metadata', route => route.fulfill({ json: metadata }))
    await page.route('**/api/action-configs*', route => route.fulfill({ json: [
      { id: 'slack', name: 'Test Slack', action_type: 'slack.notify' },
    ] }))
    await page.route('**/api/workflows/test', route => route.fulfill({ json: workflow }))
    await page.goto(`${baseURL}/workflows/test/edit`)

    const isRetry = action.type === 'task.retry'
    const dialog = page.getByRole('group', { name: isRetry ? 'Retry task' : 'Slack notification' })
    const field = isRetry ? dialog.getByLabel('Delay (seconds)') : dialog.getByLabel('Channel')
    const original = isRetry ? '10' : '#original'
    const changed = isRetry ? '50' : '#changed'
    async function open() {
      await page.getByRole('button', { name: 'Change action 1', exact: true }).click()
      // The Slack channel is one of the more options.
      if (!isRetry) await dialog.getByText('More options', { exact: true }).click()
    }

    await open()
    await field.fill(changed)
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
    await open()
    await expect(field).toHaveValue(original)
    await field.fill(changed)
    await dialog.getByRole('button', { name: 'Done', exact: true }).click()
    await open()
    await expect(field).toHaveValue(changed)
    await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()

    const saved = page.waitForRequest(request => request.method() === 'PUT' && request.url().endsWith('/api/workflows/test'))
    await page.getByRole('button', { name: 'Save changes', exact: true }).click()
    // Saving also fills the declared defaults of parameters that were not set.
    expect((await saved).postDataJSON().actions[0].params).toEqual(isRetry
      ? { delay_seconds: 50, max_retries: 10 }
      : { ...action.params, channel: '#changed', include_context: true })
  })
}
