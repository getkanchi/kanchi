import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, taskEvent } from './support/kanchi'

const rows = (ids: string[], total = ids.length) => ({
  data: ids.map(id => taskEvent(id, { task_name: `jobs.${id}` })),
  pagination: { page: 0, limit: 10, total, total_pages: 1, has_next: false, has_prev: false },
})

test('with a custom sort, new tasks are counted and offered as a refresh instead of inserted', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, { '/api/events/recent': rows(['a', 'b']) })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs?sortBy=task_name&sortOrder=asc`)
  await socket.connected()
  await expect(page.getByRole('cell', { name: 'jobs.a', exact: true })).toBeVisible()

  // Two tasks arrive. The socket may coalesce a task's events, so the count
  // comes from the API's total, not from counting events.
  api.set('/api/events/recent', rows(['a', 'b', 'y', 'z']))
  socket.send(taskEvent('z', { task_name: 'jobs.z', event_type: 'task-received' }))
  socket.send(taskEvent('y', { task_name: 'jobs.y', event_type: 'task-started' }))
  const refresh = page.getByTestId('pending-new-tasks')
  await expect(refresh).toHaveText(/2 new, refresh/)
  await expect(page.getByRole('cell', { name: 'jobs.z', exact: true })).toHaveCount(0)

  await refresh.click()
  await expect(page.getByRole('cell', { name: 'jobs.z', exact: true })).toBeVisible()
  await expect(refresh).toHaveCount(0)
})
