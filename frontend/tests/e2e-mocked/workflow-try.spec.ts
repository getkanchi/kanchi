import { test, expect } from '@playwright/test'
import metadata from './fixtures/workflow-metadata.json' with { type: 'json' }

const workflow = {
  id: 'wf', name: 'Retry the accounting sync', enabled: true, priority: 100, cooldown_seconds: 0,
  trigger: { type: 'task.failed' },
  conditions: { operator: 'AND', conditions: [{ field: 'exception_type', operator: 'equals', value: 'OperationalError' }] },
  actions: [{ type: 'task.retry', params: { delay_seconds: 30 }, continue_on_failure: true }],
  execution_count: 1, success_count: 0, failure_count: 1,
}

test('Try it on an event starts from the latest run\'s event and says what would run', async ({ page, baseURL }) => {
  const tried: unknown[] = []
  await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
  await page.route('**/api/workflows/metadata', route => route.fulfill({ json: metadata }))
  await page.route('**/api/workflows/wf', route => route.fulfill({ json: workflow }))
  await page.route('**/api/workflows/wf/executions**', route => route.fulfill({ json: [{
    id: 7, workflow_id: 'wf', triggered_at: '2026-12-18T14:00:00Z', trigger_type: 'task.failed', status: 'failed',
    trigger_event: { task_id: 't-1', task_name: 'accounting.tasks.sync_invoices', exception_type: 'OperationalError' },
  }] }))
  await page.route('**/api/workflows/wf/test**', (route) => {
    tried.push(route.request().postDataJSON())
    return route.fulfill({ json: {
      workflow_id: 'wf', workflow_name: workflow.name, test_context: {}, conditions_met: true, would_execute: true, actions: ['task.retry'],
    } })
  })
  await page.goto(`${baseURL}/workflows/wf/edit`)

  // Read back before saving: the summary says what the saved workflow does.
  const summary = page.getByTestId('workflow-editor-summary')
  await expect(summary).toContainText('exception type is OperationalError')
  await expect(summary).toContainText('Retry after 30 s')

  await page.getByRole('button', { name: 'Try it on an event', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Try it on an event' })
  await expect(dialog.getByText('(from its latest run, as JSON)')).toBeVisible()
  await expect(dialog.getByRole('textbox')).toHaveValue(/accounting\.tasks\.sync_invoices/)
  // Nothing is changed yet, so nothing warns that the saved version is tried.
  await expect(dialog.getByText(/not saved yet/)).toHaveCount(0)

  await dialog.getByRole('button', { name: 'Try it', exact: true }).click()
  await expect(dialog.getByRole('status')).toHaveText('The conditions match: it would run Retry after 30 s.')
  expect(tried[0]).toMatchObject({ task_name: 'accounting.tasks.sync_invoices' })
})

test('a change not saved yet is named in the try-out, and Save sends it', async ({ page, baseURL }) => {
  await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
  await page.route('**/api/workflows/metadata', route => route.fulfill({ json: metadata }))
  await page.route('**/api/workflows/wf', route => route.fulfill({ json: workflow }))
  await page.goto(`${baseURL}/workflows/wf/edit`)

  await page.getByRole('combobox', { name: 'Condition operator' }).selectOption('contains')
  await page.getByLabel('Value for Exception type').fill('Operational')
  await expect(page.getByTestId('workflow-editor-summary')).toContainText('exception type contains Operational')

  await page.getByRole('button', { name: 'Try it on an event', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Try it on an event' })
  await expect(dialog.getByText('Your changes are not saved yet, so this tries the workflow as it was saved.')).toBeVisible()
  // No run yet: a sample event a failed task carries.
  await expect(dialog.getByText('(as JSON)', { exact: true })).toBeVisible()
  await dialog.getByRole('button', { name: 'Close' }).click()

  const saved = page.waitForRequest(request => request.method() === 'PUT' && request.url().endsWith('/api/workflows/wf'))
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  expect((await saved).postDataJSON().conditions).toEqual({
    operator: 'AND',
    conditions: [{ field: 'exception_type', operator: 'contains', value: 'Operational' }],
  })
})

test('nothing opens over the try-out: ⌘K waits, and Back asks in its place', async ({ page, baseURL }) => {
  await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
  await page.route('**/api/workflows/metadata', route => route.fulfill({ json: metadata }))
  await page.route('**/api/workflows/wf', route => route.fulfill({ json: workflow }))
  await page.goto(`${baseURL}/workflows/wf`)
  await page.getByRole('link', { name: 'Edit', exact: true }).click()
  await expect(page).toHaveURL(/\/workflows\/wf\/edit$/)
  await page.getByLabel('Name', { exact: true }).fill('Retry the accounting sync twice')

  await page.getByRole('button', { name: 'Try it on an event', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Try it on an event' })
  await expect(dialog).toBeVisible()
  await page.keyboard.press('ControlOrMeta+k')
  await expect(page.getByTestId('command-palette')).toHaveCount(0)
  await expect(dialog).toBeVisible()

  // Back with an unsaved change: the question about it takes the try-out's place.
  await page.goBack()
  const ask = page.getByRole('alertdialog')
  await expect(ask).toContainText('will be lost')
  await expect(dialog).toHaveCount(0)
  await ask.getByRole('button', { name: 'Keep editing' }).click()
  await expect(page).toHaveURL(/\/workflows\/wf\/edit$/)

  // With nothing over the page, ⌘K opens the palette as usual.
  await page.keyboard.press('ControlOrMeta+k')
  await expect(page.getByTestId('command-palette')).toBeVisible()
})
