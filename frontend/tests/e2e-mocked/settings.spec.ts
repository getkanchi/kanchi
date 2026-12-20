import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket, queue, queues, worker } from './support/kanchi'

// Settings: sections with their controls on the right, environments added and deleted in place
// (no dialogs), history windows with Save only when something changed, a cleanup that is counted
// before anything is removed, and Slack webhooks that say which workflows post through them.

const retention = { task_successful_days: 14, task_unsuccessful_days: 30, worker_events_days: 30, workflow_executions_days: 30, task_daily_stats_days: 365, inactive_sessions_days: 30 }
const schedule = { enabled: true, preset: 'daily', hour: 3, minute: 0, weekday: 0, month_day: 1, timezone: 'UTC' }
const never = { status: 'never', started_at: null, finished_at: null, total_deleted: 0, dry_run: false, error: null, results: [] }

function snapshot(lastRun: Record<string, unknown> = never) {
  return { data_retention: retention, retention_schedule: schedule, retention_last_run: lastRun }
}

function cleanup(dryRun: boolean) {
  return {
    dry_run: dryRun,
    total_deleted: 1204,
    policy: retention,
    results: [
      { key: 'tasks_successful', label: 'Successful task history', retention_days: 14, deleted: 1200 },
      { key: 'worker_events', label: 'Worker events', retention_days: 30, deleted: 4 },
    ],
  }
}

test('a failed automatic cleanup opens the page; a cleanup is counted, then removed', async ({ page, baseURL }) => {
  const runs: boolean[] = []
  await mockKanchi(page, baseURL!, {
    '/api/config': snapshot({ ...never, status: 'error', started_at: '2026-12-18T03:00:00Z', finished_at: '2026-12-18T03:00:04Z', error: 'database is locked' }),
    '/api/config/retention/cleanup': async (route) => {
      const dryRun = new URL(route.request().url()).searchParams.get('dry_run') === 'true'
      runs.push(dryRun)
      await route.fulfill({ json: cleanup(dryRun) })
    },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/settings/workspace`)

  const state = page.getByTestId('settings-state')
  await expect(state).toContainText('The last automatic cleanup failed')
  await expect(state).toContainText('database is locked')

  // Counting first: nothing is removed by the preview.
  await state.getByRole('button', { name: 'Preview a cleanup' }).click()
  const result = page.getByTestId('cleanup-result')
  await expect(result).toContainText('A cleanup now would remove 1,204 rows.')
  await expect(result.getByRole('row')).toHaveCount(3)
  expect(runs).toEqual([true])

  await result.getByRole('button', { name: 'Remove 1,204 rows' }).click()
  await expect(result).toContainText('Removed 1,204 rows.')
  await expect(result.getByRole('button', { name: /^Remove/ })).toHaveCount(0)
  expect(runs).toEqual([true, false])
})

test('the windows line up as rows; an unsaved change is saved before a cleanup', async ({ page, baseURL }) => {
  const saved: string[] = []
  await mockKanchi(page, baseURL!, {
    '/api/config': snapshot(),
  })
  await page.route('**/api/config/settings/**', async (route) => {
    saved.push(decodeURIComponent(new URL(route.request().url()).pathname.split('/').pop()!))
    await route.fulfill({ json: { key: 'x', value: 1, value_type: 'number' } })
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/settings/workspace`)

  // Nothing failed: the page has no red line, and the cleanup row says what on means.
  await expect(page.getByTestId('settings-state')).toHaveCount(0)
  await expect(page.getByText('Removes history older than these windows.')).toBeVisible()
  const save = page.getByRole('button', { name: 'Save', exact: true })
  await expect(save).toHaveCount(0)

  await page.getByLabel('Successful runs').fill('7')
  await expect(page.getByText('Not saved yet.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Preview cleanup' })).toBeDisabled()
  await expect(page.getByText('Save your changes first: a cleanup uses the saved windows.')).toBeVisible()

  await page.getByRole('combobox', { name: 'How often' }).selectOption('weekly')
  await expect(page.getByRole('combobox', { name: 'Weekday' })).toBeVisible()

  await save.click()
  await expect(page.getByRole('status')).toHaveText('Saved.')
  expect(saved).toContain('data_retention.task_successful_days')
  expect(saved).toContain('data_retention.schedule.preset')
})

