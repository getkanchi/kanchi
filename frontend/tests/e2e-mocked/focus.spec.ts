import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket } from './support/kanchi'

// The focus ring is a 2 px outline in the accent colour (tokens.css, --focus-color),
// drawn only for keyboard focus (:focus-visible).
test('buttons show a focus ring when reached with the keyboard', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/workflows': [] })
  await mockSocket(page)
  await page.goto(`${baseURL}/workflows`)
  // The empty workflow list's one action: a link drawn as a button, with the button's ring.
  const button = page.getByRole('link', { name: 'New workflow' }).first()
  await expect(button).toBeVisible()
  const ring = (el: Element) => {
    const s = getComputedStyle(el)
    return { style: s.outlineStyle, width: s.outlineWidth }
  }
  expect((await button.evaluate(ring)).style).toBe('none')
  await button.focus()
  await expect(button).toBeFocused()
  expect(await button.evaluate(ring)).toEqual({ style: 'solid', width: '2px' })
})
