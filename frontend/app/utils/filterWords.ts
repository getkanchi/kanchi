/**
 * How the filter field writes a filter on a token: "Task charge_subscription", "Worker ≠ w-2",
 * "Queue contains bulk". "is" (and "is one of") is not written: a key beside a value already
 * says it. A task name is shortened to its last part where it is matched whole; the whole
 * filter, in words, is the token's title.
 */
import type { ParsedFilter } from '~/composables/useFilterParser'

const KEYS: Record<string, string> = { state: 'State', worker: 'Worker', task: 'Task', queue: 'Queue', id: 'ID' }
const OPERATORS: Record<string, { short: string, words: string }> = {
  is: { short: '', words: 'is' },
  in: { short: '', words: 'is one of' },
  not: { short: '≠', words: 'is not' },
  not_in: { short: '≠', words: 'is none of' },
  contains: { short: 'contains', words: 'contains' },
  starts: { short: 'starts with', words: 'starts with' },
}

function stateWord(value: string): string {
  return value.charAt(0).toUpperCase() + value.slice(1).toLowerCase()
}

function shortValue(filter: ParsedFilter, value: string): string {
  if (filter.field === 'state') return stateWord(value)
  const whole = ['is', 'in', 'not', 'not_in'].includes(filter.operator)
  if (filter.field === 'task' && whole) return value.slice(value.lastIndexOf('.') + 1) || value
  if (filter.field === 'id' && whole && value.length > 8) return `${value.slice(0, 8)}…`
  return value
}

export interface FilterWords {
  key: string
  /** Empty for "is" and "is one of". */
  operator: string
  value: string
  /** "Task is billing.tasks.charge_subscription". */
  full: string
  /** The values as they are: "billing.tasks.charge_subscription". */
  fullValue: string
}

export function describeFilter(filter: ParsedFilter): FilterWords {
  const key = KEYS[filter.field] ?? filter.field
  const operator = OPERATORS[filter.operator] ?? { short: filter.operator, words: filter.operator }
  const fullValue = filter.field === 'state' ? filter.values.map(stateWord).join(', ') : filter.values.join(', ')
  return {
    key,
    operator: operator.short,
    value: filter.values.map(value => shortValue(filter, value)).join(', '),
    full: `${key} ${operator.words} ${fullValue}`,
    fullValue,
  }
}

/** One key per filter, the same for equal filters however their values are ordered. */
export function filterKey(filter: ParsedFilter): string {
  return `${filter.field}|${filter.operator}|${[...filter.values].map(v => (filter.field === 'state' ? v.toUpperCase() : v)).sort().join(',')}`
}
