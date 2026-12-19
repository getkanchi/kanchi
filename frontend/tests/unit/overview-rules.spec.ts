import { describe, expect, it } from 'vitest'
import type { DashboardOverview, FailingTaskOverview, OverviewSeries, QueueSummary, WorkerInfo } from '~/services/apiClient'
import type { WorkerFacts } from '~/utils/workerRules'
import { aboveBand, boxState, bucketIndex, failingState, formatSeconds, headline, judgedBuckets, judgedRow, niceMax, redBuckets, sameTask, sinceBuckets } from '~/utils/overviewRules'

const series = (total: number | null, usual: OverviewSeries['usual'] = null): OverviewSeries => ({
  values: [], total, history_days: usual ? 7 : 0, band: usual ? [] : null, usual,
})

const task = (overrides: Partial<FailingTaskOverview> = {}): FailingTaskOverview => ({
  task_name: 'jobs.a', kind: 'failed', count: 5, unresolved: 5, record: null,
  first_at: '2026-12-16T13:00:00Z', last_at: '2026-12-16T13:30:00Z', latest_task_id: 't', exception: null, buckets: [],
  ...overrides,
})

const overview = (overrides: Partial<DashboardOverview> = {}): DashboardOverview => ({
  range: '24h', start: '', end: '', bucket_minutes: 20, timezone: 'UTC', bucket_dates: null, min_history_days: 3, succeeded: [],
  failed: series(0), processed: series(0), runtime_p95: series(null), tasks: [], tasks_total: 0,
  ...overrides,
})

const worker = (hostname: string, status = 'online', queues: string[] = ['default']) =>
  ({ hostname, status, queues, heartbeat_late: status === 'online' ? false : null, late_after_seconds: 15 }) as WorkerInfo
const facts = (workers: WorkerInfo[], queues: QueueSummary[] | null = []): WorkerFacts => ({ workers, orphans: [], queues })
const waiting = (name: string, depth: number) =>
  ({ name, depth, consumers: 0, attention: { level: 'bad', label: 'No consumers', detail: '', needs_attention: true } }) as QueueSummary

describe('boxState', () => {
  it('is red only above the record, and gives context from 1.5 times the usual', () => {
    const usual = { low: 30, high: 52, median: 45 }
    expect(boxState('failed', series(50, usual))).toEqual({ red: false, context: null })
    expect(boxState('failed', series(68, usual))).toEqual({ red: true, context: { direction: 'up', usual: 45 } })
    expect(boxState('runtime', series(53, usual))).toEqual({ red: true, context: null })
  })

  it('never makes Processed red, and says when it is far below the usual', () => {
    const usual = { low: 800, high: 1000, median: 900 }
    expect(boxState('processed', series(2000, usual))).toEqual({ red: false, context: { direction: 'up', usual: 900 } })
    expect(boxState('processed', series(500, usual))).toEqual({ red: false, context: { direction: 'down', usual: 900 } })
  })

  it('compares nothing without a usual range', () => {
    expect(boxState('failed', series(1000))).toEqual({ red: false, context: null })
  })
})

describe('aboveBand', () => {
  it('is above only past the top, and never without a band', () => {
    expect(aboveBand(4, { low: 0, high: 3, median: 1 })).toBe(true)
    expect(aboveBand(3, { low: 0, high: 3, median: 1 })).toBe(false)
    expect(aboveBand(4, null)).toBe(false)
  })
})

describe('redBuckets', () => {
  const top = (high: number) => ({ low: 0, high, median: 0 })

  it('leaves one bucket beating its record alone grey: a quiet day does that', () => {
    expect(redBuckets([1, 3, 1], [top(2), top(2), top(2)], true)).toEqual([false, false, false])
  })

  it('reds a stretch of buckets above their records', () => {
    expect(redBuckets([1, 3, 4, 1], [top(2), top(2), top(3), top(2)], true)).toEqual([false, true, true, false])
  })

  it('reds one bucket alone when it is more than twice its record', () => {
    expect(redBuckets([0, 5, 0], [top(2), top(2), top(2)], true)).toEqual([false, true, false])
    expect(redBuckets([0, 4, 0], [top(2), top(2), top(2)], true)).toEqual([false, false, false])
  })

  it('keeps a single failure where none ever was grey, but not two', () => {
    expect(redBuckets([1], [top(0)], true)).toEqual([false])
    expect(redBuckets([2], [top(0)], true)).toEqual([true])
    // Runtime is not a count: twice the record is enough.
    expect(redBuckets([0.7], [top(0.3)], false)).toEqual([true])
  })

  it('reds nothing without a band, or where earlier days had no value', () => {
    expect(redBuckets([9, 9], null, true)).toEqual([false, false])
    expect(redBuckets([9, 9], [null, null], true)).toEqual([false, false])
  })
})

