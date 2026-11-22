import { afterEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'
import TimeDisplay from '~/components/TimeDisplay.vue'
import { sharedClockState } from '~/composables/useTimeRefresh'
import { formatClock } from '~/composables/useDateTimeFormatters'

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => ({ getAuthConfig: async () => ({ auth_enabled: false }) }),
}))

const Many = defineComponent({
  props: { count: { type: Number, required: true } },
  setup(props) {
    return () => h('div', Array.from({ length: props.count }, (_, i) =>
      h(TimeDisplay, { key: i, timestamp: new Date(Date.now() - i * 1000).toISOString() })))
  },
})

describe('TimeDisplay', () => {
  afterEach(() => {
    vi.restoreAllMocks()
    vi.useRealTimers()
  })

  it('shares one interval and one visibility listener across every instance', () => {
    const setIntervalSpy = vi.spyOn(globalThis, 'setInterval')
    const listenerSpy = vi.spyOn(document, 'addEventListener')

    const wrapper = mount(Many, { props: { count: 200 } })
    expect(sharedClockState()).toEqual({ subscribers: 200, running: true })
    expect(setIntervalSpy).toHaveBeenCalledTimes(1)
    expect(listenerSpy.mock.calls.filter(([type]) => type === 'visibilitychange')).toHaveLength(1)

    wrapper.unmount()
    expect(sharedClockState()).toEqual({ subscribers: 0, running: false })
  })

  it('updates relative times as the shared clock ticks', async () => {
    vi.useFakeTimers()
    vi.setSystemTime(new Date('2026-12-01T12:00:00Z'))
    const wrapper = mount(TimeDisplay, { props: { timestamp: '2026-12-01T11:59:50Z', layout: 'inline' } })
    expect(wrapper.text()).toContain('10s ago')

    await vi.advanceTimersByTimeAsync(60_000)
    expect(wrapper.text()).toContain('1m ago')
    wrapper.unmount()
  })

  it('formats wall-clock times on the 24-hour clock, like the task tables', () => {
    expect(formatClock(new Date(2026, 11, 1, 15, 2, 39))).toBe('15:02:39')
  })
})
