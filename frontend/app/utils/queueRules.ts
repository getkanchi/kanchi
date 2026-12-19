/**
 * What the Queues page and the sidebar say about queues, as rules over GET /api/queues (the
 * server's verdict per queue is services/queue_health.py) and the workers. No Vue.
 *
 * Red only for what needs a person: messages wait and no online worker takes from the queue
 * (the verdict "bad"). A growing backlog or an old message is said as a count: only the
 * developer knows whether a burst is normal, and Kanchi keeps no usual depth to compare with.
 */
import type { QueueBrokerStatus, QueueSummary, WorkerInfo } from '~/services/apiClient'
import { formatShortTime } from '~/utils/taskFormat'
import { plural, twoBold, twoNames, wentWords, type SayPart } from '~/utils/workerRules'

export type QueueIconName = 'bad' | 'growing' | 'old' | 'missing' | 'waiting' | 'empty' | 'unknown'

/** Red: messages wait and nothing takes them. */
export const isStranded = (queue: QueueSummary) => queue.attention?.level === 'bad'

/** The icon for a queue's state, from its fields (the verdict says which applies first). */
export function queueIcon(queue: QueueSummary): QueueIconName {
  const level = queue.attention?.level
  if (level === 'bad') return 'bad'
  if (level === 'unknown' || !level) return 'unknown'
  if (level === 'warn') {
    if (queue.exists === false) return 'missing'
    if ((queue.depth_change ?? 0) > 0) return 'growing'
    return 'old'
  }
  return level === 'quiet' ? 'empty' : 'waiting'
}

const ORDER: Record<string, number> = { bad: 0, warn: 1, unknown: 2, ok: 3, quiet: 4 }

/** Red first, then growing and old, then by messages waiting, then by name. */
export function sortQueues(queues: QueueSummary[]): QueueSummary[] {
  return [...queues].sort((a, b) =>
    (ORDER[a.attention?.level ?? 'unknown'] ?? 2) - (ORDER[b.attention?.level ?? 'unknown'] ?? 2)
    || (b.depth ?? -1) - (a.depth ?? -1)
    || a.name.localeCompare(b.name))
}

/* ---------- words ---------- */

/** "+40", "−3", "0"; empty when not known. */
export function changeWords(value: number | null | undefined): string {
  if (value === null || value === undefined) return ''
  if (value === 0) return '0'
  return value > 0 ? `+${value.toLocaleString('en-US')}` : `−${(-value).toLocaleString('en-US')}`
}

/** "42 s", "6 min", "2 h 5 min". */
export function ageWords(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return ''
  const s = Math.max(0, Math.round(seconds))
  if (s < 60) return `${s} s`
  if (s < 3600) return `${Math.floor(s / 60)} min`
  const m = Math.floor((s % 3600) / 60)
  return m ? `${Math.floor(s / 3600)} h ${m} min` : `${Math.floor(s / 3600)} h`
}

/** "2.4", "14": a rate per minute. */
export function rateWords(value: number | null | undefined): string {
  if (value === null || value === undefined) return ''
  if (value === 0) return '0'
  if (value < 10) return String(Math.round(value * 10) / 10)
  return String(Math.round(value))
}

/** "Redis", "RabbitMQ", or the driver's own name. */
export function brokerName(broker: QueueBrokerStatus | null): string {
  const t = broker?.transport
  if (!t) return 'The broker'
  if (t === 'redis' || t === 'rediss') return 'Redis'
  if (t === 'amqp' || t === 'pyamqp' || t === 'amqps') return 'RabbitMQ'
  return t
}

/** Why depth is not known, or null when it is read. */
export function depthUnknownReason(broker: QueueBrokerStatus | null): string | null {
  if (!broker) return null
  if (broker.role === 'standby') return broker.reason || 'Another Kanchi process reads the broker; this one does not know queue depth.'
  if (broker.role === 'stopped') return broker.reason || 'The queue monitor is not running in this process.'
  if (!broker.available) return broker.reason || 'Kanchi cannot read queue depth from this broker.'
  return null
}

/** The offline workers that took from any of these queues, the latest to go first. */
export function goneConsumers(names: string[], workers: WorkerInfo[]): WorkerInfo[] {
  return workers
    .filter(w => w.status === 'offline' && w.queues?.some(q => names.includes(q)))
    .sort((a, b) => Date.parse(b.offline_since ?? b.timestamp) - Date.parse(a.offline_since ?? a.timestamp))
}

/* ---------- the opening sentence ---------- */

