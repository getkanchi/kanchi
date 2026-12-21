import { test, expect, type Page } from '@playwright/test'
import metadata from './fixtures/workflow-metadata.json' with { type: 'json' }

// Leaving the workflow editor asks first only when the form differs from what was last saved:
// a dialog for leaving within the app, the browser's prompt for closing or reloading the tab.

const workflow = {
  id: 'test', name: 'Retry timeouts', enabled: true, priority: 100, cooldown_seconds: 0,
  trigger: { type: 'task.failed', config: {} }, conditions: null,
  actions: [{ type: 'task.retry', params: { delay_seconds: 30, max_retries: 10 }, continue_on_failure: true }],
}

// Every part the editor shows, as the API returns it, to check that loading it changes nothing.
const fullWorkflow = {
  ...workflow,
  description: 'Payments only',
  conditions: { operator: 'OR', conditions: [
    { field: 'queue', operator: 'in', value: 'billing, payments' },
    { field: 'retries', operator: 'gte', value: 3 },
  ] },
  max_executions_per_hour: 20,
  cooldown_seconds: 60,
  circuit_breaker: { enabled: true, max_executions: 1, window_seconds: 600, context_field: 'root_id' },
  actions: [
    ...workflow.actions,
    { type: 'slack.notify', params: { config_id: 'slack-1', template: '{{task_name}} failed', include_context: true }, continue_on_failure: false },
  ],
}

async function mockApi(page: Page, baseURL: string, served: Record<string, unknown> = workflow) {
  const writes: string[] = []
  await page.route(`${baseURL}/api/**`, route => route.fulfill({ json: [] }))
  await page.route('**/api/workflows/metadata', route => route.fulfill({ json: metadata }))
  await page.route('**/api/action-configs*', route => route.fulfill({ json: [
    { id: 'slack-1', name: '#payments', action_type: 'slack.notify' },
  ] }))
  await page.route('**/api/workflows/test', async (route) => {
    if (route.request().method() !== 'GET') writes.push(route.request().method())
    await route.fulfill({ json: served })
  })
  await page.route('**/api/workflows', async (route) => {
    if (route.request().method() === 'POST') {
      writes.push('POST')
      await route.fulfill({ json: { ...workflow, ...route.request().postDataJSON(), id: 'created' } })
      return
    }
    await route.fulfill({ json: [workflow] })
  })
  return writes
}

/** Whether the browser's leave prompt (beforeunload) comes up when the tab is closed. */
async function promptsOnClose(page: Page): Promise<boolean> {
  const outcome = new Promise<boolean>((resolve) => {
    // Dismissing the prompt keeps the page open; without a prompt the page closes.
    page.once('dialog', async (dialog) => {
      const prompted = dialog.type() === 'beforeunload'
      await dialog.dismiss()
      resolve(prompted)
    })
    page.once('close', () => resolve(false))
  })
  await page.close({ runBeforeUnload: true })
  return outcome
}

test('a changed workflow asks before leaving; Keep editing has the focus and keeps the change', async ({ page, baseURL }) => {
  await mockApi(page, baseURL!)
  await page.goto(`${baseURL}/workflows/test/edit`)
  const name = page.getByLabel('Name', { exact: true })
  await expect(name).toHaveValue('Retry timeouts')

  await name.fill('Retry timeouts twice')
  await page.getByRole('link', { name: 'Retry timeouts' }).click()

  const dialog = page.getByRole('alertdialog')
  await expect(dialog.getByRole('heading', { name: 'Leave without saving?' })).toBeVisible()
  await expect(dialog).toContainText('Your changes to “Retry timeouts” will be lost.')
  await expect(dialog.getByRole('button', { name: 'Keep editing' })).toBeFocused()

  await page.keyboard.press('Enter')
  await expect(dialog).toBeHidden()
  await expect(page).toHaveURL(/\/workflows\/test\/edit$/)
  await expect(name).toHaveValue('Retry timeouts twice')

  // Escape keeps editing as well.
  await page.getByRole('link', { name: 'Retry timeouts' }).click()
  await expect(dialog).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()
  await expect(page).toHaveURL(/\/workflows\/test\/edit$/)

  await page.getByRole('link', { name: 'Retry timeouts' }).click()
  await dialog.getByRole('button', { name: 'Leave', exact: true }).click()
  await expect(page).toHaveURL(/\/workflows\/test$/)
})

