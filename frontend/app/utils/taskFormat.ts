/** How the task list writes names, times and runtimes. */

/** "billing.tasks.charge_subscription" → { short: "charge_subscription", app: "billing" }. */
export function splitTaskName(name: string | null | undefined): { short: string, app: string } {
  const full = (name || '').trim()
  if (!full) return { short: 'Unknown task', app: '' }
  const parts = full.split('.')
  if (parts.length < 2) return { short: full, app: '' }
  return { short: parts[parts.length - 1]!, app: parts[0]! }
}

const pad = (n: number) => String(n).padStart(2, '0')
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

/** 13:21:41 today; "15 Dec" on another day; "15 Dec 2025" in another year. */
export function formatRowTime(timestamp: string | null | undefined, now = new Date()): string {
  if (!timestamp) return ''
  const t = new Date(timestamp)
  if (Number.isNaN(t.getTime())) return ''
  if (t.toDateString() === now.toDateString()) return `${pad(t.getHours())}:${pad(t.getMinutes())}:${pad(t.getSeconds())}`
  const day = `${t.getDate()} ${MONTHS[t.getMonth()]}`
  return t.getFullYear() === now.getFullYear() ? day : `${day} ${t.getFullYear()}`
}

/** "15 Dec". */
export function formatDay(t: Date): string {
  return `${t.getDate()} ${MONTHS[t.getMonth()]}`
}

/** 13:21 today, "15 Dec" on another day: a time where a column has room for five characters. */
export function formatShortDayOrTime(timestamp: string | null | undefined, now = new Date()): string {
  if (!timestamp) return ''
  const t = new Date(timestamp)
  if (Number.isNaN(t.getTime())) return ''
  return t.toDateString() === now.toDateString() ? `${pad(t.getHours())}:${pad(t.getMinutes())}` : formatDay(t)
}

/** 13:21 today, "15 Dec 13:21" on another day. */
export function formatShortTime(timestamp: string | null | undefined, now = new Date()): string {
  if (!timestamp) return ''
  const t = new Date(timestamp)
  if (Number.isNaN(t.getTime())) return ''
  const hm = `${pad(t.getHours())}:${pad(t.getMinutes())}`
  if (t.toDateString() === now.toDateString()) return hm
  return `${t.getDate()} ${MONTHS[t.getMonth()]} ${hm}`
}

/** "16 Dec 2026, 14:03:21": the whole instant, for the run page. */
export function formatFullTime(timestamp: string | null | undefined): string {
  if (!timestamp) return ''
  const t = new Date(timestamp)
  if (Number.isNaN(t.getTime())) return ''
  return `${t.getDate()} ${MONTHS[t.getMonth()]} ${t.getFullYear()}, ${pad(t.getHours())}:${pad(t.getMinutes())}:${pad(t.getSeconds())}`
}

/** "billing.tasks.capture" → { module: "billing.tasks", short: "capture" }. */
export function splitModule(name: string | null | undefined): { module: string, short: string } {
  const full = (name || '').trim()
  const cut = full.lastIndexOf('.')
  if (cut <= 0) return { module: '', short: full || 'Unknown task' }
  return { module: full.slice(0, cut), short: full.slice(cut + 1) }
}

/** The design's durations: "340 ms", "3.04 s", "2m 05s", "1h 04m"; empty when not known. */
export function formatRuntime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || Number.isNaN(seconds)) return ''
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`
  if (seconds < 60) return `${seconds.toFixed(2)} s`
  const whole = Math.round(seconds)
  if (whole < 3600) return `${Math.floor(whole / 60)}m ${pad(whole % 60)}s`
  const minutes = Math.round(seconds / 60)
  return `${Math.floor(minutes / 60)}h ${pad(minutes % 60)}m`
}

/**
 * An exception as the design writes it, "Type: message", from the repr Celery reports
 * (`GatewayTimeout('No answer after 10.0 s')`). The overview sends only the first characters,
 * so a repr may come cut, without its closing parenthesis; its message then ends in "…".
 * Anything else is shown as it came.
 */
export function exceptionText(raw: string | null | undefined): string {
  const text = (raw || '').trim()
  const m = /^([A-Za-z_][\w.]*)\(([\s\S]*)$/.exec(text)
  if (!m) return text
  const [, type, rest] = m as unknown as [string, string, string]
  const closed = rest.endsWith(')')
  const inner = (closed ? rest.slice(0, -1) : rest).trim()
  if (!inner) return closed ? type : text
  const unescape = (value: string) => value.replace(/\\(['"\\])/g, '$1')
  if (closed) {
    const quoted = /^(['"])([\s\S]*)\1,?$/.exec(inner)
    return `${type}: ${quoted ? unescape(quoted[2]!) : inner}`
  }
  const cut = /^(['"])([\s\S]+)$/.exec(inner)
  return cut ? `${type}: ${unescape(cut[2]!)}…` : text
}
