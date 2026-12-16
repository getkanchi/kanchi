import { computed } from 'vue'
import { useOnline } from '@vueuse/core'
import { formatClock } from '~/composables/useDateTimeFormatters'

/** ok and error are known; unknown is never shown as good. */
export type StatusLevel = 'ok' | 'warn' | 'error' | 'unknown'

export type SystemStatusKey
  = | 'checking'
    | 'browser-offline'
    | 'kanchi-unreachable'
    | 'live-reconnecting'
    | 'live-refused'
    | 'not-consuming'
    | 'broker-unreachable'
    | 'degraded'
    | 'no-events'
    | 'broker-unknown'
    | 'ok'

export interface SystemStatus {
  key: SystemStatusKey
  level: StatusLevel
  /** A few words for the navbar pill. */
  label: string
  /** One sentence on what it means. */
  detail: string
}

export interface StatusCheck {
  label: string
  level: StatusLevel
  value: string
}

/**
 * What Kanchi can see, from the browser's point of view. Separates the three
 * things a user needs to tell apart: the browser cannot reach Kanchi; Kanchi
 * cannot reach the broker or is not consuming; everything is connected but no
 * event has arrived yet.
 */
export function useSystemStatus() {
  const online = useOnline()
  const health = useHealthStore()
  const ws = useWebSocketStore()

  const status = computed<SystemStatus>(() => {
    if (!online.value) {
      return { key: 'browser-offline', level: 'error', label: 'Offline', detail: 'This browser is offline, so Kanchi cannot be reached.' }
    }
    if (health.backendReachable === false) {
      return { key: 'kanchi-unreachable', level: 'error', label: 'Kanchi unreachable', detail: 'The browser cannot reach the Kanchi backend. Data on the page may be out of date.' }
    }
    if (ws.status === 'unauthorized') {
      return { key: 'live-refused', level: 'error', label: 'Live updates refused', detail: 'The backend refused the live connection; signing in again should fix it.' }
    }
    if (health.backendReachable === null) {
      return { key: 'checking', level: 'unknown', label: 'Checking…', detail: 'Waiting for the first answer from the Kanchi backend.' }
    }
    if (!ws.isConnected) {
      return ws.hasEverConnected || ws.status === 'waiting'
        ? { key: 'live-reconnecting', level: 'error', label: 'Live updates down', detail: 'The live connection to Kanchi dropped; reconnecting. Changes since then are not shown until it is back.' }
        : { key: 'checking', level: 'unknown', label: 'Connecting…', detail: 'Opening the live connection to Kanchi.' }
    }
    if (health.monitorRunning === false) {
      return { key: 'not-consuming', level: 'error', label: 'Not consuming events', detail: 'Kanchi is up but is not reading events from the broker.' }
    }
    if (health.brokerConnected === false) {
      return { key: 'broker-unreachable', level: 'error', label: 'Broker unreachable', detail: 'Kanchi cannot reach the Celery broker, so no new events arrive.' }
    }
    if (health.degraded) {
      return { key: 'degraded', level: 'warn', label: 'Degraded', detail: 'The backend reports a degraded state.' }
    }
    if (health.eventsSeen === false) {
      return { key: 'no-events', level: 'warn', label: 'No events yet', detail: 'Everything is connected, but no Celery event has arrived since Kanchi started. Are events enabled on the workers (celery worker -E)?' }
    }
    if (health.brokerConnected === null || health.monitorRunning === null) {
      return { key: 'broker-unknown', level: 'unknown', label: 'Connected', detail: 'The browser is connected to Kanchi; this backend does not report whether it reaches the broker.' }
    }
    return { key: 'ok', level: 'ok', label: 'Live', detail: 'Connected to Kanchi, Kanchi is consuming events from the broker.' }
  })

  const checks = computed<StatusCheck[]>(() => {
    const browser: StatusCheck = !online.value || health.backendReachable === false
      ? { label: 'Browser to Kanchi', level: 'error', value: online.value ? 'Unreachable' : 'Browser offline' }
      : ws.isConnected
        ? { label: 'Browser to Kanchi', level: 'ok', value: 'Connected' }
        : ws.hasEverConnected || ws.status === 'waiting' || ws.status === 'unauthorized'
          ? { label: 'Browser to Kanchi', level: 'error', value: ws.status === 'unauthorized' ? 'Refused' : 'Reconnecting' }
          : { label: 'Browser to Kanchi', level: 'unknown', value: 'Connecting' }

    const tri = (value: boolean | null, good: string, bad: string): Pick<StatusCheck, 'level' | 'value'> =>
      value === null ? { level: 'unknown', value: 'Not known' } : value ? { level: 'ok', value: good } : { level: 'error', value: bad }

    const lastEvent = health.lastEventAt
    const events: StatusCheck = health.eventsSeen === null
      ? { label: 'Events', level: 'unknown', value: 'Not known' }
      : health.eventsSeen
        ? { label: 'Events', level: 'ok', value: lastEvent ? `Last at ${formatClock(lastEvent)}` : 'Arriving' }
        : { label: 'Events', level: 'warn', value: 'None since start' }

    return [
      browser,
      { label: 'Kanchi to broker', ...tri(health.brokerConnected, 'Connected', 'Unreachable') },
      { label: 'Event monitor', ...tri(health.monitorRunning, 'Running', 'Stopped') },
      events,
    ]
  })

  return { status, checks }
}

export const statusBadgeVariant = {
  ok: 'secondary',
  warn: 'outline',
  error: 'destructive',
  unknown: 'outline',
} as const

export const statusDot = {
  ok: 'online',
  warn: 'warning',
  error: 'offline',
  unknown: 'muted',
} as const
