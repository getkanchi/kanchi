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