test('deleting a Slack webhook names the workflows that post through it', async ({ page, baseURL }) => {
  const webhook = { id: 'c1', name: '#payments', action_type: 'slack.notify', usage_count: 12, last_used_at: null, config: { webhook_url: 'https://hooks.slack.com/…ab9z', webhook_url_set: true } }
  const posting = (id: string, name: string) => ({
    id, name, enabled: true, trigger: { type: 'task.failed' }, priority: 100, cooldown_seconds: 0,
    actions: [{ type: 'slack.notify', params: { config_id: 'c1', template: 'x' } }],
    execution_count: 0, success_count: 0, failure_count: 0,
  })
  await mockKanchi(page, baseURL!, {
    '/api/config': snapshot(),
    '/api/action-configs': [webhook],
    '/api/workflows': [posting('w1', 'Alert on failed charges'), posting('w2', 'Page the on-call engineer')],
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/settings/workspace`)

  const row = page.getByTestId('slack-webhook')
  await expect(row).toContainText('Used by “Alert on failed charges” and “Page the on-call engineer”')
  await row.getByRole('button', { name: 'Delete', exact: true }).click()
  // The row asks, in place: no dialog.
  await expect(page.getByRole('dialog')).toHaveCount(0)
  const ask = row.getByRole('group', { name: 'Delete #payments' })
  await expect(ask).toContainText('2 workflows post through it: “Alert on failed charges” and “Page the on-call engineer”. Their Slack action fails until it gets another webhook.')
  await row.getByRole('button', { name: 'Keep it' }).click()
  await expect(ask).toHaveCount(0)
  await expect(row.getByRole('button', { name: 'Edit' })).toBeVisible()
})

test('an environment is added in place, says what its patterns match, and is deleted in its row', async ({ page, baseURL }) => {
  const created: Array<Record<string, unknown>> = []
  const environments: Array<Record<string, unknown>> = [
    { id: 'e1', name: 'Staging', description: null, queue_patterns: ['staging-*'], worker_patterns: [], is_active: false, is_default: false, created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z' },
  ]
  const api = await mockKanchi(page, baseURL!, {
    '/api/config': snapshot(),
    '/api/queues': queues([queue('media', 0), queue('search', 0), queue('billing', 0)]),
    '/api/workers': [worker('media-worker-1@pod'), worker('sync-worker-1@pod')],
    '/api/environments': async (route) => {
      if (route.request().method() === 'POST') {
        const body = route.request().postDataJSON() as Record<string, unknown>
        created.push(body)
        const env = { id: 'e2', description: null, is_active: false, created_at: '2026-12-19T00:00:00Z', updated_at: '2026-12-19T00:00:00Z', ...body }
        environments.push(env)
        await route.fulfill({ status: 201, json: env })
        return
      }
      await route.fulfill({ json: environments })
    },
  })
  api.set('/api/environments/e1', async (route) => {
    environments.splice(0, 1)
    await route.fulfill({ status: 204, body: '' })
  })
  await mockSocket(page)

  // The environment menu opens Settings at its environments, not a dialog.
  await page.goto(`${baseURL}/`)
  await page.getByRole('button', { name: /^Environment:/ }).first().click()
  await page.getByRole('menuitem', { name: 'Manage environments' }).click()
  await expect(page).toHaveURL(/\/settings\/workspace#environments$/)
  await expect(page.getByRole('dialog')).toHaveCount(0)

  const section = page.locator('#environments')
  // Staging matches none of the three queues Kanchi has seen: its row says so.
  await expect(section.getByTestId('environment-row')).toHaveCount(1)
  await expect(section.getByTestId('environment-note')).toHaveText('No queue or worker Kanchi has seen matches it, so it shows nothing yet.')

  await section.getByRole('button', { name: 'New environment' }).click()
  const editor = section.getByTestId('environment-editor')
  await editor.getByLabel('Name').fill('Production')
  // A pasted list becomes one token each; the line under the field says what they match.
  await editor.getByLabel('Queues').fill('media, search')
  await editor.getByLabel('Queues').press('Enter')
  await expect(editor.getByTestId('pattern-token')).toHaveText(['media', 'search'])
  await expect(editor.getByTestId('queue-match')).toHaveText('Matches media and search: 2 of the 3 queues Kanchi has seen.')
  await editor.getByLabel('Workers').fill('nope-*')
  await editor.getByLabel('Workers').press('Enter')
  await expect(editor.getByTestId('worker-match')).toHaveText('Matches none of the 2 workers Kanchi has seen.')
  await expect(editor).toContainText('A task shows when its queue or its worker matches.')
  await editor.getByRole('button', { name: 'Remove nope-*' }).click()
  await editor.getByRole('checkbox', { name: 'Default environment' }).click()
  await editor.getByRole('button', { name: 'Add environment' }).click()

  await expect(editor).toHaveCount(0)
  expect(created).toEqual([{ name: 'Production', queue_patterns: ['media', 'search'], worker_patterns: [], is_default: true }])
  await expect(section.getByTestId('environment-row')).toHaveCount(2)
  await expect(section.getByTestId('environment-row').nth(1)).toContainText('Default')

  // Deleting asks in the row, then removes it.
  const staging = section.getByTestId('environment-row').first()
  await staging.getByRole('button', { name: 'Delete', exact: true }).click()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(staging).toContainText('Delete Staging? Tasks stay; browsers showing it go back to all environments.')
  await staging.getByRole('button', { name: 'Delete environment' }).click()
  await expect(section.getByTestId('environment-row')).toHaveCount(1)
  await expect(section.getByTestId('environment-row')).toContainText('Production')
})

test('a long database URL stays inside the mobile connection card', async ({ page, baseURL }) => {
  const database = 'sqlite:////home/agent/Developer/kanchi/.local/dev/kanchi.db'
  await page.setViewportSize({ width: 382, height: 578 })
  await mockKanchi(page, baseURL!, {
    '/api/config': snapshot(),
    '/api/health/details': { database_url: database },
  })
  await mockSocket(page)
  await page.goto(`${baseURL}/settings/workspace`)

  const card = page.locator('#connection .bg-raised')
  const value = card.getByText(database)
  await expect(value).toBeVisible()
  expect(await value.evaluate(el => el.scrollWidth > el.clientWidth)).toBe(true)
  await expect(value).toHaveCSS('text-overflow', 'ellipsis')
  const bounds = await card.evaluate(el => el.getBoundingClientRect().toJSON())
  const url = await value.evaluate(el => el.getBoundingClientRect().toJSON())
  expect(url.left).toBeGreaterThanOrEqual(bounds.left)
  expect(url.right).toBeLessThanOrEqual(bounds.right)
})
