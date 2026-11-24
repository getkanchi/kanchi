/**
 * The client side of Kanchi's WebSocket protocol (docs/websocket-protocol.md,
 * "How a client should behave"), on top of one open connection at a time
 * from liveConnection.ts. No Vue or Pinia here, so it can be tested against a
 * fake socket.
 *
 * - On every (re)connect it says hello for version 2 with the active
 *   environment. An `error` answer, or no answer within `helloTimeoutMs` (a
 *   backend from before version 2 ignores the message), falls back to
 *   version 1 for that connection.
 * - Load, then follow: after hello_ok (or the fallback), after a `resync` and
 *   after an environment change it buffers incoming messages, calls `load()`
 *   (the REST fetches of whatever the page shows), then applies the buffer on
 *   top and goes on applying messages as they come. Re-applying a message the
 *   fetch already reflected is harmless: each one carries the latest state of
 *   its task, worker or action.
 * - Each frame's events are handed to `apply()` in one call, in order.
 * - Environment changes go to the server as `set_environment`; what arrives
 *   between sending it and `environment_set` belongs to the old environment
 *   and is dropped.
 * - Version 2 has a server heartbeat: no frame for twice its interval means
 *   the connection is dead (the transport closes it and reconnects). Version 1
 *   keeps the transport's own pings.
 * - It never sends set_mode, subscribe or get_stored.
 *
 * Version 1 has no server-side environment filter, and neither does a version
 * 2 connection whose environment the server refused; `apply()` is told to
 * filter locally then.
 */
import type { Liveness } from './liveConnection'
import { classifyEvent, type LiveEnvironment, type LiveEvent } from '~/types/live'

export type LoadReason
  /** The first connection. */
  = | 'connect'
  /** A later connection: nothing from the gap was replayed. */
    | 'reconnect'
  /** The server said messages may be missing. */
    | 'resync'
  /** The active environment changed. */
    | 'environment'

export type LivePhase
  /** No open connection. */
  = | 'closed'
  /** hello sent, waiting for hello_ok. */
    | 'negotiating'
  /** Fetching through REST; incoming messages are buffered. */
    | 'loading'
  /** Applying messages as they arrive. */
    | 'live'

export interface ApplyContext {
  /** The server did not filter these events by environment; the client must. */
  filterLocally: boolean
}

export interface LiveSessionOptions {
  /** Send a message on the current connection; false if it is not open. */
  send: (message: unknown) => boolean
  setLiveness: (liveness: Liveness) => void
  /** The active environment (null: everything). */
  environment: () => LiveEnvironment | null
  /** Fetch from REST what is shown. Messages are buffered until it settles. */
  load: (reason: LoadReason) => Promise<unknown>
  /** Apply events in order, as one update. */
  apply: (events: LiveEvent[], context: ApplyContext) => void
  onState?: (state: { protocol: 1 | 2 | null, phase: LivePhase }) => void
  helloTimeoutMs?: number
  /** Liveness for a version 1 connection (the transport's defaults). */
  v1Liveness: Liveness
  warn?: (message: string, detail?: unknown) => void
}

export const LATEST_PROTOCOL = 2
const DEFAULT_HELLO_TIMEOUT_MS = 4_000
const DEFAULT_HEARTBEAT_MS = 15_000

type Message = Record<string, unknown>

function asMessage(value: unknown): Message | null {
  return typeof value === 'object' && value !== null && !Array.isArray(value) ? value as Message : null
}

/** The environment as the protocol carries it: the two pattern lists, nothing else. */
export function toLiveEnvironment(environment: { queue_patterns?: string[] | null, worker_patterns?: string[] | null } | null | undefined): LiveEnvironment | null {
  if (!environment) return null
  return {
    queue_patterns: [...(environment.queue_patterns ?? [])],
    worker_patterns: [...(environment.worker_patterns ?? [])],
  }
}

