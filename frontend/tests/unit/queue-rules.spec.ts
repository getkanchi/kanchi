import { describe, expect, it } from 'vitest'
import type { QueueBrokerStatus, QueueSummary } from '~/services/apiClient'
import {
  changeWords,
  queueIcon,
  queueSayWords,
  queuesHeadline,
  queuesSay,
  sortQueues,
} from '~/utils/queueRules'

const broker = (overrides: Partial<QueueBrokerStatus> = {}): QueueBrokerStatus => ({
  role: 'leader', transport: 'redis', available: true, reason: null, polled_at: null,
  poll_interval_seconds: 10, unacked_total: 0, depth_meaning: '', ...overrides,
})

function queue(name: string, depth: number | null, overrides: Partial<QueueSummary> = {}): QueueSummary {
  const consumers = overrides.consumers === undefined ? 1 : overrides.consumers
  const level = depth === null ? 'unknown' : depth === 0 ? 'quiet' : consumers === 0 ? 'bad' : (overrides.depth_change ?? 0) > 0 ? 'warn' : 'ok'
  return {
    name, sources: ['worker'], exists: null, depth, unacked: null, consumers, consumers_from: 'workers', workers: [],
    depth_change: 0, change_window_seconds: 300, oldest_task_id: null, oldest_age_seconds: null, by_priority: {},
    sent_per_minute: null, finished_per_minute: null, measured_at: null, error: null,
    attention: { level, label: level, detail: '', needs_attention: level === 'bad' || level === 'warn' },
    ...overrides,
  } as QueueSummary
}

const said = (parts: ReturnType<typeof queuesSay>) => parts.map(p => (typeof p === 'string' ? p : `*${p.b}*`)).join('')

describe('queuesHeadline', () => {
  it('is red only for messages that wait with no online consumer', () => {
    const line = queuesHeadline(
      [queue('sync', 186, { consumers: 0 }), queue('reports', 0, { consumers: 0 }), queue('media', 40)],
      broker(),
    )
    expect(line.kind).toBe('stranded')
    expect(said(queuesSay(line))).toBe('*sync* has no consumer.')
  })

  it('counts more than two stranded queues instead of naming them', () => {
    const line = queuesHeadline([queue('a', 1, { consumers: 0 }), queue('b', 2, { consumers: 0 }), queue('c', 3, { consumers: 0 })], broker())
    expect(said(queuesSay(line))).toBe('3 queues have no consumer.')
  })

  it('a growing backlog is a count, not a warning', () => {
    const line = queuesHeadline([queue('billing', 40, { depth_change: 40 }), queue('mailer', 0)], broker())
    expect(line.kind).toBe('calm')
    expect(said(queuesSay(line))).toBe('Every queue with messages waiting has a consumer. *billing* grew in the last 5 min.')
  })

  it('does not claim a consumer it does not know', () => {
    const line = queuesHeadline([queue('billing', 3, { consumers: null })], broker())
    expect(said(queuesSay(line))).toBe('3 messages wait; Kanchi does not know yet which workers take from every queue.')
  })

  it('says all empty only when nothing waits', () => {
    expect(said(queuesSay(queuesHeadline([queue('a', 0), queue('b', 0), queue('c', 0)], broker())))).toBe('All 3 queues are empty.')
    expect(said(queuesSay(queuesHeadline([queue('a', 0), queue('b', 0)], broker())))).toBe('Both queues are empty.')
    expect(said(queuesSay(queuesHeadline([queue('a', 0)], broker())))).toBe('The only queue is empty.')
  })

  it('a standby process says why it does not know depth', () => {
    const line = queuesHeadline([queue('a', null)], broker({ role: 'standby', available: false, reason: null }))
    expect(line.kind).toBe('unknown')
    expect(said(queuesSay(line))).toBe('Kanchi does not know how many messages wait. Another Kanchi process reads the broker; this one does not know queue depth.')
  })

  it('nothing known yet is not red', () => {
    expect(queuesHeadline([], broker()).kind).toBe('empty')
  })
})

describe('a queue', () => {
  it('sorts red first, then by messages waiting', () => {
    const list = sortQueues([queue('quiet', 0), queue('busy', 900), queue('stuck', 3, { consumers: 0 }), queue('growing', 10, { depth_change: 4 })])
    expect(list.map(q => q.name)).toEqual(['stuck', 'growing', 'busy', 'quiet'])
  })

  it('gets an icon from its fields', () => {
    expect(queueIcon(queue('a', 3, { consumers: 0 }))).toBe('bad')
    expect(queueIcon(queue('a', 3, { depth_change: 2 }))).toBe('growing')
    expect(queueIcon(queue('a', 3))).toBe('waiting')
    expect(queueIcon(queue('a', 0))).toBe('empty')
    expect(queueIcon(queue('a', null))).toBe('unknown')
  })

  it('says its flow when it grows, and how long the oldest waited', () => {
    const q = queue('billing', 40, { depth_change: 40, sent_per_minute: 12, finished_per_minute: 4.25, oldest_age_seconds: 410 })
    expect(queueSayWords(q, [])).toBe('Up 40 in 5 min: 12 sent a minute, 4.3 done. The oldest has waited 6 min.')
    expect(queueSayWords(queue('media', 4), [])).toBe('')
  })

  it('writes a change with its sign', () => {
    expect([changeWords(40), changeWords(-1200), changeWords(0), changeWords(null)]).toEqual(['+40', '−1,200', '0', ''])
  })
})
