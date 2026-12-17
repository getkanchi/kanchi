import { describe, expect, it } from 'vitest'
import type { DashboardOverview, FailingTaskOverview, OverviewSeries, WorkerInfo } from '~/services/apiClient'
import { aboveBand, boxState, bucketIndex, failingState, headline, niceMax, sinceBuckets } from '~/utils/overviewRules'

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

const worker = (hostname: string, status = 'online') => ({ hostname, status }) as WorkerInfo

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

describe('headline', () => {
  const failing = task({ task_name: 'jobs.broken', record: 1 })
  const usual = task({ task_name: 'jobs.usual', record: 9 })
  const slow = series(5, { low: 1, high: 4, median: 2 })

  it('names an unusual failing task first', () => {
    const line = headline(overview({ tasks: [usual, failing], runtime_p95: slow }), [worker('a', 'offline')])
    expect(line).toEqual({ kind: 'failing', task: failing })
  })

  it('then offline workers, then a runtime above its record', () => {
    expect(headline(overview({ tasks: [usual], runtime_p95: slow }), [worker('a'), worker('b', 'offline')]))
      .toMatchObject({ kind: 'workers', total: 2 })
    expect(headline(overview({ tasks: [usual], runtime_p95: slow }), [worker('a')]))
      .toEqual({ kind: 'slow', value: 5, record: 4, days: 7 })
  })

  it('is calm otherwise, and calls it usual only with a band', () => {
    const withBand = overview({ tasks: [usual], failed: { ...series(9, { low: 1, high: 12, median: 6 }) } })
    expect(headline(withBand, [worker('a')])).toEqual({ kind: 'calm', usual: true, failures: 9, workers: 1 })
    expect(headline(overview(), [])).toEqual({ kind: 'calm', usual: false, failures: 0, workers: 0 })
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
