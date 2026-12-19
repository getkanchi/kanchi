import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, taskEvent } from './support/kanchi'

test('the bulk selection bar appears only while tasks are selected', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': {
      data: [taskEvent('task-1'), taskEvent('task-2')],
      pagination: { page: 0, limit: 10, total: 2, total_pages: 1, has_next: false, has_prev: false },
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await expect(page.getByRole('checkbox', { name: 'Select task task-1' })).toBeVisible()
  await expect(page.getByText(/\d+ selected/)).toHaveCount(0)
  await expect(page.getByText(/Limit \d+ per action/)).toHaveCount(0)

  await page.getByRole('checkbox', { name: 'Select task task-1' }).click()
  await expect(page.getByText('1 selected')).toBeVisible()

  await page.getByRole('checkbox', { name: 'Select task task-1' }).click()
  await expect(page.getByText(/\d+ selected/)).toHaveCount(0)
})
