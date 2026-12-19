import { test, expect, type Page, type Route } from '@playwright/test'
import { NOW, mockKanchi, mockSocket, taskEvent } from './support/kanchi'

/** Reruns as the design does them: sent at once from the run's panel, followed by its line. */

type Json = Parameters<typeof taskEvent>[1]

function list(...rows: ReturnType<typeof taskEvent>[]) {
  return { data: rows, pagination: { page: 0, limit: 10, total: rows.length, total_pages: 1, has_next: false, has_prev: false } }
}

function action(items: Array<{ original: string, rerun?: string, outcome?: string, reason?: string }>, type = 'rerun') {
  return {
    id: `action-${Math.random().toString(36).slice(2)}`,
    action_type: type,
    status: 'completed',
    initiated_by: 'anonymous',
    initiated_by_current_session: true,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    original_task_ids: items.map(i => i.original),
    selected_count: items.length,
    created_count: items.filter(i => (i.outcome ?? 'created') === 'created').length,
    skipped_count: items.filter(i => (i.outcome ?? 'created') !== 'created').length,
    failed_count: 0,
    rerun_lifecycle_counts: {},
    items: items.map((i, n) => ({
      id: n + 1,
      original_task_id: i.original,
      outcome: i.outcome ?? 'created',
      rerun_task_id: i.rerun ?? null,
      rerun_task: null,
      reason: i.reason ?? null,
      created_at: NOW,
      updated_at: NOW,
    })),
  }
}

function preflight(items: Json[]) {
  return { total: items.length, ready_count: items.length, unavailable_count: 0, replayable_count: items.length, repairable_count: 0, blocked_count: 0, max_selection_size: 100, items }
}

/** POST /api/task-actions: the bodies sent, and the action each answers with. */
function actionsRoute(answer: (body: { action_type: string, task_ids: string[] }) => unknown, bodies: unknown[] = []) {
  return async (route: Route) => {
    if (route.request().method() !== 'POST') {
      await route.fulfill({ json: { data: [], max_selection_size: 100 } })
      return
    }
    const body = route.request().postDataJSON()
    bodies.push(body)
    await route.fulfill({ json: answer(body) })
  }
}

async function openRun(page: Page, name: string) {
  await page.getByRole('cell', { name, exact: true }).click()
  return page.getByTestId('task-run-panel')
}

const charge = (id: string, overrides: Json = {}) => taskEvent(id, {
  task_name: 'billing.tasks.charge',
  event_type: 'task-failed',
  exception: 'GatewayTimeout()',
  args: ['acct_1'],
  kwargs: { amount: 49.5, currency: 'EUR' },
  ...overrides,
})

test.beforeEach(async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
})

test('Rerun sends at once, and the line under the buttons follows it until it worked', async ({ page, baseURL }) => {
  const bodies: unknown[] = []
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1')),
    '/api/task-actions': actionsRoute(() => action([{ original: 't-1', rerun: 'r-1' }]), bodies),
    '/api/events/r-1': [charge('r-1', { event_type: 'task-succeeded', exception: null })],
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  const panel = await openRun(page, 'billing.tasks.charge')
  await panel.getByRole('button', { name: 'Rerun', exact: true }).click()
  const line = panel.getByTestId('rerun-line')
  await expect(line).toContainText(/Rerun at \d\d:\d\d:\d\d by you, running\./)
  await expect.poll(() => bodies).toEqual([{ action_type: 'rerun', task_ids: ['t-1'] }])
  // No review dialog.
  await expect(page.getByRole('dialog', { name: /rerun/i })).toHaveCount(0)

  socket.send(charge('r-1', { event_type: 'task-started', exception: null }))
  await expect(line).toContainText('by you, running.')
  socket.send(charge('r-1', { event_type: 'task-succeeded', exception: null }))
  await expect(line).toContainText('by you, worked.')

  await line.getByRole('button', { name: 'Open' }).click()
  await expect(page).toHaveURL(/task=r-1/)
})

