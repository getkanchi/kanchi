import type { BadgeVariants } from '~/components/ui/badge'

// Type aliases for task status and event types
export type TaskStatus = 'PENDING' | 'RECEIVED' | 'RUNNING' | 'SUCCESS' | 'FAILED' | 'RETRY' | 'REVOKED' | 'ORPHANED' | 'UNKNOWN'
export type TaskEventType = 'task-sent' | 'task-received' | 'task-started' | 'task-succeeded' | 'task-failed' | 'task-retried' | 'task-revoked' | 'task-orphaned'

/** The states the UI draws (TaskStatus.vue, StatusIcon.vue). */
export type TaskStatusKey = 'success' | 'failed' | 'running' | 'pending' | 'received' | 'retry' | 'revoked' | 'orphaned' | 'unknown'

const STATUS_KEYS: Record<string, TaskStatusKey> = {
  'task-sent': 'pending',
  'task-received': 'received',
  'task-started': 'running',
  'task-succeeded': 'success',
  'task-failed': 'failed',
  'task-retried': 'retry',
  'task-revoked': 'revoked',
  'task-orphaned': 'orphaned',
  'success': 'success',
  'completed': 'success',
  'failed': 'failed',
  'failure': 'failed',
  'error': 'failed',
  'running': 'running',
  'started': 'running',
  'processing': 'running',
  'pending': 'pending',
  'waiting': 'pending',
  'received': 'received',
  'retry': 'retry',
  'retrying': 'retry',
  'revoked': 'revoked',
  'cancelled': 'revoked',
  'orphaned': 'orphaned',
}

/** A status (SUCCESS, failed, ...) or a Celery event type (task-failed, ...) as the state the UI draws. */
export function taskStatusFrom(value?: string | null): TaskStatusKey {
  if (!value) return 'unknown'
  return STATUS_KEYS[value.toLowerCase()] ?? 'unknown'
}

export const useTaskStatus = () => {
  const eventTypeToStatus = (eventType: string): TaskStatus => {
    switch (eventType) {
      case 'task-sent':
        return 'PENDING'
      case 'task-received':
        return 'RECEIVED'
      case 'task-started':
        return 'RUNNING'
      case 'task-succeeded':
        return 'SUCCESS'
      case 'task-failed':
        return 'FAILED'
      case 'task-retried':
        return 'RETRY'
      case 'task-revoked':
        return 'REVOKED'
      case 'task-orphaned':
        return 'ORPHANED'
      default:
        return 'UNKNOWN'
    }
  }

  const statusVariants: Record<string, BadgeVariants['variant']> = {
    success: 'success',
    failed: 'failed',
    pending: 'pending',
    running: 'running',
    retry: 'retry',
    revoked: 'revoked',
    received: 'received',
    orphaned: 'orphaned',
  }

  const getStatusVariant = (status: string): BadgeVariants['variant'] => {
    const statusLower = status.toLowerCase()
    return statusVariants[statusLower] || 'outline'
  }

  const formatStatus = (status: string): string => {
    return status.charAt(0).toUpperCase() + status.slice(1).toLowerCase()
  }

  const getAllStatuses = (): TaskStatus[] => {
    return ['PENDING', 'RECEIVED', 'RUNNING', 'SUCCESS', 'FAILED', 'RETRY', 'REVOKED', 'ORPHANED']
  }

  const getDotColorClass = (status: string): string => {
    // Being online is the normal state: grey. Only what needs a person is red.
    const colors: Record<string, string> = {
      online: 'bg-fg-subtle',
      success: 'bg-fg-subtle',
      offline: 'bg-danger',
      error: 'bg-danger',
      warning: 'bg-fg',
      info: 'bg-fg-subtle',
      muted: 'bg-fg-subtle',
    }
    return colors[status.toLowerCase()] || 'bg-fg-subtle'
  }

  return {
    eventTypeToStatus,
    statusVariants,
    getStatusVariant,
    formatStatus,
    getAllStatuses,
    getDotColorClass,
  }
}
