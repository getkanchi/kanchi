import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, taskEvent } from './support/kanchi'

test('typing filters the commands and the highlighted command is visible', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!)
  await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await expect(page.locator('main').first()).toBeVisible()

  await page.keyboard.press('ControlOrMeta+k')
  const palette = page.getByTestId('command-palette')
  await expect(palette).toBeVisible()
  await expect(palette.locator('input')).toBeFocused()
  await page.keyboard.type('open task')
  const openTask = palette.getByRole('option', { name: 'Open task by ID…' })
  await expect(openTask).toBeVisible()
  await expect(palette.getByRole('option', { name: /theme/ })).toHaveCount(0)
  await expect(palette.getByText('No matching command.')).toHaveCount(0)
  // A rerun starts from the run itself, as the design does; the palette has no rerun command.
  await expect(palette.getByRole('option', { name: /Rerun/ })).toHaveCount(0)

  await page.keyboard.press('ArrowDown')
  await expect(openTask).toHaveAttribute('data-highlighted', '')
  const background = await openTask.evaluate(el => getComputedStyle(el).backgroundColor)
  expect(background).not.toBe('rgba(0, 0, 0, 0)')
})

test('it works on every page and finds a task through the API client by its ID', async ({ page, baseURL }) => {
  const taskId = '7f1c2d4e-1111-4222-8333-944455556666'
  let auth: string | undefined
  await mockKanchi(page, baseURL!, {
    '/api/workflows': [],
    [`/api/events/${taskId}`]: async (route) => {
      auth = route.request().headers()['x-session-id']
      await route.fulfill({ json: [taskEvent(taskId, { task_name: 'billing.capture', event_type: 'task-failed' })] })
    },
    [`/api/events/${taskId}x`]: route => route.fulfill({ status: 404, json: { detail: 'Task not found' } }),
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workflows`)
  await expect(page.getByRole('link', { name: 'New workflow' }).first()).toBeVisible()

  await page.keyboard.press('ControlOrMeta+k')
  const palette = page.getByTestId('command-palette')
  await palette.getByRole('option', { name: 'Open task by ID…' }).click()
  await page.getByRole('textbox', { name: 'Task ID' }).fill(`${taskId}x`)
  await expect(palette).toContainText('No task with ID')

  await page.getByRole('textbox', { name: 'Task ID' }).fill(taskId)
  await expect(palette.getByTestId('command-palette-task')).toContainText('billing.capture')
  // Sent through the API client, so the session (and, with sign-in on, the token) goes along.
  expect(auth).toBeTruthy()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(new RegExp(`/tasks/${taskId}$`))
})

test('the lookup is debounced and does not download recent events', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, {
    '/api/events/abcdef123456': [taskEvent('abcdef123456')],
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await expect(page.locator('main').first()).toBeVisible()
  // The dashboard loads its own recent events first; count only what follows that.
  await expect.poll(async () => {
    const before = api.count('/api/events/recent')
    await page.waitForTimeout(500)
    return before > 0 && api.count('/api/events/recent') === before
  }).toBe(true)
  const recentBefore = api.count('/api/events/recent')

  await page.keyboard.press('ControlOrMeta+k')
  await page.getByTestId('command-palette').getByRole('option', { name: 'Open task by ID…' }).click()
  await page.getByRole('textbox', { name: 'Task ID' }).pressSequentially('abcdef123456', { delay: 20 })
  await expect(page.getByTestId('command-palette-task')).toBeVisible()

  expect(api.count('/api/events/recent')).toBe(recentBefore)
  const lookups = ['abc', 'abcd', 'abcde', 'abcdef', 'abcdef1', 'abcdef12', 'abcdef123', 'abcdef1234', 'abcdef12345', 'abcdef123456']
    .reduce((n, id) => n + api.count(`/api/events/${id}`), 0)
  expect(lookups).toBeLessThanOrEqual(2)
})
