import { test, expect, type Page } from '@playwright/test'
import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'
import { openTaskList } from './support/sandbox'

async function openLogin(page: Page) {
  await page.goto('/ui/login')
  await expect(page.getByRole('button', { name: 'Continue with Google' })).toBeEnabled()
  const unauthorized = await page.request.get('/api/environments')
  expect(unauthorized.status()).toBe(401)
}

async function popup(page: Page) {
  const opened = page.waitForEvent('popup')
  await page.getByRole('button', { name: 'Continue with Google' }).click()
  const provider = await opened
  await expect(provider.getByRole('heading', { name: 'Local OAuth test provider' })).toBeVisible()
  return provider
}

async function expectAuthenticated(page: Page) {
  await expect(page).toHaveURL(/\/ui\/(\?.*)?$/)
  await expect.poll(() => page.evaluate(() => Boolean(localStorage.getItem('kanchi_access_token')))).toBe(true)
  const response = await page.evaluate(async () => {
    const headers = {
      'Authorization': `Bearer ${localStorage.getItem('kanchi_access_token')}`,
      'X-Session-ID': localStorage.getItem('kanchi_session_id') || '',
    }
    const user = await fetch('/api/auth/me', { headers })
    const environments = await fetch('/api/environments', { headers })
    return { user: await user.json(), status: environments.status }
  })
  expect(response.user.email).toBe('developer@example.test')
  expect(response.status).toBe(200)
}

test('OAuth popup returns real tokens to the private browser context and closes', async ({ page }) => {
  await openLogin(page)
  const provider = await popup(page)
  expect(await provider.evaluate(() => window.opener !== null)).toBe(true)
  const closed = provider.waitForEvent('close')
  await provider.getByRole('link', { name: 'Sign in', exact: true }).click()
  await closed
  await expectAuthenticated(page)
  await page.reload()
  await expectAuthenticated(page)
})

test('lost window.opener delivers tokens through the state-bound channel', async ({ page }) => {
  await openLogin(page)
  const provider = await popup(page)
  const closed = provider.waitForEvent('close')
  await provider.getByRole('link', { name: 'Sign in without window.opener', exact: true }).click()
  await closed
  await expectAuthenticated(page)
})

test('provider COOP isolation severs the opener and login still completes', async ({ page }) => {
  await openLogin(page)
  const provider = await popup(page)
  await provider.getByRole('link', { name: 'Sign in with Cross-Origin-Opener-Policy' }).click()
  await expect(provider.getByRole('heading', { name: 'Isolated provider' })).toBeVisible()
  expect(await provider.evaluate(() => window.opener)).toBeNull()
  const closed = provider.waitForEvent('close')
  await provider.getByRole('link', { name: 'Finish sign in' }).click()
  await closed
  await expectAuthenticated(page)
})

