import { describe, expect, it } from 'vitest'
import type { RetentionLastRun, RetentionScheduleConfig } from '~/services/apiClient'
import { cleanupLine, lastCleanupWords, rowsWords, scheduleWords, utcTimeWords } from '~/utils/settingsRules'

const schedule = (overrides: Partial<RetentionScheduleConfig> = {}): RetentionScheduleConfig => ({
  enabled: true, preset: 'daily', hour: 3, minute: 0, weekday: 0, month_day: 1, timezone: 'UTC', ...overrides,
})
const never: RetentionLastRun = {
  status: 'never', started_at: null, finished_at: null, total_deleted: 0, dry_run: false, error: null, results: [],
}
const now = new Date(2026, 11, 18, 15, 0)
// The local time the UTC instant shows as, so the test holds in any time zone.
const localAt = (iso: string) => {
  const t = new Date(iso)
  return `${String(t.getHours()).padStart(2, '0')}:${String(t.getMinutes()).padStart(2, '0')}`
}

describe('scheduleWords', () => {
  it('says each preset in words, with the viewer\'s clock beside UTC when they differ', () => {
    const local = localAt('2026-12-18T03:00:00Z')
    const time = local === '03:00' ? '03:00 UTC' : `03:00 UTC (${local} here)`
    expect(utcTimeWords(3, 0, now)).toBe(time)
    expect(scheduleWords(schedule(), now)).toBe(`every day at ${time}`)
    expect(scheduleWords(schedule({ preset: 'weekly', weekday: 6 }), now)).toBe(`every Sunday at ${time}`)
    expect(scheduleWords(schedule({ preset: 'monthly', month_day: 31 }), now)).toBe(`on day 31 of every month at ${time}`)
    expect(scheduleWords(schedule({ preset: 'hourly', minute: 5 }), now)).toBe('every hour at minute 05')
  })
})

describe('lastCleanupWords', () => {
  it('stands alone in the automatic cleanup row with "cleanup" as its noun', () => {
    expect(lastCleanupWords({ ...never, status: 'success', finished_at: '2026-12-18T13:00:02Z', total_deleted: 0 }, now, 'cleanup'))
      .toMatch(/^The last cleanup, at .+, found nothing old enough to remove\.$/)
    expect(lastCleanupWords({ ...never, status: 'running' }, now, 'cleanup')).toBe('A cleanup is running now.')
    expect(lastCleanupWords(never, now, 'cleanup')).toBeNull()
    expect(lastCleanupWords({ ...never, status: 'error', error: 'x' }, now, 'cleanup')).toBeNull()
  })
})

describe('cleanupLine', () => {
  it('is red only when the last automatic cleanup failed, with its error', () => {
    const line = cleanupLine(schedule(), { ...never, status: 'error', finished_at: '2026-12-18T03:00:04Z', error: 'database is locked' }, now)
    expect(line).toEqual({ tone: 'red', title: 'The last automatic cleanup failed', why: 'database is locked', at: localAt('2026-12-18T03:00:04Z') })
  })

  it('says when cleanup runs and what the last one removed', () => {
    const line = cleanupLine(schedule({ preset: 'hourly', minute: 0 }), { ...never, status: 'success', finished_at: '2026-12-18T13:00:02Z', total_deleted: 1204 }, now)
    expect(line).toEqual({ tone: 'quiet', title: `Kanchi cleans up every hour at minute 00. The last one removed 1,204 rows, at ${localAt('2026-12-18T13:00:02Z')}.` })
  })

  it('says a cleanup that removed nothing found nothing old enough, not "0 rows"', () => {
    const line = cleanupLine(schedule({ preset: 'hourly', minute: 0 }), { ...never, status: 'success', finished_at: '2026-12-18T13:00:02Z', total_deleted: 0 }, now)
    expect(line.title).toBe(`Kanchi cleans up every hour at minute 00. The last one, at ${localAt('2026-12-18T13:00:02Z')}, found nothing old enough to remove.`)
  })

  it('says it has not cleaned up yet, or that cleanup is off', () => {
    expect(cleanupLine(schedule({ preset: 'hourly' }), never, now).title).toBe('Kanchi cleans up every hour at minute 00. It has not cleaned up yet.')
    expect(cleanupLine(schedule({ enabled: false }), never, now).title).toBe('Automatic cleanup is off: history stays until someone cleans it up.')
  })

  it('counts rows as the dashboard does, and one row in the singular', () => {
    expect(rowsWords(1)).toBe('1 row')
    expect(rowsWords(0)).toBe('0 rows')
    expect(rowsWords(1204)).toBe('1,204 rows')
  })
})
