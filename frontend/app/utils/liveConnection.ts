/**
 * The browser's WebSocket to Kanchi, as a small unit with no Vue or Pinia in
 * it, so the reconnect rules can be tested against a fake socket.
 *
 * - Retries without limit, with capped, jittered exponential backoff.
 * - Only the current socket's events count: a late close or message from a
 *   socket that was replaced is ignored, so there is never a second live
 *   socket delivering every event twice.
 * - `nudge()` reconnects at once (the browser came back online, the tab became
 *   visible) instead of waiting out the backoff.
 * - `onConnected` runs after every successful (re)connect; the protocol on
 *   top (liveSession.ts) says hello there and refetches what is shown.
 * - Liveness: while open, a socket that has received nothing for
 *   `staleAfterMs` is closed and replaced. By default the client pings every
 *   `heartbeatMs` (version 1 has no server heartbeat); `setLiveness()` changes
 *   both for the current socket (version 2: no pings, twice the server's
 *   heartbeat interval).
 * - Close code 1013 (too many connections) backs off longer; 4401 refreshes
 *   the token first (below).
 * - Authentication: the socket opens without a token in the URL; when auth is
 *   required the first message is {"type": "auth", "token": ...} and the
 *   connection counts as open once the server answers {"type": "auth_ok"}. A
 *   close with code 4401 means the token was refused. An older backend only
 *   reads the token from the URL; when a token-less attempt ends before
 *   auth_ok without 4401, the next attempt uses the URL form, and the session
 *   keeps the URL form only if that attempt succeeds.
 */

export interface SocketLike {
  readyState: number
  onopen: ((event: unknown) => void) | null
  onclose: ((event: { code: number, reason?: string }) => void) | null
  onmessage: ((event: { data: unknown }) => void) | null
  onerror: ((event: unknown) => void) | null
  send: (data: string) => void
  close: (code?: number, reason?: string) => void
}

export type ConnectionStatus
  /** Not started, or stopped with disconnect(). */
  = | 'idle'
  /** Opening the socket (first attempt or a retry). */
    | 'connecting'
  /** Socket open, waiting for auth_ok. */
    | 'authenticating'
  /** Receiving events. */
    | 'open'
  /** The last attempt failed or the socket dropped; a retry is scheduled. */
    | 'waiting'
  /** The server refused the token (4401); a retry is scheduled after onUnauthorized. */
    | 'unauthorized'

export interface LiveConnectionOptions {
  /** WebSocket URL without a token. */
  url: () => string
  /** True when the server requires authentication. */
  authRequired: () => boolean
  /** The current access token, or null when there is none. */
  token: () => string | null
  createSocket: (url: string) => SocketLike
  onMessage: (message: unknown) => void
  onStatus?: (status: ConnectionStatus) => void
  /** After every successful connect; `reconnect` is false for the first one. */
  onConnected?: (info: { reconnect: boolean }) => void
  /** The server refused the token (close code 4401). Refresh it here. */
  onUnauthorized?: () => void | Promise<void>
  baseDelayMs?: number
  maxDelayMs?: number
  /** Give up on an authenticating socket that has not answered after this long. */
  authTimeoutMs?: number
  /** Send a ping this often while open (until setLiveness changes it). */
  heartbeatMs?: number
  /** Close the socket when nothing has arrived for this long while open. */
  staleAfterMs?: number
  random?: () => number
}

const OPEN = 1
export const UNAUTHORIZED_CLOSE_CODE = 4401
export const TOO_MANY_CONNECTIONS_CLOSE_CODE = 1013
/** After a 1013, the next retry waits as if this many attempts had failed (about 8 to 16 s). */
const BUSY_SERVER_ATTEMPT = 4

export interface Liveness {
  /** Ping this often; null sends no pings. */
  pingMs: number | null
  /** Close the socket when nothing has arrived for this long. */
  staleAfterMs: number
}

/** Pings and the stale limit when the server sends no heartbeat (protocol version 1). */
const DEFAULT_PING_MS = 25_000
const DEFAULT_STALE_AFTER_MS = 70_000
export const DEFAULT_LIVENESS: Liveness = { pingMs: DEFAULT_PING_MS, staleAfterMs: DEFAULT_STALE_AFTER_MS }

export class LiveConnection {
  private readonly options: Required<Omit<LiveConnectionOptions, 'onStatus' | 'onConnected' | 'onUnauthorized'>>
    & Pick<LiveConnectionOptions, 'onStatus' | 'onConnected' | 'onUnauthorized'>

