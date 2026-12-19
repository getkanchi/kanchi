/**
 * Task arguments as Python wrote them, for reading: one line when it fits in 48 characters,
 * otherwise one entry per line, indented under its bracket (the design's argument block). Typed
 * values read as the Python that builds them; a value Kanchi could not read shows Celery's text.
 */
import { getPlaceholderOriginal, getPlaceholderReason, isPayloadPlaceholder, isRestEntry, isTypedValue, type TypedValueType } from '~/utils/payload'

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
    return `{${Object.entries(value as Record<string, unknown>).map(([k, v]) => (isRestEntry(k, v) ? '...' : `${pyString(k)}: ${pyLine(v)}`)).join(', ')}}`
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
    if (isRestEntry(k, v)) return `${i ? pad : ''}...`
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

/* ---- Python's own text (a task's result, as Celery reported it) ---- */

interface Group {
  open: string
  close: string
  /** Its entries, split at its top-level commas. */
  items: Entry[]
  /** Python wrote a comma before the close, as in `(1,)`. */
  trailing: boolean
}
/** One entry: text and the brackets inside it, such as `'sizes': [160, 320]`. */
type Entry = Array<string | Group>

const CLOSES: Record<string, string> = { '(': ')', '[': ']', '{': '}' }

/** The text's brackets and entries, or null when a quote or bracket does not close (a cut repr). */
function readGroups(text: string): Entry | null {
  const root: Group = { open: '', close: '', items: [[]], trailing: false }
  const stack: Group[] = [root]
  const top = () => stack[stack.length - 1]!
  const add = (piece: string | Group) => {
    const entry = top().items[top().items.length - 1]!
    const last = entry[entry.length - 1]
    if (typeof piece === 'string' && typeof last === 'string') entry[entry.length - 1] = last + piece
    else entry.push(piece)
  }
  for (let i = 0; i < text.length; i++) {
    const ch = text[i]!
    if (ch === '\'' || ch === '"') {
      let j = i + 1
      while (j < text.length && text[j] !== ch) j += text[j] === '\\' ? 2 : 1
      if (j >= text.length) return null
      add(text.slice(i, j + 1))
      i = j
    } else if (CLOSES[ch]) {
      const group: Group = { open: ch, close: CLOSES[ch]!, items: [[]], trailing: false }
      add(group)
      stack.push(group)
    } else if (ch === ')' || ch === ']' || ch === '}') {
      const group = top()
      if (stack.length === 1 || group.close !== ch) return null
      if (group.items.length > 1 && !group.items[group.items.length - 1]!.length) {
        group.items.pop()
        group.trailing = true
      }
      stack.pop()
    } else if (ch === ',' && stack.length > 1) {
      top().items.push([])
      if (text[i + 1] === ' ') i++
    } else {
      add(ch)
    }
  }
  return stack.length === 1 ? root.items[0]! : null
}

function entryLine(entry: Entry): string {
  return entry.map(piece => (typeof piece === 'string' ? piece : groupLine(piece))).join('')
}
function groupLine(group: Group): string {
  return group.open + group.items.map(entryLine).join(', ') + (group.trailing ? ',' : '') + group.close
}
function entryBlock(entry: Entry, column: number): string {
  let out = ''
  const at = () => (out.includes('\n') ? out.length - out.lastIndexOf('\n') - 1 : column + out.length)
  for (const piece of entry) {
    if (typeof piece === 'string') {
      out += piece
      continue
    }
    const one = groupLine(piece)
    if (at() + one.length <= WIDTH) {
      out += one
      continue
    }
    const inner = at() + 1
    const pad = ' '.repeat(inner)
    out += piece.open + piece.items.map((item, i) => (i ? pad : '') + entryBlock(item, inner)).join(',\n')
      + (piece.trailing ? ',' : '') + piece.close
  }
  return out
}

/**
 * Python's repr of a value, wrapped as the arguments are: an entry per line under its bracket
 * once the line passes 48 characters. Text whose quotes or brackets do not close, such as a repr
 * Celery cut, stays as it came.
 */
export function pyReprBlock(text: string): string {
  const entry = readGroups(text)
  return entry ? entryBlock(entry, 0) : text
}
