import { describe, expect, it } from 'vitest'
import type { QueueSummary, TaskEvent, WorkerInfo } from '~/services/apiClient'
import {
  calmProofWords,
  calmTitleWords,
  offlineWorkers,
  usualVersion,
  wentAtWords,
  workerInEnvironment,
  workersHeadline,
  type WorkerFacts,
} from '~/utils/workerRules'

const NOW = '2026-12-17T13:50:00Z'

function worker(hostname: string, overrides: Partial<WorkerInfo> = {}): WorkerInfo {
  return {
    hostname,
    status: 'online',
    timestamp: NOW,
    active_tasks: 0,
    processed_tasks: 0,
    sw_ident: 'py-celery',
    sw_ver: '5.4.0',
    sw_sys: 'Linux',
    loadavg: null,
    freq: 2,
    queues: ['default'],
    tasks_per_minute: 0,
    online_since: null,
    offline_since: null,
    offline_reason: null,
    heartbeat_interval_seconds: 2,
    late_after_seconds: 15,
    offline_after_seconds: 30,
    heartbeat_late: false,
    ...overrides,
  }
}

const gone = (hostname: string, queues: string[] | null, overrides: Partial<WorkerInfo> = {}) =>
  worker(hostname, { status: 'offline', queues, offline_since: '2026-12-17T13:45:00Z', offline_reason: 'silent', heartbeat_late: null, ...overrides })

function queue(name: string, depth: number, level: 'bad' | 'ok' | 'quiet' = depth ? 'ok' : 'quiet'): QueueSummary {
  return {
    name,
    sources: ['worker'],
    depth,
    consumers: level === 'bad' ? 0 : 1,
    workers: [],
    by_priority: {},
    attention: { level, label: level === 'bad' ? 'No consumers' : 'Waiting', detail: '', needs_attention: level === 'bad' },
  } as QueueSummary
}

function orphan(taskId: string, hostname: string, resolved = false): TaskEvent {
  return { task_id: taskId, task_name: 'reports.tasks.generate_quarterly_revenue_report_for_region', hostname, resolved } as unknown as TaskEvent
}

const facts = (workers: WorkerInfo[], extra: Partial<WorkerFacts> = {}): WorkerFacts => ({ workers, orphans: [], queues: [], ...extra })

