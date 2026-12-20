/**
 * Workflow automation types
 * Based on backend Pydantic models from WORKFLOW_SYSTEM_PLAN.md
 */
import type { WorkflowRunMark } from '../src/types/api'

// ==================== Condition Types ====================

export type ConditionOperator
  = | 'equals'
    | 'not_equals'
    | 'in'
    | 'not_in'
    | 'matches'
    | 'gt'
    | 'lt'
    | 'gte'
    | 'lte'
    | 'contains'
    | 'starts_with'
    | 'ends_with'

export interface Condition {
  field: string
  operator: ConditionOperator
  value: any
}

export interface ConditionGroup {
  operator: 'AND' | 'OR'
  conditions: Condition[]
}

// ==================== Trigger Types ====================

export interface TriggerConfig {
  type: string
  config?: Record<string, any>
}

// ==================== Circuit Breaker Types ====================

export interface CircuitBreakerConfig {
  enabled: boolean
  max_executions: number
  window_seconds: number
  context_field?: string
}

// ==================== Action Types ====================

export interface ActionConfig {
  type: string
  config_id?: string
  params: Record<string, any>
  continue_on_failure?: boolean
}

export interface ActionResult {
  action_type: string
  status: 'success' | 'failed' | 'skipped'
  result?: Record<string, any>
  error_message?: string
  duration_ms: number
}

// ==================== Workflow Types ====================

export interface WorkflowDefinition {
  id?: string
  name: string
  description?: string
  enabled: boolean
  trigger: TriggerConfig
  conditions?: ConditionGroup | null
  actions: ActionConfig[]
  priority: number
  max_executions_per_hour?: number
  cooldown_seconds: number
  circuit_breaker?: CircuitBreakerConfig
  created_at?: string
  updated_at?: string
  created_by?: string
  execution_count: number
  last_executed_at?: string
  success_count: number
  failure_count: number
  /** Only in the list (GET /api/workflows): the latest runs, newest first, at most 16. */
  recent_runs?: WorkflowRunMark[]
}

export interface WorkflowCreateRequest {
  name: string
  description?: string
  enabled: boolean
  trigger: TriggerConfig
  conditions?: ConditionGroup | null
  actions: ActionConfig[]
  priority?: number
  max_executions_per_hour?: number
  cooldown_seconds?: number
  circuit_breaker?: CircuitBreakerConfig
}

export interface WorkflowUpdateRequest {
  name?: string
  description?: string
  enabled?: boolean
  trigger?: TriggerConfig
  conditions?: ConditionGroup | null
  actions?: ActionConfig[]
  priority?: number
  max_executions_per_hour?: number
  cooldown_seconds?: number
  circuit_breaker?: CircuitBreakerConfig
}

// ==================== Workflow Execution Types ====================

export type WorkflowExecutionStatus
  = | 'pending'
    | 'running'
    | 'completed'
    | 'failed'
    | 'rate_limited'
    | 'circuit_open'

export interface WorkflowExecutionRecord {
  id: number
  workflow_id: string
  triggered_at: string
  trigger_type: string
  trigger_event: Record<string, any>
  status: WorkflowExecutionStatus
  actions_executed?: ActionResult[]
  error_message?: string
  stack_trace?: string
  started_at?: string
  completed_at?: string
  duration_ms?: number
  workflow_snapshot?: Record<string, any>
}

// ==================== Action Config Types ====================

export interface ActionConfigDefinition {
  id?: string
  name: string
  description?: string
  action_type: string
  config: Record<string, any>
  created_at?: string
  updated_at?: string
  created_by?: string
  usage_count: number
  last_used_at?: string
}

export interface ActionConfigCreateRequest {
  name: string
  description?: string
  action_type: string
  config: Record<string, any>
}

export interface ActionConfigUpdateRequest {
  name?: string
  description?: string
  config?: Record<string, any>
}

// ==================== Metadata Types ====================

export interface TriggerMetadata {
  type: string
  label: string
  description: string
  category: 'task' | 'worker' | 'schedule'
}

/** One parameter of an action, as GET /api/workflows/metadata describes it. */
export interface ActionParamMetadata {
  name: string
  label: string
  kind: 'config' | 'string' | 'template' | 'number' | 'boolean' | 'select'
  required?: boolean
  default?: string | number | boolean | null
  help?: string
  placeholder?: string
  options?: { value: string, label: string }[]
  /** For kind "config": the action type of the stored destination it refers to. */
  config_type?: string
  minimum?: number
  maximum?: number
  integer?: boolean
  advanced?: boolean
}

export interface ActionTypeMetadata {
  type: string
  label: string
  description?: string
  category?: string
  /** Whether the action can be sent once from the builder with a sample event. */
  testable?: boolean
  params?: ActionParamMetadata[]
}

export interface ConditionFieldMetadata {
  field: string
  label: string
  type: 'string' | 'number'
  triggers: string[]
  note?: string
}

export interface WorkflowMetadata {
  triggers: TriggerMetadata[]
  actions: ActionTypeMetadata[]
  condition_fields?: ConditionFieldMetadata[]
  operators?: { string: ConditionOperator[], number: ConditionOperator[] }
}

// ==================== UI Helper Types ====================

export interface WorkflowTestRequest {
  workflow_id: string
  test_context: Record<string, any>
}

export interface WorkflowTestResponse {
  workflow_id: string
  workflow_name: string
  test_context: Record<string, any>
  conditions_met: boolean
  would_execute: boolean
  actions: string[]
  /** Present when the test ran the actions (run_actions=true) and the conditions matched. */
  action_results?: ActionResult[]
}

export interface ActionTestRequest {
  type: string
  params: ActionConfig['params']
  trigger_type?: string
}

export interface SlackWebhookTestRequest {
  webhook_url?: string
  config_id?: string
}
