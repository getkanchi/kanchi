import { describe, expect, it } from 'vitest'
import { isTypedValue, typedValueHint } from '~/utils/payload'

describe('typed values', () => {
  it('recognises exactly the backend\'s shape', () => {
    expect(isTypedValue({ __type__: 'datetime', __value__: '2024-01-02T00:00:00' })).toBe(true)
    expect(isTypedValue({ __type__: 'datetime', __value__: 'x', extra: 1 })).toBe(false)
    expect(isTypedValue({ __type__: 'set', __value__: 'x' })).toBe(false)
    expect(isTypedValue(['datetime'])).toBe(false)
  })

  it('hints at text that does not look like the type, and accepts the usual forms', () => {
    expect(typedValueHint('datetime', '2024-01-02T03:04:05+00:00')).toBeNull()
    expect(typedValueHint('datetime', '2024-01-02 03:04:05.123Z')).toBeNull()
    expect(typedValueHint('date', '2024-01-02')).toBeNull()
    expect(typedValueHint('uuid', '{6F1C3F0E-1D2B-4C5A-9E8F-0A1B2C3D4E5F}')).toBeNull()
    expect(typedValueHint('decimal', '-1_000.50')).toBeNull()
    expect(typedValueHint('decimal', 'NaN')).toBeNull()
    expect(typedValueHint('uuid', 'not-a-uuid')).toMatch(/does not look like a uuid/)
    expect(typedValueHint('datetime', 'tomorrow')).toMatch(/does not look like a datetime/)
    expect(typedValueHint('decimal', '')).toMatch(/decimal/)
    expect(typedValueHint('bytes', '')).toBeNull()
  })
})