  private socket: SocketLike | null = null
  private retryTimer: ReturnType<typeof setTimeout> | null = null
  private authTimer: ReturnType<typeof setTimeout> | null = null
  private heartbeatTimer: ReturnType<typeof setInterval> | null = null
  private pingTimer: ReturnType<typeof setInterval> | null = null
  private attempt = 0
  private started = false
  private hasConnected = false
  private lastMessageAt = 0
  private liveness: Liveness = { pingMs: null, staleAfterMs: 0 }
  /** Use the URL token for this attempt (fallback for an older backend). */
  private legacyAttempt = false
  /** The URL token worked: keep using it for this session. */
  private legacyConfirmed = false
  private currentStatus: ConnectionStatus = 'idle'

  constructor(options: LiveConnectionOptions) {
    this.options = {
      baseDelayMs: 1_000,
      maxDelayMs: 30_000,
      authTimeoutMs: 10_000,
      heartbeatMs: DEFAULT_PING_MS,
      staleAfterMs: DEFAULT_STALE_AFTER_MS,
      random: Math.random,
      ...options,
    }
  }

  get status(): ConnectionStatus {
    return this.currentStatus
  }

  /** Delay before retry number `attempt` (0-based): exponential, capped, with jitter in [50%, 100%]. */
  delayFor(attempt: number): number {
    const { baseDelayMs, maxDelayMs, random } = this.options
    const ceiling = Math.min(maxDelayMs, baseDelayMs * 2 ** Math.min(attempt, 30))
    return Math.round(ceiling * (0.5 + random() * 0.5))
  }

  /** Start connecting; does nothing if already started. */
  start() {
    if (this.started) return
    this.started = true
    this.open()
  }

  /** Close the socket for good: no handlers stay attached and no retry is pending. */
  stop() {
    this.started = false
    this.clearTimers()
    this.dropSocket()
    this.attempt = 0
    this.setStatus('idle')
  }

  /** Drop the current socket and connect again now (for example after a token change). */
  restart() {
    this.stop()
    this.start()
  }

  /** Connect now if not connected, skipping the backoff (browser online, tab visible). */
  nudge() {
    if (!this.started) return
    if (this.currentStatus === 'open' || this.currentStatus === 'connecting' || this.currentStatus === 'authenticating') {
      return
    }
    this.clearRetry()
    this.attempt = 0
    this.open()
  }

  /** Change how the current socket's liveness is checked; a new socket starts with the defaults. */
  setLiveness(liveness: Liveness) {
    this.liveness = { ...liveness }
    if (this.currentStatus === 'open') this.startHeartbeat()
  }

  /** Close the current socket now and reconnect after the usual backoff. */
  drop(code = 4000, reason = 'dropped') {
    if (this.socket && this.currentStatus === 'open') this.socket.close(code, reason)
  }

  send(message: unknown): boolean {
    if (!this.socket || this.currentStatus !== 'open' || this.socket.readyState !== OPEN) return false
    this.socket.send(JSON.stringify(message))
    return true
  }

