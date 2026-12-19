/**
 * Does a task or worker event belong to an environment? The server filters a
 * version 2 stream itself (agent/ws_protocol.py, ported from this file); the
 * browser only needs this on a version 1 connection, or when the server
 * refused the environment.
 *
 * The rule (docs/websocket-protocol.md, "Environment filtering"): a pattern is
 * trimmed and matched against the whole trimmed value, ignoring case; `*`
 * matches any run of characters and `?` exactly one, neither across a line
 * break; every other character matches itself. The queue value is
 * `routing_key`, else `queue`; the worker value is `hostname`. With queue and
 * worker patterns, either may match.
 *
 * It used to compile each pattern into a RegExp (`.*` for `*`, case-insensitive
 * without the `u` flag). That backtracks exponentially on a pattern like
 * `*a*a*a…b`, so a hostile pattern could hang the tab. This version gives the
 * same answers (agent/tests/unit/fixtures/environment_match_cases.json is the
 * shared table) in time linear in the value for each pattern: it compares
 * UTF-16 code units after the RegExp `i` flag's Canonicalize step and runs the
 * pattern as a set of states instead of backtracking. It has no imports, so
 * the backend's parity test can run it under Node.
 */

export interface EnvironmentPatterns {
  queue_patterns?: string[] | null
  worker_patterns?: string[] | null
}

interface EnvironmentMatchTarget {
  hostname?: string | null
  routing_key?: string | null
  queue?: string | null
}

const STAR = -1
const ANY = -2

function isLineTerminator(unit: number) {
  return unit === 0x0A || unit === 0x0D || unit === 0x2028 || unit === 0x2029
}

/** Canonicalize() of a RegExp with the `i` flag and without `u` (ECMA-262 22.2.2.7.3). */
function canonicalize(unit: number): number {
  if (unit < 128) return unit >= 97 && unit <= 122 ? unit - 32 : unit
  const upper = String.fromCharCode(unit).toUpperCase()
  if (upper.length !== 1) return unit
  const upperUnit = upper.charCodeAt(0)
  return upperUnit < 128 ? unit : upperUnit
}

function units(value: string): number[] {
  const result = new Array<number>(value.length)
  for (let i = 0; i < value.length; i++) result[i] = canonicalize(value.charCodeAt(i))
  return result
}

/** A pattern as tokens: STAR, ANY, or a canonical code unit. Runs of `*` collapse into one. */
function compile(pattern: string): number[] {
  const tokens: number[] = []
  for (const unit of units(pattern.trim())) {
    if (unit === 0x2A) {
      if (tokens[tokens.length - 1] !== STAR) tokens.push(STAR)
    } else if (unit === 0x3F) {
      tokens.push(ANY)
    } else {
      tokens.push(unit)
    }
  }
  return tokens
}

/** Anchored match of `tokens` against `value`, simulating every position at once. */
function matchTokens(tokens: number[], value: number[]): boolean {
  const size = tokens.length + 1
  let current = new Uint8Array(size)
  let next = new Uint8Array(size)

  // A STAR may match nothing, so reaching it also reaches the token after it.
  const close = (states: Uint8Array) => {
    for (let p = 0; p < tokens.length; p++) {
      if (states[p] && tokens[p] === STAR) states[p + 1] = 1
    }
  }

  current[0] = 1
  close(current)
  for (const unit of value) {
    next.fill(0)
    let alive = false
    const terminator = isLineTerminator(unit)
    for (let p = 0; p < tokens.length; p++) {
      if (!current[p]) continue
      const token = tokens[p]
      if (token === STAR) {
        if (!terminator) {
          next[p] = 1
          alive = true
        }
      } else if (token === ANY ? !terminator : token === unit) {
        next[p + 1] = 1
        alive = true
      }
    }
    if (!alive) return false
    close(next)
    const swap = current
    current = next
    next = swap
  }
  return current[tokens.length] === 1
}

const compiled = new Map<string, number[]>()
const MAX_CACHED_PATTERNS = 1000

function tokensFor(pattern: string): number[] {
  let tokens = compiled.get(pattern)
  if (!tokens) {
    tokens = compile(pattern)
    if (compiled.size >= MAX_CACHED_PATTERNS) compiled.clear()
    compiled.set(pattern, tokens)
  }
  return tokens
}

/** Does one value match any of the patterns? False for an empty value or no patterns. */
export function matchesAnyPattern(value: string | null, patterns: string[] | null | undefined): boolean {
  if (!value || !patterns?.length) return false
  const normalized = value.trim()
  if (!normalized) return false
  const valueUnits = units(normalized)
  return patterns.some(pattern => matchTokens(tokensFor(pattern), valueUnits))
}

export function matchesEnvironment(target: EnvironmentMatchTarget, environment: EnvironmentPatterns | null): boolean {
  if (!environment) return true

  const hasQueuePatterns = Boolean(environment.queue_patterns?.length)
  const hasWorkerPatterns = Boolean(environment.worker_patterns?.length)
  if (!hasQueuePatterns && !hasWorkerPatterns) return true

  const queueMatches = hasQueuePatterns
    && matchesAnyPattern(target.routing_key ?? target.queue ?? null, environment.queue_patterns)
  const workerMatches = hasWorkerPatterns
    && matchesAnyPattern(target.hostname ?? null, environment.worker_patterns)
  return queueMatches || workerMatches
}

export const useEnvironmentMatcher = () => ({ matchesEnvironment })
