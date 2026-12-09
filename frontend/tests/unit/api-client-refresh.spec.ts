import { describe, expect, it } from 'vitest'
import type { InternalAxiosRequestConfig } from 'axios'
import { ApiService } from '~/services/apiClient'

/** Every request answers 401, as for a session that has ended. */
function refusingService() {
  const service = new ApiService('http://kanchi.test')
  const calls: string[] = []
  const instance = (service as unknown as { api: { instance: { defaults: { adapter: unknown } } } }).api.instance
  instance.defaults.adapter = async (config: InternalAxiosRequestConfig) => {
    calls.push(String(config.url))
    if (calls.length > 20) throw new Error('runaway')
    throw Object.assign(new Error('Request failed with status code 401'), {
      config,
      response: { status: 401, data: {}, headers: {}, config },
    })
  }
  return { service, calls }
}

describe('ApiService on 401', () => {
  it('refreshes once and does not try to refresh a refused refresh', async () => {
    const { service, calls } = refusingService()
    service.registerUnauthorizedHandler(async () => {
      try {
        await service.refreshAuthToken('dead-refresh-token')
        return true
      } catch {
        return false
      }
    })

    await expect(service.getCurrentUser()).rejects.toThrow('401')
    expect(calls.filter(url => url.includes('/api/auth/refresh'))).toHaveLength(1)
    expect(calls).toHaveLength(2)
  })
})
