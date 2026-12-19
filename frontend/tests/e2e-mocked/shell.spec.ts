import { test, expect } from '@playwright/test'
import { healthy, mockKanchi, mockSocket } from './support/kanchi'

test('from 1024 px the sidebar holds the pages and search; live says nothing', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1280, height: 800 })
  await mockKanchi(page, baseURL!, { '/api/health': healthy(), '/api/workflows': [], '/api/registry/tasks': [], '/api/registry/tags': [] })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await socket.connected()

  const nav = page.getByRole('navigation', { name: 'Main' })
  await expect(nav.getByRole('link', { name: 'Dashboard' })).toHaveAttribute('aria-current', 'page')
  await nav.getByRole('link', { name: 'Workflows' }).click()
  await expect(page).toHaveURL(/\/workflows$/)
  await expect(nav.getByRole('link', { name: 'Workflows' })).toHaveAttribute('aria-current', 'page')
  await expect(nav.getByRole('link', { name: 'Dashboard' })).not.toHaveAttribute('aria-current', 'page')

  await nav.getByRole('button', { name: 'Search' }).click()
  const palette = page.getByTestId('command-palette')
  await expect(palette).toBeVisible()
  await palette.getByRole('option', { name: 'Go to Tasks', exact: true }).click()
  await expect(page).toHaveURL(/\/runs(\?|$)/)
  await expect(palette).toHaveCount(0)
  await expect(nav.getByRole('link', { name: 'Tasks' })).toHaveAttribute('aria-current', 'page')

  // Task types, main's task registry, keeps its address and counts as Tasks in the navigation.
  await page.getByRole('navigation', { name: 'Tasks' }).getByRole('link', { name: 'Task types' }).click()
  await expect(page).toHaveURL(/\/tasks$/)
  await expect(nav.getByRole('link', { name: 'Tasks' })).toHaveAttribute('aria-current', 'page')

  // Live is the normal state: no line for it.
  await expect(page.getByTestId('connection-status')).toHaveCount(0)
  await expect(nav.getByRole('button', { name: /^Switch to/ })).toBeVisible()
})

test('below 1024 px a compact bar replaces the sidebar and fits a phone', async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await mockKanchi(page, baseURL!, { '/api/health': healthy() })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/`)
  await socket.connected()

  // Live: no connection line in the bar either.
  await expect(page.getByTestId('connection-status')).toHaveCount(0)
  const nav = page.getByRole('navigation', { name: 'Main' })
  await expect(nav.getByRole('link', { name: 'Tasks' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Search' })).toBeVisible()
  await expect(nav.getByRole('link')).toHaveCount(6)
  const header = await page.locator('header').first().evaluate(el => el.scrollWidth - el.clientWidth)
  expect(header).toBe(0)
})
