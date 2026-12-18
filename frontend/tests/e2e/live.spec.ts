// The live stream against the real stack: Redis, a Celery worker running
// scripts/local/tasks.py, the backend with sign-in, and the UI.
import { test, expect, type WebSocketRoute } from '@playwright/test'
import { apiGet, openTaskList, signIn, submitTask, waitForTaskEvent, watchLiveSocket } from './support/sandbox'

test('a task sent to the worker appears in the table and follows its state without a reload', async ({ page }) => {
  const live = watchLiveSocket(page)
  await signIn(page)
  await live.negotiated()
  let loads = 0
  page.on('load', () => loads++)
  await openTaskList(page)

  const id = submitTask('add.delay(20, 22)')
  const table = page.getByTestId('task-table')
  const row = table.getByRole('row').filter({ has: page.getByRole('checkbox', { name: `Select task ${id}`, exact: true }) })
  await expect(row).toBeVisible({ timeout: 30_000 })
  await expect(row).toContainText(/success/i, { timeout: 30_000 })
  expect(loads).toBe(0)

  // Protocol 2: events came in batches, and nothing asked for the old modes.
  expect(live.frames.some(frame => frame.startsWith('{"type":"batch"') && frame.includes(id))).toBe(true)
})

test('a failed task shows on the dashboard without a reload', async ({ page }) => {
  const live = watchLiveSocket(page)
  await signIn(page)
  await live.negotiated()

  const id = submitTask('fail.delay()')
  // The dashboard fetches its overview again soon after a failure arrives live. Nothing failed
  // in this sandbox before, so the failing task is the opening sentence.
  const headline = page.getByTestId('dashboard-headline')
  await expect(headline).toContainText('fail is failing', { timeout: 30_000 })
  await expect(headline.getByRole('link', { name: 'View failures' })).toHaveAttribute('href', new RegExp(`task=${id}`), { timeout: 30_000 })
})

test('pausing the table holds new tasks back until it is refreshed', async ({ page }) => {
  const live = watchLiveSocket(page)
  await signIn(page)
  await live.negotiated()
  await openTaskList(page)

  const toggle = page.getByTestId('live-toggle')
  await toggle.click()
  await expect(toggle).toHaveAttribute('data-state', 'off')

  const id = submitTask('add.delay(1, 1)')
  await waitForTaskEvent(page, id, ['task-succeeded'])
  await expect(page.getByTestId('task-table').getByRole('checkbox', { name: `Select task ${id}`, exact: true })).toHaveCount(0)
  await expect(page.getByTestId('pending-new-tasks')).toHaveText(/new, refresh/, { timeout: 15_000 })
})

test('Rerun sends at once, runs on the worker, and the line under the buttons follows it', async ({ page }) => {
  const live = watchLiveSocket(page)
  await signIn(page)
  await live.negotiated()

  const id = submitTask('add.delay(2, 40)')
  await waitForTaskEvent(page, id, ['task-succeeded'])
  await page.goto(`/ui/tasks/${id}`)
  await live.negotiated(2)

  await page.getByRole('button', { name: 'Rerun', exact: true }).click()
  const line = page.getByTestId('rerun-line')
  await expect(line).toContainText(/Rerun at \d\d:\d\d:\d\d by you, (running|worked)\./)
  await expect(line).toContainText('by you, worked.', { timeout: 30_000 })

  await line.getByRole('button', { name: 'Open' }).click()
  await expect(page).not.toHaveURL(new RegExp(`/tasks/${id}$`))
  const rerunId = page.url().split('/').pop()!
  await expect(page.getByText('A rerun of the run from')).toBeVisible()
  const events = await apiGet<Array<{ event_type: string, result: unknown }>>(page, `/api/events/${rerunId}`)
  // Celery's task-succeeded event carries the result's repr.
  expect(String(events.find(event => event.event_type === 'task-succeeded')?.result)).toBe('42')
})

