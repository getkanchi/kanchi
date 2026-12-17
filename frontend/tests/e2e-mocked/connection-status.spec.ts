import { test, expect } from '@playwright/test'
import { healthy, mockKanchi, mockSocket } from './support/kanchi'

test('with the socket down the page never shows a green Live', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, { '/api/health': healthy() })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.connected()
  await expect(page.getByTestId('live-toggle')).toHaveAttribute('data-state', 'live')
  await expect(page.getByTestId('connection-status')).toHaveAttribute('data-status', 'ok')

  socket.accept(false)
  await socket.closeAll()
  await expect(page.getByTestId('live-toggle')).toHaveAttribute('data-state', 'interrupted')
  await expect(page.getByTestId('live-toggle')).toContainText('Live paused: reconnecting')
  await expect(page.getByTestId('connection-status')).toContainText('Live updates down')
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