test('a rerun that fails says it failed again', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1')),
    '/api/task-actions': actionsRoute(() => action([{ original: 't-1', rerun: 'r-1' }])),
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  const panel = await openRun(page, 'billing.tasks.charge')
  await panel.getByRole('button', { name: 'Rerun', exact: true }).click()
  socket.send(charge('r-1'))
  await expect(panel.getByTestId('rerun-line')).toContainText('by you, failed again.')
})

test('a rerun Kanchi refuses says why, in the check\'s words', async ({ page, baseURL }) => {
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1')),
    '/api/task-actions': async (route: Route) => {
      if (route.request().method() !== 'POST') return route.fulfill({ json: { data: [], max_selection_size: 100 } })
      await route.fulfill({ status: 400, json: { detail: 'No selected tasks can be rerun.' } })
    },
    '/api/task-actions/rerun/preflight': preflight([{ task_id: 't-1', review_state: 'blocked', ready: false, reason: 'Kanchi never saw this task\'s arguments.' }]),
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  const panel = await openRun(page, 'billing.tasks.charge')
  await panel.getByRole('button', { name: 'Rerun', exact: true }).click()
  await expect(panel.getByRole('alert')).toHaveText('Kanchi did not rerun it: Kanchi never saw this task\'s arguments.')
})

test('Edit and rerun turns the arguments into fields in place, lists the change and sends it', async ({ page, baseURL }) => {
  const submitted: unknown[] = []
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1')),
    '/api/task-actions/rerun/preflight': preflight([{
      task_id: 't-1', review_state: 'replayable', ready: true, reason: null, fingerprint: 'fp-1',
      baseline: { args: ['acct_1'], kwargs: { amount: 49.5, currency: 'EUR' } },
    }]),
    '/api/task-actions/rerun': async (route: Route) => {
      submitted.push(route.request().postDataJSON())
      await route.fulfill({ json: action([{ original: 't-1', rerun: 'r-1' }]) })
    },
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  const panel = await openRun(page, 'billing.tasks.charge')
  const tree = panel.getByTestId('arg-tree')
  const before = await tree.boundingBox()
  await panel.getByRole('button', { name: 'Edit and rerun' }).click()
  const editor = panel.getByTestId('rerun-editor')
  await expect(editor).toContainText('Edit and rerun')
  // The cursor is in the first value, ready to type.
  await expect(editor.locator('input, select').first()).toBeFocused()
  // The same rows, now inputs: nothing jumps.
  const after = await editor.getByTestId('arg-tree').boundingBox()
  expect(Math.abs(after!.x - before!.x)).toBeLessThan(1)
  await expect(panel.getByRole('button', { name: 'Resolve' })).toHaveCount(0)

  const send = editor.getByRole('button', { name: 'Rerun with changes' })
  await expect(send).toBeDisabled()
  const amount = editor.getByRole('textbox', { name: 'amount=' })
  await amount.fill('5x')
  await expect(editor).toContainText('Not a number')
  await amount.fill('52')
  await expect(editor).toContainText('What you changed')
  await expect(editor).toContainText('49.5 → 52')
  await editor.getByRole('button', { name: 'Rerun with 1 change' }).click()

  await expect.poll(() => submitted).toEqual([{ items: [{ task_id: 't-1', decision: 'submit', fingerprint: 'fp-1', args: ['acct_1'], kwargs: { amount: 52, currency: 'EUR' } }] }])
  await expect(panel.getByTestId('rerun-editor')).toHaveCount(0)
  const line = panel.getByTestId('rerun-line')
  await expect(line).toContainText('by you, with 1 changed value, running.')
  await line.getByRole('button', { name: 'Changes' }).click()
  await expect(panel).toContainText('49.5 → 52')
})

