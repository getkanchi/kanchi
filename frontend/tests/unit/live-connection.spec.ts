import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { LiveConnection, type LiveConnectionOptions, type SocketLike } from '~/utils/liveConnection'

class FakeSocket implements SocketLike {
  static all: FakeSocket[] = []
  readyState = 0
  sent: unknown[] = []
  closedWith: number | null = null
  onopen: SocketLike['onopen'] = null
  onclose: SocketLike['onclose'] = null
  onmessage: SocketLike['onmessage'] = null
  onerror: SocketLike['onerror'] = null

  constructor(public url: string) {
    FakeSocket.all.push(this)
  }

  send(data: string) {
    this.sent.push(JSON.parse(data))
  }

  close(code = 1000) {
    this.closedWith = code
    this.readyState = 3
  }

  // Server side
  serverOpen() {
    this.readyState = 1
    this.onopen?.({})
  }

  serverSend(message: unknown) {
    this.onmessage?.({ data: JSON.stringify(message) })
  }

  serverClose(code = 1006) {
    this.readyState = 3
    this.onclose?.({ code })
  }

  /** The handshake failed (backend down, or an old backend rejecting it). */
  refuse() {
    this.serverClose(1006)
  }
}

const latest = () => FakeSocket.all[FakeSocket.all.length - 1]!

function connection(overrides: Partial<LiveConnectionOptions> = {}) {
  const messages: unknown[] = []
  const connects: Array<{ reconnect: boolean }> = []
  const conn = new LiveConnection({
    url: () => 'ws://kanchi.test/ws',
    authRequired: () => false,
    token: () => null,
    createSocket: url => new FakeSocket(url),
    onMessage: message => messages.push(message),
    onConnected: info => connects.push(info),
    random: () => 1, // no jitter: delays are exactly the ceiling
    ...overrides,
  })
  return { conn, messages, connects }
}

