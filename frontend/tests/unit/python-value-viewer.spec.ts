import { describe, expect, it, vi } from 'vitest'
import { mountSuspended } from '@nuxt/test-utils/runtime'
import PythonValueViewer from '~/components/PythonValueViewer.vue'

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => ({ getAuthConfig: async () => ({ auth_enabled: false }) }),
}))

const range = (n: number) => Array.from({ length: n }, (_, i) => `item-${i}`)

describe('PythonValueViewer', () => {
  it('keeps small collections open', async () => {
    const wrapper = await mountSuspended(PythonValueViewer, {
      props: { value: { ids: range(3) }, title: 'Kwargs', copyKey: 'k' },
    })
    expect(wrapper.text()).toContain('"item-2"')
    expect(wrapper.text()).toContain('3 items')
  })

  it('collapses a nested collection of more than ten items and shows its length', async () => {
    const wrapper = await mountSuspended(PythonValueViewer, {
      props: { value: { ids: range(400) }, title: 'Kwargs', copyKey: 'k' },
    })
    expect(wrapper.text()).toContain('400 items')
    expect(wrapper.text()).not.toContain('"item-0"')
  })

  it('shows the first ten entries of a large top-level collection and offers the rest', async () => {
    const wrapper = await mountSuspended(PythonValueViewer, {
      props: { value: range(400), title: 'Args', copyKey: 'a' },
    })
    expect(wrapper.text()).toContain('"item-9"')
    expect(wrapper.text()).not.toContain('"item-10"')
    const more = wrapper.findAll('button').find(button => button.text() === 'Show 390 more')
    expect(more).toBeDefined()
    await more!.trigger('click')
    expect(wrapper.text()).toContain('"item-399"')
  })
})
