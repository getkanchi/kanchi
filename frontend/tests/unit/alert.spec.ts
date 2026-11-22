import { describe, expect, it, vi } from 'vitest'
import { mountSuspended } from '@nuxt/test-utils/runtime'
import { Alert } from '~/components/alert'

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => ({ getAuthConfig: async () => ({ auth_enabled: false }) }),
}))

describe('Alert', () => {
  it('renders the destructive variant like an error, with its icon', async () => {
    const wrapper = await mountSuspended(Alert, {
      props: { variant: 'destructive' },
      slots: { default: () => 'Could not load settings' },
    })
    expect(wrapper.classes()).toContain('bg-status-error-bg')
    expect(wrapper.find('svg').exists()).toBe(true)
    expect(wrapper.text()).toContain('Could not load settings')
  })
})