describe('workersHeadline: going offline is a fact, its consequences need a person', () => {
  it('a pod replaced on a deploy is calm: its queues have other consumers', () => {
    const line = workersHeadline(facts([
      worker('media-worker-6f4d8b-p2k9s', { queues: ['media', 'search'] }),
      gone('media-worker-6f4d8b-w8j3n', ['media', 'search'], { offline_reason: 'shut_down' }),
    ], { queues: [queue('media', 40), queue('search', 0)] }))

    expect(line.kind).toBe('calm')
    if (line.kind !== 'calm') return
    expect(calmTitleWords(line)).toBe('1 worker is online')
    expect(calmProofWords(line)).toBe('It sent a heartbeat in the last 15 s. The one that went offline left no orphaned run, and its queues have other consumers.')
  })

  it('does not claim other consumers when the replacement has not said its queues', () => {
    const line = workersHeadline(facts([
      worker('new', { queues: null }),
      gone('old', ['media']),
    ]))
    expect(line.kind).toBe('calm')
    if (line.kind !== 'calm') return
    expect(line.covered).toBe(false)
    expect(calmProofWords(line)).not.toContain('other consumers')
  })

  it('runs left orphaned come first, with how the worker went', () => {
    const line = workersHeadline(facts([
      worker('a'),
      gone('sync-worker-58d7c4-k8p3v', ['sync']),
    ], { orphans: [orphan('t1', 'sync-worker-58d7c4-k8p3v')], queues: [queue('sync', 12, 'bad')] }))

    expect(line.kind).toBe('orphaned')
    if (line.kind !== 'orphaned') return
    expect(line.runs.map(r => r.task_id)).toEqual(['t1'])
  })

  it('a resolved orphan is not a consequence any more', () => {
    const line = workersHeadline(facts([worker('a'), gone('b', ['default'])], { orphans: [] }))
    expect(line.kind).toBe('calm')
  })

  it('a queue left with waiting messages and no online consumer is red', () => {
    const line = workersHeadline(facts([
      worker('a', { queues: ['default'] }),
      gone('sync-worker', ['sync', 'billing']),
    ], { queues: [queue('sync', 186, 'bad'), queue('billing', 0, 'quiet')] }))

    expect(line.kind).toBe('stranded')
    if (line.kind !== 'stranded') return
    expect(line.queues.map(q => q.name)).toEqual(['sync'])
  })

  it('an empty queue nobody takes from is not red', () => {
    const line = workersHeadline(facts([worker('a'), gone('b', ['reports'])], { queues: [queue('reports', 0, 'quiet')] }))
    expect(line.kind).toBe('calm')
  })

  it('no worker online is red; nothing heard yet is not', () => {
    expect(workersHeadline(facts([gone('a', ['default'])])).kind).toBe('none-online')
    expect(workersHeadline(facts([])).kind).toBe('empty')
  })

  it('cannot call anything calm while Kanchi receives no events', () => {
    const line = workersHeadline(facts([worker('a', { heartbeat_late: null }), worker('b', { heartbeat_late: null })]))
    expect(line).toEqual({ kind: 'blind', online: 2 })
  })

  it('a late heartbeat is said, not coloured', () => {
    const line = workersHeadline(facts([worker('a'), worker('search-worker-74c6d9-h5v2k', { heartbeat_late: true })]))
    expect(line.kind).toBe('late')
  })

  it('calm proves itself with the heartbeat limit', () => {
    const line = workersHeadline(facts([worker('a'), worker('b', { late_after_seconds: 30 })]))
    if (line.kind !== 'calm') throw new Error(line.kind)
    expect(calmTitleWords(line)).toBe('Both workers are online')
    expect(calmProofWords(line)).toBe('Each sent a heartbeat in the last 30 s.')
  })
})

describe('worker facts', () => {
  it('lists offline workers latest first, with their orphans and stranded queues', () => {
    const list = offlineWorkers(facts([
      gone('early', ['a'], { offline_since: '2026-12-17T13:00:00Z' }),
      gone('late', ['sync'], { offline_since: '2026-12-17T13:40:00Z' }),
    ], { orphans: [orphan('t1', 'early')], queues: [queue('sync', 3, 'bad')] }))

    expect(list.map(o => [o.worker.hostname, o.orphans.length, o.stranded.length, o.needsPerson])).toEqual([
      ['late', 0, 1, true],
      ['early', 1, 0, true],
    ])
  })

  it('says how a worker went, or that it is not known', () => {
    const now = new Date('2026-12-17T13:50:00Z')
    expect(wentAtWords(gone('a', null), now)).toMatch(/^Went silent at \d\d:\d\d$/)
    expect(wentAtWords(gone('a', null, { offline_reason: 'shut_down' }), now)).toMatch(/^Shut down at/)
    expect(wentAtWords(gone('a', null, { offline_reason: null }), now)).toMatch(/^Offline since/)
    expect(wentAtWords(gone('a', null, { offline_reason: null, offline_since: null }), now)).toBe('Offline')
  })

  it('finds the usual Celery version among online workers', () => {
    expect(usualVersion([worker('a'), worker('b'), worker('c', { sw_ver: '5.3.6' })])).toBe('5.4.0')
    expect(usualVersion([worker('a', { sw_ver: null })])).toBeNull()
  })

  it('an environment selects workers by their worker patterns only', () => {
    const env = { queue_patterns: ['billing'], worker_patterns: ['billing-*'] }
    expect(workerInEnvironment(worker('billing-worker-1'), env)).toBe(true)
    expect(workerInEnvironment(worker('mail-worker-1', { queues: ['billing'] }), env)).toBe(false)
    expect(workerInEnvironment(worker('mail-worker-1'), { queue_patterns: ['billing'], worker_patterns: [] })).toBe(true)
    expect(workerInEnvironment(worker('x'), null)).toBe(true)
  })
})