export class LiveSession {
  private readonly options: LiveSessionOptions
  private currentProtocol: 1 | 2 | null = null
  private currentPhase: LivePhase = 'closed'
  /** Bumped on every connect and disconnect; a load from an older connection is ignored. */
  private generation = 0
  private reconnect = false
  private helloTimer: ReturnType<typeof setTimeout> | null = null
  /** Messages that arrived while loading, in order. */
  private buffer: unknown[] = []
  /** Another load is needed when the current one settles (a resync or environment change came in). */
  private reloadReason: LoadReason | null = null
  /** set_environment messages sent and not yet acknowledged. */
  private awaitingEnvironment = 0
  /** The environment changed while negotiating; send it once hello_ok arrives. */
  private environmentChangedEarly = false
  /** The server refused the environment, so it does not filter; filter here. */
  private serverRefusedEnvironment = false
  /** `set_environment: null` replaced a refused environment and is not acknowledged yet. */
  private sentNullEnvironment = false

  constructor(options: LiveSessionOptions) {
    this.options = options
  }

  get protocol() {
    return this.currentProtocol
  }

  get phase() {
    return this.currentPhase
  }

  /** A connection opened (authenticated when sign-in is on): say hello. */
  connected({ reconnect }: { reconnect: boolean }) {
    this.reset()
    this.reconnect = reconnect
    this.setPhase('negotiating')
    const sent = this.options.send({
      type: 'hello',
      protocol: LATEST_PROTOCOL,
      environment: this.options.environment(),
    })
    if (!sent) {
      this.fallBackToV1()
      return
    }
    this.helloTimer = setTimeout(() => {
      this.helloTimer = null
      if (this.currentPhase === 'negotiating') this.fallBackToV1()
    }, this.options.helloTimeoutMs ?? DEFAULT_HELLO_TIMEOUT_MS)
  }

  /** The connection is gone; nothing buffered survives it. */
  disconnected() {
    this.reset()
    this.setPhase('closed')
  }

  /** One frame from the server, parsed. */
  receive(raw: unknown) {
    const message = asMessage(raw)
    if (!message) return
    switch (this.currentPhase) {
      case 'closed':
        return
      case 'negotiating':
        if (message.type === 'hello_ok') {
          this.startV2(message)
        } else if (message.type === 'error') {
          this.options.warn?.('[live] the server refused hello; using protocol 1', message)
          this.fallBackToV1()
        }
        // Anything else is a version 1 frame sent before the switch (the
        // welcome, early events); the load after hello_ok covers them.
        return
      default:
        if (this.currentProtocol === 2) {
          if (message.type === 'batch' && Array.isArray(message.messages)) {
            this.enqueue(message.messages)
          }
          return
        }
        this.enqueue([message])
    }
  }

  /**
   * The active environment changed. Returns true when this session will call
   * `load('environment')` for it; false when there is no connection to do it
   * on (the next connect loads anyway).
   */
  environmentChanged(): boolean {
    switch (this.currentPhase) {
      case 'closed':
        return false
      case 'negotiating':
        this.environmentChangedEarly = true
        return true
      default:
        if (this.currentProtocol === 2) {
          this.sendEnvironment()
        } else {
          this.startLoad('environment')
        }
        return true
    }
  }

  private startV2(helloOk: Message) {
    this.clearHelloTimer()
    this.currentProtocol = 2
    const heartbeat = typeof helloOk.heartbeat_interval_ms === 'number' && helloOk.heartbeat_interval_ms > 0
      ? helloOk.heartbeat_interval_ms
      : DEFAULT_HEARTBEAT_MS
    this.options.setLiveness({ pingMs: null, staleAfterMs: 2 * heartbeat })
    if (this.environmentChangedEarly) {
      // hello carried the old environment: switch first, and load once it is acknowledged.
      this.environmentChangedEarly = false
      this.setPhase('live')
      this.sendEnvironment()
      return
    }
    this.startLoad(this.reconnect ? 'reconnect' : 'connect')
  }

