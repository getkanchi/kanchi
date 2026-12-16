import { isAxiosError } from 'axios'

/**
 * What went wrong with a request, in the terms a user can act on:
 * - unreachable: no answer from the backend (network down, backend stopped,
 *   or a proxy in front of it answering 502/503/504);
 * - rejected: the backend answered and refused the request (4xx);
 * - failed: the backend answered with an error of its own (5xx);
 * - unknown: anything else (a bug in the page, an unexpected answer).
 */
export type RequestErrorKind = 'unreachable' | 'rejected' | 'failed' | 'unknown'

export interface RequestErrorInfo {
  kind: RequestErrorKind
  /** HTTP status when the backend (or a proxy) answered. */
  status: number | null
  /** A sentence for the page. */
  summary: string
  /** The underlying message, for details. */
  detail: string
  at: Date
}

const PROXY_UNAVAILABLE = new Set([502, 503, 504])

function serverDetail(data: unknown): string | null {
  if (data && typeof data === 'object' && 'detail' in data) {
    const detail = (data as { detail: unknown }).detail
    if (typeof detail === 'string') return detail
  }
  return null
}

export function describeRequestError(err: unknown): RequestErrorInfo {
  const at = new Date()
  const detail = err instanceof Error ? err.message : String(err)

  if (isAxiosError(err)) {
    const status = err.response?.status ?? null
    if (status === null || PROXY_UNAVAILABLE.has(status)) {
      return { kind: 'unreachable', status, summary: 'The Kanchi backend is unreachable.', detail, at }
    }
    const reason = serverDetail(err.response?.data)
    if (status === 401) {
      return { kind: 'rejected', status, summary: 'The backend rejected the request: you are not signed in, or your session expired.', detail: reason ?? detail, at }
    }
    if (status === 403) {
      return { kind: 'rejected', status, summary: 'The backend rejected the request: your account may not do this.', detail: reason ?? detail, at }
    }
    if (status === 404) {
      return { kind: 'rejected', status, summary: 'The backend does not know this item (HTTP 404).', detail: reason ?? detail, at }
    }
    if (status >= 400 && status < 500) {
      return { kind: 'rejected', status, summary: `The backend rejected the request (HTTP ${status}).`, detail: reason ?? detail, at }
    }
    return { kind: 'failed', status, summary: `The backend failed to answer (HTTP ${status}).`, detail: reason ?? detail, at }
  }

  if (err instanceof TypeError && /fetch|network/i.test(err.message)) {
    return { kind: 'unreachable', status: null, summary: 'The Kanchi backend is unreachable.', detail, at }
  }

  return { kind: 'unknown', status: null, summary: 'Something went wrong in the page.', detail, at }
}

/** True for a failed GET through the API client: the page renders those where the data would be. */
export function isReadRequestError(err: unknown): boolean {
  return isAxiosError(err) && (err.config?.method ?? 'get').toLowerCase() === 'get'
}
