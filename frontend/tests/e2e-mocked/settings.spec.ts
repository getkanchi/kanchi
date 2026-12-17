import { test, expect } from '@playwright/test'
import { mockKanchi, mockSocket } from './support/kanchi'

// Settings: one sentence on cleanup, history windows as sentences, a cleanup that is counted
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

test('the windows are sentences; an unsaved change is saved before a cleanup', async ({ page, baseURL }) => {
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

  await expect(page.getByTestId('settings-state')).toContainText(/^Kanchi cleans up every day at 03:00 UTC.*It has not cleaned up yet\.$/)
  const save = page.getByRole('button', { name: 'Save', exact: true })
  await expect(save).toBeDisabled()

  await page.getByLabel('Keep successful task history for').fill('7')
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
  await expect(row).toContainText('Used by Alert on failed charges and Page the on-call engineer')
  await row.getByRole('button', { name: 'Delete', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Delete #payments?' })
  await expect(dialog).toContainText('2 workflows post through it: “Alert on failed charges” and “Page the on-call engineer”. Their Slack action fails until it gets another webhook.')
  await dialog.getByRole('button', { name: 'Keep it' }).click()
  await expect(dialog).toHaveCount(0)
})