export type QueuesHeadline
  = | { kind: 'stranded', queues: QueueSummary[] }
    | { kind: 'unknown', reason: string, total: number }
    | { kind: 'calm', total: number, holding: QueueSummary[], waiting: number, growing: QueueSummary[], consumersKnown: boolean }
    | { kind: 'empty' }

/**
 * The first of:
 * 1. queues with messages waiting and no online worker taking from them (red);
 * 2. depth not known in this process (a standby, another broker, the monitor stopped);
 * 3. calm: every queue with messages waiting has a consumer ("consumersKnown" false when one's
 *    count is not known, and then it is not claimed); the counts, and which grew;
 * 4. no queue known yet.
 */
export function queuesHeadline(queues: QueueSummary[], broker: QueueBrokerStatus | null): QueuesHeadline {
  const reason = depthUnknownReason(broker)
  if (!queues.length) return reason ? { kind: 'unknown', reason, total: 0 } : { kind: 'empty' }
  const stranded = queues.filter(isStranded)
  if (stranded.length) return { kind: 'stranded', queues: stranded }
  if (reason) return { kind: 'unknown', reason, total: queues.length }
  const holding = queues.filter(q => (q.depth ?? 0) > 0)
  return {
    kind: 'calm',
    total: queues.length,
    holding,
    waiting: holding.reduce((sum, q) => sum + (q.depth ?? 0), 0),
    growing: holding.filter(q => (q.depth_change ?? 0) > 0),
    consumersKnown: holding.every(q => q.consumers !== null && q.consumers !== undefined),
  }
}

/** The Queues page's one sentence for each line; the panel says the counts per queue. */
export function queuesSay(line: QueuesHeadline): SayPart[] {
  switch (line.kind) {
    case 'stranded':
      return [...twoBold(line.queues.map(q => q.name), 'queue'), line.queues.length > 1 ? ' have no consumer.' : ' has no consumer.']
    case 'unknown':
      return [`Kanchi does not know how many messages wait. ${line.reason}`]
    case 'calm': {
      if (!line.holding.length) {
        if (line.total === 1) return ['The only queue is empty.']
        return [line.total === 2 ? 'Both queues are empty.' : `All ${line.total} queues are empty.`]
      }
      const grew: SayPart[] = line.growing.length
        ? [' ', ...twoBold(line.growing.map(q => q.name), 'queue'), ` grew in the last ${ageWords(line.growing[0]!.change_window_seconds ?? 300)}.`]
        : []
      if (!line.consumersKnown) {
        return [`${plural(line.waiting, 'message')} wait${line.waiting === 1 ? 's' : ''}; Kanchi does not know yet which workers take from every queue.`, ...grew]
      }
      return ['Every queue with messages waiting has a consumer.', ...grew]
    }
    case 'empty':
      return ['No queue yet. Kanchi lists a queue once a worker takes from it or a task is sent to it.']
  }
  return []
}

/** The one sentence beside a queue (its panel): what its numbers say, red only when stranded. */
export function queueSayWords(queue: QueueSummary, workers: WorkerInfo[], now = new Date()): string {
  const depth = queue.depth ?? 0
  if (isStranded(queue)) {
    const gone = goneConsumers([queue.name], workers)
    const one = gone.length === 1 ? gone[0]! : null
    const when = one ? formatShortTime(one.offline_since, now) : ''
    const who = one
      ? ` ${one.hostname} took from it until it ${wentWords(one)}${when ? ` at ${when}` : ''}.`
      : gone.length ? ` ${twoNames(gone.map(w => w.hostname), 'worker')} took from it until they went offline.` : ''
    return `${plural(depth, 'message')} wait${depth === 1 ? 's' : ''} and no online worker takes from ${queue.name}.${who}`
  }
  if (queue.exists === false) return 'The broker has no queue of this name.'
  const parts: string[] = []
  if ((queue.depth_change ?? 0) > 0) {
    const flow = queue.sent_per_minute !== null && queue.sent_per_minute !== undefined && queue.finished_per_minute !== null && queue.finished_per_minute !== undefined
      ? `: ${rateWords(queue.sent_per_minute)} sent a minute, ${rateWords(queue.finished_per_minute)} done`
      : ''
    parts.push(`Up ${(queue.depth_change ?? 0).toLocaleString('en-US')} in ${ageWords(queue.change_window_seconds ?? 300)}${flow}.`)
  }
  if ((queue.oldest_age_seconds ?? 0) > 300) parts.push(`The oldest has waited ${ageWords(queue.oldest_age_seconds)}.`)
  return parts.join(' ')
}