describe('sinceBuckets', () => {
  // Six 20-minute buckets from 12:00 UTC.
  const clock = overview({ start: '2026-12-16T12:00:00Z', succeeded: Array(6).fill(0) })

  it('reds the buckets from the one the named failure began in, with or without a band', () => {
    expect(sinceBuckets(clock, '2026-12-16T12:45:00Z')).toEqual([false, false, true, true, true, true])
    expect(clock.failed.band).toBeNull()
  })

  it('reds nothing without a named failure', () => {
    expect(sinceBuckets(clock, null)).toEqual(Array(6).fill(false))
    expect(sinceBuckets(clock, 'not a time')).toEqual(Array(6).fill(false))
  })

  it('keeps a moment outside the range on its first or last bucket', () => {
    expect(bucketIndex(clock, '2026-12-16T11:00:00Z')).toBe(0)
    expect(bucketIndex(clock, '2026-12-16T15:00:00Z')).toBe(5)
  })

  it('finds a local day on the 30-day range by its date', () => {
    const local = (y: number, m: number, d: number, h: number) => new Date(y, m - 1, d, h).toISOString()
    const days = overview({ range: '30d', bucket_minutes: 1440, succeeded: [0, 0, 0], bucket_dates: ['2026-11-30', '2026-12-01', '2026-12-02'] })
    expect(bucketIndex(days, local(2026, 12, 1, 0))).toBe(1)
    expect(bucketIndex(days, local(2026, 12, 1, 23))).toBe(1)
    expect(bucketIndex(days, local(2026, 11, 2, 9))).toBe(0)
    expect(bucketIndex(days, local(2026, 12, 9, 9))).toBe(2)
  })
})

describe('failingState', () => {
  it('reads the counts the backend sent', () => {
    expect(failingState(task({ record: 6 }))).toBe('usual')
    expect(failingState(task({ record: 4 }))).toBe('unusual')
    // No earlier days: nothing proves it usual.
    expect(failingState(task({ record: null }))).toBe('unusual')
    expect(failingState(task({ record: null, unresolved: 0 }))).toBe('resolved')
    expect(failingState(task({ kind: 'orphaned', record: null }))).toBe('unusual')
  })
})

describe('judgedRow', () => {
  // The judged range: invoices unusual since 13:10, receipts as usual, cleanup resolved.
  const judged = overview({
    range: '6h',
    start: '2026-12-16T08:00:00Z',
    tasks: [
      task({ task_name: 'billing.invoices', count: 11, unusual_since: '2026-12-16T13:10:00Z', count_since: 4 }),
      task({ task_name: 'mail.receipts', record: 9 }),
      task({ task_name: 'jobs.cleanup', unresolved: 0 }),
    ],
  })

  it('takes the state and the since from the judged range, whatever the shown range counted', () => {
    // A month counts more and has no record: on its own it would be unusual since it began.
    const month = (name: string) => task({ task_name: name, count: 300, record: null, first_at: '2026-12-01T09:00:00Z', unusual_since: '2026-12-01T09:00:00Z' })
    expect(judgedRow(month('billing.invoices'), judged)).toEqual({ state: 'unusual', since: '2026-12-16T13:10:00Z', sinceCount: 4 })
    expect(judgedRow(month('mail.receipts'), judged)).toEqual({ state: 'usual', since: null, sinceCount: null })
    expect(judgedRow(month('jobs.cleanup'), judged)).toEqual({ state: 'resolved', since: null, sinceCount: null })
  })

  it('falls back to when it began, as the headline does', () => {
    const plain = overview({ tasks: [task({ task_name: 'jobs.a', first_at: '2026-12-16T12:00:00Z', unusual_since: null })] })
    expect(judgedRow(task({ task_name: 'jobs.a' }), plain)).toEqual({ state: 'unusual', since: '2026-12-16T12:00:00Z', sinceCount: 5 })
  })

  it('keeps a task that did not fail in the judged range grey: earlier, or resolved', () => {
    expect(judgedRow(task({ task_name: 'reports.quarterly', record: null }), judged)).toEqual({ state: 'earlier', since: null, sinceCount: null })
    expect(judgedRow(task({ task_name: 'reports.quarterly', unresolved: 0 }), judged)).toEqual({ state: 'resolved', since: null, sinceCount: null })
    // An orphaned run is another row than a failure of the same task.
    expect(judgedRow(task({ task_name: 'mail.receipts', kind: 'orphaned' }), judged)).toEqual({ state: 'earlier', since: null, sinceCount: null })
  })

  it('matches a task by name and kind', () => {
    expect(sameTask(task(), task({ count: 9 }))).toBe(true)
    expect(sameTask(task(), task({ kind: 'orphaned' }))).toBe(false)
    expect(sameTask(task(), null)).toBe(false)
  })
})

