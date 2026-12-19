/**
 * What an environment's patterns match, in words, for the environment editor in Settings. The
 * names are the queues and workers Kanchi has seen (the queue list and the worker list); the
 * rule is the one every page filters by (useEnvironmentMatcher: `*` any run of characters, `?`
 * one, case ignored). A task belongs to an environment when its queue matches a queue pattern or
 * its worker matches a worker pattern; with no patterns at all the environment shows everything.
 */
import { matchesAnyPattern } from '~/composables/useEnvironmentMatcher'
import { namesWords } from '~/utils/workflowRules'

export type PatternKind = 'queue' | 'worker'

/** The names one kind of pattern matches, out of all the names Kanchi has seen. */
export function namesMatched(patterns: string[], names: string[]): string[] {
  if (!patterns.length) return []
  return names.filter(name => matchesAnyPattern(name, patterns))
}

const plural = (kind: PatternKind, count: number) => `${kind}${count === 1 ? '' : 's'}`

/**
 * The line under a pattern field: "Matches media and search: 2 of the 7 queues Kanchi has seen.",
 * "Matches none of the 3 workers Kanchi has seen.", or null while the field is empty.
 */
export function matchWords(kind: PatternKind, patterns: string[], names: string[]): string | null {
  if (!patterns.length) return null
  if (!names.length) return `Kanchi has not seen a ${kind} yet, so it cannot tell what this matches.`
  const matched = namesMatched(patterns, names)
  if (!matched.length) {
    return names.length === 1
      ? `Matches no ${kind}: the only one Kanchi has seen is ${names[0]}.`
      : `Matches none of the ${names.length} ${plural(kind, names.length)} Kanchi has seen.`
  }
  if (matched.length === names.length) {
    return names.length === 1
      ? `Matches ${names[0]}, the only ${kind} Kanchi has seen.`
      : `Matches all ${names.length} ${plural(kind, names.length)} Kanchi has seen.`
  }
  return `Matches ${namesWords(matched)}: ${matched.length} of the ${names.length} ${plural(kind, names.length)} Kanchi has seen.`
}

/** The editor's closing line: what the two kinds of pattern do together. */
export function combineWords(queuePatterns: string[], workerPatterns: string[]): string {
  if (!queuePatterns.length && !workerPatterns.length) return 'With no patterns it shows everything.'
  if (queuePatterns.length && workerPatterns.length) return 'A task shows when its queue or its worker matches.'
  return queuePatterns.length ? 'A task shows when its queue matches.' : 'A task shows when its worker matches.'
}

/**
 * The patterns typed or pasted into a field, split on commas, spaces and line breaks, without
 * blanks or ones already there. "prod-*, staging-*" adds two.
 */
export function splitPatterns(text: string, existing: string[] = []): string[] {
  const seen = new Set(existing)
  const added: string[] = []
  for (const part of text.split(/[\s,]+/)) {
    const pattern = part.trim()
    if (!pattern || seen.has(pattern)) continue
    seen.add(pattern)
    added.push(pattern)
  }
  return added
}

/**
 * A row's note in the environment list, only when it says something a person should check: the
 * environment has patterns and nothing Kanchi has seen matches them, so choosing it shows an
 * empty Kanchi. Null otherwise, and while Kanchi has seen neither queues nor workers.
 */
export function emptyMatchWords(
  environment: { queue_patterns?: string[] | null, worker_patterns?: string[] | null },
  queues: string[],
  workers: string[],
): string | null {
  const queuePatterns = environment.queue_patterns ?? []
  const workerPatterns = environment.worker_patterns ?? []
  if (!queuePatterns.length && !workerPatterns.length) return null
  if (!queues.length && !workers.length) return null
  if (namesMatched(queuePatterns, queues).length || namesMatched(workerPatterns, workers).length) return null
  return 'No queue or worker Kanchi has seen matches it, so it shows nothing yet.'
}

/** A row's patterns as one line: "Queues media-*, search · Workers *@pod-a", or "Everything". */
export function patternsLine(environment: { queue_patterns?: string[] | null, worker_patterns?: string[] | null }): string {
  const parts: string[] = []
  if (environment.queue_patterns?.length) parts.push(`Queues ${environment.queue_patterns.join(', ')}`)
  if (environment.worker_patterns?.length) parts.push(`Workers ${environment.worker_patterns.join(', ')}`)
  return parts.length ? parts.join(' · ') : 'Every queue and worker'
}