describe('LiveConnection', () => {
  beforeEach(() => {
    FakeSocket.all = []
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('opens, delivers messages and reports the first connect', () => {
    const { conn, messages, connects } = connection()
    conn.start()
    expect(conn.status).toBe('connecting')
    latest().serverOpen()
    expect(conn.status).toBe('open')
    latest().serverSend({ event_type: 'task-received', task_id: 'a' })
    expect(messages).toEqual([{ event_type: 'task-received', task_id: 'a' }])
    expect(connects).toEqual([{ reconnect: false }])
  })

  it('keeps retrying without limit, with capped exponential backoff', async () => {
    const { conn } = connection({ baseDelayMs: 1000, maxDelayMs: 30_000 })
    conn.start()
    const delays: number[] = []
    for (let i = 0; i < 12; i++) {
      const before = FakeSocket.all.length
      latest().refuse()
      expect(conn.status).toBe('waiting')
      let waited = 0
      while (FakeSocket.all.length === before) {
        await vi.advanceTimersByTimeAsync(250)
        waited += 250
      }
      delays.push(waited)
    }
    expect(delays.slice(0, 6)).toEqual([1000, 2000, 4000, 8000, 16_000, 30_000])
    expect(delays.slice(6).every(delay => delay === 30_000)).toBe(true)
    expect(FakeSocket.all).toHaveLength(13)
  })

  it('jitters each delay between half and all of the ceiling', () => {
    const low = connection({ random: () => 0 }).conn
    const high = connection({ random: () => 0.999 }).conn
    expect(low.delayFor(3)).toBe(4000)
    expect(high.delayFor(3)).toBeLessThanOrEqual(8000)
    expect(high.delayFor(3)).toBeGreaterThan(7900)
    expect(low.delayFor(50)).toBe(15_000)
  })

  it('resets the backoff after a successful connect and reports later connects as reconnects', async () => {
    const { conn, connects } = connection()
    conn.start()
    latest().refuse()
    await vi.advanceTimersByTimeAsync(1000)
    latest().refuse()
    await vi.advanceTimersByTimeAsync(2000)
    latest().serverOpen()
    latest().serverClose(1012)
    await vi.advanceTimersByTimeAsync(999)
    expect(FakeSocket.all).toHaveLength(3)
    await vi.advanceTimersByTimeAsync(1)
    expect(FakeSocket.all).toHaveLength(4)
    latest().serverOpen()
    expect(connects).toEqual([{ reconnect: false }, { reconnect: true }])
  })

  it('ignores a late close and late messages from a socket it replaced', async () => {
    const { conn, messages } = connection()
    conn.start()
    const first = latest()
    first.serverOpen()

    conn.restart()
    const second = latest()
    expect(second).not.toBe(first)
    expect(first.closedWith).toBe(1000)
    second.serverOpen()

    // The old socket's events arrive late: they must change nothing.
    first.onclose?.({ code: 1006 })
    first.onmessage?.({ data: JSON.stringify({ event_type: 'task-received', task_id: 'dup' }) })
    expect(conn.status).toBe('open')
    expect(messages).toEqual([])

    await vi.advanceTimersByTimeAsync(60_000)
    expect(FakeSocket.all).toHaveLength(2)
  })

  it('stop() detaches the socket and cancels the pending retry', async () => {
    const { conn } = connection()
    conn.start()
    const socket = latest()
    socket.refuse()
    conn.stop()
    expect(conn.status).toBe('idle')
    await vi.advanceTimersByTimeAsync(120_000)
    expect(FakeSocket.all).toHaveLength(1)

    conn.start()
    const open = latest()
    open.serverOpen()
    conn.stop()
    expect(open.onclose).toBeNull()
    expect(open.onmessage).toBeNull()
  })

  it('reconnects at once when nudged (browser online, tab visible)', async () => {
    const { conn } = connection()
    conn.start()
    latest().refuse()
    latest() // the dead socket
    await vi.advanceTimersByTimeAsync(1000)
    latest().refuse()
    expect(FakeSocket.all).toHaveLength(2)

    conn.nudge()
    expect(FakeSocket.all).toHaveLength(3)
    latest().serverOpen()
    conn.nudge()
    expect(FakeSocket.all).toHaveLength(3)
  })

  it('closes a socket that has gone quiet so it reconnects', async () => {
    const { conn } = connection({ heartbeatMs: 10_000, staleAfterMs: 25_000 })
    conn.start()
    const socket = latest()
    socket.serverOpen()
    await vi.advanceTimersByTimeAsync(10_000)
    expect(socket.sent).toContainEqual({ type: 'ping' })
    await vi.advanceTimersByTimeAsync(20_000)
    expect(socket.closedWith).toBe(4000)
  })

  describe('authentication', () => {
    const auth = (overrides: Partial<LiveConnectionOptions> = {}) => connection({
      authRequired: () => true,
      token: () => 'secret-token',
      ...overrides,
    })

    it('sends the token as the first message, not in the URL, and opens on auth_ok', () => {
      const { conn, messages, connects } = auth()
      conn.start()
      const socket = latest()
      expect(socket.url).toBe('ws://kanchi.test/ws')
      socket.serverOpen()
      expect(conn.status).toBe('authenticating')
      expect(socket.sent[0]).toEqual({ type: 'auth', token: 'secret-token' })

      socket.serverSend({ event_type: 'task-received', task_id: 'early' })
      expect(messages).toEqual([])
      expect(connects).toEqual([])

      socket.serverSend({ type: 'auth_ok' })
      expect(conn.status).toBe('open')
      expect(connects).toEqual([{ reconnect: false }])
      socket.serverSend({ event_type: 'task-received', task_id: 'a' })
      expect(messages).toEqual([{ event_type: 'task-received', task_id: 'a' }])
    })

    it('sends no auth message when authentication is disabled', () => {
      const { conn } = connection({ token: () => 'unused' })
      conn.start()
      latest().serverOpen()
      expect(latest().sent).toEqual([])
      expect(conn.status).toBe('open')
    })

    it('treats close code 4401 as a refused token: refreshes it and retries without the URL form', async () => {
      const onUnauthorized = vi.fn()
      const { conn } = auth({ onUnauthorized })
      conn.start()
      latest().serverOpen()
      latest().serverClose(4401)
      expect(conn.status).toBe('unauthorized')
      await vi.advanceTimersByTimeAsync(0)
      expect(onUnauthorized).toHaveBeenCalledOnce()
      await vi.advanceTimersByTimeAsync(1000)
      expect(FakeSocket.all).toHaveLength(2)
      expect(latest().url).not.toContain('token=')
    })

    it('falls back to the URL token for an older backend and keeps it for the session', async () => {
      const { conn, connects } = auth()
      conn.start()
      // An older backend rejects the handshake when the URL has no token.
      latest().refuse()
      await vi.advanceTimersByTimeAsync(1000)
      expect(latest().url).toBe('ws://kanchi.test/ws?token=secret-token')
      latest().serverOpen()
      expect(conn.status).toBe('open')
      expect(connects).toEqual([{ reconnect: false }])

      latest().serverClose(1012)
      await vi.advanceTimersByTimeAsync(1000)
      expect(latest().url).toBe('ws://kanchi.test/ws?token=secret-token')
    })

    it('goes back to the new protocol when the URL form fails too (backend down)', async () => {
      const { conn } = auth()
      conn.start()
      latest().refuse()
      await vi.advanceTimersByTimeAsync(1000)
      expect(latest().url).toContain('token=')
      latest().refuse()
      await vi.advanceTimersByTimeAsync(2000)
      expect(latest().url).toBe('ws://kanchi.test/ws')
    })

    it('gives up on a server that never answers the auth message', async () => {
      const { conn } = auth({ authTimeoutMs: 5000 })
      conn.start()
      const socket = latest()
      socket.serverOpen()
      await vi.advanceTimersByTimeAsync(5000)
      expect(socket.closedWith).toBe(4000)
    })
  })
})
