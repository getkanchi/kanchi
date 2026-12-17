import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket } from './support/kanchi'

// The sign-in page: the methods this Kanchi offers, which accounts may use them, and the API's
// own reason when it refuses. The OAuth round trip itself is tested against the sandbox
// (tests/e2e/oauth.spec.ts).

const everyMethod = {
  auth_enabled: true,
  basic_enabled: true,
  oauth_providers: ['google', 'github'],
  allowed_email_patterns: ['*@payments.example.com', '*@ops.example.com'],
}

test('a refused password shows the API\'s reason, and the page says which accounts may sign in', async ({ page, baseURL }) => {
  const attempts: unknown[] = []
  await mockKanchi(page, baseURL!, {
    '/api/auth/config': everyMethod,
    '/api/auth/basic/login': async (route) => {
      attempts.push(route.request().postDataJSON())
      await route.fulfill({ status: 401, json: { detail: 'Invalid username or password' } })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/tasks`)

  await expect(page).toHaveURL(/\/login$/)
  await expect(page.getByRole('heading', { name: 'Sign in to Kanchi' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Continue with GitHub' })).toBeEnabled()
  await expect(page.getByRole('button', { name: 'Continue with Google' })).toBeEnabled()
  await expect(page.getByText('Use a GitHub or Google account with an address at payments.example.com and ops.example.com.', { exact: true })).toBeVisible()

  await page.getByLabel('Username').fill('oncall')
  await page.getByLabel('Password').fill('not-the-password')
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()

  await expect(page.getByRole('alert')).toHaveText('Invalid username or password')
  expect(attempts).toEqual([expect.objectContaining({ username: 'oncall', password: 'not-the-password' })])
  await expect(page.getByRole('button', { name: 'Sign in', exact: true })).toBeEnabled()
})

test('with only a provider and no allowed patterns, the page is one button', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/auth/config': { auth_enabled: true, basic_enabled: false, oauth_providers: ['google'], allowed_email_patterns: [] },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/login`)

  await expect(page.getByRole('button', { name: 'Continue with Google' })).toBeVisible()
  await expect(page.getByLabel('Username')).toHaveCount(0)
  await expect(page.getByText(/^Use a /)).toHaveCount(0)
})

test('with sign-in off, the page says so and opens the dashboard', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!)
  await mockSocket(page)
  await page.goto(`${baseURL}/login`)

  await expect(page.getByRole('heading', { name: 'Sign-in is off' })).toBeVisible()
  await expect(page.getByText('Anyone who can open this Kanchi can use it.')).toBeVisible()
  await page.getByRole('link', { name: 'Open the dashboard' }).click()
  await expect(page).toHaveURL(/\/$/)
})
