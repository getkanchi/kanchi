import { defineStore } from 'pinia'
import { ref, computed } from 'vue'
import { useApiService } from '../services/apiClient'
import { mergeRunMarks } from '../utils/workflowRuns'
import type {
  WorkflowDefinition,
  WorkflowCreateRequest,
  WorkflowUpdateRequest,
  WorkflowExecutionRecord,
  ActionConfigDefinition,
  ActionConfigCreateRequest,
  ActionConfigUpdateRequest,
  ActionResult,
  ActionTestRequest,
  SlackWebhookTestRequest,
  ActionTypeMetadata,
  ConditionFieldMetadata,
  ConditionOperator,
  TriggerMetadata,
  WorkflowMetadata,
  WorkflowTestResponse,
} from '~/types/workflow'

/** The API's own message (FastAPI `detail`) when there is one, so a 400 says what is wrong. */
function errorMessage(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  if (typeof detail === 'string' && detail) return detail
  if (Array.isArray(detail) && detail[0]?.msg) return String(detail[0].msg)
  return err instanceof Error ? err.message : fallback
}

export const useWorkflowsStore = defineStore('workflows', () => {
  const apiService = useApiService()

  const workflows = ref<WorkflowDefinition[]>([])
  const currentWorkflow = ref<WorkflowDefinition | null>(null)
  const executions = ref<WorkflowExecutionRecord[]>([])
  const actionConfigs = ref<ActionConfigDefinition[]>([])
  const triggerCatalog = ref<TriggerMetadata[]>([])
  const actionCatalog = ref<ActionTypeMetadata[]>([])
  const conditionFields = ref<ConditionFieldMetadata[]>([])
  const conditionOperators = ref<{ string: ConditionOperator[], number: ConditionOperator[] }>({
    string: [],
    number: [],
  })
  const metadataLoaded = ref(false)

  const isLoading = ref(false)
  const error = ref<string | null>(null)

  // Pages that follow live runs, and the runs that arrived during each list fetch in flight.
  const runHandlers = new Set<(runs: WorkflowExecutionRecord[]) => void>()
  const runsDuringFetch = new Set<WorkflowExecutionRecord[]>()

  const enabledWorkflows = computed(() =>
    workflows.value.filter(w => w.enabled),
  )

  const activeWorkflowsCount = computed(() => enabledWorkflows.value.length)

  const workflowsByTrigger = computed(() => {
    const grouped: Record<string, WorkflowDefinition[]> = {}
    workflows.value.forEach((workflow) => {
      const trigger = workflow.trigger.type
      if (!grouped[trigger]) {
        grouped[trigger] = []
      }
      grouped[trigger].push(workflow)
    })
    return grouped
  })

  async function fetchWorkflowMetadata(force = false) {
    if (metadataLoaded.value && !force) return
    try {
      const metadata: WorkflowMetadata = await apiService.getWorkflowMetadata()
      triggerCatalog.value = metadata.triggers || []
      actionCatalog.value = metadata.actions || []
      conditionFields.value = metadata.condition_fields || []
      conditionOperators.value = metadata.operators || { string: [], number: [] }
      metadataLoaded.value = true
    } catch (err) {
      error.value = errorMessage(err, 'Failed to load workflow metadata')
      throw err
    }
  }

  async function fetchWorkflows(params?: {
    enabled_only?: boolean
    trigger_type?: string
  }) {
    // Runs that arrive while the list is fetched go on top of the answer, which may predate them.
    const arrived: WorkflowExecutionRecord[] = []
    runsDuringFetch.add(arrived)
    try {
      isLoading.value = true
      error.value = null
      const fetched = await apiService.getWorkflows(params)
      workflows.value = arrived.length ? withRuns(fetched, arrived) : fetched
    } catch (err) {
      error.value = errorMessage(err, 'Failed to fetch workflows')
      throw err
    } finally {
      runsDuringFetch.delete(arrived)
      isLoading.value = false
    }
  }

  async function fetchWorkflow(workflowId: string) {
    try {
      isLoading.value = true
      error.value = null
      const workflow = await apiService.getWorkflow(workflowId)
      currentWorkflow.value = workflow
      return workflow
    } catch (err) {
      error.value = errorMessage(err, 'Failed to fetch workflow')
      currentWorkflow.value = null
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function createWorkflow(data: WorkflowCreateRequest) {
    try {
      isLoading.value = true
      error.value = null
      const workflow = await apiService.createWorkflow(data)
      workflows.value.unshift(workflow)
      return workflow
    } catch (err) {
      error.value = errorMessage(err, 'Failed to create workflow')
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function updateWorkflow(workflowId: string, data: WorkflowUpdateRequest) {
    try {
      isLoading.value = true
      error.value = null
      const updated = await apiService.updateWorkflow(workflowId, data)

      const index = workflows.value.findIndex(w => w.id === workflowId)
      if (index !== -1) {
        // A single workflow comes back without its latest runs; keep the ones the list has.
        workflows.value[index] = { ...workflows.value[index], ...updated }
      }

      if (currentWorkflow.value?.id === workflowId) {
        currentWorkflow.value = updated
      }

      return updated
    } catch (err) {
      error.value = errorMessage(err, 'Failed to update workflow')
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function deleteWorkflow(workflowId: string) {
    try {
      isLoading.value = true
      error.value = null
      await apiService.deleteWorkflow(workflowId)

      workflows.value = workflows.value.filter(w => w.id !== workflowId)

      if (currentWorkflow.value?.id === workflowId) {
        currentWorkflow.value = null
      }
    } catch (err) {
      error.value = errorMessage(err, 'Failed to delete workflow')
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function toggleWorkflow(workflowId: string) {
    const workflow = workflows.value.find(w => w.id === workflowId)
    if (!workflow) return

    return updateWorkflow(workflowId, { enabled: !workflow.enabled })
  }

  async function fetchWorkflowExecutions(workflowId: string, params?: {
    limit?: number
    offset?: number
  }) {
    try {
      isLoading.value = true
      error.value = null
      executions.value = await apiService.getWorkflowExecutions(workflowId, params)
    } catch (err) {
      error.value = errorMessage(err, 'Failed to fetch executions')
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function fetchRecentExecutions(params?: {
    status?: string
    limit?: number
  }) {
    try {
      isLoading.value = true
      error.value = null
      executions.value = await apiService.getRecentWorkflowExecutions(params)
    } catch (err) {
      error.value = errorMessage(err, 'Failed to fetch recent executions')
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function testWorkflow(
    workflowId: string,
    testContext: Record<string, unknown>,
    runActions = false,
  ): Promise<WorkflowTestResponse> {
    try {
      error.value = null
      return await apiService.testWorkflow(workflowId, testContext, runActions)
    } catch (err) {
      throw new Error(errorMessage(err, 'Failed to test workflow'), { cause: err })
    }
  }

  /** Send one action once with a sample event; the result says whether it was delivered. */
  async function testAction(request: ActionTestRequest): Promise<ActionResult> {
    try {
      return await apiService.testWorkflowAction(request)
    } catch (err) {
      throw new Error(errorMessage(err, 'Failed to send the test'), { cause: err })
    }
  }

  /** Send a test message to a Slack webhook before it is saved. */
  async function testSlackWebhook(request: SlackWebhookTestRequest): Promise<ActionResult> {
    try {
      return await apiService.testSlackWebhook(request)
    } catch (err) {
      throw new Error(errorMessage(err, 'Failed to send the test'), { cause: err })
    }
  }

  function conditionFieldsFor(triggerType: string | undefined): ConditionFieldMetadata[] {
    if (!triggerType) return []
    return conditionFields.value.filter(field => field.triggers.includes(triggerType))
  }

  async function fetchActionConfigs(params?: { action_type?: string }) {
    try {
      isLoading.value = true
      error.value = null
      const loaded: ActionConfigDefinition[] = await apiService.getActionConfigs(params)
      // Loading one type replaces only that type: the builder may need more than one kind
      // of destination at the same time.
      actionConfigs.value = params?.action_type
        ? [...actionConfigs.value.filter(c => c.action_type !== params.action_type), ...loaded]
        : loaded
    } catch (err) {
      error.value = errorMessage(err, 'Failed to fetch action configs')
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function createActionConfig(data: ActionConfigCreateRequest) {
    try {
      isLoading.value = true
      error.value = null
      const config = await apiService.createActionConfig(data)
      actionConfigs.value.unshift(config)
      return config
    } catch (err) {
      error.value = errorMessage(err, 'Failed to create action config')
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function updateActionConfig(configId: string, data: ActionConfigUpdateRequest) {
    try {
      isLoading.value = true
      error.value = null
      const updated = await apiService.updateActionConfig(configId, data)

      const index = actionConfigs.value.findIndex(c => c.id === configId)
      if (index !== -1) {
        actionConfigs.value[index] = updated
      }

      return updated
    } catch (err) {
      error.value = errorMessage(err, 'Failed to update action config')
      throw err
    } finally {
      isLoading.value = false
    }
  }

  async function deleteActionConfig(configId: string) {
    try {
      isLoading.value = true
      error.value = null
      await apiService.deleteActionConfig(configId)
      actionConfigs.value = actionConfigs.value.filter(c => c.id !== configId)
    } catch (err) {
      error.value = errorMessage(err, 'Failed to delete action config')
      throw err
    } finally {
      isLoading.value = false
    }
  }

  // ==================== Live runs ====================

  /** Run `handler` with each batch of live runs (a page that shows one workflow listens here). */
  function onRuns(handler: (runs: WorkflowExecutionRecord[]) => void) {
    runHandlers.add(handler)
    return () => {
      runHandlers.delete(handler)
    }
  }

  /** Each workflow with its runs among `runs` merged into its run marks. */
  function withRuns(list: WorkflowDefinition[], runs: WorkflowExecutionRecord[]): WorkflowDefinition[] {
    const byWorkflow = new Map<string, WorkflowExecutionRecord[]>()
    for (const run of runs) byWorkflow.set(run.workflow_id, [...(byWorkflow.get(run.workflow_id) ?? []), run])
    return list.map((workflow) => {
      const mine = workflow.id ? byWorkflow.get(workflow.id) : undefined
      return mine ? { ...workflow, recent_runs: mergeRunMarks(workflow.recent_runs ?? [], mine) } : workflow
    })
  }

  /** Live runs from the WebSocket: each the run's full current state, merged by id. */
  function applyLiveRuns(runs: WorkflowExecutionRecord[]) {
    for (const arrived of runsDuringFetch) arrived.push(...runs)
    if (workflows.value.length) workflows.value = withRuns(workflows.value, runs)
    for (const handler of runHandlers) {
      try {
        handler(runs)
      } catch (err) {
        console.error('[Workflows] run handler failed:', err)
      }
    }
  }

  function clearError() {
    error.value = null
  }

  function setCurrentWorkflow(workflow: WorkflowDefinition | null) {
    currentWorkflow.value = workflow
  }

  return {
    workflows,
    currentWorkflow,
    executions,
    actionConfigs,
    isLoading,
    error,

    enabledWorkflows,
    activeWorkflowsCount,
    workflowsByTrigger,
    triggerCatalog,
    actionCatalog,
    conditionFields,
    conditionOperators,

    fetchWorkflows,
    fetchWorkflow,
    createWorkflow,
    updateWorkflow,
    deleteWorkflow,
    toggleWorkflow,
    fetchWorkflowExecutions,
    fetchRecentExecutions,
    applyLiveRuns,
    onRuns,
    testWorkflow,
    testAction,
    testSlackWebhook,
    conditionFieldsFor,
    fetchActionConfigs,
    createActionConfig,
    updateActionConfig,
    deleteActionConfig,
    fetchWorkflowMetadata,
    clearError,
    setCurrentWorkflow,
  }
})