describe('judgedBuckets', () => {
  // The judged range: eighteen 20-minute buckets from 12:00 UTC, the last two red.
  const judged = overview({ range: '6h', start: '2026-12-16T12:00:00Z', succeeded: Array(18).fill(0) })
  const red = Array.from({ length: 18 }, (_, i) => i >= 16)

  it('is the judged red itself on the judged range', () => {
    expect(judgedBuckets(judged, judged, red)).toEqual(red)
  })

  it('reds the shown buckets that overlap a red judged one', () => {
    // 24 hours in hours from 18:00 the day before: the last hour holds both red buckets.
    const day = overview({ range: '24h', start: '2026-12-15T18:00:00Z', bucket_minutes: 60, succeeded: Array(24).fill(0) })
    expect(judgedBuckets(day, judged, red)).toEqual(Array.from({ length: 24 }, (_, i) => i === 23))
    expect(judgedBuckets(day, judged, Array(18).fill(false))).toEqual(Array(24).fill(false))
  })

  it('reds the local day that holds them on the 30-day range', () => {
    const today = new Date(Date.parse('2026-12-16T17:30:00Z'))
    const date = (offset: number) => {
      const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() + offset)
      return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
    }
    const month = overview({ range: '30d', bucket_minutes: 1440, succeeded: [0, 0, 0], bucket_dates: [date(-2), date(-1), date(0)] })
    expect(judgedBuckets(month, judged, red)).toEqual([false, false, true])
  })
})

describe('headline', () => {
  const failing = task({ task_name: 'jobs.broken', record: 1 })
  const usual = task({ task_name: 'jobs.usual', record: 9 })
  const slow = series(5, { low: 1, high: 4, median: 2 })

  it('names an unusual failing task first', () => {
    const line = headline(overview({ tasks: [usual, failing], runtime_p95: slow }), facts([worker('a', 'offline')]))
    expect(line).toEqual({ kind: 'failing', task: failing })
  })

  it('then workers whose going needs a person, then a runtime above its record', () => {
    const stranded = headline(overview({ tasks: [usual], runtime_p95: slow }), facts([worker('a'), worker('b', 'offline', ['sync'])], [waiting('sync', 40)]))
    expect(stranded).toMatchObject({ kind: 'workers', line: { kind: 'stranded' } })
    expect(headline(overview({ tasks: [usual], runtime_p95: slow }), facts([worker('b', 'offline')])))
      .toMatchObject({ kind: 'workers', line: { kind: 'none-online' } })
    expect(headline(overview({ tasks: [usual], runtime_p95: slow }), facts([worker('a')])))
      .toEqual({ kind: 'slow', value: 5, record: 4, days: 7 })
  })

  it('does not make a replaced worker red: its queues have another consumer', () => {
    const line = headline(overview({ tasks: [usual] }), facts([worker('new'), worker('old', 'offline')]))
    expect(line).toMatchObject({ kind: 'calm', workers: { kind: 'calm', online: 1 } })
  })

  it('is calm otherwise, and calls it usual only with a band', () => {
    const withBand = overview({ tasks: [usual], failed: { ...series(9, { low: 1, high: 12, median: 6 }) } })
    expect(headline(withBand, facts([worker('a')]))).toMatchObject({ kind: 'calm', usual: true, failures: 9, workers: { kind: 'calm', online: 1 } })
    expect(headline(overview(), facts([]))).toMatchObject({ kind: 'calm', usual: false, failures: 0, workers: { kind: 'empty' } })
  })
})

describe('niceMax', () => {
  it('rounds up to a readable axis, with a whole half-way line for counts', () => {
    expect(niceMax(3.7)).toBe(4)
    expect(niceMax(0.83)).toBeCloseTo(1)
    expect(niceMax(130)).toBe(160)
    expect(niceMax(5, true)).toBe(6)
    expect(niceMax(0, true)).toBe(2)
  })
})

describe('formatSeconds', () => {
  it('reads zero in seconds, like the other axis labels', () => {
    expect([0, 0.34, 3.14, 42, 600].map(formatSeconds)).toEqual(['0 s', '340 ms', '3.1 s', '42 s', '10 min'])
  })
})
