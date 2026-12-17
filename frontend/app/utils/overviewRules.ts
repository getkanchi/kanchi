/**
 * The dashboard's rules: when a number is red, when it gets context, which task the opening
 * sentence names. Every rule reads the numbers the backend counted (GET /api/tasks/overview);
 * nothing here estimates.
 *
 * The band (design rule 19): where a measurement was in the same window, at the same time of
 * day, on each of the last 7 days Kanchi has, lowest to highest. Its top is the record. The
 * backend sends a band only when it holds at least `min_history_days` such days; without one,
 * nothing is compared and nothing is called usual. The 7- and 30-day ranges never have one: an
 * earlier day's window would overlap their own.
 */
import type { DashboardOverview, FailingTaskOverview, OverviewSeries, UsualRange, WorkerInfo } from '~/services/apiClient'

export type OverviewRangeKey = DashboardOverview['range']
export type MetricKey = 'failed' | 'runtime' | 'processed'

export const RANGES: ReadonlyArray<{ value: OverviewRangeKey, label: string, words: string }> = [
  { value: '1h', label: '1h', words: 'hour' },
  { value: '6h', label: '6h', words: '6 hours' },
  { value: '24h', label: '24h', words: '24 hours' },
  { value: '7d', label: '7d', words: '7 days' },
  { value: '30d', label: '30d', words: '30 days' },
]

export function rangeWords(range: OverviewRangeKey): string {
  return RANGES.find(r => r.value === range)?.words ?? range
}

/** From 1.5 times the usual (the median of the earlier days) a number gets its context. */
export const ODD = 1.5

export interface BoxState {
  /** Above the record: more than in this window on any earlier day. Red. */
  red: boolean
  /** "↑ from 131": the value is at least 1.5 times the usual (or at most 1 / 1.5 for Processed). */
  context: { direction: 'up' | 'down', usual: number } | null
}

/**
 * A metric box. Red only above the record, because inside the band is where it has been before;
 * the usual range only earns context. Processed is never red: more work done is not a fault, and
 * less is shown as context for the developer to judge.
 */
export function boxState(metric: MetricKey, series: OverviewSeries): BoxState {
  const value = series.total
  const usual = series.usual
  if (value === null || value === undefined || !usual) return { red: false, context: null }
  const red = metric !== 'processed' && value > usual.high
  let context: BoxState['context'] = null
  if (value >= ODD * usual.median && value > usual.median) context = { direction: 'up', usual: usual.median }
  else if (metric === 'processed' && usual.median > 0 && value <= usual.median / ODD) context = { direction: 'down', usual: usual.median }
  return { red, context }
}

/** A bucket is red when its value is above the band's top at that time of day. */
export function aboveBand(value: number | null | undefined, band: UsualRange | null | undefined): boolean {
  return value !== null && value !== undefined && Boolean(band) && value > band!.high
}

/**
 * The bucket a moment falls in: a local day on the 30-day range, a clock bucket otherwise.
 * Before the range is bucket 0, after it the last one.
 */
export function bucketIndex(overview: DashboardOverview, at: string): number {
  const n = overview.succeeded.length
  const t = new Date(at)
  if (overview.bucket_dates) {
    const pad = (v: number) => String(v).padStart(2, '0')
    const day = `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}`
    const i = overview.bucket_dates.findIndex(d => d >= day)
    return i === -1 ? n - 1 : i
  }
  const i = Math.floor((t.getTime() - Date.parse(overview.start)) / (overview.bucket_minutes * 60_000))
  return Math.min(Math.max(i, 0), n - 1)
}

/**
 * Which buckets of failures are red, as the design draws them: from the bucket the failure the
 * headline names began in ("since", the same moment the headline says) to now; grey before it.
 * Without a named failure nothing is red. This holds with or without a band, so a failing task
 * is red on the chart on a new install and over 30 days too. The Failed chart and the failed
 * part of Processed use it.
 */