  private fallBackToV1() {
    this.clearHelloTimer()
    this.currentProtocol = 1
    this.environmentChangedEarly = false
    this.options.setLiveness(this.options.v1Liveness)
    this.startLoad(this.reconnect ? 'reconnect' : 'connect')
  }

  private sendEnvironment() {
    if (this.options.send({ type: 'set_environment', environment: this.options.environment() })) {
      this.awaitingEnvironment++
    } else {
      this.startLoad('environment')
    }
  }

  private enqueue(messages: unknown[]) {
    let events: LiveEvent[] = []
    const flush = () => {
      if (events.length) this.options.apply(events, { filterLocally: this.filterLocally })
      events = []
    }

    for (const raw of messages) {
      const message = asMessage(raw)
      if (!message) continue
      const type = message.type

      if (this.awaitingEnvironment > 0) {
        // Until the server confirms the switch, everything belongs to the old environment.
        if (type === 'environment_set') {
          this.awaitingEnvironment--
          if (this.awaitingEnvironment === 0) {
            this.serverRefusedEnvironment = this.sentNullEnvironment
            this.sentNullEnvironment = false
            this.startLoad('environment')
          }
        } else if (type === 'error' && message.error === 'invalid_environment') {
          // The server keeps the old environment: turn its filter off and filter here instead.
          this.options.warn?.('[live] the server refused the environment; filtering in the browser', message)
          this.awaitingEnvironment--
          if (this.options.send({ type: 'set_environment', environment: null })) {
            this.awaitingEnvironment++
            this.sentNullEnvironment = true
          }
        }
        continue
      }

      if (this.currentPhase === 'loading') {
        if (type === 'resync') {
          // Messages before the resync may be incomplete: fetch again, keep only what follows.
          this.buffer = []
          this.reloadReason = 'resync'
        } else {
          this.buffer.push(message)
        }
        continue
      }

      if (type === 'resync') {
        flush()
        this.startLoad('resync')
        continue
      }
      if (type === 'error') {
        this.options.warn?.('[live] server error message', message)
        continue
      }
      const event = classifyEvent(message)
      if (event) events.push(event)
      // pong, heartbeat, the welcome message and anything unknown need nothing.
    }
    flush()
  }

  private get filterLocally() {
    return this.currentProtocol !== 2 || this.serverRefusedEnvironment
  }

  private startLoad(reason: LoadReason) {
    if (this.currentPhase === 'loading') {
      this.buffer = []
      this.reloadReason = reason
      return
    }
    this.buffer = []
    this.setPhase('loading')
    this.runLoad(reason)
  }

  private runLoad(reason: LoadReason) {
    const generation = this.generation
    void Promise.resolve()
      .then(() => this.options.load(reason))
      .catch((error: unknown) => {
        // The stores record their own errors; follow the stream anyway.
        this.options.warn?.('[live] load failed', error)
      })
      .then(() => {
        if (generation !== this.generation || this.currentPhase !== 'loading') return
        if (this.reloadReason) {
          const next = this.reloadReason
          this.reloadReason = null
          this.runLoad(next)
          return
        }
        const buffered = this.buffer
        this.buffer = []
        this.setPhase('live')
        this.enqueue(buffered)
      })
  }

  private reset() {
    this.generation++
    this.clearHelloTimer()
    this.currentProtocol = null
    this.buffer = []
    this.reloadReason = null
    this.awaitingEnvironment = 0
    this.environmentChangedEarly = false
    this.serverRefusedEnvironment = false
    this.sentNullEnvironment = false
  }

  private clearHelloTimer() {
    if (this.helloTimer !== null) {
      clearTimeout(this.helloTimer)
      this.helloTimer = null
    }
  }

  private setPhase(phase: LivePhase) {
    this.currentPhase = phase
    this.options.onState?.({ protocol: this.currentProtocol, phase })
  }
}
