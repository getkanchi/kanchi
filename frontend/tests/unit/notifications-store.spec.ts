import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => ({ getAuthConfig: async () => ({ auth_enabled: false }) }),
}))

describe('notifications store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('keeps errors until dismissed and hides other kinds after a while', () => {
    const store = useNotificationsStore()
    const error = store.notify({ kind: 'error', title: 'Rerun failed' })
    store.notify({ kind: 'success', title: 'Saved' })
    vi.advanceTimersByTime(10_000)
    expect(store.items.map(i => i.title)).toEqual(['Rerun failed'])
    store.dismiss(error)
    expect(store.items).toEqual([])
  })

  it('folds repeats with the same key into one entry with a count', () => {
    const store = useNotificationsStore()
    store.notify({ kind: 'error', title: 'Backend unreachable', key: 'net' })
    store.notify({ kind: 'error', title: 'Backend unreachable', key: 'net' })
    expect(store.items).toHaveLength(1)
    expect(store.items[0]!.count).toBe(2)
  })

  it('shows at most four at once', () => {
    const store = useNotificationsStore()
    for (let i = 0; i < 6; i++) store.notify({ kind: 'error', title: `e${i}` })
    expect(store.items.map(i => i.title)).toEqual(['e2', 'e3', 'e4', 'e5'])
  })
})
