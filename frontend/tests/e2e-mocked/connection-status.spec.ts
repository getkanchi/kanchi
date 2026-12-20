import { test, expect } from '@playwright/test'
import { healthy, mockKanchi, mockSocket } from './support/kanchi'

test('the live toggle stays in place and usable while the socket reconnects', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 382, height: 578 })
  await mockKanchi(page, baseURL!, { '/api/health': healthy() })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()
  const toggle = page.getByTestId('live-toggle')
  await expect(toggle).toHaveAttribute('data-state', 'live')
  await page.evaluate(() => document.fonts.ready)
  const width = () => toggle.evaluate(button => button.offsetWidth)
  const liveWidth = await width()
  await expect(page.getByTestId('connection-status')).toHaveCount(0)

  socket.accept(false)
  await socket.closeAll()
  await expect(toggle).toHaveAttribute('data-state', 'interrupted')
  await expect(toggle).toHaveAccessibleName('Pause')
  expect(await width()).toBe(liveWidth)
  await expect(page.getByTestId('connection-status')).toContainText('Live updates down')

  await toggle.click()
  await expect(toggle).toHaveAccessibleName('Resume')
  expect(await width()).toBe(liveWidth)
})

test('the connection pill tells an unreachable backend from a broker problem from a quiet install', async ({ page, baseURL }) => {
  const api = await mockKanchi(page, baseURL!, { '/api/health': healthy({ broker_connected: false }) })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)
  const pill = page.getByTestId('connection-status')
  await expect(pill).toHaveAttribute('data-status', 'broker-unreachable')
  await expect(pill).toContainText('Broker unreachable')

  api.set('/api/health', healthy({ last_event_at: null }))
  await page.reload()
  await expect(pill).toHaveAttribute('data-status', 'no-events')

  api.set('/api/health', route => route.abort('connectionrefused'))
  await page.reload()
  await expect(pill).toHaveAttribute('data-status', 'kanchi-unreachable')
  await expect(pill).toContainText('Kanchi unreachable')
})

test('an older backend without the new health fields is not shown as all good', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/health': { status: 'healthy', monitor_running: true, workers: 1 } })
  await mockSocket(page)
  await page.goto(`${baseURL}/`)
  const pill = page.getByTestId('connection-status')
  await expect(pill).toHaveAttribute('data-status', 'broker-unknown')
  await pill.click()
  await expect(page.getByTestId('check-Kanchi to broker')).toContainText('Not known')
})

test('switching between Runs and Task types keeps the tabs in place', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 382, height: 578 })
  await mockKanchi(page, baseURL!, { '/api/health': healthy(), '/api/registry/tasks': [], '/api/registry/tags': [] })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()

  const tabs = page.getByRole('navigation', { name: 'Tasks' })
  const pause = page.getByRole('button', { name: 'Pause', exact: true })
  await expect(pause).toBeEnabled()
  await page.evaluate(() => document.fonts.ready)
  const bounds = await tabs.boundingBox()

  await tabs.getByText('Task types').click()
  await expect(page).toHaveURL(/\/tasks$/)
  await expect(tabs).toBeVisible()
  expect(await tabs.boundingBox()).toEqual(bounds)
  await expect(pause).toBeDisabled()

  await tabs.getByText('Runs').click()
  await expect(pause).toBeEnabled()
  expect(await tabs.boundingBox()).toEqual(bounds)
})
