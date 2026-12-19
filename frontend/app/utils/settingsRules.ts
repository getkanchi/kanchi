/**
 * The settings page's words: when automatic cleanup runs, and the page's opening sentence about
 * it. Everything reads the saved schedule and the scheduler's record of its last run
 * (GET /api/config, `retention_schedule` and `retention_last_run`); manual cleanups do not
 * write that record, so the sentence speaks of the last automatic cleanup.
 */
import type { RetentionLastRun, RetentionScheduleConfig } from '~/services/apiClient'
import { formatShortTime } from '~/utils/taskFormat'
import { formatCount } from '~/utils/overviewRules'

export const WEEKDAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

const pad = (value: number) => String(value).padStart(2, '0')

/**
 * "03:00 UTC", with the viewer's own clock beside it when that differs: "03:00 UTC (04:00 here)".
 * The schedule is stored in UTC; everything else in Kanchi shows local time.
 */
export function utcTimeWords(hour: number, minute: number, now = new Date()): string {
  const utc = `${pad(hour)}:${pad(minute)} UTC`
  const at = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate(), hour, minute))
  const local = `${pad(at.getHours())}:${pad(at.getMinutes())}`
  return local === `${pad(hour)}:${pad(minute)}` ? utc : `${utc} (${local} here)`
}

/** "every day at 03:00 UTC", "every Monday at …", "on day 1 of every month at …", "every hour at minute 15". */
export function scheduleWords(schedule: RetentionScheduleConfig, now = new Date()): string {
  const hour = Number(schedule.hour ?? 3)
  const minute = Number(schedule.minute ?? 0)
  const time = utcTimeWords(hour, minute, now)
  switch (schedule.preset) {
    case 'hourly':
      return `every hour at minute ${pad(minute)}`
    case 'weekly':
      return `every ${WEEKDAYS[Number(schedule.weekday ?? 0)] ?? 'Monday'} at ${time}`
    case 'monthly':
      return `on day ${schedule.month_day ?? 1} of every month at ${time}`
    default:
      return `every day at ${time}`
  }
}

export type CleanupLine
  = | { tone: 'red', title: string, why: string | null, at: string }
    | { tone: 'quiet', title: string }

/** "1 row", "1,204 rows": counts written as on the dashboard. */
export function rowsWords(count: number): string {
  return `${formatCount(count)} ${count === 1 ? 'row' : 'rows'}`
}

/**
 * What the last automatic cleanup did, or null before the first one (and after a failure, which
 * cleanupLine says in red): "One is running now.", "The last one removed 1,204 rows, at 03:00.",
 * "The last one, at 03:00, found nothing old enough to remove." Standing alone, `noun` is
 * 'cleanup': "The last cleanup, at 03:00, …".
 */
export function lastCleanupWords(lastRun: RetentionLastRun, now = new Date(), noun: 'one' | 'cleanup' = 'one'): string | null {
  if (lastRun.status === 'running') return noun === 'one' ? 'One is running now.' : 'A cleanup is running now.'
  if (lastRun.status !== 'success' || !lastRun.finished_at) return null
  return lastRun.total_deleted > 0
    ? `The last ${noun} removed ${rowsWords(lastRun.total_deleted)}, at ${formatShortTime(lastRun.finished_at, now)}.`
    : `The last ${noun}, at ${formatShortTime(lastRun.finished_at, now)}, found nothing old enough to remove.`
}

/**
 * The opening sentence. Red only when the last automatic cleanup failed: then history grows past
 * its windows until someone looks. Otherwise one quiet sentence says when cleanup runs and what
 * the last one did, or that it is off.
 */
export function cleanupLine(schedule: RetentionScheduleConfig, lastRun: RetentionLastRun, now = new Date()): CleanupLine {
  if (lastRun.status === 'error') {
    return {
      tone: 'red',
      title: 'The last automatic cleanup failed',
      why: lastRun.error,
      at: formatShortTime(lastRun.finished_at ?? lastRun.started_at, now),
    }
  }
  const last = lastCleanupWords(lastRun, now)
  if (!schedule.enabled) {
    return {
      tone: 'quiet',
      title: `Automatic cleanup is off: history stays until someone cleans it up.${last ? ` ${last}` : ''}`,
    }
  }
  return {
    tone: 'quiet',
    title: `Kanchi cleans up ${scheduleWords(schedule, now)}. ${last ?? 'It has not cleaned up yet.'}`,
  }
}
