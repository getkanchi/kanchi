import type { KIconName } from '~/components/icons/KIcon.vue'

export interface NavItem {
  label: string
  path: string
  icon: KIconName
  /** Other sections the item stands for, e.g. Tasks for the task types and run pages. */
  also?: string[]
}

/** Where the live task list is; a run page leads back to it. */
export const taskListPath = '/runs'

/** Main's task registry, now called task types; its route is unchanged. */
export const taskTypesPath = '/tasks'

/**
 * The navigation. Main's routes are unchanged; the live task list, which was the dashboard,
 * has its own route, and old dashboard links with its parameters forward there
 * (middleware/task-list-links.ts).
 */
export const navItems: NavItem[] = [
  { label: 'Dashboard', path: '/', icon: 'dashboard' },
  { label: 'Tasks', path: taskListPath, icon: 'tasks', also: [taskTypesPath] },
  { label: 'Queues', path: '/queues', icon: 'queues' },
  { label: 'Workflows', path: '/workflows', icon: 'workflows' },
  { label: 'Workers', path: '/workers', icon: 'workers' },
  { label: 'Settings', path: '/settings/workspace', icon: 'settings' },
]

/** Pages the command palette goes to: the navigation, and task types under its own name. */
export const paletteItems: NavItem[] = [
  ...navItems.slice(0, 2),
  { label: 'Task types', path: taskTypesPath, icon: 'tasks' },
  ...navItems.slice(2),
]

function inSection(current: string, path: string) {
  if (path === '/') return current === '/'
  const section = path.split('/').slice(0, 2).join('/')
  return current === section || current.startsWith(`${section}/`)
}

export function isActivePath(current: string, item: NavItem | string) {
  if (typeof item === 'string') return inSection(current, item)
  return [item.path, ...(item.also ?? [])].some(path => inSection(current, path))
}

/** "⌘K" on Apple devices, "Ctrl K" elsewhere. */
export function paletteShortcut() {
  if (typeof navigator === 'undefined') return '⌘K'
  return /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘K' : 'Ctrl K'
}
