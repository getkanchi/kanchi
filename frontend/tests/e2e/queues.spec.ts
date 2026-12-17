// Queue depth against the real stack: tasks sent to a queue no worker takes from wait in
// Redis; the ingesting backend reads their number from the broker, and the Queues page and
// the sidebar say so. Purging the queue takes the red away.
import { test, expect } from '@playwright/test'
import { apiGet, purgeQueue, signIn, submitTask } from './support/sandbox'

interface QueueList { queues: Array<{ name: string, depth: number | null, consumers: number | null }> }

test('messages waiting in a queue nobody takes from are read from Redis and shown red until purged', async ({ page }) => {
  // Two broker polls (KANCHI_QUEUE_POLL_SECONDS, 10 s) and the page's own reads.
  test.setTimeout(120_000)
  await signIn(page)
  const queue = `e2e-held-${Date.now() % 100_000}`
  for (let i = 0; i < 3; i++) submitTask(`add.apply_async((1, ${i}), queue=${JSON.stringify(queue)})`)

  // Kanchi learns the queue from the task-sent events and reads its depth at the next poll.
  await expect.poll(async () => {
    const list = await apiGet<QueueList>(page, '/api/queues')
    const row = list.queues?.find(q => q.name === queue)
    return row ? `${row.depth}/${row.consumers}` : 'not listed'
  }, { timeout: 60_000, intervals: [1_000] }).toBe('3/0')

  await page.getByRole('navigation', { name: 'Main' }).getByRole('link', { name: /^Queues/ }).click()
  await expect(page).toHaveURL(/\/ui\/queues/)
  const headline = page.getByTestId('queues-headline')
  await expect(headline).toContainText(`${queue} has no consumer.`)
  await expect(page.getByTestId('queues-list').locator(`[data-queue="${queue}"]`)).toContainText('3')
  await expect(page.getByTestId('queues-count')).toBeVisible()

  expect(purgeQueue(queue)).toBe(3)
  await expect(headline).not.toHaveAttribute('data-kind', 'stranded', { timeout: 40_000 })
  await expect(page.getByTestId('queues-list').locator(`[data-queue="${queue}"]`)).toContainText('Empty')
})
