import { test, expect, type Route } from '@playwright/test'
import { mockKanchi, mockSocket } from './support/kanchi'

test('while the auth config is pending the app shell is shown, not a blank page', async ({ page, baseURL }) => {
  let release: (() => Promise<void>) | null = null
  await mockKanchi(page, baseURL!, {
    '/api/auth/config': (route: Route) => {
      release = () => route.fulfill({ json: { auth_enabled: false, basic_enabled: false, oauth_providers: [], allowed_email_patterns: [] } })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/`, { waitUntil: 'domcontentloaded' })

  const shell = page.getByTestId('app-shell')
  await expect(shell).toBeVisible()
  await expect(shell).toContainText('Connecting to Kanchi')
  await expect.poll(() => release !== null).toBe(true)

  await release!()
  await expect(shell).toHaveCount(0)
  await expect(page.locator('main').first()).toBeVisible()
})
