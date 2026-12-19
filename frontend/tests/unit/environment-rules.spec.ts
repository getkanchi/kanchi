import { describe, expect, it } from 'vitest'
import { combineWords, emptyMatchWords, matchWords, namesMatched, patternsLine, splitPatterns } from '~/utils/environmentRules'

const queues = ['billing', 'media', 'search', 'staging-media']
const workers = ['media-worker-6f4d8b-x7q2m@pod', 'sync-worker-58d7c4-r4n8d@pod']

describe('namesMatched', () => {
  it('uses the rule every page filters by: * any run, ? one character, case ignored', () => {
    expect(namesMatched(['MEDIA'], queues)).toEqual(['media'])
    expect(namesMatched(['*media'], queues)).toEqual(['media', 'staging-media'])
    expect(namesMatched(['s?arch'], queues)).toEqual(['search'])
    expect(namesMatched([], queues)).toEqual([])
  })
})

describe('matchWords', () => {
  it('says nothing while the field is empty', () => {
    expect(matchWords('queue', [], queues)).toBeNull()
  })

  it('names what matches, out of what Kanchi has seen', () => {
    expect(matchWords('queue', ['media', 'search'], queues)).toBe('Matches media and search: 2 of the 4 queues Kanchi has seen.')
    expect(matchWords('queue', ['*'], queues)).toBe('Matches all 4 queues Kanchi has seen.')
    expect(matchWords('worker', ['sync-*'], workers)).toBe('Matches sync-worker-58d7c4-r4n8d@pod: 1 of the 2 workers Kanchi has seen.')
    expect(matchWords('queue', ['*i*'], queues)).toBe('Matches billing, media and 1 more: 3 of the 4 queues Kanchi has seen.')
  })

  it('says when nothing matches, and when there is nothing to match against', () => {
    expect(matchWords('worker', ['prod-*'], workers)).toBe('Matches none of the 2 workers Kanchi has seen.')
    expect(matchWords('queue', ['prod-*'], ['default'])).toBe('Matches no queue: the only one Kanchi has seen is default.')
    expect(matchWords('queue', ['default'], ['default'])).toBe('Matches default, the only queue Kanchi has seen.')
    expect(matchWords('queue', ['prod-*'], [])).toBe('Kanchi has not seen a queue yet, so it cannot tell what this matches.')
  })
})

describe('combineWords', () => {
  it('says what the two kinds of pattern do together', () => {
    expect(combineWords([], [])).toBe('With no patterns it shows everything.')
    expect(combineWords(['a'], [])).toBe('A task shows when its queue matches.')
    expect(combineWords([], ['a'])).toBe('A task shows when its worker matches.')
    expect(combineWords(['a'], ['b'])).toBe('A task shows when its queue or its worker matches.')
  })
})

describe('splitPatterns', () => {
  it('splits a typed or pasted list and drops blanks and repeats', () => {
    expect(splitPatterns('prod-*, staging-*')).toEqual(['prod-*', 'staging-*'])
    expect(splitPatterns('a\nb  c,,a')).toEqual(['a', 'b', 'c'])
    expect(splitPatterns('a, b', ['a'])).toEqual(['b'])
    expect(splitPatterns('   ')).toEqual([])
  })
})

describe('emptyMatchWords', () => {
  it('speaks only when an environment with patterns matches nothing Kanchi has seen', () => {
    expect(emptyMatchWords({ queue_patterns: ['prod-*'], worker_patterns: [] }, queues, workers)).toBe('No queue or worker Kanchi has seen matches it, so it shows nothing yet.')
    expect(emptyMatchWords({ queue_patterns: ['prod-*'], worker_patterns: ['sync-*'] }, queues, workers)).toBeNull()
    expect(emptyMatchWords({ queue_patterns: [], worker_patterns: [] }, queues, workers)).toBeNull()
    expect(emptyMatchWords({ queue_patterns: ['prod-*'] }, [], [])).toBeNull()
  })
})

describe('patternsLine', () => {
  it('writes both kinds on one line', () => {
    expect(patternsLine({ queue_patterns: ['media', 'search'], worker_patterns: ['sync-*'] })).toBe('Queues media, search · Workers sync-*')
    expect(patternsLine({ queue_patterns: [], worker_patterns: [] })).toBe('Every queue and worker')
  })
})