test('provider denial with no opener reaches the main tab and permits retry', async ({ page }) => {
  await openLogin(page)
  const provider = await popup(page)
  const closed = provider.waitForEvent('close')
  await provider.getByRole('link', { name: 'Deny without window.opener' }).click()
  await closed
  await expect(page.getByText('Sign-in was cancelled or denied at the provider.', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Continue with Google' })).toBeEnabled()
  expect(await page.evaluate(() => localStorage.getItem('kanchi_access_token'))).toBeNull()
  const retry = await popup(page)
  await retry.getByRole('link', { name: 'Sign in', exact: true }).click()
  await expectAuthenticated(page)
})

test('popup blocking shows an actionable error without requesting authorization', async ({ page }) => {
  await page.addInitScript(() => {
    window.open = () => null
  })
  await openLogin(page)
  let authorizeRequests = 0
  page.on('request', (request) => {
    if (request.url().includes('/oauth/google/authorize')) authorizeRequests++
  })
  await page.getByRole('button', { name: 'Continue with Google' }).click()
  await expect(page.getByText('The login popup was blocked. Allow popups and try again.')).toBeVisible()
  expect(authorizeRequests).toBe(0)
  await expect(page.getByRole('button', { name: 'Continue with Google' })).toBeEnabled()
})

test('popup is opened before a slow authorization request loses user activation', async ({ page }) => {
  await openLogin(page)
  let release!: () => void
  const gate = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route('**/api/auth/oauth/google/authorize?**', async (route) => {
    await gate
    await route.continue()
  })
  const opened = page.waitForEvent('popup')
  await page.getByRole('button', { name: 'Continue with Google' }).click()
  const provider = await opened
  expect(provider.url()).toBe('about:blank')
  release()
  await expect(provider.getByRole('heading', { name: 'Local OAuth test provider' })).toBeVisible()
  await provider.getByRole('link', { name: 'Sign in', exact: true }).click()
  await expectAuthenticated(page)
})

test('unrelated windows and channels cannot complete a pending login', async ({ page }) => {
  await openLogin(page)
  const provider = await popup(page)
  await page.evaluate(() => {
    window.postMessage({ type: 'oauth-complete', payload: { error: 'untrusted message' } }, window.location.origin)
    const unrelated = new BroadcastChannel('kanchi-oauth:wrong-state')
    unrelated.postMessage({ type: 'oauth-complete', payload: { error: 'untrusted channel' } })
    unrelated.close()
  })
  await expect(page.getByText('untrusted message', { exact: true })).toHaveCount(0)
  await expect(page.getByText('untrusted channel', { exact: true })).toHaveCount(0)
  await expect(page).toHaveURL(/\/ui\/login$/)
  await provider.getByRole('link', { name: 'Sign in', exact: true }).click()
  await expectAuthenticated(page)
})

test('cancelling a pending authorization closes the popup and allows a new login', async ({ page }) => {
  await openLogin(page)
  let release!: () => void
  const gate = new Promise<void>((resolve) => {
    release = resolve
  })
  await page.route('**/api/auth/oauth/google/authorize?**', async (route) => {
    await gate
    await route.continue()
  })
  const opened = page.waitForEvent('popup')
  await page.getByRole('button', { name: 'Continue with Google' }).click()
  const provider = await opened
  const closed = provider.waitForEvent('close')
  await page.getByRole('button', { name: 'Cancel sign-in' }).click()
  await closed
  release()
  await page.unrouteAll({ behavior: 'wait' })
  await expect(page.getByRole('button', { name: 'Continue with Google' })).toBeEnabled()
  const retry = await popup(page)
  await retry.getByRole('link', { name: 'Sign in', exact: true }).click()
  await expectAuthenticated(page)
})

test('authorization errors close the blank popup and restore the sign-in button', async ({ page }) => {
  await openLogin(page)
  await page.route('**/api/auth/oauth/google/authorize?**', route => route.fulfill({
    status: 400,
    contentType: 'application/json',
    body: JSON.stringify({ detail: 'OAuth is unavailable' }),
  }))
  const opened = page.waitForEvent('popup')
  await page.getByRole('button', { name: 'Continue with Google' }).click()
  const provider = await opened
  await expect.poll(() => provider.isClosed()).toBe(true)
  await expect(page.getByText('OAuth is unavailable', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Continue with Google' })).toBeEnabled()
})

test('authenticated task monitoring receives worker events and live WebSocket updates', async ({ page }) => {
  await openLogin(page)
  const provider = await popup(page)
  await provider.getByRole('link', { name: 'Sign in', exact: true }).click()
  await expectAuthenticated(page)
  const root = resolve(process.cwd(), '..')
  const redisPort = process.env.KANCHI_LOCAL_REDIS_PORT || '16389'
  const frames: string[] = []
  page.on('websocket', socket => socket.on('framereceived', frame => frames.push(frame.payload.toString())))
  await page.reload()
  await expectAuthenticated(page)
  await expect.poll(() => frames.length, { timeout: 15_000 }).toBeGreaterThan(0)
  // The list is open before the tasks are sent, so their rows have to arrive live.
  await openTaskList(page)
  const taskIds = execFileSync(resolve(root, '.local/venv/bin/python'), [resolve(root, 'scripts/local/tasks.py')], {
    env: { ...process.env, CELERY_BROKER_URL: `redis://127.0.0.1:${redisPort}/0` },
    encoding: 'utf8',
  }).trim().split('\n')
  expect(taskIds).toHaveLength(3)
  await expect.poll(async () => page.evaluate(async (ids) => {
    const headers = { Authorization: `Bearer ${localStorage.getItem('kanchi_access_token')}` }
    const histories = await Promise.all(ids.map(id => fetch(`/api/events/${id}`, { headers }).then(r => r.json())))
    return histories.map(events => Array.isArray(events) ? events.some(event => ['task-succeeded', 'task-failed'].includes(event.event_type)) : false)
  }, taskIds), { timeout: 30_000 }).toEqual([true, true, true])
  await expect.poll(() => frames.some(frame => taskIds.some(id => frame.includes(id))), { timeout: 20_000 }).toBe(true)
  await expect(page.getByRole('checkbox', { name: `Select task ${taskIds[1]}`, exact: true })).toBeVisible()
  const progress = await page.evaluate(async (id) => {
    const response = await fetch(`/api/tasks/${id}/progress`, {
      headers: { Authorization: `Bearer ${localStorage.getItem('kanchi_access_token')}` },
    })
    return response.json()
  }, taskIds[2])
  expect(progress.latest.progress).toBe(100)
})
