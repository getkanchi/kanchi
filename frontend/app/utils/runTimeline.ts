/**
 * A run's attempts from its events, for the run page's waterfall: for each attempt how long it
 * waited (from when Kanchi first saw the run, or from the retry before it) and how long it ran.
 * Celery retries a task under the same id, so the attempts are in the run's own events:
 * task-started opens one; task-retried, task-failed or task-succeeded closes it.
 */

export interface TimelineEvent {
  event_type: string
  timestamp: string
  runtime?: number | null
}

export interface Attempt {
  /** Seconds between the previous step and this attempt's start. */
  wait: number
  /** Seconds it ran; null while it waits for its turn. */
  run: number | null
  state: 'done' | 'failed' | 'retry' | 'running' | 'waiting'
}

export interface Timeline {
  attempts: Attempt[]
  total: number
}

const END: Record<string, Attempt['state']> = {
  'task-succeeded': 'done',
  'task-failed': 'failed',
  'task-retried': 'retry',
  'task-revoked': 'failed',
  'task-rejected': 'failed',
}

const at = (e: TimelineEvent) => Date.parse(e.timestamp)

/**
 * `orphanedAt`: when Kanchi marked an unfinished attempt orphaned; it ends there. `now` closes
 * an attempt that is still running.
 */
export function runTimeline(events: TimelineEvent[], options: { now?: number, orphanedAt?: string | null, runtime?: number | null } = {}): Timeline | null {
  const sorted = [...events].filter(e => Number.isFinite(at(e))).sort((a, b) => at(a) - at(b))
  if (!sorted.length) return null
  const now = options.now ?? Date.now()
  const attempts: Attempt[] = []
  let prevEnd = at(sorted[0]!)
  let start: number | null = null
  let retried = false
  for (const e of sorted) {
    const t = at(e)
    if (e.event_type === 'task-started') {
      start = t
      retried = false
      continue
    }
    const state = END[e.event_type]
    if (!state) continue
    const run = e.runtime ?? (start !== null ? (t - start) / 1000 : null)
    if (start === null && run === null) {
      // A retry or failure Kanchi saw without its start: nothing to draw for it.
      prevEnd = t
      continue
    }
    const begin = start ?? t - (run ?? 0) * 1000
    attempts.push({ wait: Math.max(0, (begin - prevEnd) / 1000), run: Math.max(0, run ?? 0), state })
    prevEnd = begin + Math.max(0, run ?? 0) * 1000
    start = null
    retried = state === 'retry'
  }
  if (start !== null) {
    const end = options.orphanedAt ? Date.parse(options.orphanedAt) : now
    attempts.push({ wait: Math.max(0, (start - prevEnd) / 1000), run: Math.max(0, (end - start) / 1000), state: options.orphanedAt ? 'failed' : 'running' })
  } else if (retried) {
    attempts.push({ wait: Math.max(0, (now - prevEnd) / 1000), run: null, state: 'waiting' })
  }
  if (!attempts.length) {
    // Only the final event is known: the run as one bar.
    if (options.runtime === null || options.runtime === undefined) return null
    const last = sorted[sorted.length - 1]!
    attempts.push({ wait: 0, run: options.runtime, state: END[last.event_type] ?? 'done' })
  }
  const total = attempts.reduce((sum, a) => sum + a.wait + (a.run ?? 0), 0)
  return { attempts, total }
}
