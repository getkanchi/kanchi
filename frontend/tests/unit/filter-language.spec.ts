import { describe, expect, it } from 'vitest'
import type { TaskEventResponse } from '~/services/apiClient'

// One table drives the parser round trip and the live-event matcher, so the
// two halves of the filter language are checked against the same inputs.

const event = {
  task_id: '0b9d4f2e-7c1a-4e5b-9f3d-2a6c8e1b4d7f',
  task_name: 'billing.tasks.SendInvoice',
  hostname: 'celery@worker-1',
  routing_key: 'emails',
  event_type: 'task-failed',
  timestamp: '2026-11-28T10:00:00Z',
  args: ['inv-42'],
  kwargs: { retry: true },
} as TaskEventResponse

interface Case {
  input: string
  parsed: { field: string, operator: string, values: string[] }
  serialized: string
  matches: boolean
}

const cases: Case[] = [
  { input: 'state:FAILED', parsed: { field: 'state', operator: 'is', values: ['FAILED'] }, serialized: 'state:FAILED', matches: true },
  { input: 'state:is:failed', parsed: { field: 'state', operator: 'is', values: ['failed'] }, serialized: 'state:failed', matches: true },
  { input: 'STATE:NOT:SUCCESS', parsed: { field: 'state', operator: 'not', values: ['SUCCESS'] }, serialized: 'state:not:SUCCESS', matches: true },
  { input: 'state:in:SUCCESS, FAILED', parsed: { field: 'state', operator: 'in', values: ['SUCCESS', 'FAILED'] }, serialized: 'state:in:SUCCESS,FAILED', matches: true },
  { input: 'state:not_in:FAILED,RETRY', parsed: { field: 'state', operator: 'not_in', values: ['FAILED', 'RETRY'] }, serialized: 'state:not_in:FAILED,RETRY', matches: false },
  { input: 'worker:celery@worker-1', parsed: { field: 'worker', operator: 'is', values: ['celery@worker-1'] }, serialized: 'worker:celery@worker-1', matches: true },
  { input: 'worker:contains:WORKER', parsed: { field: 'worker', operator: 'contains', values: ['WORKER'] }, serialized: 'worker:contains:WORKER', matches: true },
  { input: 'worker:starts:worker', parsed: { field: 'worker', operator: 'starts', values: ['worker'] }, serialized: 'worker:starts:worker', matches: false },
  { input: 'task:is:billing.tasks.SendInvoice', parsed: { field: 'task', operator: 'is', values: ['billing.tasks.SendInvoice'] }, serialized: 'task:billing.tasks.SendInvoice', matches: true },
  { input: 'task:not:billing.tasks.SendInvoice', parsed: { field: 'task', operator: 'not', values: ['billing.tasks.SendInvoice'] }, serialized: 'task:not:billing.tasks.SendInvoice', matches: false },
  { input: 'task:starts:billing.', parsed: { field: 'task', operator: 'starts', values: ['billing.'] }, serialized: 'task:starts:billing.', matches: true },
  { input: 'queue:in:default,emails', parsed: { field: 'queue', operator: 'in', values: ['default', 'emails'] }, serialized: 'queue:in:default,emails', matches: true },
  { input: 'queue:not_in:emails', parsed: { field: 'queue', operator: 'not_in', values: ['emails'] }, serialized: 'queue:not_in:emails', matches: false },
  { input: 'id:starts:0b9d4f2e', parsed: { field: 'id', operator: 'starts', values: ['0b9d4f2e'] }, serialized: 'id:starts:0b9d4f2e', matches: true },
  { input: 'id:contains:FFFF', parsed: { field: 'id', operator: 'contains', values: ['FFFF'] }, serialized: 'id:contains:FFFF', matches: false },
  // A value with a colon keeps its explicit operator so it parses back the same.
  { input: 'task:is:module:Task', parsed: { field: 'task', operator: 'is', values: ['module:Task'] }, serialized: 'task:is:module:Task', matches: false },
]

const invalid = [
  '',
  '   ',
  'state',
  'colour:is:red',
  'state:contains:FAIL',
  'state:is:EXPLODED',
  'worker:is:',
  'queue:in:a,,b',
  'task:matches:foo',
]

describe('filter language', () => {
  const { parseFilter, serializeFilter, filtersToQueryString, queryStringToFilters } = useFilterParser()
  const { matchesFilters, matchesFilter } = useEventMatcher()

  describe.each(cases)('$input', ({ input, parsed, serialized, matches }) => {
    it('parses', () => {
      expect(parseFilter(input)).toEqual({ ...parsed, raw: input })
    })

    it('serialises and parses back to the same filter', () => {
      const first = parseFilter(input)!
      expect(serializeFilter(first)).toBe(serialized)
      const second = parseFilter(serializeFilter(first))!
      expect({ ...second, raw: undefined }).toEqual({ ...first, raw: undefined })
    })

    it(`${matches ? 'matches' : 'does not match'} the sample event`, () => {
      expect(matchesFilter(event, parseFilter(input)!)).toBe(matches)
    })
  })

  it.each(invalid)('rejects %j', (input) => {
    expect(parseFilter(input)).toBeNull()
  })

  it('round-trips a whole query string and AND-s the filters', () => {
    const query = cases.map(c => c.input).join(';')
    const filters = queryStringToFilters(query)
    expect(filters).toHaveLength(cases.length)

    const again = queryStringToFilters(filtersToQueryString(filters))
    expect(again.map(f => [f.field, f.operator, f.values])).toEqual(filters.map(f => [f.field, f.operator, f.values]))

    const matching = cases.filter(c => c.matches).map(c => parseFilter(c.input)!)
    expect(matchesFilters(event, matching)).toBe(true)
    expect(matchesFilters(event, filters)).toBe(false)
  })

  it('drops invalid parts of a query string', () => {
    expect(queryStringToFilters('state:FAILED;colour:red;;worker:in:a,b').map(f => f.raw))
      .toEqual(['state:FAILED', 'worker:in:a,b'])
  })

  it('treats an orphaned event as ORPHANED whatever its event type', () => {
    const orphan = { ...event, event_type: 'task-started', is_orphan: true } as TaskEventResponse
    expect(matchesFilter(orphan, parseFilter('state:ORPHANED')!)).toBe(true)
    expect(matchesFilter(orphan, parseFilter('state:RUNNING')!)).toBe(false)
  })

  it('matches free-text search across name, id, host, type, args and kwargs', () => {
    expect(matchesFilters(event, [], 'sendinvoice')).toBe(true)
    expect(matchesFilters(event, [], 'inv-42')).toBe(true)
    expect(matchesFilters(event, [], '"retry":true')).toBe(true)
    expect(matchesFilters(event, [], 'nothing-like-this')).toBe(false)
  })

  it('applies the time range inclusively', () => {
    expect(matchesFilters(event, [], undefined, { start: '2026-11-28T10:00:00Z', end: '2026-11-28T10:00:00Z' })).toBe(true)
    expect(matchesFilters(event, [], undefined, { start: '2026-11-28T10:00:01Z' })).toBe(false)
    expect(matchesFilters(event, [], undefined, { end: '2026-11-28T09:59:59Z' })).toBe(false)
    expect(matchesFilters(event, [], undefined, { start: null, end: null })).toBe(true)
  })
})
