import { test, expect } from '@playwright/test'
import workflowMetadata from './fixtures/workflow-metadata.json' with { type: 'json' }

for (const mode of ['new', 'edit']) {
  test(`${mode}: workflow and action switches update the saved payload`, async ({ page, baseURL }) => {
    const actions = [
      { type: 'task.retry', params: { delay_seconds: 0 }, continue_on_failure: true },
      { type: 'slack.notify', params: { config_id: 'slack', template: 'Task failed' }, continue_on_failure: true },
    ]
    const workflow = {
      id: 'test', name: 'Switch regression', enabled: true, priority: 100, cooldown_seconds: 0,
      trigger: { type: 'task.failed' }, actions,
    }
    await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
    await page.route('**/api/workflows/metadata', route => route.fulfill({ json: workflowMetadata }))
    await page.route('**/api/action-configs*', route => route.fulfill({ json: [
      { id: 'slack', name: 'Test Slack', action_type: 'slack.notify' },
    ] }))
    await page.route('**/api/workflows/test', route => route.fulfill({ json: workflow }))
    await page.route('**/api/workflows', route => route.fulfill({ json: workflow }))
    const metadata = page.waitForResponse('**/api/workflows/metadata')
    await page.goto(`${baseURL}/workflows/${mode === 'new' ? 'new' : 'test/edit'}`)
    await metadata

    if (mode === 'new') {
      await page.getByLabel('Name', { exact: true }).fill(workflow.name)
      await page.getByRole('combobox', { name: 'The event that sets it off' }).selectOption('task.failed')
      await page.getByRole('button', { name: 'Add an action', exact: true }).click()
      await page.getByRole('menuitem', { name: /^Retry task/ }).click()
      // Retry has no required parameter, so closing its row keeps it.
      await page.keyboard.press('Escape')
      await expect(page.getByTestId('workflow-action')).toHaveCount(1)
    } else {
      for (let index = 0; index < actions.length; index++) {
        await page.getByRole('button', { name: `Change action ${index + 1}`, exact: true }).click()
        const dialog = page.getByRole('group', { name: index === 0 ? 'Retry task' : 'Slack notification' })
        await dialog.getByText('More options', { exact: true }).click()
        const toggle = dialog.getByRole('switch', { name: 'Run the next action if this one fails' })
        await expect(toggle).toBeChecked()
        await toggle.click()
        await expect(toggle).not.toBeChecked()
        await dialog.getByRole('button', { name: 'Done', exact: true }).click()
      }
    }

    const enabled = page.getByRole('switch', { name: 'On', exact: true })
    await expect(enabled).toBeChecked()
    await enabled.click()
    await expect(enabled).not.toBeChecked()
    await expect(page.getByText('Off: it is saved, but does not run until switched on.')).toBeVisible()
    const saved = page.waitForRequest(request =>
      request.method() === (mode === 'new' ? 'POST' : 'PUT') && /\/api\/workflows(?:\/test)?$/.test(request.url()))
    await page.getByRole('button', { name: mode === 'new' ? 'Create workflow' : 'Save changes', exact: true }).click()
    const payload = (await saved).postDataJSON()
    expect(payload.enabled).toBe(false)
    if (mode === 'edit') expect(payload.actions.map(action => action.continue_on_failure)).toEqual([false, false])
  })
}