  private open() {
    this.clearRetry()
    this.dropSocket()
    this.setStatus('connecting')

    const authRequired = this.options.authRequired()
    const token = authRequired ? this.options.token() : null
    const useUrlToken = authRequired && Boolean(token) && (this.legacyConfirmed || this.legacyAttempt)
    let url = this.options.url()
    if (useUrlToken && token) {
      url = `${url}${url.includes('?') ? '&' : '?'}token=${encodeURIComponent(token)}`
    }
    const expectAuthOk = authRequired && !useUrlToken

    let socket: SocketLike
    try {
      socket = this.options.createSocket(url)
    } catch {
      this.scheduleRetry()
      return
    }
    this.socket = socket

    socket.onopen = () => {
      if (socket !== this.socket) return
      this.lastMessageAt = Date.now()
      if (expectAuthOk) {
        this.setStatus('authenticating')
        socket.send(JSON.stringify({ type: 'auth', token }))
        this.authTimer = setTimeout(() => {
          if (socket === this.socket && this.currentStatus === 'authenticating') socket.close(4000, 'auth timeout')
        }, this.options.authTimeoutMs)
        return
      }
      if (useUrlToken) this.legacyConfirmed = true
      this.markOpen()
    }

    socket.onmessage = (event) => {
      if (socket !== this.socket) return
      this.lastMessageAt = Date.now()
      let message: unknown
      try {
        message = typeof event.data === 'string' ? JSON.parse(event.data) : event.data
      } catch {
        return
      }
      if (this.currentStatus === 'authenticating') {
        if (isType(message, 'auth_ok')) {
          this.markOpen()
        }
        // Nothing else counts until the server has accepted the token.
        return
      }
      this.options.onMessage(message)
    }

    socket.onerror = () => {
      // A close event always follows; it decides what happens next.
    }

    socket.onclose = (event) => {
      if (socket !== this.socket) return
      const wasAuthenticating = this.currentStatus === 'authenticating' || (expectAuthOk && this.currentStatus === 'connecting')
      this.detach(socket)
      this.socket = null
      this.clearTimers()
      if (!this.started) return

      if (event.code === UNAUTHORIZED_CLOSE_CODE) {
        this.legacyAttempt = false
        this.setStatus('unauthorized')
        void Promise.resolve(this.options.onUnauthorized?.()).catch(() => {}).finally(() => {
          if (this.started && this.currentStatus === 'unauthorized') this.scheduleRetry()
        })
        return
      }

      if (event.code === TOO_MANY_CONNECTIONS_CLOSE_CODE) {
        this.attempt = Math.max(this.attempt, BUSY_SERVER_ATTEMPT)
      }
      if (wasAuthenticating && !this.legacyConfirmed) {
        // Possibly an older backend that wants the token in the URL: try that once.
        this.legacyAttempt = true
      } else if (useUrlToken && !this.legacyConfirmed) {
        // The URL form did not work either; go back to the new protocol.
        this.legacyAttempt = false
      }
      this.scheduleRetry()
    }
  }

  private markOpen() {
    this.clearAuthTimer()
    this.attempt = 0
    this.legacyAttempt = false
    this.liveness = { pingMs: this.options.heartbeatMs, staleAfterMs: this.options.staleAfterMs }
    this.setStatus('open')
    this.startHeartbeat()
    const reconnect = this.hasConnected
    this.hasConnected = true
    this.options.onConnected?.({ reconnect })
  }

  private startHeartbeat() {
    this.stopHeartbeat()
    const { pingMs, staleAfterMs } = this.liveness
    if (pingMs !== null) {
      this.pingTimer = setInterval(() => this.send({ type: 'ping' }), pingMs)
    }
    // Check often enough to notice a stale socket within a quarter of the limit.
    this.heartbeatTimer = setInterval(() => {
      const socket = this.socket
      if (!socket || this.currentStatus !== 'open') return
      if (Date.now() - this.lastMessageAt >= staleAfterMs) {
        // Half-open socket (laptop sleep, proxy drop) or a silent server: reconnect.
        socket.close(4000, 'stale')
      }
    }, Math.max(250, staleAfterMs / 4))
  }

  private scheduleRetry() {
    this.clearRetry()
    if (!this.started) return
    if (this.currentStatus !== 'unauthorized') this.setStatus('waiting')
    const delay = this.delayFor(this.attempt)
    this.attempt++
    this.retryTimer = setTimeout(() => {
      this.retryTimer = null
      if (this.started) this.open()
    }, delay)
  }

  private dropSocket() {
    const socket = this.socket
    if (!socket) return
    this.socket = null
    this.detach(socket)
    try {
      socket.close(1000, 'replaced')
    } catch {
      // already closed
    }
  }

  private detach(socket: SocketLike) {
    socket.onopen = null
    socket.onclose = null
    socket.onmessage = null
    socket.onerror = null
  }

  private clearRetry() {
    if (this.retryTimer !== null) {
      clearTimeout(this.retryTimer)
      this.retryTimer = null
    }
  }

  private clearAuthTimer() {
    if (this.authTimer !== null) {
      clearTimeout(this.authTimer)
      this.authTimer = null
    }
  }

  private stopHeartbeat() {
    if (this.heartbeatTimer !== null) {
      clearInterval(this.heartbeatTimer)
      this.heartbeatTimer = null
    }
    if (this.pingTimer !== null) {
      clearInterval(this.pingTimer)
      this.pingTimer = null
    }
  }

  private clearTimers() {
    this.clearRetry()
    this.clearAuthTimer()
    this.stopHeartbeat()
  }

  private setStatus(status: ConnectionStatus) {
    if (this.currentStatus === status) return
    this.currentStatus = status
    this.options.onStatus?.(status)
  }
}

function isType(message: unknown, type: string): boolean {
  return typeof message === 'object' && message !== null && (message as { type?: unknown }).type === type
}
