import { describe, expect, it } from 'vitest'
import type { WorkflowDefinition } from '~/types/workflow'
import type { WorkflowRunMark } from '~/services/apiClient'
import {
  actionOutcomes,
  failedCountWords,
  failedLastRun,
  flowChips,
  limitsWords,
  missingWords,
  namesWords,
  onWords,
  runLink,
  runMarks,
  triggeredWords,
  workflowHeadline,
  workflowState,
} from '~/utils/workflowRules'

const run = (id: number, status: WorkflowRunMark['status'], minute = id): WorkflowRunMark => ({
  id, status, triggered_at: `2026-12-18T14:${String(minute).padStart(2, '0')}:00Z`, error_message: status === 'failed' ? 'Slack returned HTTP 500' : null,
})

const workflow = (overrides: Partial<WorkflowDefinition> = {}): WorkflowDefinition => ({
  id: 'w1',
  name: 'Alert on failed charges',
  enabled: true,
  trigger: { type: 'task.failed' },
  conditions: { operator: 'AND', conditions: [{ field: 'task_name', operator: 'equals', value: 'billing.tasks.charge_subscription' }] },
  actions: [{ type: 'slack.notify', params: { config_id: 'c1', template: '{{task_name}} failed' } }],
  priority: 100,
  cooldown_seconds: 0,
  execution_count: 0,
  success_count: 0,
  failure_count: 0,
  recent_runs: [],
  ...overrides,
})

describe('flowChips', () => {
  it('reads trigger, conditions and actions, with short task names and the webhook by its name', () => {
    const chips = flowChips(workflow(), [{ type: 'task.failed', label: 'Task Failed', description: '', category: 'task' }], [{ id: 'c1', name: '#payments', action_type: 'slack.notify', config: {} }])
    expect(chips.map(c => c.text)).toEqual(['Task failed', 'name is charge_subscription', 'Slack #payments'])
    expect(chips[1]!.title).toBe('name is billing.tasks.charge_subscription')
  })

  it('folds conditions past two into "+N more", and joins OR conditions into one chip', () => {
    const conditions = [
      { field: 'queue', operator: 'equals' as const, value: 'a' },
      { field: 'runtime', operator: 'gt' as const, value: 30 },
      { field: 'exception', operator: 'contains' as const, value: 'Timeout' },
    ]
    expect(flowChips(workflow({ conditions: { operator: 'AND', conditions } })).map(c => c.text))
      .toEqual(['Task failed', 'queue is a', 'runtime > 30', '+1 more', 'Slack'])
    expect(flowChips(workflow({ conditions: { operator: 'OR', conditions } }))[1]!.text)
      .toBe('queue is a or runtime > 30 or exception contains Timeout')
  })

  it('says how a retry waits', () => {
    const retry = (delay: number) => flowChips(workflow({ conditions: null, actions: [{ type: 'task.retry', params: { delay_seconds: delay } }] }))[1]!.text
    expect([retry(0), retry(30), retry(120), retry(3600)]).toEqual(['Retry now', 'Retry after 30 s', 'Retry after 2 min', 'Retry after 1 h'])
  })
})

describe('runMarks', () => {
  it('puts the newest on the right; a failed run is red only while the workflow is on', () => {
    const runs = [run(3, 'failed'), run(2, 'rate_limited'), run(1, 'completed')]
    const on = runMarks(workflow({ recent_runs: runs }), () => 't')
    expect(on.map(m => [m.state, m.red])).toEqual([['done', false], ['limited', false], ['failed', true]])
    expect(runMarks(workflow({ enabled: false, recent_runs: runs }), () => 't').some(m => m.red)).toBe(false)
  })
})

describe('workflowHeadline', () => {
  it('names the workflows that are on and failed on their latest run, the latest failure first', () => {
    const a = workflow({ id: 'a', name: 'A', recent_runs: [run(5, 'failed'), run(4, 'completed')] })
    const b = workflow({ id: 'b', name: 'B', recent_runs: [run(9, 'failed')] })
    const off = workflow({ id: 'c', name: 'C', enabled: false, recent_runs: [run(10, 'failed')] })
    const earlier = workflow({ id: 'd', name: 'D', recent_runs: [run(8, 'completed'), run(7, 'failed')] })
    const line = workflowHeadline([a, b, off, earlier])
    expect(line?.kind).toBe('failing')
    expect(line?.kind === 'failing' && line.failing.map(w => w.name)).toEqual(['B', 'A'])
  })

  it('is calm with proof only when one that is on has run', () => {
    const ran = workflow({ id: 'a', name: 'A', recent_runs: [run(5, 'completed')] })
    const idle = workflow({ id: 'b', name: 'B' })
    expect(workflowHeadline([ran, idle])).toMatchObject({ kind: 'calm', on: 2, total: 2, last: { name: 'A' } })
    expect(workflowHeadline([idle])).toMatchObject({ kind: 'idle', on: 1 })
    expect(workflowHeadline([workflow({ enabled: false })])).toMatchObject({ kind: 'off', total: 1 })
    expect(workflowHeadline([])).toBeNull()
  })

  it('counts, and names two at most', () => {
    expect(namesWords(['A'])).toBe('A')
    expect(namesWords(['A', 'B'])).toBe('A and B')
    expect(namesWords(['A', 'B', 'C', 'D'])).toBe('A, B and 2 more')
    expect([onWords(1, 1), onWords(2, 2), onWords(4, 4), onWords(3, 5)])
      .toEqual(['The only workflow is on.', 'Both workflows are on.', 'All 4 workflows are on.', '3 of 5 workflows are on.'])
  })
})