test('closing the tab with a change brings up the browser\'s prompt', async ({ page, baseURL }) => {
  await mockApi(page, baseURL!)
  await page.goto(`${baseURL}/workflows/test/edit`)
  await page.getByLabel('Name', { exact: true }).fill('Retry timeouts twice')
  expect(await promptsOnClose(page)).toBe(true)
})

test('an untouched form leaves without a question, in the app and when the tab closes', async ({ page, baseURL }) => {
  await mockApi(page, baseURL!, fullWorkflow)
  await page.goto(`${baseURL}/workflows/test/edit`)
  await expect(page.getByLabel('Name', { exact: true })).toHaveValue('Retry timeouts')
  await expect(page.getByTestId('workflow-condition')).toHaveCount(2)
  await expect(page.getByTestId('workflow-action')).toHaveCount(2)
  await page.getByRole('link', { name: 'Retry timeouts' }).click()
  await expect(page).toHaveURL(/\/workflows\/test$/)
  await expect(page.getByRole('alertdialog')).toHaveCount(0)

  await page.goto(`${baseURL}/workflows/new`)
  await expect(page.getByRole('heading', { name: 'New workflow' })).toBeVisible()
  expect(await promptsOnClose(page)).toBe(false)
})

test('after Save the editor leaves without a question', async ({ page, baseURL }) => {
  const writes = await mockApi(page, baseURL!)
  await page.goto(`${baseURL}/workflows/test/edit`)
  await page.getByLabel('Name', { exact: true }).fill('Retry timeouts twice')
  await page.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(page).toHaveURL(/\/workflows\/test$/)
  await expect(page.getByRole('alertdialog')).toHaveCount(0)
  expect(writes).toEqual(['PUT'])
})

test('a new workflow asks once it has something in it, and not after Create', async ({ page, baseURL }) => {
  const writes = await mockApi(page, baseURL!)
  await page.goto(`${baseURL}/workflows/new`)
  await page.getByLabel('Name', { exact: true }).fill('Page on payment failures')
  await page.getByRole('link', { name: 'Workflows', exact: true }).first().click()

  const dialog = page.getByRole('alertdialog')
  await expect(dialog).toContainText('The new workflow “Page on payment failures” will be lost.')
  await dialog.getByRole('button', { name: 'Keep editing' }).click()
  await expect(page).toHaveURL(/\/workflows\/new$/)

  await page.getByLabel('The event that sets it off').selectOption('task.failed')
  await page.getByRole('button', { name: 'Add an action' }).click()
  await page.getByRole('menuitem', { name: /Retry/ }).click()
  await page.getByRole('group', { name: 'Retry task' }).getByRole('button', { name: 'Add action', exact: true }).click()
  await page.getByRole('button', { name: 'Create workflow', exact: true }).click()
  await expect(page).toHaveURL(/\/workflows\/created$/)
  await expect(dialog).toHaveCount(0)
  expect(writes).toEqual(['POST'])
})

test('Copy opens an independent, disabled draft and creates only on save', async ({ page, baseURL }) => {
  const writes = await mockApi(page, baseURL!, { ...fullWorkflow, execution_count: 7 })
  await page.goto(`${baseURL}/workflows/test`)
  await page.getByRole('link', { name: 'Copy', exact: true }).click()
  const name = page.getByLabel('Name', { exact: true })
  await expect(name).toHaveValue('Copy of Retry timeouts')
  await expect(page.locator('#workflow-enabled')).toHaveAttribute('aria-checked', 'false')
  expect(writes).toEqual([])

  await name.fill('Retry payments')
  const request = page.waitForRequest(req => req.method() === 'POST' && req.url().endsWith('/api/workflows'))
  await page.getByRole('button', { name: 'Create workflow' }).click()
  const { id: _id, ...definition } = fullWorkflow
  expect((await request).postDataJSON()).toEqual({ ...definition, name: 'Retry payments', enabled: false })
  await expect(page).toHaveURL(`${baseURL}/workflows/created`)
  expect(writes).toEqual(['POST'])
})
