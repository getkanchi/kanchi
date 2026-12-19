/**
 * A Python traceback, read from the text Celery reports: the error, the frames of the app's own
 * code (innermost first, the one that raised with its line), and how many library frames sit
 * around them. The run page shows the app's frames and folds the library's (the design's
 * traceback, plans/run-page.md).
 */

export interface Frame {
  /** As Python printed it. */
  path: string
  /** Short enough to read: the app's last two path parts, a library's path after site-packages. */
  file: string
  line: number
  func: string
  code: string | null
  library: boolean
}

export interface Traceback {
  /** "GatewayTimeout", or null when the text has no exception line. */
  type: string | null
  message: string
  /** The app's frames, innermost (where it raised) first. */
  own: Frame[]
  /** Library frames, innermost first. */
  library: Frame[]
}

const FRAME = /^\s*File "(.+)", line (\d+), in (.+)$/
const LIBRARY = /(?:^|\/)(?:site-packages|dist-packages)\/|\/lib\/python\d[\d.]*\/(?!site-packages)|^<frozen /

export function isLibraryPath(path: string): boolean {
  return LIBRARY.test(path)
}

export function shortPath(path: string): string {
  const lib = path.match(/(?:site-packages|dist-packages)\/(.+)$/)
  if (lib) return lib[1]!
  const std = path.match(/\/lib\/python\d[\d.]*\/(.+)$/)
  if (std) return std[1]!
  const parts = path.split('/').filter(Boolean)
  return parts.slice(-2).join('/')
}

/** "GatewayTimeout('No answer')" → type and message; anything else is all message. */
export function splitException(text: string | null | undefined): { type: string | null, message: string } {
  const value = (text ?? '').trim()
  const call = value.match(/^([A-Za-z_][\w.]*)\(([\s\S]*)\)$/)
  if (call) {
    let message = call[2]!.trim()
    const quoted = message.match(/^(['"])([\s\S]*)\1,?$/)
    if (quoted) message = quoted[2]!
    return { type: call[1]!.split('.').pop()!, message }
  }
  // Python's last traceback line: "billing.gateway.GatewayTimeout: No answer", or the bare name.
  const colon = value.match(/^([A-Za-z_][\w.]*)(?::\s?([\s\S]*))?$/)
  if (colon && /^[A-Z]/.test(colon[1]!.split('.').pop()!)) return { type: colon[1]!.split('.').pop()!, message: colon[2] ?? '' }
  return { type: null, message: value }
}

export function parseTraceback(text: string | null | undefined, exception?: string | null): Traceback | null {
  if (!text || !text.includes('File "')) {
    if (!exception) return null
    return { ...splitException(exception), own: [], library: [] }
  }
  const lines = text.replace(/\r\n/g, '\n').split('\n')
  const frames: Frame[] = []
  let last = -1
  for (let i = 0; i < lines.length; i++) {
    const m = lines[i]!.match(FRAME)
    if (!m) continue
    const next = lines[i + 1]
    const code = next !== undefined && /^\s{4,}\S/.test(next) && !FRAME.test(next) ? next.replace(/^\s{4}/, '') : null
    frames.push({ path: m[1]!, file: shortPath(m[1]!), line: Number(m[2]), func: m[3]!.trim(), code: code?.trimEnd() ?? null, library: isLibraryPath(m[1]!) })
    last = code === null ? i : i + 1
  }
  // What follows the last frame is the exception (the last non-empty line that is not a caret line).
  const tail = lines.slice(last + 1).map(l => l.trimEnd()).filter(l => l && !/^\s*[\^~]+\s*$/.test(l))
  const errorLine = tail.length ? tail[tail.length - 1]!.trim() : (exception ?? '')
  const split = splitException(errorLine)
  const inner = [...frames].reverse()
  return {
    type: split.type ?? splitException(exception).type,
    message: split.type ? split.message : (exception ? splitException(exception).message : errorLine),
    own: inner.filter(f => !f.library),
    library: inner.filter(f => f.library),
  }
}
