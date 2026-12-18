import { describe, expect, it } from 'vitest'
import { AxiosError, AxiosHeaders } from 'axios'
import { describeRequestError, isReadRequestError } from '~/utils/requestError'

function axiosError(status: number | null, method = 'get', data: unknown = {}) {
  const config = { method, headers: new AxiosHeaders() }
  const response = status === null
    ? undefined
    : { status, statusText: '', data, headers: {}, config }
  return new AxiosError(status === null ? 'Network Error' : `Request failed with status code ${status}`, status === null ? 'ERR_NETWORK' : 'ERR_BAD_RESPONSE', config, {}, response)
}

describe('describeRequestError', () => {
  it('calls a request without an answer unreachable', () => {
    expect(describeRequestError(axiosError(null))).toMatchObject({ kind: 'unreachable', status: null })
  })

  it('calls a proxy that cannot reach the backend unreachable', () => {
    for (const status of [502, 503, 504]) {
      expect(describeRequestError(axiosError(status)).kind).toBe('unreachable')
    }
  })

  it('tells a rejected request apart, with the reason for 401 and 403', () => {
    expect(describeRequestError(axiosError(401))).toMatchObject({ kind: 'rejected', status: 401 })
    expect(describeRequestError(axiosError(401)).summary).toMatch(/not signed in/)
    expect(describeRequestError(axiosError(403)).summary).toMatch(/may not/)
    expect(describeRequestError(axiosError(422, 'get', { detail: 'bad filter' }))).toMatchObject({ kind: 'rejected', detail: 'bad filter' })
  })

  it('calls a 500 a failure of the backend', () => {
    expect(describeRequestError(axiosError(500))).toMatchObject({ kind: 'failed', status: 500 })
  })

  it('calls anything else unknown', () => {
    expect(describeRequestError(new Error('boom'))).toMatchObject({ kind: 'unknown', detail: 'boom' })
  })

  it('recognises failed reads', () => {
    expect(isReadRequestError(axiosError(500, 'get'))).toBe(true)
    expect(isReadRequestError(axiosError(500, 'post'))).toBe(false)
    expect(isReadRequestError(new Error('x'))).toBe(false)
  })
})
