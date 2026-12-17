import { describe, expect, it } from 'vitest'
import { formatClock } from '~/composables/useDateTimeFormatters'

describe('formatClock', () => {
  it('formats wall-clock times on the 24-hour clock, like the task tables', () => {
    expect(formatClock(new Date(2026, 11, 1, 15, 2, 39))).toBe('15:02:39')
  })
})
