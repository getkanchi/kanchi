/**
 * Task arguments as a tree, for reading them and for editing a rerun (the design's argument
 * fields): positional arguments `[0]`, `[1]`, keyword arguments by name, lists and dicts that open
 * and fold to a one-line preview. A path is `[0, i, ...]` for positional and `[1, name, ...]` for
 * keyword arguments, as the design's editor keeps them.
 */
import { getPlaceholderOriginal, getPlaceholderReason, isPayloadPlaceholder, isRestEntry, isTypedValue, type TypedValue } from '~/utils/payload'
import { pyLine } from '~/utils/pyRepr'

export type Path = Array<string | number>
export type ArgPair = [unknown[], Record<string, unknown>]

/** Lists show this many items until someone asks for the rest. */
export const LIST_SHOWN = 10
/** While editing, a list longer than this shows its last three items and what holds work; the rest fold. */
export const EDIT_LIST_SHOWN = 8
/** Everything opens when the arguments have at most this many values. */
export const OPEN_ROWS = 12

/** A list or dict the tree opens (not a typed value or a marker, which are values). */
export function isBranch(value: unknown): value is unknown[] | Record<string, unknown> {
  return Boolean(value) && typeof value === 'object' && !isPayloadPlaceholder(value) && !isTypedValue(value)
}

/** A value Celery cut off: Kanchi has only the part before the cut. */
export function isCut(value: unknown): boolean {
  return isPayloadPlaceholder(value) && getPlaceholderReason(value) === 'truncated'
}

/** A value Kanchi could not read as Python; it has only Celery's text. */
export function isUnreadable(value: unknown): boolean {
  return isPayloadPlaceholder(value) && getPlaceholderReason(value) !== 'truncated'
}

/** A value someone has to type before a rerun: cut off, or not readable. */
export function isMarker(value: unknown): boolean {
  return isPayloadPlaceholder(value)
}

export function entries(value: unknown[] | Record<string, unknown>): Array<[string | number, unknown]> {
  return Array.isArray(value) ? value.map((item, i) => [i, item]) : Object.entries(value)
}

/** Values (not lists or dicts) in the arguments. */
export function leaves(value: unknown): number {
  if (!isBranch(value)) return 1
  return entries(value).reduce((n, [, item]) => n + leaves(item), 0)
}

export function countMarkers(value: unknown): number {
  if (isMarker(value)) return 1
  if (!isBranch(value)) return 0
  return entries(value).reduce((n, [, item]) => n + countMarkers(item), 0)
}

export function getAt(root: unknown, path: Path): unknown {
  let value = root
  for (const key of path) {
    if (value === null || typeof value !== 'object') return undefined
    value = (value as Record<string | number, unknown>)[key]
  }
  return value
}

/** A copy of `root` with `value` at `path`. */
export function setAt<T>(root: T, path: Path, value: unknown): T {
  if (!path.length) return value as T
  const [key, ...rest] = path
  const copy = (Array.isArray(root) ? [...root] : { ...(root as object) }) as Record<string | number, unknown>
  copy[key!] = setAt(copy[key!], rest, value)
  return copy as T
}

/** A copy of `root` without the list item or dict entry at `path`. */
export function removeAt<T>(root: T, path: Path): T {
  const parent = getAt(root, path.slice(0, -1))
  const last = path[path.length - 1]
  if (Array.isArray(parent)) return setAt(root, path.slice(0, -1), parent.filter((_, i) => i !== last))
  if (!isBranch(parent)) return root
  const next = Object.fromEntries(Object.entries(parent).filter(([key]) => key !== String(last)))
  return setAt(root, path.slice(0, -1), next)
}

export function same(a: unknown, b: unknown): boolean {
  return JSON.stringify(a) === JSON.stringify(b)
}

/**
 * Whether a branch starts open: all of them when the arguments have at most 12 values, otherwise
 * the arguments themselves, and anything holding a cut-off (or unreadable) part or a change.
 */