export function sinceBuckets(overview: DashboardOverview, since: string | null | undefined): boolean[] {
  const n = overview.succeeded.length
  if (!since || Number.isNaN(Date.parse(since))) return Array(n).fill(false)
  const from = bucketIndex(overview, since)
  return Array.from({ length: n }, (_, i) => i >= from)
}

export type FailingState = 'unusual' | 'usual' | 'resolved'

/**
 * A failing task's row.
 * - Orphaned runs are never usual: a worker stopped while they ran (only unresolved ones come).
 * - Failures are usual when there were at least as many in this window on one of the earlier
 *   days (count ≤ record). Grey, "as usual".
 * - Without history there is no proof they are usual, so they count as unusual (rule 9: calm
 *   needs proof).
 * - When every failure in the window is resolved, the developer has decided: grey, "resolved".
 */
export function failingState(task: FailingTaskOverview): FailingState {
  if (task.kind === 'orphaned') return 'unusual'
  if (task.unresolved === 0) return 'resolved'
  if (task.record !== null && task.record !== undefined && task.count <= task.record) return 'usual'
  return 'unusual'
}

export type Headline
  = | { kind: 'failing', task: FailingTaskOverview }
    | { kind: 'workers', offline: WorkerInfo[], total: number }
    | { kind: 'slow', value: number, record: number, days: number }
    | { kind: 'calm', usual: boolean, failures: number, workers: number }

/**
 * The opening sentence (rule 20), the first of:
 * 1. the most unusual failing task (the backend sends them most unusual first);
 * 2. workers that are offline;
 * 3. runtime p95 above its record;
 * 4. calm, which says what proves it: every worker online, and failures, if any, inside their
 *    usual range ("as usual" needs a band; without one it only says what it counted).
 */
export function headline(overview: DashboardOverview, workers: WorkerInfo[]): Headline {
  const failing = overview.tasks.find(task => failingState(task) === 'unusual')
  if (failing) return { kind: 'failing', task: failing }
  const offline = workers.filter(worker => worker.status === 'offline')
  if (offline.length) return { kind: 'workers', offline, total: workers.length }
  const runtime = overview.runtime_p95
  if (runtime.usual && runtime.total !== null && runtime.total !== undefined && runtime.total > runtime.usual.high) {
    return { kind: 'slow', value: runtime.total, record: runtime.usual.high, days: runtime.history_days }
  }
  return {
    kind: 'calm',
    usual: Boolean(overview.failed.band),
    failures: overview.failed.total ?? 0,
    workers: workers.length,
  }
}

/**
 * A round axis maximum at or above `max`: 1, 1.2, 1.6, 2, 3, 4, 5, 6 or 8 times a power of ten.
 * For counts the half-way line must be a whole number too, so an odd maximum becomes even.
 */
export function niceMax(max: number, counts = false): number {
  if (!(max > 0)) return counts ? 2 : 1
  const power = 10 ** Math.floor(Math.log10(max))
  const step = [1, 1.2, 1.6, 2, 3, 4, 5, 6, 8, 10].find(f => max / power <= f + 1e-9) ?? 10
  const nice = step * power
  if (!counts) return nice
  return Math.max(2, Math.ceil(nice / 2) * 2)
}

/** Counts in the boxes' small charts are averaged over three buckets, so one busy minute does not hide the shape. */
export function smooth(values: number[]): number[] {
  return values.map((_, i) => {
    const window = values.slice(Math.max(0, i - 1), i + 2)
    return window.reduce((a, b) => a + b, 0) / window.length
  })
}

/** "1,234". */
export function formatCount(value: number | null | undefined): string {
  if (value === null || value === undefined) return '–'
  return Math.round(value).toLocaleString('en-US')
}

/** "3.1 s", "340 ms": a runtime in the boxes and on the axis. */
export function formatSeconds(value: number | null | undefined): string {
  if (value === null || value === undefined) return '–'
  if (value < 1) return `${Math.round(value * 1000)} ms`
  if (value < 10) return `${value.toFixed(1)} s`
  if (value < 120) return `${Math.round(value)} s`
  return `${Math.round(value / 60)} min`
}