test('a rerun Kanchi recorded, opened after a reload, still says who sent it and what changed', async ({ page, baseURL }) => {
  const rerun = taskEvent('r-1', {
    task_name: 'billing.tasks.charge',
    event_type: 'task-succeeded',
    exception: null,
    args: ['acct_1'],
    kwargs: { amount: 52, currency: 'EUR' },
    submitted_rerun_kind: 'edited_override',
    submitted_rerun_args: ['acct_1'],
    submitted_rerun_kwargs: { amount: 52, currency: 'EUR' },
  })
  const recorded = { ...action([{ original: 't-1', rerun: 'r-1' }]), initiated_by_current_session: true }
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1', { rerun_by: [rerun], has_reruns: true, rerun_count: 1 })),
    '/api/task-actions': { data: [recorded], max_selection_size: 100 },
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  const panel = await openRun(page, 'billing.tasks.charge')
  const line = panel.getByTestId('rerun-line')
  await expect(line).toContainText('by you, with 1 changed value, worked.')
  await line.getByRole('button', { name: 'Changes' }).click()
  await expect(panel).toContainText('49.5 → 52')
})

test('cut-off arguments: Rerun asks for the cut-off part first', async ({ page, baseURL }) => {
  const cut = { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'truncated', original: '{\'id\': \'inv_9\', \'amo...' }
  const submitted: unknown[] = []
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1', { args: ['acct_1', [{ id: 'inv_8' }, cut]], kwargs: {} })),
    '/api/task-actions/rerun/preflight': preflight([{
      task_id: 't-1', review_state: 'repairable', ready: false, reason: 'Celery cut the arguments.', fingerprint: 'fp-2',
      baseline: { args: ['acct_1', [{ id: 'inv_8' }, cut]], kwargs: {} },
    }]),
    '/api/task-actions/rerun': async (route: Route) => {
      submitted.push(route.request().postDataJSON())
      await route.fulfill({ json: action([{ original: 't-1', rerun: 'r-1' }]) })
    },
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  const panel = await openRun(page, 'billing.tasks.charge')
  await expect(panel.getByTestId('run-arguments')).toContainText('cut off by Celery')
  await expect(panel).toContainText('app.amqp.argsrepr_maxsize')
  await expect(panel.getByRole('button', { name: 'Edit and rerun' })).toHaveCount(0)
  await panel.getByRole('button', { name: 'Rerun', exact: true }).click()

  const editor = panel.getByTestId('rerun-editor')
  await expect(editor).toContainText('Fill in the cut-off part')
  await expect(editor).toContainText('Everything after the cut is missing')
  await expect(editor.getByRole('button', { name: '1 cut-off value left' })).toBeDisabled()
  // The cursor waits in the value to fill in, not in the first one.
  await expect(editor.getByRole('textbox', { name: '[1], cut off' })).toBeFocused()
  await editor.getByRole('textbox', { name: '[1], cut off' }).fill('{"id": "inv_9"}')
  await editor.getByRole('button', { name: 'Rerun with these arguments' }).click()
  await expect.poll(() => submitted).toEqual([{ items: [{ task_id: 't-1', decision: 'submit', fingerprint: 'fp-2', args: ['acct_1', [{ id: 'inv_8' }, '{"id": "inv_9"}']], kwargs: {} }] }])
  await expect(panel.getByTestId('rerun-line')).toContainText('with the cut-off part filled in, running.')
})