test('Edit and rerun sends the changed arguments, and the line lists the change', async ({ page }) => {
  const live = watchLiveSocket(page)
  await signIn(page)
  await live.negotiated()

  const id = submitTask('add.delay(2, 40)')
  await waitForTaskEvent(page, id, ['task-succeeded'])
  await page.goto(`/ui/tasks/${id}`)
  await live.negotiated(2)

  await page.getByRole('button', { name: 'Edit and rerun' }).click()
  const editor = page.getByTestId('rerun-editor')
  await editor.getByRole('textbox', { name: '[1]' }).fill('41')
  await editor.getByRole('button', { name: 'Rerun with 1 change' }).click()

  const line = page.getByTestId('rerun-line')
  await expect(line).toContainText('by you, with 1 changed value, worked.', { timeout: 30_000 })
  await line.getByRole('button', { name: 'Changes' }).click()
  await expect(page.getByText('40 → 41')).toBeVisible()
  await line.getByRole('button', { name: 'Open' }).click()
  await expect(page).not.toHaveURL(new RegExp(`/tasks/${id}$`))
  const rerunId = page.url().split('/').pop()!
  const events = await apiGet<Array<{ event_type: string, result: unknown }>>(page, `/api/events/${rerunId}`)
  expect(String(events.find(event => event.event_type === 'task-succeeded')?.result)).toBe('43')
})

test('after the WebSocket is dropped and comes back, the table catches up', async ({ page }) => {
  // Sit between the page and the backend so the test can cut the connection.
  let accepting = true
  const connections: Array<{ client: WebSocketRoute, server: WebSocketRoute }> = []
  const frames: string[] = []
  await page.routeWebSocket(/\/ws(\?.*)?$/, (client) => {
    if (!accepting) {
      void client.close({ code: 1006 })
      return
    }
    const server = client.connectToServer()
    client.onMessage(message => server.send(message))
    server.onMessage((message) => {
      frames.push(String(message))
      client.send(message)
    })
    client.onClose((code, reason) => void server.close({ code, reason }))
    server.onClose((code, reason) => void client.close({ code, reason }))
    connections.push({ client, server })
  })
  const helloOks = () => frames.filter(frame => frame.includes('"type":"hello_ok"')).length

  await signIn(page)
  await expect.poll(helloOks, { timeout: 20_000 }).toBe(1)
  let loads = 0
  page.on('load', () => loads++)
  await openTaskList(page)

  // The connection drops and stays down while a task runs.
  accepting = false
  await Promise.all(connections.flatMap(({ client, server }) => [
    server.close({ code: 1000, reason: 'test' }),
    client.close({ code: 1012, reason: 'restart' }),
  ]))
  await expect(page.getByTestId('live-toggle')).toHaveAttribute('data-state', 'interrupted')
  const missed = submitTask('add.delay(7, 7)')
  await waitForTaskEvent(page, missed, ['task-succeeded'])
  const table = page.getByTestId('task-table')
  await expect(table.getByRole('checkbox', { name: `Select task ${missed}`, exact: true })).toHaveCount(0)

  // It comes back: the page reconnects, says hello again, refetches, and shows what it missed.
  accepting = true
  await page.evaluate(() => window.dispatchEvent(new Event('online')))
  await expect.poll(helloOks, { timeout: 30_000 }).toBe(2)
  await expect(page.getByTestId('live-toggle')).toHaveAttribute('data-state', 'live')
  await expect(table.getByRole('checkbox', { name: `Select task ${missed}`, exact: true })).toBeVisible()

  // And it follows again, through exactly one socket.
  const after = submitTask('add.delay(8, 8)')
  await expect(table.getByRole('checkbox', { name: `Select task ${after}`, exact: true })).toHaveCount(1, { timeout: 30_000 })
  expect(connections).toHaveLength(2)
  expect(loads).toBe(0)
})
