/**
 * The sign-in page's words. They read GET /api/auth/config: the OAuth providers this Kanchi
 * offers and ALLOWED_EMAIL_PATTERNS, the fnmatch patterns a provider's verified email must
 * match (the backend's `security/auth.py`). The patterns do not apply to username and password.
 */

/** "Google", "GitHub or Google", "A, B or C". */
export function orWords(items: string[]): string {
  if (items.length <= 1) return items[0] ?? ''
  return `${items.slice(0, -1).join(', ')} or ${items[items.length - 1]}`
}

/**
 * "a", "a and b", "a, b and c". Every one is named: someone at the third domain needs to read it
 * to know they may sign in, so no "and 1 more" here.
 */
function andWords(items: string[]): string {
  if (items.length <= 1) return items[0] ?? ''
  return `${items.slice(0, -1).join(', ')} and ${items[items.length - 1]}`
}

/** "*@example.com" is an address at example.com; anything else is a pattern to show as it is. */
const DOMAIN_PATTERN = /^\*@([^*?[\]]+)$/

/**
 * Which accounts may sign in, under the provider buttons, or null when any verified account may
 * (no patterns). "Use a Google account with an address at example.com." when every pattern is a
 * whole domain; otherwise the patterns themselves.
 */
export function accountWords(providers: string[], patterns: string[]): string | null {
  const kept = patterns.map(pattern => pattern.trim()).filter(Boolean)
  if (!providers.length || !kept.length) return null
  const account = `${orWords(providers)} account`
  const domains = kept.map(pattern => DOMAIN_PATTERN.exec(pattern)?.[1])
  if (domains.every(Boolean)) {
    return `Use a ${account} with an address at ${andWords(domains as string[])}.`
  }
  return `Use a ${account} whose address matches ${andWords(kept)}.`
}
