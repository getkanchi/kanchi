import { defineStore, storeToRefs } from 'pinia'
import { ref, computed, watch } from 'vue'
import { useAuthStore } from './auth'
import { useTasksStore } from './tasks'
import { useWorkersStore, type WorkerEventMessage } from './workers'
import { useOrphanTasksStore } from './orphanTasks'
import { useFailedTasksStore } from './failedTasks'
import { useTaskActionsStore } from './taskActions'
import { useBackendUrls } from '~/composables/useBackendUrls'
import { LiveConnection, type ConnectionStatus, type SocketLike } from '~/utils/liveConnection'
import type { TaskActionDetailDTO, TaskEventResponse, TaskProgressEventResponse, TaskStepsEventResponse } from '~/services/apiClient'

export interface WebSocketMessage {
  type: string
  [key: string]: unknown
}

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

type ConnectedHandler = (info: { reconnect: boolean }) => void

/**
 * The live event stream. The socket always stays in the server's live mode:
 * whether the task table follows live events is the tasks store's own setting
 * (`isLiveMode`), so pausing the table never freezes worker status, the failed
 * and orphaned panels or rerun progress.
 */
export const useWebSocketStore = defineStore('websocket', () => {
  const tasksStore = useTasksStore()
  const workersStore = useWorkersStore()
  const orphanTasksStore = useOrphanTasksStore()
  const failedTasksStore = useFailedTasksStore()
  const taskActionsStore = useTaskActionsStore()

  const status = ref<ConnectionStatus>('idle')
  const connectionInfo = ref<ConnectionInfo | null>(null)
  /** When the socket last became open. */
  const connectedAt = ref<Date | null>(null)
  /** When the socket was last lost (null while open or never opened). */
  const disconnectedAt = ref<Date | null>(null)
  const lastMessageAt = ref<Date | null>(null)
  const hasEverConnected = ref(false)

  const isConnected = computed(() => status.value === 'open')
  const isConnecting = computed(() => status.value === 'connecting' || status.value === 'authenticating')

  const authStore = useAuthStore()
  const { authEnabled, isAuthenticated, accessToken, configLoading } = storeToRefs(authStore)

  const connectedHandlers = new Set<ConnectedHandler>()
  const taskEventHandlers = new Set<(event: TaskEventResponse) => void>()

  /** Run `handler` for every task-* event (a page that shows one task listens here). */
  function onTaskEvent(handler: (event: TaskEventResponse) => void) {
    taskEventHandlers.add(handler)
    return () => {
      taskEventHandlers.delete(handler)
    }
  }

  /** Run `handler` after every successful (re)connect; returns a function that unregisters it. */
  function onConnected(handler: ConnectedHandler) {
    connectedHandlers.add(handler)
    return () => {
      connectedHandlers.delete(handler)
    }
  }

  const connection = new LiveConnection({
    url: () => normalizeWebSocketUrl(useBackendUrls().wsUrl),
    authRequired: () => authEnabled.value,
    token: () => accessToken.value,
    // The DOM WebSocket's handler types are narrower than SocketLike's; the shapes match.
    createSocket: url => new WebSocket(url) as unknown as SocketLike,
    onMessage: (message) => {
      lastMessageAt.value = new Date()
      handleMessage(message)
    },
    onStatus: (next) => {
      const previous = status.value
      status.value = next
      if (next === 'open') {
        connectedAt.value = new Date()
        disconnectedAt.value = null
      } else if (previous === 'open') {
        disconnectedAt.value = new Date()
      }
    },
    onConnected: (info) => {
      hasEverConnected.value = true
      for (const handler of connectedHandlers) {
        try {
          handler(info)
        } catch (err) {
          console.error('[WebSocket] connect handler failed:', err)
        }
      }
    },
    onUnauthorized: async () => {
      if (authStore.refreshToken) {
        await authStore.refreshTokens()
      }
    },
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

  function sendMessage(message: WebSocketMessage) {
    return connection.send(message)
  }

  function handleMessage(raw: unknown) {
    if (typeof raw !== 'object' || raw === null) return
    const message = raw as Record<string, unknown>
    const messageType = message.type
    if (typeof messageType === 'string') {
      if (messageType === 'connection') {
        connectionInfo.value = message as unknown as ConnectionInfo
      }
      // pong, subscription_response, mode_changed, auth_ok and friends need no handling.
      return
    }

    const eventType = message.event_type
    if (typeof eventType !== 'string') return

    if (eventType.startsWith('task-')) {
      const event = message as unknown as TaskEventResponse
      tasksStore.handleLiveEvent(event)
      orphanTasksStore.updateFromLiveEvent(event)
      failedTasksStore.updateFromLiveEvent(event)
      taskActionsStore.handleTaskLifecycleEvent(event)
      for (const handler of taskEventHandlers) handler(event)
    } else if (eventType === 'kanchi-task-progress' || eventType === 'kanchi-task-steps') {
      tasksStore.handleProgressLiveEvent(message as unknown as TaskProgressEventResponse | TaskStepsEventResponse)
    } else if (eventType === 'kanchi-task-action') {
      const action = message as unknown as TaskActionDetailDTO
      taskActionsStore.handleLiveEvent(action)
      failedTasksStore.updateFromTaskAction(action)
    } else if (eventType.startsWith('worker-')) {
      workersStore.updateFromLiveEvent(message as unknown as WorkerEventMessage)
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

    connect,
    disconnect,
    reconnect,
    onConnected,
    onTaskEvent,
    sendMessage,
    handleMessage,
  }
})
