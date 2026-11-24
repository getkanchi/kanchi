export const PAYLOAD_PLACEHOLDER_KEY = '__kanchi_placeholder__'
export const PAYLOAD_PLACEHOLDER_VALUE = 'celery_payload_truncated'
export const DEFAULT_PLACEHOLDER_MESSAGE = 'Value truncated before reaching Kanchi.'

/** Collections with more entries than this start collapsed in the value viewer. */
export const COLLAPSE_COLLECTIONS_OVER = 10
/** An expanded collection renders at most this many entries until asked for the rest. */
export const RENDER_CHILDREN_LIMIT = 100

export function containsTruncatedValue(value: unknown): boolean {
  if (Array.isArray(value)) {
    return value.some(containsTruncatedValue)
  }

  if (value && typeof value === 'object') {
    const record = value as Record<string, unknown>
    if (record[PAYLOAD_PLACEHOLDER_KEY] === PAYLOAD_PLACEHOLDER_VALUE) {
      return true
    }
    return Object.values(record).some(containsTruncatedValue)
  }

  return false
}

/** A marker for a value Kanchi could not rebuild; it must be replaced before a rerun. */
export function isPayloadPlaceholder(value: unknown): value is Record<string, unknown> {
  return Boolean(
    value
    && typeof value === 'object'
    && (value as Record<string, unknown>)[PAYLOAD_PLACEHOLDER_KEY] === PAYLOAD_PLACEHOLDER_VALUE,
  )
}

export function getPlaceholderMessage(value: unknown): string {
  if (!isPayloadPlaceholder(value)) {
    return DEFAULT_PLACEHOLDER_MESSAGE
  }
  const record = value as Record<string, unknown>
  return typeof record.message === 'string' ? record.message : DEFAULT_PLACEHOLDER_MESSAGE
}

export function collectTruncationMessages(value: unknown): string[] {
  const messages = new Set<string>()

  function walk(node: unknown) {
    if (Array.isArray(node)) {
      node.forEach(walk)
      return
    }

    if (node && typeof node === 'object') {
      const record = node as Record<string, unknown>
      if (isPayloadPlaceholder(record)) {
        messages.add(getPlaceholderMessage(record))
        return
      }

      Object.values(record).forEach(walk)
    }
  }

  walk(value)

  return Array.from(messages)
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

export function typedValue(type: TypedValueType, text: string): TypedValue {
  return { __type__: type, __value__: text }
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

/** The text Celery reported for a value Kanchi could not rebuild, when it was kept. */
export function getPlaceholderOriginal(value: unknown): string | null {
  return isPayloadPlaceholder(value) && typeof value.original === 'string' ? value.original : null
}

export const PLACEHOLDER_REASON_LABELS: Record<PlaceholderReason, string> = {
  truncated: 'cut off by Celery',
  unreadable: 'not readable',
}

/** Whether any placeholder in `value` has the given reason. */
export function containsPlaceholderReason(value: unknown, reason: PlaceholderReason): boolean {
  if (isPayloadPlaceholder(value)) return getPlaceholderReason(value) === reason
  if (Array.isArray(value)) return value.some(item => containsPlaceholderReason(item, reason))
  if (value && typeof value === 'object' && !isTypedValue(value)) {
    return Object.values(value).some(item => containsPlaceholderReason(item, reason))
  }
  return false
}

const PYTHON_TYPED: Record<TypedValueType, (text: string) => string> = {
  datetime: text => `datetime.datetime.fromisoformat(${JSON.stringify(text)})`,
  date: text => `datetime.date.fromisoformat(${JSON.stringify(text)})`,
  time: text => `datetime.time.fromisoformat(${JSON.stringify(text)})`,
  uuid: text => `uuid.UUID(${JSON.stringify(text)})`,
  decimal: text => `decimal.Decimal(${JSON.stringify(text)})`,
  bytes: text => `${JSON.stringify(text)}.encode()`,
}

/** A Python expression for a payload value, for the copyable `send_task` snippet. */
export function pythonLiteral(value: unknown): string {
  if (value === null || value === undefined) return 'None'
  if (typeof value === 'boolean') return value ? 'True' : 'False'
  if (typeof value === 'string') return JSON.stringify(value)
  if (typeof value === 'number') return String(value)
  if (Array.isArray(value)) return `[${value.map(pythonLiteral).join(', ')}]`
  if (isTypedValue(value)) return PYTHON_TYPED[value.__type__](String(value.__value__))
  if (isPayloadPlaceholder(value)) return '...'
  if (typeof value === 'object') {
    return `{${Object.entries(value).map(([key, item]) => `${JSON.stringify(key)}: ${pythonLiteral(item)}`).join(', ')}}`
  }
  return JSON.stringify(value)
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
