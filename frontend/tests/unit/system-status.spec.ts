import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { effectScope } from 'vue'
import type { HealthData } from '~/stores/health'

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => ({ getAuthConfig: async () => ({ auth_enabled: false }) }),
}))

class InertSocket {
  readyState = 0
  onopen = null
  onclose = null
  onmessage = null
  onerror = null
  send() {}
  close() {}
}

function setup(health: HealthData | null, socket: 'open' | 'connecting' | 'waiting' | 'unauthorized', options: { unreachable?: boolean, everConnected?: boolean } = {}) {
  const healthStore = useHealthStore()
  const ws = useWebSocketStore()
  healthStore.health = health
  healthStore.fetchError = options.unreachable
    ? { kind: 'unreachable', status: null, summary: '', detail: '', at: new Date() }
    : null
  ws.status = socket
  ws.hasEverConnected = options.everConnected ?? socket === 'open'
  const scope = effectScope()
  const result = scope.run(() => useSystemStatus())!
  return { ...result, scope }
}

const full = (overrides: Partial<HealthData> = {}): HealthData => ({
  status: 'healthy',
  monitor_running: true,
  broker_connected: true,
  last_event_at: '2026-12-01T11:00:00Z',
  workers_online: 2,
  ...overrides,
})

describe('useSystemStatus', () => {
  beforeEach(() => {
    vi.stubGlobal('WebSocket', InertSocket)
    setActivePinia(createPinia())
  })

  it('says it is checking before the first health answer, never that all is well', () => {
    const { status } = setup(null, 'connecting')
    expect(status.value).toMatchObject({ key: 'checking', level: 'unknown' })
  })

  it('says Kanchi is unreachable when the health request gets no answer', () => {
    const { status, checks } = setup(full(), 'waiting', { unreachable: true, everConnected: true })
    expect(status.value).toMatchObject({ key: 'kanchi-unreachable', level: 'error' })
    expect(checks.value.find(c => c.label === 'Kanchi to broker')!.level).toBe('unknown')
  })

  it('says live updates are down when the socket dropped but HTTP still works', () => {
    const { status } = setup(full(), 'waiting', { everConnected: true })
    expect(status.value).toMatchObject({ key: 'live-reconnecting', level: 'error' })
  })

  it('separates a backend that cannot reach the broker', () => {
    expect(setup(full({ broker_connected: false }), 'open').status.value.key).toBe('broker-unreachable')
    expect(setup(full({ monitor_running: false }), 'open').status.value.key).toBe('not-consuming')
  })

  it('says everything is connected but no event has arrived yet', () => {
    const { status, checks } = setup(full({ last_event_at: null }), 'open')
    expect(status.value).toMatchObject({ key: 'no-events', level: 'warn' })
    expect(checks.value.find(c => c.label === 'Events')).toMatchObject({ level: 'warn', value: 'None since start' })
  })

  it('treats missing fields from an older backend as not known, not as good', () => {
    const { status, checks } = setup({ status: 'healthy', monitor_running: true }, 'open')
    expect(status.value).toMatchObject({ key: 'broker-unknown', level: 'unknown' })
    expect(checks.value.find(c => c.label === 'Kanchi to broker')).toMatchObject({ level: 'unknown', value: 'Not known' })
    expect(checks.value.find(c => c.label === 'Events')).toMatchObject({ level: 'unknown' })
  })

  it('is green only when every part is known to be good', () => {
    const { status, checks } = setup(full(), 'open')
    expect(status.value).toMatchObject({ key: 'ok', level: 'ok' })
    expect(checks.value.every(c => c.level === 'ok')).toBe(true)
  })

  it('reports a refused live connection', () => {
    expect(setup(full(), 'unauthorized').status.value.key).toBe('live-refused')
  })
})
