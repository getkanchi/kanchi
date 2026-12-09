import { describe, expect, it } from 'vitest'
import { compareEvents, eventMicros, isOlderEvent } from '~/utils/eventOrder'

// A real rerun on the local sandbox: four events inside one millisecond.
const sent = { event_type: 'task-sent', timestamp: '2026-12-01T20:12:39.047108+00:00' }
const received = { event_type: 'task-received', timestamp: '2026-12-01T20:12:39.047408+00:00' }
const started = { event_type: 'task-started', timestamp: '2026-12-01T20:12:39.047438+00:00' }
const succeeded = { event_type: 'task-succeeded', timestamp: '2026-12-01T20:12:39.047522+00:00' }

describe('event order', () => {
  it('reads microseconds that a Date drops', () => {
    expect(new Date(sent.timestamp).getTime()).toBe(new Date(succeeded.timestamp).getTime())
    expect(eventMicros(succeeded.timestamp) - eventMicros(sent.timestamp)).toBe(414)
    expect(eventMicros('2026-12-01T20:12:39Z')).toBe(Date.parse('2026-12-01T20:12:39Z') * 1000)
    expect(eventMicros('2026-12-01T20:12:39.5Z')).toBe(Date.parse('2026-12-01T20:12:39.500Z') * 1000)
    expect(eventMicros(null)).toBeNaN()
    expect(eventMicros('not a time')).toBeNaN()
  })

  it('orders events that share a millisecond', () => {
    const shuffled = [started, succeeded, sent, received]
    expect([...shuffled].sort(compareEvents)).toEqual([sent, received, started, succeeded])
    expect([...shuffled].sort((a, b) => compareEvents(b, a))[0]).toBe(succeeded)
  })

  it('breaks an exact tie by the stage of the task', () => {
    const at = '2026-12-01T20:12:39.047000+00:00'
    const tied = [
      { event_type: 'task-succeeded', timestamp: at },
      { event_type: 'task-received', timestamp: at },
      { event_type: 'task-started', timestamp: at },
    ]
    expect([...tied].sort(compareEvents).map(event => event.event_type))
      .toEqual(['task-received', 'task-started', 'task-succeeded'])
  })

  it('never calls an event older when a timestamp cannot be read', () => {
    expect(isOlderEvent(received, succeeded)).toBe(true)
    expect(isOlderEvent(succeeded, received)).toBe(false)
    expect(isOlderEvent({ event_type: 'task-received', timestamp: null }, succeeded)).toBe(false)
  })
})
