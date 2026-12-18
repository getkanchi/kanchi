import { defineStore, storeToRefs } from 'pinia'
import { ref, computed, watch } from 'vue'
import { useAuthStore } from './auth'
import { useTasksStore } from './tasks'
import { useWorkersStore } from './workers'
import { useOrphanTasksStore } from './orphanTasks'
import { useFailedTasksStore } from './failedTasks'
import { useTaskActionsStore } from './taskActions'
import { useRerunsStore } from './reruns'
import { useWorkflowsStore } from './workflows'
import { useEnvironmentStore } from './environment'
import { useBackendUrls } from '~/composables/useBackendUrls'
import { matchesEnvironment } from '~/composables/useEnvironmentMatcher'
import { DEFAULT_LIVENESS, LiveConnection, type ConnectionStatus, type SocketLike } from '~/utils/liveConnection'
import { LiveSession, toLiveEnvironment, type ApplyContext, type LivePhase, type LoadReason } from '~/utils/liveSession'
import type { TaskEvent, TaskProgressEvent } from '~/services/apiClient'
import type { LiveEvent, TaskActionEvent, TaskStepsEvent, WorkerEvent, WorkflowRunEvent } from '~/types/live'

export interface ConnectionInfo {
  status: string
  timestamp: string
  message: string
  total_connections: number
}

function normalizeWebSocketUrl(url: string): string {
  if (url.startsWith('https://')) {
    return `wss://${url.slice(8)}`
  }
  if (url.startsWith('http://')) {
    return `ws://${url.slice(7)}`
  }
  if (url.startsWith('/') && typeof window !== 'undefined') {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    return `${protocol}//${window.location.host}${url}`
  }
  return url
}

/** Fetch what a page shows from REST; the stream is buffered until every loader settles. */
export type LoadHandler = (info: { reason: LoadReason }) => unknown

/**
 * The live event stream (docs/websocket-protocol.md). `utils/liveConnection.ts`
 * keeps one socket open, `utils/liveSession.ts` speaks the protocol on it, and
 * this store connects both to the stores:
 *
 * - Pages register what they show with `onLoad`. Loaders run after every
 *   (re)connect, after the server's `resync` and after an environment change,
 *   while incoming events are buffered; the buffer is applied once they settle.
 * - Each frame's events are applied with one update per store.
 * - The server filters by the active environment (protocol 2); on protocol 1
 *   this store filters task and worker events itself.
 * - The stream is never paused: whether the task table follows it is the tasks
 *   store's own setting (`isLiveMode`), so pausing the table never freezes
 *   worker status, the failed and orphaned panels or rerun progress.
 */