describe('one workflow', () => {
  it('says how its latest run went', () => {
    expect(workflowState(workflow({ enabled: false }), [run(1, 'failed')])).toEqual({ kind: 'off' })
    expect(workflowState(workflow(), [])).toEqual({ kind: 'never' })
    expect(workflowState(workflow(), [run(3, 'failed'), run(2, 'completed'), run(1, 'failed')]))
      .toMatchObject({ kind: 'failed', failed: 2, of: 3, run: { id: 3 } })
    expect(workflowState(workflow({ execution_count: 7 }), [run(3, 'completed')])).toMatchObject({ kind: 'ok', count: 7 })
  })

  it('reads the latest finished run: a run still going has no outcome yet', () => {
    const going = [run(4, 'running'), run(3, 'failed'), run(2, 'completed')]
    expect(workflowState(workflow(), going)).toMatchObject({ kind: 'failed', failed: 1, of: 2, run: { id: 3 } })
    expect(workflowState(workflow({ execution_count: 2 }), [run(4, 'running'), run(3, 'completed')])).toMatchObject({ kind: 'ok', count: 2 })
    // On the list too: a failing workflow stays red, and Show the run opens the failed one.
    const failing = workflow({ recent_runs: going })
    expect(failedLastRun(failing)).toBe(true)
    expect(runLink(failing)).toEqual({ path: '/workflows/w1', query: { run: '3' } })
    expect(failedCountWords(failing)).toBe('It failed 1 of its last 2 runs.')
    expect(failedLastRun(workflow({ recent_runs: [run(5, 'completed'), ...going] }))).toBe(false)
  })

  it('reads a run: what set it off and what each action did', () => {
    expect(triggeredWords('task.failed', { task_name: 'billing.tasks.charge_subscription' })).toBe('charge_subscription failed')
    expect(triggeredWords('worker.offline', { hostname: 'sync-3@pod' })).toBe('sync-3@pod went offline')
    const outcomes = actionOutcomes(
      [{ action_type: 'slack.notify', status: 'success', result: { message: 'hi' } }, { action_type: 'task.retry', status: 'failed', error_message: 'Kanchi cannot rebuild the arguments' }],
      [{ type: 'slack.notify', params: { config_id: 'c1' } }, { type: 'task.retry', params: { delay_seconds: 30 } }],
      [{ id: 'c1', name: '#payments', action_type: 'slack.notify', config: {} }],
    )
    expect(outcomes.map(o => [o.title, o.ok, o.words])).toEqual([
      ['Slack #payments', true, 'sent'],
      ['Retry after 30 s', false, 'Kanchi cannot rebuild the arguments'],
    ])
  })

  it('says the limits a developer set, and nothing for the defaults', () => {
    expect(limitsWords(workflow())).toEqual([])
    expect(limitsWords(workflow({
      max_executions_per_hour: 6,
      cooldown_seconds: 300,
      circuit_breaker: { enabled: true, max_executions: 1, window_seconds: 600 },
      priority: 200,
    }))).toEqual([
      'At most 6 runs an hour.',
      'Waits 5 min after a run before it runs again.',
      'At most 1 run per 10 min for each task chain.',
      'Priority 200: workflows with a higher priority run first.',
    ])
  })

  it('counts runs per worker for a worker event when the breaker names no field, as the backend does', () => {
    expect(limitsWords(workflow({
      trigger: { type: 'worker.offline' },
      circuit_breaker: { enabled: true, max_executions: 2, window_seconds: 3600 },
    }))).toEqual(['At most 2 runs per 1 h for each worker.'])
  })
})

describe('missingWords', () => {
  const draft = { name: '', enabled: true, trigger: { type: '' }, conditions: null, actions: [] }

  it('lists what a new workflow still needs, in the order of the form', () => {
    expect(missingWords(draft)).toEqual(['A name', 'The event that sets it off', 'An action'])
  })

  it('counts conditions without a value, which would never match', () => {
    expect(missingWords({
      ...draft,
      name: 'Alert',
      trigger: { type: 'task.failed' },
      conditions: { operator: 'AND', conditions: [
        { field: 'task_name', operator: 'equals', value: ' ' },
        { field: 'queue', operator: 'in', value: [] },
        { field: 'exception_type', operator: 'equals', value: 'TimeoutError' },
      ] },
      actions: [{ type: 'task.retry', params: {} }],
    })).toEqual(['Values for 2 conditions'])
  })
})
