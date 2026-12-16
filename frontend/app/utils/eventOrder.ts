/**
 * Ordering task events.
 *
 * Celery stamps events with microseconds, and all the events of a fast task can fall in
 * one millisecond, which is all a JavaScript Date keeps. Ordering by `new Date(...)`
 * then leaves "received", "started" and "succeeded" tied, and the page shows whichever
 * came first. Compare with the microseconds from the timestamp text, and break a real
 * tie by where the event sits in a task's life.
 */

interface OrderedEvent {
  timestamp?: string | null
  event_type?: string | null
}

const STAGE: Record<string, number> = {
  'task-sent': 0,
  'task-received': 1,
  'task-started': 2,
  'task-retried': 3,
  'task-orphaned': 3,
  'task-succeeded': 4,
  'task-failed': 4,
  'task-revoked': 4,
  'task-rejected': 4,
}

/** Microseconds since the epoch, or NaN when the timestamp cannot be read. */
export function eventMicros(timestamp: string | null | undefined): number {
  if (!timestamp) return Number.NaN
  const millis = Date.parse(timestamp)
  if (Number.isNaN(millis)) return Number.NaN
  const fraction = /\.(\d+)/.exec(timestamp)?.[1] ?? ''
  return millis * 1000 + Number(`${fraction}000000`.slice(3, 6))
}

function stage(event: OrderedEvent): number {
  return STAGE[event.event_type ?? ''] ?? 2
}

/** Negative when `a` happened before `b`, positive when after, zero when they cannot be told apart. */
export function compareEvents(a: OrderedEvent, b: OrderedEvent): number {
  const timeA = eventMicros(a.timestamp)
  const timeB = eventMicros(b.timestamp)
  if (!Number.isNaN(timeA) && !Number.isNaN(timeB) && timeA !== timeB) return timeA - timeB
  return stage(a) - stage(b)
}

/** True when `event` happened before `known`. An unreadable timestamp is never "older". */
export function isOlderEvent(event: OrderedEvent, known: OrderedEvent): boolean {
  if (Number.isNaN(eventMicros(event.timestamp)) || Number.isNaN(eventMicros(known.timestamp))) return false
  return compareEvents(event, known) < 0
}
