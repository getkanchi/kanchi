/**
 * Task arguments as Python wrote them, for reading: one line when it fits in 48 characters,
 * otherwise one entry per line, indented under its bracket (the design's argument block). Typed
 * values read as the Python that builds them; a value Kanchi could not read shows Celery's text.
 *
 * Arguments Celery cut off end where the cut is: what came after it is unknown, so the text stops
 * there (`cutText`).
 */
import { getPlaceholderOriginal, getPlaceholderReason, isPayloadPlaceholder, isTypedValue, type TypedValueType } from '~/utils/payload'

const WIDTH = 48

function pyString(text: string): string {
  const quote = text.includes('\'') && !text.includes('"') ? '"' : '\''
  const body = text
    .replace(/\\/g, '\\\\')
    .replace(/\n/g, '\\n')
    .replace(/\r/g, '\\r')
    .replace(/\t/g, '\\t')
  return quote + (quote === '\'' ? body.replace(/'/g, '\\\'') : body) + quote
}

/** The Python that builds a typed value. */
const TYPED: Record<TypedValueType, string> = {
  datetime: 'datetime.datetime.fromisoformat',
  date: 'datetime.date.fromisoformat',
  time: 'datetime.time.fromisoformat',
  uuid: 'uuid.UUID',
  decimal: 'decimal.Decimal',
  bytes: '',
}

/** A cut-off value's text without Celery's trailing ellipsis. */
function cutFragment(value: unknown): string {
  return (getPlaceholderOriginal(value) ?? '').replace(/(\.\.\.|…)$/, '')
}

/** One line. */
export function pyLine(value: unknown): string {
  if (value === null || value === undefined) return 'None'
  if (value === true) return 'True'
  if (value === false) return 'False'
  if (typeof value === 'number') return String(value)
  if (typeof value === 'string') return pyString(value)
  if (isPayloadPlaceholder(value)) {
    return getPlaceholderReason(value) === 'truncated' ? `${cutFragment(value)}…` : (getPlaceholderOriginal(value) ?? '…')
  }
  if (isTypedValue(value)) {
    const text = pyString(String(value.__value__))
    return value.__type__ === 'bytes' ? `${text}.encode()` : `${TYPED[value.__type__]}(${text})`
  }
  if (Array.isArray(value)) return `[${value.map(pyLine).join(', ')}]`
  if (typeof value === 'object') {
    return `{${Object.entries(value as Record<string, unknown>).map(([k, v]) => `${pyString(k)}: ${pyLine(v)}`).join(', ')}}`
  }
  return String(value)
}

/** Wrapped: an entry per line once the one-line form passes 48 characters at this indent. */
export function pyBlock(value: unknown, indent = 0): string {
  const one = pyLine(value)
  if (indent + one.length <= WIDTH || !value || typeof value !== 'object' || isPayloadPlaceholder(value) || isTypedValue(value)) return one
  const pad = ' '.repeat(indent + 1)
  if (Array.isArray(value)) {
    return `[${value.map((item, i) => (i ? pad : '') + pyBlock(item, indent + 1)).join(',\n')}]`
  }
  return `{${Object.entries(value as Record<string, unknown>).map(([k, v], i) => {
    const head = `${pyString(k)}: `
    return (i ? pad : '') + head + pyBlock(v, indent + 1 + head.length)
  }).join(',\n')}}`
}

/** Whether Celery cut any of the values. */
export function hasCut(value: unknown): boolean {
  if (isPayloadPlaceholder(value)) return getPlaceholderReason(value) === 'truncated'
  if (Array.isArray(value)) return value.some(hasCut)
  if (value && typeof value === 'object' && !isTypedValue(value)) return Object.values(value).some(hasCut)
  return false
}

/**
 * The call's arguments as one text up to Celery's cut, `(a, b)` and then `{'k': v}` as Celery
 * writes them, ending at the cut: Kanchi knows nothing after it.
 */
export function cutText(args: unknown[], kwargs: Record<string, unknown>): string {
  let out = ''
  let stopped = false
  const walk = (value: unknown): void => {
    if (stopped) return
    if (isPayloadPlaceholder(value) && getPlaceholderReason(value) === 'truncated') {
      out += cutFragment(value)
      stopped = true
      return
    }
    if (Array.isArray(value)) {
      out += '['
      value.forEach((item, i) => {
        if (stopped) return
        if (i) out += ', '
        walk(item)
      })
      if (!stopped) out += ']'
      return
    }
    if (value && typeof value === 'object' && !isTypedValue(value) && !isPayloadPlaceholder(value)) {
      out += '{'
      Object.entries(value as Record<string, unknown>).forEach(([k, v], i) => {
        if (stopped) return
        out += `${i ? ', ' : ''}${pyString(k)}: `
        walk(v)
      })
      if (!stopped) out += '}'
      return
    }
    out += pyLine(value)
  }
  out += '('
  args.forEach((item, i) => {
    if (stopped) return
    if (i) out += ', '
    walk(item)
  })
  if (!stopped) {
    out += args.length === 1 ? ',)' : ')'
    if (Object.keys(kwargs).length) {
      out += ' '
      walk(kwargs)
    }
  }
  return out
}
