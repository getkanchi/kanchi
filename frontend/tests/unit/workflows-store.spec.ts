import { beforeEach, describe, expect, it, vi } from 'vitest'
import { createPinia, setActivePinia } from 'pinia'
import { useWorkflowsStore } from '~/stores/workflows'
import metadata from '../e2e-mocked/fixtures/workflow-metadata.json'

const api = vi.hoisted(() => ({
  getWorkflowMetadata: vi.fn(),
  getActionConfigs: vi.fn(),
  createWorkflow: vi.fn(),
  testWorkflowAction: vi.fn(),
  // The auth plugin runs when the Nuxt test app starts.
  getAuthConfig: vi.fn(async () => ({ auth_enabled: false })),
}))

vi.mock('~/services/apiClient', async importOriginal => ({
  ...(await importOriginal<typeof import('~/services/apiClient')>()),
  useApiService: () => api,
}))

function apiError(status: number, detail: unknown) {
  return Object.assign(new Error(`Request failed with status code ${status}`), { response: { status, data: { detail } } })
}

describe('workflows store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
    vi.clearAllMocks()
  })

  it('shows the reason the API gives for refusing a workflow', async () => {
    api.createWorkflow.mockRejectedValueOnce(apiError(400, 'Action 1: Slack Notification: Slack webhook is required'))
    const store = useWorkflowsStore()
    await expect(store.createWorkflow({} as never)).rejects.toThrow()
    expect(store.error).toBe('Action 1: Slack Notification: Slack webhook is required')
  })

  it('turns a failed test send into an error with the API message', async () => {
    api.testWorkflowAction.mockRejectedValueOnce(apiError(400, 'Retry Task cannot be sent as a test'))
    const store = useWorkflowsStore()
    await expect(store.testAction({ type: 'task.retry', params: {} })).rejects.toThrow('Retry Task cannot be sent as a test')
  })

  it('loading one destination type keeps the others', async () => {
    const store = useWorkflowsStore()
    api.getActionConfigs.mockResolvedValueOnce([{ id: 's', name: 'S', action_type: 'slack.notify', config: {}, usage_count: 0 }])
    await store.fetchActionConfigs({ action_type: 'slack.notify' })
    api.getActionConfigs.mockResolvedValueOnce([{ id: 'w', name: 'W', action_type: 'pager.notify', config: {}, usage_count: 0 }])
    await store.fetchActionConfigs({ action_type: 'pager.notify' })
    expect(store.actionConfigs.map(c => c.id).sort()).toEqual(['s', 'w'])
  })

  it('offers only the condition fields a trigger provides', async () => {
    api.getWorkflowMetadata.mockResolvedValueOnce(metadata)
    const store = useWorkflowsStore()
    await store.fetchWorkflowMetadata()
    const failed = store.conditionFieldsFor('task.failed').map(f => f.field)
    expect(failed).toContain('exception_type')
    expect(failed).not.toContain('runtime')
    expect(store.conditionFieldsFor('task.succeeded').map(f => f.field)).toContain('runtime')
    expect(store.conditionFieldsFor('worker.offline').map(f => f.field)).toEqual(['hostname'])
    expect(store.conditionFieldsFor(undefined)).toEqual([])
    expect(store.conditionOperators.number).toContain('gt')
  })
})
