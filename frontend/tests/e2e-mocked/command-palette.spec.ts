import { test, expect } from '@playwright/test'
import { emptyPage, mockKanchi, mockSocket, taskEvent } from './support/kanchi'

test('typing filters the actions and the first one is highlighted', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/registry/tasks': [] })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await expect(page.locator('main').first()).toBeVisible()

  await page.keyboard.press('ControlOrMeta+k')
  const palette = page.getByTestId('command-palette')
  await expect(palette).toBeVisible()
  await expect(palette.locator('input')).toBeFocused()
  await expect(palette.locator('input')).toHaveAttribute('placeholder', 'Search tasks, pages and actions')
  await expect(palette.getByRole('option', { name: 'Show failed tasks' })).toBeVisible()
  // A rerun starts from the run itself, as the design does; the palette has no rerun command.
  await expect(palette.getByRole('option', { name: /Rerun/ })).toHaveCount(0)

  await page.keyboard.type('queues')
  const queues = palette.getByRole('option', { name: 'Go to Queues' })
  await expect(queues).toBeVisible()
  await expect(palette.getByRole('option')).toHaveCount(1)
  await expect(queues).toHaveAttribute('data-highlighted', '')
  const background = await queues.evaluate(el => getComputedStyle(el).backgroundColor)
  expect(background).not.toBe('rgba(0, 0, 0, 0)')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(/\/queues$/)

  await page.keyboard.press('ControlOrMeta+k')
  await expect(palette.locator('input')).toBeFocused()
  await page.keyboard.type('zzz')
  await expect(palette).toContainText('Nothing found')
})

test('a task type opens its latest run in the task list', async ({ page, baseURL }) => {
  const latest = 'c41a8e10-2222-4333-8444-955566667777'
  const asked: string[] = []
  const type = (id: string, name: string, lastSeen: string) => ({
    id, name, human_readable_name: null, description: null, tags: [],
    created_at: '2026-12-01T09:00:00Z', updated_at: '2026-12-01T09:00:00Z', first_seen: '2026-12-01T09:00:00Z', last_seen: lastSeen,
  })
  await mockKanchi(page, baseURL!, {
    '/api/registry/tasks': [
      type('1', 'mailer.tasks.send_receipt', '2026-12-01T10:00:00Z'),
      type('2', 'billing.tasks.charge_subscription', '2026-12-01T11:00:00Z'),
    ],
    '/api/events/recent': async (route) => {
      const url = new URL(route.request().url())
      const filters = url.searchParams.get('filters') ?? ''
      asked.push(filters)
      await route.fulfill({
        json: filters === 'task:billing.tasks.charge_subscription' && url.searchParams.get('limit') === '1'
          ? { ...emptyPage(1), data: [taskEvent(latest, { task_name: 'billing.tasks.charge_subscription', event_type: 'task-failed' })] }
          : emptyPage(),
      })
    },
    [`/api/events/${latest}`]: [taskEvent(latest, { task_name: 'billing.tasks.charge_subscription', event_type: 'task-failed' })],
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/workers`)
  await expect(page.locator('main').first()).toBeVisible()

  await page.keyboard.press('ControlOrMeta+k')
  const palette = page.getByTestId('command-palette')
  // Most recently seen first, by its own name, with the first part of its module.
  await expect(palette.getByRole('group', { name: 'Tasks' }).getByRole('option')).toHaveText([/charge_subscription\s*billing/, /send_receipt\s*mailer/])

  await page.keyboard.type('charge')
  const option = palette.getByRole('option', { name: /charge_subscription/ })
  await expect(option).toHaveAttribute('data-highlighted', '')
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(new RegExp(`/runs\\?.*\\btask=${latest}$`))
  expect(asked).toContain('task:billing.tasks.charge_subscription')
})

test('it works on every page and finds a run through the API client by its ID', async ({ page, baseURL }) => {
  const taskId = '7f1c2d4e-1111-4222-8333-944455556666'
  let auth: string | undefined
  await mockKanchi(page, baseURL!, {
    '/api/workflows': [],
    '/api/registry/tasks': [],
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
  const search = palette.locator('input')
  await search.fill(`${taskId}x`)
  await expect(palette).toContainText('Nothing found')

  await search.fill(taskId)
  const found = palette.getByTestId('command-palette-task')
  await expect(found).toContainText('capture')
  await expect(found).toHaveAttribute('data-highlighted', '')
  // Sent through the API client, so the session (and, with sign-in on, the token) goes along.
  expect(auth).toBeTruthy()
  await page.keyboard.press('Enter')
  await expect(page).toHaveURL(new RegExp(`/runs\\?.*\\btask=${taskId}$`))
})

test('the lookup is debounced and does not download recent events', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, {
    '/api/registry/tasks': [],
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
  await page.getByTestId('command-palette').locator('input').pressSequentially('abcdef123456', { delay: 20 })
  await expect(page.getByTestId('command-palette-task')).toBeVisible()

  expect(api.count('/api/events/recent')).toBe(recentBefore)
  const lookups = ['abcdef12', 'abcdef123', 'abcdef1234', 'abcdef12345', 'abcdef123456']
    .reduce((n, id) => n + api.count(`/api/events/${id}`), 0)
  expect(lookups).toBeLessThanOrEqual(2)
})
