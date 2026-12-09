import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket } from './support/kanchi'

test('buttons show a focus ring when reached with the keyboard', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/workflows': [] })
  await mockSocket(page)
  await page.goto(`${baseURL}/workflows`)
  const button = page.getByRole('button', { name: 'Create Workflow' }).first()
  await expect(button).toBeVisible()
  const before = await button.evaluate(el => getComputedStyle(el).boxShadow)
  await button.focus()
  await expect(button).toBeFocused()
  const after = await button.evaluate(el => getComputedStyle(el).boxShadow)
  expect(after).not.toBe('none')
  expect(after).not.toBe(before)
})
