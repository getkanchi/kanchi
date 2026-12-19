import { describe, expect, it } from 'vitest'
import { missingParamWords } from '~/components/workflows/actionParams'
import metadata from '../e2e-mocked/fixtures/workflow-metadata.json'
import type { ActionTypeMetadata } from '~/types/workflow'

const catalog = metadata.actions as ActionTypeMetadata[]

describe('missingParamWords', () => {
  it('names the required parameters an action lacks, for "it needs its …"', () => {
    expect(missingParamWords({ type: 'slack.notify', params: {} }, catalog)).toEqual(['Slack webhook', 'message'])
    expect(missingParamWords({ type: 'slack.notify', params: { config_id: 'c1', template: '  ' } }, catalog)).toEqual(['message'])
  })

  it('says nothing for a complete action, one with only optional parameters, or an unknown kind', () => {
    expect(missingParamWords({ type: 'slack.notify', params: { config_id: 'c1', template: 'x' } }, catalog)).toEqual([])
    expect(missingParamWords({ type: 'task.retry', params: {} }, catalog)).toEqual([])
    expect(missingParamWords({ type: 'unknown', params: {} }, catalog)).toEqual([])
  })
})