test('keyword arguments Celery cut in a key read as cut off; the rerun is sent without what followed', async ({ page, baseURL }) => {
  // Celery wrote "{'invoice': 'inv_9', 'amount': 4900, 'curr...', ...}": the entries before the
  // cut, and "..." for what followed it.
  const rest = { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'truncated', original: '...' }
  const kwargs = { 'invoice': 'inv_9', 'amount': 4900, '...': rest }
  const submitted: unknown[] = []
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1', { args: [], kwargs })),
    '/api/task-actions/rerun/preflight': preflight([{
      task_id: 't-1', review_state: 'repairable', ready: false, reason: 'Celery cut the arguments.', fingerprint: 'fp-3',
      baseline: { args: [], kwargs },
    }]),
    '/api/task-actions/rerun': async (route: Route) => {
      submitted.push(route.request().postDataJSON())
      await route.fulfill({ json: action([{ original: 't-1', rerun: 'r-1' }]) })
    },
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  const panel = await openRun(page, 'billing.tasks.charge')
  const args = panel.getByTestId('run-arguments')
  await expect(args).toContainText('\'inv_9\'')
  await expect(args.locator('[data-path=\'[1,"..."]\']')).toContainText('Cut off by Celery')
  await expect(panel).not.toContainText('could not read')
  await panel.getByRole('button', { name: 'Rerun', exact: true }).click()

  const editor = panel.getByTestId('rerun-editor')
  await expect(editor).toContainText('Fill in the cut-off part')
  await expect(editor).toContainText('Cut off by Celery. Remove this to send without what followed.')
  // What followed the cut is no argument: nothing to type, only to remove.
  await expect(editor.locator('[data-path=\'[1,"..."]\'] input')).toHaveCount(0)
  await expect(editor.getByRole('button', { name: '1 cut-off value left' })).toBeDisabled()
  await expect(editor.getByRole('button', { name: 'Remove what Celery cut off' })).toBeFocused()
  await editor.getByRole('button', { name: 'Remove what Celery cut off' }).click()
  await editor.getByRole('button', { name: 'Rerun with these arguments' }).click()
  await expect.poll(() => submitted).toEqual([{ items: [{ task_id: 't-1', decision: 'submit', fingerprint: 'fp-3', args: [], kwargs: { invoice: 'inv_9', amount: 4900 } }] }])
})

