import { defineStore } from 'pinia'
import { ref } from 'vue'

export type NotificationKind = 'error' | 'warning' | 'success' | 'info'

export interface AppNotification {
  id: number
  kind: NotificationKind
  title: string
  message?: string
  /** Notifications with the same key replace each other instead of stacking. */
  key?: string
  count: number
}

export interface NotifyOptions {
  kind?: NotificationKind
  title: string
  message?: string
  key?: string
  /** Milliseconds before it hides itself; 0 keeps it until dismissed. Errors stay by default. */
  timeoutMs?: number
}

const MAX_VISIBLE = 4

/** The one place transient messages go: request failures of actions, unexpected errors. */
export const useNotificationsStore = defineStore('notifications', () => {
  const items = ref<AppNotification[]>([])
  let nextId = 1
  const timers = new Map<number, ReturnType<typeof setTimeout>>()

  function dismiss(id: number) {
    items.value = items.value.filter(item => item.id !== id)
    const timer = timers.get(id)
    if (timer) {
      clearTimeout(timer)
      timers.delete(id)
    }
  }

  function notify(options: NotifyOptions): number {
    const kind = options.kind ?? 'info'
    const existing = options.key ? items.value.find(item => item.key === options.key) : undefined
    let id: number
    if (existing) {
      id = existing.id
      items.value = items.value.map(item => item.id === id
        ? { ...item, kind, title: options.title, message: options.message, count: item.count + 1 }
        : item)
    } else {
      id = nextId++
      items.value = [...items.value, { id, kind, title: options.title, message: options.message, key: options.key, count: 1 }]
        .slice(-MAX_VISIBLE)
    }

    const timeoutMs = options.timeoutMs ?? (kind === 'error' ? 0 : 6000)
    const previous = timers.get(id)
    if (previous) clearTimeout(previous)
    if (timeoutMs > 0) {
      timers.set(id, setTimeout(() => dismiss(id), timeoutMs))
    }
    return id
  }

  function clear() {
    for (const timer of timers.values()) clearTimeout(timer)
    timers.clear()
    items.value = []
  }

  return { items, notify, dismiss, clear }
})
