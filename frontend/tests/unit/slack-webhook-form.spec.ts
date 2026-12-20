import { describe, expect, it, vi } from 'vitest'
import { mountSuspended } from '@nuxt/test-utils/runtime'
import { flushPromises } from '@vue/test-utils'
import SlackWebhookForm from '~/components/workflows/SlackWebhookForm.vue'
import type { ActionResult } from '~/types/workflow'

const api = vi.hoisted(() => ({
  testSlackWebhook: vi.fn(),
  // The auth plugin runs when the Nuxt test app starts.
  getAuthConfig: vi.fn(async () => ({ auth_enabled: false })),
}))

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => api,
}))

function deferred() {
  let resolve!: (value: ActionResult) => void
  let reject!: (reason: unknown) => void
  const promise = new Promise<ActionResult>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

const delivered = (): ActionResult => ({
  action_type: 'slack.notify',
  status: 'success',
  duration_ms: 10,
})

function urlInput(wrapper: Awaited<ReturnType<typeof mountSuspended>>) {
  return wrapper.find('input[type="url"]')
}

function nameInput(wrapper: Awaited<ReturnType<typeof mountSuspended>>) {
  return wrapper.find('input[placeholder="#payments"]')
}

function testButton(wrapper: Awaited<ReturnType<typeof mountSuspended>>) {
  return wrapper.findAll('button').find(b => b.text().includes('Test'))!
}

async function fillForm(wrapper: Awaited<ReturnType<typeof mountSuspended>>, url: string) {
  await nameInput(wrapper).setValue('payments')
  await urlInput(wrapper).setValue(url)
}

describe('SlackWebhookForm test button', () => {
  it('shows the result of a test on the URL it was sent from', async () => {
    const wrapper = await mountSuspended(SlackWebhookForm)
    await fillForm(wrapper, 'https://hooks.slack.com/services/T/A/one')
    const pending = deferred()
    api.testSlackWebhook.mockReturnValueOnce(pending.promise)
    await testButton(wrapper).trigger('click')

    pending.resolve(delivered())
    await flushPromises()

    expect(api.testSlackWebhook).toHaveBeenCalledWith({ webhook_url: 'https://hooks.slack.com/services/T/A/one' })
    expect(wrapper.text()).toContain('Delivered')
  })

  it('ignores a successful result whose URL was changed before it finished', async () => {
    const wrapper = await mountSuspended(SlackWebhookForm)
    await fillForm(wrapper, 'https://hooks.slack.com/services/T/A/one')
    const pending = deferred()
    api.testSlackWebhook.mockReturnValueOnce(pending.promise)
    await testButton(wrapper).trigger('click')

    await urlInput(wrapper).setValue('https://hooks.slack.com/services/T/B/two')
    pending.resolve(delivered())
    await flushPromises()

    expect(wrapper.text()).not.toContain('Delivered')
  })

  it('ignores a failed result whose URL was changed before it finished', async () => {
    const wrapper = await mountSuspended(SlackWebhookForm)
    await fillForm(wrapper, 'https://hooks.slack.com/services/T/A/one')
    const pending = deferred()
    api.testSlackWebhook.mockReturnValueOnce(pending.promise)
    await testButton(wrapper).trigger('click')

    await urlInput(wrapper).setValue('https://hooks.slack.com/services/T/B/two')
    pending.reject(new Error('boom'))
    await flushPromises()

    expect(wrapper.text()).not.toContain('boom')
    expect(wrapper.text()).not.toContain('The test failed')
  })

  it('shows the failure message of a rejected test on the unchanged URL', async () => {
    const wrapper = await mountSuspended(SlackWebhookForm)
    await fillForm(wrapper, 'https://hooks.slack.com/services/T/A/one')
    const pending = deferred()
    api.testSlackWebhook.mockReturnValueOnce(pending.promise)
    await testButton(wrapper).trigger('click')

    pending.reject(new Error('boom'))
    await flushPromises()

    expect(wrapper.text()).toContain('boom')
  })
})