export function startsOpen(path: Path, value: unknown, all: ArgPair, base?: ArgPair): boolean {
  if (leaves(all) <= OPEN_ROWS) return true
  if (path.length <= 2) return true
  if (countMarkers(value) > 0) return true
  return base ? !same(getAt(base, path), value) : false
}

/** One line for a folded list or dict, as Python writes it, with at most 12 items of a list. */
export function preview(value: unknown): string {
  if (isCut(value)) return `${cutFragment(value)}…`
  if (Array.isArray(value)) return `[${value.slice(0, 12).map(preview).join(', ')}${value.length > 12 ? ', …' : ''}]`
  if (isBranch(value)) return `{${Object.entries(value).map(([k, v]) => (isRestEntry(k, v) ? '...' : `${pyLine(k)}: ${preview(v)}`)).join(', ')}}`
  return pyLine(value)
}

/** The text of a cut-off value without Celery's trailing ellipsis. */
export function cutFragment(value: unknown): string {
  return (getPlaceholderOriginal(value) ?? '').replace(/(\.\.\.|…)$/, '')
}

/** A short value for a change line. */
export function short(value: unknown): string {
  if (value === undefined) return 'nothing'
  const text = isMarker(value) ? 'cut off' : preview(value)
  return text.length > 40 ? `${text.slice(0, 39)}…` : text
}

export interface Change {
  path: string
  before: string
  after: string
}

/** What differs between two argument values, by path (`[0].account.ref`, `amount`). */
export function diff(a: unknown, b: unknown, path = '', out: Change[] = []): Change[] {
  if (same(a, b)) return out
  if (isBranch(a) && isBranch(b) && Array.isArray(a) === Array.isArray(b)) {
    const list = Array.isArray(a)
    const keys = [...new Set([...Object.keys(a), ...Object.keys(b)])]
    for (const key of keys) {
      const ka = (a as Record<string, unknown>)[key]
      const kb = (b as Record<string, unknown>)[key]
      diff(ka, kb, path + (list ? `[${key}]` : `${path ? '.' : ''}${key}`), out)
    }
    return out
  }
  out.push({ path: path || 'arguments', before: short(a), after: short(b) })
  return out
}

/** Every change between two argument pairs, positional as `[0]...`, keyword by name. */
export function diffArgs(base: ArgPair, cur: ArgPair): Change[] {
  return [...diff(base[0], cur[0]), ...diff(base[1], cur[1])]
}

/** What a leaf is, for its input. */
export type LeafKind = 'string' | 'number' | 'bool' | 'none' | 'typed' | 'marker'

export function leafKind(value: unknown): LeafKind {
  if (isMarker(value)) return 'marker'
  if (value === null || value === undefined) return 'none'
  if (typeof value === 'boolean') return 'bool'
  if (typeof value === 'number') return 'number'
  if (isTypedValue(value)) return 'typed'
  return 'string'
}

/** The text an input shows for a leaf. */
export function inputText(value: unknown): string {
  const kind = leafKind(value)
  if (kind === 'none' || kind === 'marker') return ''
  if (kind === 'typed') return String((value as TypedValue).__value__)
  return String(value)
}

/**
 * The value an input's text stands for, given what the leaf was: a number stays a number (or is
 * not one: `invalid`), an empty None stays None, a filled marker becomes the text, a typed value
 * keeps its type.
 */
export function parseInput(kind: LeafKind, text: string, was: unknown): { value: unknown, invalid?: boolean } {
  const t = text.trim()
  if (kind === 'number') {
    if (/^-?\d+$/.test(t) || /^-?(\d+\.\d*|\.\d+|\d+(\.\d*)?e[+-]?\d+)$/i.test(t)) return { value: Number(t) }
    return { value: text, invalid: true }
  }
  if (kind === 'bool') return { value: text === 'True' }
  if (kind === 'none') return { value: text === '' ? null : text }
  if (kind === 'marker') return { value: text === '' ? was : text }
  if (kind === 'typed') return { value: { ...(was as TypedValue), __value__: text } }
  return { value: text }
}