test('long arguments read as a tree: folded invoices, ten at a time, a long text in three lines, copied as JSON', async ({ page, baseURL, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  const invoices = Array.from({ length: 70 }, (_, i) => ({ id: `inv_${1000 + i}`, amount: 120.5 + i, lines: [{ sku: `sku_${i}`, qty: 1 }] }))
  const note = 'Reconcile with the ledger export before posting. '.repeat(12)
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(taskEvent('s-1', {
      task_name: 'accounting.sync_customer_invoices_to_accounting_system',
      event_type: 'task-succeeded',
      args: ['cust_83', invoices],
      kwargs: { note, dry_run: false },
    })),
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  const panel = await openRun(page, 'accounting.sync_customer_invoices_to_accounting_system')
  const tree = panel.getByTestId('arg-tree')
  await expect(tree).toContainText('[0]')
  await expect(tree).toContainText('\'cust_83\'')
  // More than 12 values: the arguments are open, each invoice folds to one line.
  await expect(tree).toContainText('{\'id\': \'inv_1000\', \'amount\': 120.5, \'lines\': [{\'sku\': \'sku_0\', \'qty\': 1}]}')
  const folded = tree.locator('button[aria-expanded="false"]')
  await expect(folded).toHaveCount(10)
  await tree.getByRole('button', { name: 'Show the other 60' }).click()
  await expect(folded).toHaveCount(70)
  await folded.first().click()
  await expect(tree.locator('[data-path=\'[0,1,0,"id"]\']')).toContainText('\'inv_1000\'')

  await tree.getByRole('button', { name: 'Show all' }).click()
  await expect(tree.getByRole('button', { name: 'Show less' })).toBeVisible()

  await panel.getByRole('button', { name: 'Copy as JSON' }).click()
  await expect(panel.getByRole('button', { name: 'Copied' })).toBeVisible()
  const copied = JSON.parse(await page.evaluate(() => navigator.clipboard.readText()))
  expect(copied.args[1]).toHaveLength(70)
  expect(copied.kwargs.dry_run).toBe(false)
})

test('editing a long list shows its end and what needs filling in; the earlier items fold above', async ({ page, baseURL }) => {
  const ids = Array.from({ length: 55 }, (_, i) => `inv_${1000 + i}`)
  const cut = { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'truncated', original: '\'inv_10...' }
  const args = ['cust_83', [...ids, cut]]
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1', { task_name: 'accounting.sync_invoices', args, kwargs: {} })),
    '/api/task-actions/rerun/preflight': preflight([{
      task_id: 't-1', review_state: 'repairable', ready: false, reason: 'Celery cut the arguments.', fingerprint: 'fp-3',
      baseline: { args, kwargs: {} },
    }]),
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  const panel = await openRun(page, 'accounting.sync_invoices')
  await panel.getByRole('button', { name: 'Rerun', exact: true }).click()
  const editor = panel.getByTestId('rerun-editor')
  await expect(editor).toContainText('Fill in the cut-off part')
  // The last three of 56: [53], [54] and the cut-off [55], with the 53 before them folded above.
  const more = editor.getByRole('button', { name: 'Show 53 earlier items' })
  await expect(more).toBeVisible()
  await expect(editor.locator('[data-path=\'[0,1,53]\']')).toBeVisible()
  await expect(editor.getByRole('textbox', { name: '[55], cut off' })).toBeFocused()
  await expect(editor.locator('[data-path=\'[0,1,52]\']')).toHaveCount(0)
  await more.click()
  await expect(editor.locator('[data-path=\'[0,1,0]\']')).toBeVisible()
})

test('several selected runs: Rerun N counts them as they finish, and Kanchi says you can leave', async ({ page, baseURL }) => {
  const bodies: unknown[] = []
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1'), charge('t-2'), charge('t-3', { task_name: 'billing.tasks.refund' })),
    '/api/task-actions': actionsRoute(body => action(body.task_ids.map((id, i) => ({ original: id, rerun: `r-${i + 1}` }))), bodies),
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  await page.getByRole('checkbox', { name: 'Select task t-2' }).click()
  await page.getByRole('checkbox', { name: 'Select task t-3' }).click()
  const bar = page.getByTestId('selection-bar')
  await expect(bar).toContainText('2 selected')
  await bar.getByRole('button', { name: 'Rerun 2' }).click()
  await expect.poll(() => bodies).toEqual([{ action_type: 'rerun', task_ids: ['t-2', 't-3'] }])

  const strip = page.getByTestId('rerun-strip')
  await expect(strip).toContainText('0 of 2 finished')
  await expect(strip).toContainText('You can leave this page. The reruns continue.')
  socket.send(charge('r-1', { event_type: 'task-succeeded', exception: null }))
  await expect(strip).toContainText('1 of 2 finished')
  socket.send(charge('r-2', { event_type: 'task-succeeded', exception: null }))
  await expect(strip).toContainText('All 2 reruns succeeded')
})

test('a selection with one cut-off run says it is left out, in the singular', async ({ page, baseURL }) => {
  const cut = { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'truncated', original: '{\'id\': \'inv_9\', \'amo...' }
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1'), charge('t-2', { args: ['acct_1', [{ id: 'inv_8' }, cut]], kwargs: {} })),
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  await page.getByRole('checkbox', { name: 'Select visible tasks' }).click()
  const bar = page.getByTestId('selection-bar')
  await expect(bar).toContainText('1 has cut-off arguments and is left out of a rerun.')
  await expect(bar.getByRole('button', { name: 'Rerun 1' })).toBeVisible()
})

test('several selected failures: Resolve N resolves them and runs nothing', async ({ page, baseURL }) => {
  const bodies: Array<{ action_type: string }> = []
  await mockKanchi(page, baseURL!, {
    '/api/events/recent': list(charge('t-1'), charge('t-2')),
    '/api/task-actions': actionsRoute(body => action(body.task_ids.map(id => ({ original: id, outcome: 'changed' })), 'resolve'), bodies),
  })
  const socket = await mockSocket(page)
  await page.goto(`${baseURL}/runs`)
  await socket.negotiated()

  await page.getByRole('checkbox', { name: 'Select visible tasks' }).click()
  await page.getByTestId('selection-bar').getByRole('button', { name: 'Resolve 2' }).click()
  await expect.poll(() => bodies.map(b => b.action_type)).toEqual(['resolve'])
  const strip = page.getByTestId('rerun-strip')
  await expect(strip).toContainText('2 failures resolved')
  await expect(strip).toContainText('Nothing was run.')
})
