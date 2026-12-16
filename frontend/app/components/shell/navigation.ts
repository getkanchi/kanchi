import type { KIconName } from '~/components/icons/KIcon.vue'

export interface NavItem {
  label: string
  path: string
  icon: KIconName
}

/** The pages main ships; their routes are unchanged. */
export const navItems: NavItem[] = [
  { label: 'Dashboard', path: '/', icon: 'dashboard' },
  { label: 'Tasks', path: '/tasks', icon: 'tasks' },
  { label: 'Workflows', path: '/workflows', icon: 'workflows' },
  { label: 'Settings', path: '/settings/workspace', icon: 'settings' },
]

export function isActivePath(current: string, path: string) {
  if (path === '/') return current === '/'
  const section = path.split('/').slice(0, 2).join('/')
  return current === section || current.startsWith(`${section}/`)
}

/** "⌘K" on Apple devices, "Ctrl K" elsewhere. */
export function paletteShortcut() {
  if (typeof navigator === 'undefined') return '⌘K'
  return /Mac|iPhone|iPad/.test(navigator.platform) ? '⌘K' : 'Ctrl K'
}
