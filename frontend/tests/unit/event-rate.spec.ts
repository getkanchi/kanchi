import { describe, expect, it } from 'vitest'
import { formatEventRate } from '~/composables/useEventRate'

// The sidebar's live line: short enough to fit beside the theme and account buttons.
describe('formatEventRate', () => {
  it('says quiet, under one, a count, and thousands in short', () => {
    expect(formatEventRate(0)).toBe('quiet')
    expect(formatEventRate(0.3)).toBe('<1 event/s')
    expect(formatEventRate(1.2)).toBe('1 event/s')
    expect(formatEventRate(148)).toBe('148 events/s')
    expect(formatEventRate(999.4)).toBe('999 events/s')
    expect(formatEventRate(1000)).toBe('1k events/s')
    expect(formatEventRate(1480)).toBe('1.5k events/s')
    expect(formatEventRate(9949)).toBe('9.9k events/s')
    expect(formatEventRate(12400)).toBe('12k events/s')
  })
})
