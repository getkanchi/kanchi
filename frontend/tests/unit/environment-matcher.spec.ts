import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { describe, expect, it } from 'vitest'
import { matchesEnvironment } from '~/composables/useEnvironmentMatcher'

interface MatchCase {
  name: string
  target: { hostname?: string | null, queue?: string | null, routing_key?: string | null }
  environment: { queue_patterns?: string[] | null, worker_patterns?: string[] | null } | null
  expected: boolean
}

// The table the server's matcher (agent/ws_protocol.py) is tested against; its
// expected values came from this file's earlier RegExp version.
// Vitest runs from frontend/.
const CASES: MatchCase[] = JSON.parse(readFileSync(
  resolve(process.cwd(), '../agent/tests/unit/fixtures/environment_match_cases.json'),
  'utf8',
))

describe('matchesEnvironment', () => {
  it.each(CASES.map(c => [c.name, c] as const))('%s', (_name, c) => {
    expect(matchesEnvironment(c.target, c.environment)).toBe(c.expected)
  })

  it('answers a pattern that made the old RegExp backtrack for minutes at once', () => {
    const started = performance.now()
    expect(matchesEnvironment({ routing_key: 'a'.repeat(200) }, { queue_patterns: ['*a'.repeat(60) + 'b'] })).toBe(false)
    expect(performance.now() - started).toBeLessThan(200)
  })

  it('does not let a wildcard cross a line break, as the RegExp did not', () => {
    expect(matchesEnvironment({ routing_key: 'a\nb' }, { queue_patterns: ['a*b'] })).toBe(false)
    expect(matchesEnvironment({ routing_key: 'a\nb' }, { queue_patterns: ['a?b'] })).toBe(false)
    expect(matchesEnvironment({ routing_key: 'a\nb' }, { queue_patterns: ['a\nb'] })).toBe(true)
  })

  it('ignores case the way the RegExp i flag does', () => {
    expect(matchesEnvironment({ hostname: 'CELERY@Prod-1' }, { worker_patterns: ['celery@prod-?'] })).toBe(true)
    // ſ upper-cases to ASCII S, which the i flag (without u) does not treat as equal to s.
    expect(matchesEnvironment({ hostname: 'ſ' }, { worker_patterns: ['s'] })).toBe(false)
  })
})