export const useWebSocketStore = defineStore('websocket', () => {
  const tasksStore = useTasksStore()
  const workersStore = useWorkersStore()
  const orphanTasksStore = useOrphanTasksStore()
  const failedTasksStore = useFailedTasksStore()
  const taskActionsStore = useTaskActionsStore()
  const rerunsStore = useRerunsStore()
  const workflowsStore = useWorkflowsStore()
  const environmentStore = useEnvironmentStore()

  const status = ref<ConnectionStatus>('idle')
  const connectionInfo = ref<ConnectionInfo | null>(null)
  /** When the socket last became open. */
  const connectedAt = ref<Date | null>(null)
  /** When the socket was last lost (null while open or never opened). */
  const disconnectedAt = ref<Date | null>(null)
  const lastMessageAt = ref<Date | null>(null)
  const hasEverConnected = ref(false)
  /** The protocol version of the current connection; null until negotiated. */
  const protocol = ref<1 | 2 | null>(null)
  const phase = ref<LivePhase>('closed')

  const isConnected = computed(() => status.value === 'open')
  const isConnecting = computed(() => status.value === 'connecting' || status.value === 'authenticating')

  const authStore = useAuthStore()
  const { authEnabled, isAuthenticated, accessToken, configLoading } = storeToRefs(authStore)

  const loadHandlers = new Set<LoadHandler>()
  const taskEventHandlers = new Set<(events: TaskEvent[]) => void>()

  /**
   * Run `handler` whenever what is shown must be fetched again: after every
   * (re)connect, a resync or an environment change. Return a promise to hold
   * live events back until the fetch is done. Returns an unregister function.
   */
  function onLoad(handler: LoadHandler) {
    loadHandlers.add(handler)
    return () => {
      loadHandlers.delete(handler)
    }
  }

  /** Run `handler` with each batch of task-* events (a page that shows one task listens here). */
  function onTaskEvents(handler: (events: TaskEvent[]) => void) {
    taskEventHandlers.add(handler)
    return () => {
      taskEventHandlers.delete(handler)
    }
  }

  async function runLoaders(reason: LoadReason) {
    await Promise.allSettled([...loadHandlers].map(handler => Promise.resolve().then(() => handler({ reason }))))
  }

  function applyEvents(events: LiveEvent[], { filterLocally }: ApplyContext) {
    const environment = environmentStore.activeEnvironment
    const tasks: TaskEvent[] = []
    const workers: WorkerEvent[] = []
    const progress: Array<TaskProgressEvent | TaskStepsEvent> = []
    const actions: TaskActionEvent[] = []
    const runs: WorkflowRunEvent[] = []

    for (const item of events) {
      switch (item.kind) {
        case 'task':
          if (filterLocally && !matchesEnvironment(item.event, environment)) break
          tasks.push(item.event)
          break
        case 'worker':
          if (filterLocally && !matchesEnvironment({ hostname: item.event.hostname }, environment)) break
          workers.push(item.event)
          break
        case 'progress':
        case 'steps':
          progress.push(item.event)
          break
        case 'action':
          actions.push(item.event)
          break
        case 'workflowRun': {
          // A run belongs where the event that set it off belongs (the server's rule).
          const trigger = item.event.trigger_event ?? {}
          const target = item.event.trigger_type.startsWith('worker')
            ? { hostname: trigger.hostname ?? null }
            : { routing_key: trigger.routing_key ?? null, queue: trigger.queue ?? null, hostname: trigger.hostname ?? null }
          if (filterLocally && !matchesEnvironment(target, environment)) break
          runs.push(item.event)
          break
        }
      }
    }

    if (tasks.length) {
      tasksStore.applyLiveEvents(tasks)
      orphanTasksStore.applyLiveEvents(tasks)
      failedTasksStore.applyLiveEvents(tasks)
      rerunsStore.applyTaskEvents(tasks)
      for (const handler of taskEventHandlers) {
        try {
          handler(tasks)
        } catch (err) {
          console.error('[WebSocket] task event handler failed:', err)
        }
      }
    }
    if (progress.length) tasksStore.applyProgressEvents(progress)
    if (actions.length) {
      taskActionsStore.applyLiveEvents(actions)
      failedTasksStore.applyTaskActions(actions)
    }
    if (workers.length) workersStore.applyLiveEvents(workers)
    if (runs.length) workflowsStore.applyLiveRuns(runs)
  }

  const connection = new LiveConnection({
    url: () => normalizeWebSocketUrl(useBackendUrls().wsUrl),
    authRequired: () => authEnabled.value,
    token: () => accessToken.value,
    // The DOM WebSocket's handler types are narrower than SocketLike's; the shapes match.
    createSocket: url => new WebSocket(url) as unknown as SocketLike,
    onMessage: (message) => {
      lastMessageAt.value = new Date()
      if (typeof message === 'object' && message !== null && (message as { status?: unknown }).status === 'connected') {
        connectionInfo.value = message as ConnectionInfo
      }
      session.receive(message)
    },
    onStatus: (next) => {
      const previous = status.value
      status.value = next
      if (next === 'open') {
        connectedAt.value = new Date()
        disconnectedAt.value = null
      } else {
        if (previous === 'open') disconnectedAt.value = new Date()
        session.disconnected()
      }
    },
    onConnected: (info) => {
      hasEverConnected.value = true
      session.connected(info)
    },
    // 4401: the token was refused, or the session ended (signed out elsewhere, expired,
    // past its maximum lifetime). Refresh; when that fails too, sign out, which stops
    // the socket instead of retrying with a dead token.
    onUnauthorized: async () => {
      if (!authStore.refreshToken) return
      try {
        await authStore.refreshTokens()
      } catch {
        authStore.clearAuthState({ persist: true })
      }
    },
  })

  const session = new LiveSession({
    send: message => connection.send(message),
    setLiveness: liveness => connection.setLiveness(liveness),
    environment: () => toLiveEnvironment(environmentStore.activeEnvironment),
    load: runLoaders,
    apply: applyEvents,
    onState: (state) => {
      protocol.value = state.protocol
      phase.value = state.phase
    },
    v1Liveness: DEFAULT_LIVENESS,
    warn: (message, detail) => console.warn(message, detail),
  })

  function connect() {
    connection.start()
  }

  function disconnect() {
    connection.stop()
  }

  /** Try now instead of waiting for the next scheduled retry. */
  function reconnect() {
    if (status.value === 'idle') {
      connection.start()
    } else {
      connection.nudge()
    }
  }

  if (import.meta.client) {
    watch([configLoading, authEnabled, isAuthenticated], () => {
      if (configLoading.value) return
      if (!authEnabled.value || isAuthenticated.value) {
        connection.start()
      } else {
        connection.stop()
      }
    }, { immediate: true })

    // A refreshed token needs no new socket (the server checked the token when
    // the socket opened), but one the server refused should be retried now.
    watch(accessToken, () => {
      if (status.value === 'unauthorized') connection.nudge()
    })

    // The server filters by environment: tell it, and refetch once it has switched.
    // Without a connection there is nothing to switch; refetch right away.
    watch(
      () => {
        const environment = environmentStore.activeEnvironment
        return JSON.stringify([environment?.id ?? null, toLiveEnvironment(environment)])
      },
      () => {
        if (!session.environmentChanged()) void runLoaders('environment')
      },
    )

    window.addEventListener('online', () => connection.nudge())
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden) connection.nudge()
    })
  }

  return {
    status,
    isConnected,
    isConnecting,
    connectionInfo,
    connectedAt,
    disconnectedAt,
    lastMessageAt,
    hasEverConnected,
    protocol,
    phase,

    connect,
    disconnect,
    reconnect,
    onLoad,
    onTaskEvents,
  }
})
