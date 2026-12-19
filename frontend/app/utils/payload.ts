export const PAYLOAD_PLACEHOLDER_KEY = '__kanchi_placeholder__'
export const PAYLOAD_PLACEHOLDER_VALUE = 'celery_payload_truncated'

/** A marker for a value Kanchi could not rebuild; it must be replaced before a rerun. */
export function isPayloadPlaceholder(value: unknown): value is Record<string, unknown> {
  return Boolean(
    value
    && typeof value === 'object'
    && (value as Record<string, unknown>)[PAYLOAD_PLACEHOLDER_KEY] === PAYLOAD_PLACEHOLDER_VALUE,
  )
}

/**
 * Typed values (agent/utils/task_payload.py): a value JSON lacks but Celery's
 * JSON serializer carries arrives as {"__type__": "datetime", "__value__":
 * "2024-01-02T00:00:00"}. The backend turns it back into the Python object when
 * the task is sent again, and accepts exactly these two keys.
 */
export const TYPED_VALUE_TYPES = ['datetime', 'date', 'time', 'uuid', 'decimal', 'bytes'] as const
export type TypedValueType = typeof TYPED_VALUE_TYPES[number]
export interface TypedValue {
  __type__: TypedValueType
  __value__: string
}

export function isTypedValue(value: unknown): value is TypedValue {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const keys = Object.keys(value)
  const record = value as Record<string, unknown>
  return keys.length === 2
    && TYPED_VALUE_TYPES.includes(record.__type__ as TypedValueType)
    && '__value__' in record
}

/** An example of the text each typed value takes (Python's own formats). */
export const TYPED_VALUE_EXAMPLES: Record<TypedValueType, string> = {
  datetime: '2024-01-02T03:04:05+00:00',
  date: '2024-01-02',
  time: '03:04:05',
  uuid: '6f1c3f0e-1d2b-4c5a-9e8f-0a1b2c3d4e5f',
  decimal: '19.99',
  bytes: 'text as UTF-8',
}

/** Why Kanchi could not rebuild a value: Celery cut it off, or the text is not a value. */
export type PlaceholderReason = 'truncated' | 'unreadable'

export function getPlaceholderReason(value: unknown): PlaceholderReason {
  // Markers written before "reason" existed only ever meant truncation.
  return isPayloadPlaceholder(value) && value.reason === 'unreadable' ? 'unreadable' : 'truncated'
}

/**
 * The entry of a dict Celery cut that stands for whatever followed the cut: Celery's `...`
 * (agent/utils/task_payload.py, REST_KEY). The task never had an argument by this name.
 */
export const REST_KEY = '...'

/** A dict's `...` entry: what followed Celery's cut, which Kanchi does not have. */
export function isRestEntry(key: string | number | undefined, value: unknown): boolean {
  return key === REST_KEY && isPayloadPlaceholder(value) && getPlaceholderReason(value) === 'truncated'
}

/** The text Celery reported for a value Kanchi could not rebuild, when it was kept. */
export function getPlaceholderOriginal(value: unknown): string | null {
  return isPayloadPlaceholder(value) && typeof value.original === 'string' ? value.original : null
}

const LOOKS_LIKE: Record<TypedValueType, RegExp> = {
  // Loose on purpose: Python's fromisoformat accepts more forms than a pattern
  // here should second-guess. The backend checks for real when the task is sent.
  datetime: /^\s*\d{4}-?\d{2}-?\d{2}([T ][\d:.,]+)?(Z|[+-]\d{2}(:?\d{2})?)?\s*$/i,
  date: /^\s*\d{4}-?\d{2}-?\d{2}\s*$/,
  time: /^\s*\d{2}(:?\d{2}(:?\d{2}([.,]\d+)?)?)?(Z|[+-]\d{2}(:?\d{2})?)?\s*$/i,
  uuid: /^\s*(urn:uuid:)?\{?[0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}\}?\s*$/i,
  decimal: /^\s*[+-]?((\d(_?\d)*)?(\.(\d(_?\d)*)?)?(e[+-]?\d(_?\d)*)?|inf(inity)?|s?nan\d*)\s*$/i,
  bytes: /[\s\S]*/,
}

/** A warning when `text` does not look like a `type` value; null when it does. */
export function typedValueHint(type: TypedValueType, text: string): string | null {
  if (type === 'bytes') return null
  if (!text.trim() || !/[0-9a-z]/i.test(text) || !LOOKS_LIKE[type].test(text)) {
    return `This does not look like a ${type} (for example ${TYPED_VALUE_EXAMPLES[type]}). Kanchi checks it when the rerun is sent.`
  }
  return null
}
