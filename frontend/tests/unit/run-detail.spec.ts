import { describe, expect, it } from 'vitest'
import { parseTraceback, shortPath, splitException } from '~/utils/traceback'
import { cutText, hasCut, pyBlock, pyLine } from '~/utils/pyRepr'
import { runTimeline } from '~/utils/runTimeline'
import { formatRuntime } from '~/utils/taskFormat'

const TRACE = `Traceback (most recent call last):
  File "/usr/lib/python3.12/site-packages/celery/app/trace.py", line 453, in trace_task
    R = retval = fun(*args, **kwargs)
  File "/app/billing/tasks.py", line 41, in charge
    receipt = gateway.capture(order_id, amount)
  File "/app/billing/gateway.py", line 88, in capture
    raise GatewayTimeout(f"No answer after {self.timeout} s")
  File "/usr/lib/python3.12/site-packages/requests/sessions.py", line 589, in request
    resp = self.send(prep, **send_kwargs)
billing.gateway.GatewayTimeout: No answer after 30 s`

describe('parseTraceback', () => {
  it('reads the error, the app frames innermost first and the library frames', () => {
    const t = parseTraceback(TRACE, 'GatewayTimeout(\'No answer after 30 s\')')!
    expect(t.type).toBe('GatewayTimeout')
    expect(t.message).toBe('No answer after 30 s')
    expect(t.own.map(f => `${f.file}:${f.line} ${f.func}`)).toEqual(['billing/gateway.py:88 capture', 'billing/tasks.py:41 charge'])
    expect(t.own[0]!.code).toBe('raise GatewayTimeout(f"No answer after {self.timeout} s")')
    expect(t.library.map(f => f.file)).toEqual(['requests/sessions.py', 'celery/app/trace.py'])
  })

  it('falls back to the exception when there is no traceback', () => {
    expect(parseTraceback(null, 'KeyError(\'sku\')')).toEqual({ type: 'KeyError', message: 'sku', own: [], library: [] })
    expect(parseTraceback('Traceback (most recent call last):\n  ...', 'GatewayTimeout: upstream took 30 s'))
      .toEqual({ type: 'GatewayTimeout', message: 'upstream took 30 s', own: [], library: [] })
    expect(parseTraceback(null, null)).toBeNull()
  })

  it('keeps text that is not an exception as the message', () => {
    expect(splitException('worker lost')).toEqual({ type: null, message: 'worker lost' })
    expect(shortPath('/srv/app/billing/tasks.py')).toBe('billing/tasks.py')
  })
})

describe('pyRepr', () => {
  it('writes values as Python does', () => {
    expect(pyLine([1, 'a', null, true, { k: 'it\'s' }])).toBe('[1, \'a\', None, True, {\'k\': "it\'s"}]')
  })

  it('wraps a value longer than 48 characters, one entry per line', () => {
    const value = { order_id: 'ord_7Hk2PqX9', items: ['sku_1', 'sku_2', 'sku_3'], currency: 'EUR' }
    expect(pyBlock(value)).toBe('{\'order_id\': \'ord_7Hk2PqX9\',\n \'items\': [\'sku_1\', \'sku_2\', \'sku_3\'],\n \'currency\': \'EUR\'}')
  })

  it('ends cut-off arguments at the cut', () => {
    const cut = { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'truncated', original: '{\'rows\': [1, 2, 3...' }
    expect(hasCut([1, cut])).toBe(true)
    expect(hasCut([1, { a: 2 }])).toBe(false)
    expect(cutText([7, cut, 9], { k: 1 })).toBe('(7, {\'rows\': [1, 2, 3')
    expect(cutText([7], { k: cut })).toBe('(7,) {\'k\': {\'rows\': [1, 2, 3')
  })
})

describe('runTimeline', () => {
  const at = (s: number) => new Date(Date.UTC(2026, 11, 18, 12, 0, s)).toISOString()

  it('draws each attempt from its start to its end, with the wait before it', () => {
    const t = runTimeline([
      { event_type: 'task-received', timestamp: at(0) },
      { event_type: 'task-started', timestamp: at(1) },
      { event_type: 'task-retried', timestamp: at(3) },
      { event_type: 'task-started', timestamp: at(8) },
      { event_type: 'task-failed', timestamp: at(10), runtime: 2 },
    ])!
    expect(t.attempts).toEqual([
      { wait: 1, run: 2, state: 'retry' },
      { wait: 5, run: 2, state: 'failed' },
    ])
    expect(t.total).toBe(10)
  })

  it('keeps a running attempt open until now, and an orphaned one until it was marked', () => {
    const events = [{ event_type: 'task-received', timestamp: at(0) }, { event_type: 'task-started', timestamp: at(2) }]
    expect(runTimeline(events, { now: Date.parse(at(6)) })!.attempts).toEqual([{ wait: 2, run: 4, state: 'running' }])
    expect(runTimeline(events, { orphanedAt: at(5) })!.attempts).toEqual([{ wait: 2, run: 3, state: 'failed' }])
  })

  it('waits after a retry that has not started again', () => {
    const t = runTimeline([
      { event_type: 'task-started', timestamp: at(0) },
      { event_type: 'task-retried', timestamp: at(1) },
    ], { now: Date.parse(at(4)) })!
    expect(t.attempts.at(-1)).toEqual({ wait: 3, run: null, state: 'waiting' })
  })

  it('draws one bar from the runtime when only the last event is known', () => {
    expect(runTimeline([{ event_type: 'task-succeeded', timestamp: at(5) }], { runtime: 1.5 }))
      .toEqual({ attempts: [{ wait: 0, run: 1.5, state: 'done' }], total: 1.5 })
    expect(runTimeline([{ event_type: 'task-succeeded', timestamp: at(5) }])).toBeNull()
  })
})

describe('formatRuntime', () => {
  it('writes durations as the design does', () => {
    expect(formatRuntime(0.34)).toBe('340 ms')
    expect(formatRuntime(3.042)).toBe('3.04 s')
    expect(formatRuntime(186)).toBe('3m 06s')
    expect(formatRuntime(119.6)).toBe('2m 00s')
    expect(formatRuntime(3840)).toBe('1h 04m')
    expect(formatRuntime(null)).toBe('')
  })
})

describe('exceptionText', () => {
  it('writes an exception as Type: message, from Celery\'s repr', async () => {
    const { exceptionText } = await import('~/utils/taskFormat')
    expect(exceptionText('GatewayTimeout(\'No answer after 10.0 s\')')).toBe('GatewayTimeout: No answer after 10.0 s')
    expect(exceptionText('OperationalError(\'(psycopg2.OperationalError) host "db" isn\\\'t up\')')).toBe('OperationalError: (psycopg2.OperationalError) host "db" isn\'t up')
    expect(exceptionText('KeyError(\'sku\', 3)')).toBe('KeyError: \'sku\', 3')
    expect(exceptionText('SoftTimeLimitExceeded()')).toBe('SoftTimeLimitExceeded')
    expect(exceptionText('worker lost')).toBe('worker lost')
    // The overview cuts the repr after its first characters.
    expect(exceptionText('OperationalError(\'connection to "db" failed: Connection timed o')).toBe('OperationalError: connection to "db" failed: Connection timed o…')
    expect(exceptionText('Weird(no quote')).toBe('Weird(no quote')
    expect(exceptionText(null)).toBe('')
  })
})
