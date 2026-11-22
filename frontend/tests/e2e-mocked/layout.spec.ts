import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket } from './support/kanchi'

test('the content area never gets narrower as the window gets wider', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!)
  await mockSocket(page)
  const widths: number[] = []
  for (const width of [1440, 1535, 1600, 1920]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto(`${baseURL}/`)
    const box = await page.locator('main').first().boundingBox()
    widths.push(Math.round(box!.width))
  }
  for (let i = 1; i < widths.length; i++) {
    expect(widths[i]!, `content width at each window size: ${widths.join(', ')}`).toBeGreaterThanOrEqual(widths[i - 1]!)
  }
})
