import { test, expect, type Page } from '@playwright/test'
import { mockKanchi, mockSocket, taskEvent } from './support/kanchi'

// The task list's filter field: one row that never wraps. A state filter is a status button;
// every other filter is a compact token on the same line as the text; what does not fit is "+N".

const NAME = 'billing.tasks.charge_subscription'
const WORKER = 'celery@billing-worker-7f9c8d6b5-x2k4q'

async function open(page: Page, baseURL: string, filters: string) {
  await mockKanchi(page, baseURL, {
    '/api/events/recent': {
      data: [taskEvent('t-1', { task_name: NAME, event_type: 'task-failed', exception: 'GatewayTimeout()' })],
      pagination: { page: 0, limit: 50, total: 1, total_pages: 1, has_next: false, has_prev: false },
    },
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs?filters=${encodeURIComponent(filters)}`)
  await socket.connected()
  return page.getByTestId('filter-field')
}

test('View failures lands on Failed pressed and one token for the task, in one row', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const field = await open(page, baseURL!, `state:FAILED;task:${NAME}`)

  const status = page.getByRole('group', { name: 'Status' })
  await expect(status.getByRole('button', { name: 'Failed' })).toHaveAttribute('aria-pressed', 'true')
  const tokens = field.getByTestId('filter-token')
  await expect(tokens).toHaveCount(1)
  // Key, then the short name; no "is", and the whole filter on hover.
  await expect(tokens.first()).toHaveText('Taskcharge_subscription')
  await expect(tokens.first().getByRole('button', { name: `Edit filter: Task is ${NAME}` })).toHaveAttribute('title', `Task is ${NAME}`)
  await expect(field).not.toContainText(/state|Failed/i)

  // One row: the field is a control's height, the search icon is left of the token.
  const box = (await field.boundingBox())!
  expect(box.height).toBe(32)
  const token = (await tokens.first().boundingBox())!
  expect(token.height).toBe(22)
  const icon = (await field.locator('svg').first().boundingBox())!
  expect(icon.x).toBeLessThan(token.x)
  expect(token.y).toBeGreaterThan(box.y)
  expect(token.y + token.height).toBeLessThan(box.y + box.height)
})

test('three filters: the field stays one row, the rest is "+N", and a token opens its editor', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  const field = await open(page, baseURL!, `state:FAILED;task:${NAME};worker:not:${WORKER};queue:contains:bulk-exports`)

  await expect(page.getByRole('group', { name: 'Status' }).getByRole('button', { name: 'Failed' })).toHaveAttribute('aria-pressed', 'true')
  expect((await field.boundingBox())!.height).toBe(32)
  const shown = await field.getByTestId('filter-token').count()
  const more = field.getByTestId('filter-more')
  await expect(more).toHaveText(`+${3 - shown}`)
  // The text keeps 120 px.
  expect((await field.getByRole('textbox', { name: 'Filter tasks' }).boundingBox())!.width).toBeGreaterThanOrEqual(120)

  // "+N" lists every filter in full, with the operator only where it is not "is".
  await more.click()
  const list = page.getByRole('dialog', { name: /more filters/ })
  await expect(list.getByRole('button', { name: /^Edit filter/ })).toHaveText([`Task ${NAME}`, `Worker ≠ ${WORKER}`, 'Queue contains bulk-exports'])

  // Choosing one opens the filter editor on it; a change replaces it in the URL.
  await list.getByRole('button', { name: /Edit filter: Queue/ }).click()
  const editor = page.getByRole('dialog', { name: 'Add filter' })
  await expect(editor.getByText('Edit filter', { exact: true })).toBeVisible()
  await expect(editor.getByLabel('Value')).toHaveValue('bulk-exports')
  await editor.getByLabel('Value').fill('reports')
  await editor.getByRole('button', { name: 'Apply filter' }).click()
  await expect(page).toHaveURL(/queue(:|%3A)contains(:|%3A)reports/)
  await expect(page).not.toHaveURL(/bulk-exports/)
  await expect(page).toHaveURL(/state(:|%3A)FAILED/)
})

test('a token removes its filter; Backspace removes the last token, never the pressed status', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const field = await open(page, baseURL!, `state:FAILED;task:${NAME};worker:celery@w-2`)

  await field.getByRole('button', { name: 'Remove filter: Worker is celery@w-2' }).click()
  await expect(page).not.toHaveURL(/worker/)
  await field.getByRole('textbox', { name: 'Filter tasks' }).press('Backspace')
  await expect(page).not.toHaveURL(/task(:|%3A)billing/)
  await expect(page).toHaveURL(/state(:|%3A)FAILED/)
  await expect(field.getByTestId('filter-token')).toHaveCount(0)
  await expect(page.getByRole('group', { name: 'Status' }).getByRole('button', { name: 'Failed' })).toHaveAttribute('aria-pressed', 'true')
})

test('a state filter no status button matches is one token, and no status is pressed', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const field = await open(page, baseURL!, 'state:in:SUCCESS,FAILED')

  await expect(field.getByTestId('filter-token')).toHaveText(['StateSuccess, Failed'])
  const status = page.getByRole('group', { name: 'Status' })
  for (const name of ['All', 'Failed', 'Success']) await expect(status.getByRole('button', { name })).toHaveAttribute('aria-pressed', 'false')
})
