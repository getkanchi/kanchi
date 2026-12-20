/**
 * The browser's client for the Kanchi API: the generated client from
 * src/types/api.ts (`npm run generate:api`) plus authentication headers and a
 * token refresh on 401. Request and response types are the generated ones;
 * the few declared here are for endpoints whose response the backend does not
 * describe in its schema.
 */
import type { AxiosRequestConfig } from 'axios'
import { Api } from '../src/types/api'
import type { ActionResult, ActionTestRequest, SlackWebhookTestRequest } from '~/types/workflow'
import type {
  AppConfigSnapshot,
  AppSetting,
  AppSettingUpdate,
  AuthConfigResponse,
  DashboardOverview,
  DataRetentionConfig,
  EnvironmentCreate,
  EnvironmentResponse,
  EnvironmentUpdate,
  LoginResponse,
  QueueDetail,
  QueueListResponse,
  RerunPreflightResponse,
  RerunSubmitItem,
  RetentionCleanupResponse,
  TaskActionDetail,
  TaskActionListResponse,
  TaskActionType,
  TaskDailyStatsResponse,
  TaskEvent,
  TaskListResponse,
  TaskProgressSnapshot,
  TaskRegistryResponse,
  TaskRegistryStats,
  TaskRegistryUpdate,
  TaskTimelineResponse,
  UserInfo,
  UserSessionResponse,
  UserSessionUpdate,
  WorkerInfo,
} from '../src/types/api'
import type { HealthData } from '~/stores/health'
import { useBackendUrls } from '~/composables/useBackendUrls'

export type {
  AppConfigSnapshot,
  AppSetting,
  AppSettingUpdate,
  AuthConfigResponse,
  AuthTokens,
  DashboardOverview,
  DataRetentionConfig,
  EnvironmentCreate,
  EnvironmentResponse,
  EnvironmentUpdate,
  FailingTaskOverview,
  LoginResponse,
  OverviewSeries,
  QueueAttention,
  QueueBrokerStatus,
  QueueDetail,
  QueueListResponse,
  QueueSample,
  QueueSummary,
  RerunInputBaseline,
  RerunInputIssue,
  RerunKind,
  RerunPreflightItem,
  RerunPreflightResponse,
  RerunQueueSource,
  RerunReviewState,
  RerunSubmissionTarget,
  RerunSubmitDecision,
  RerunSubmitItem,
  RetentionCleanupResponse,
  RetentionCleanupResult,
  RetentionLastRun,
  RetentionScheduleConfig,
  StepDefinition,
  TaskActionDetail,
  TaskActionItem,
  TaskActionItemOutcome,
  TaskActionListResponse,
  TaskActionStatus,
  TaskActionSummary,
  TaskActionType,
  TaskDailyStatsResponse,
  TaskEvent,
  TaskIssueConfig,
  TaskListPagination,
  TaskListResponse,
  TaskProgressEvent,
  TaskProgressSnapshot,
  TaskRegistryResponse,
  TaskRegistryStats,
  TaskRegistryUpdate,
  TaskTimelineResponse,
  TimelineBucket,
  UserInfo,
  UserSessionResponse,
  UsualRange,
  UserSessionUpdate,
  WorkerInfo,
  WorkflowListItem,
  WorkflowRunMark,
} from '../src/types/api'

export type AuthProvider = 'google' | 'github'

/** Query of GET /api/events/recent, as the generated client declares it. */
export type TaskListQuery = NonNullable<Parameters<Api<unknown>['api']['getRecentEventsApiEventsRecentGet']>[0]>

/** POST and DELETE /api/tasks/{task_id}/resolve (no response model in the schema). */
export interface TaskResolution {
  task_id: string
  resolved: boolean
  resolved_by: string | null
  resolved_at: string | null
}

/** GET /api/auth/oauth/{provider}/authorize (no response model in the schema). */
export interface OAuthAuthorization {
  authorization_url: string
  state: string
}

/** GET /api/registry/tasks/{task_name}/trend (the schema says only "an object"). */
export interface TaskTrendSummary {
  task_name: string
  days: number
  start_date: string
  end_date: string
  total_executions: number
  total_succeeded: number
  total_failed: number
  avg_success_rate: number
  avg_failure_rate: number
  avg_runtime?: number | null
}

/** Path segments go into the URL as they are in the generated client; escape them here. */
const segment = encodeURIComponent

/** A request header that tells the interceptor to leave out the session (see below). */
const ALL_ENVIRONMENTS = 'X-Kanchi-All-Environments'

export class ApiService {
  private api: Api<unknown>

  private accessToken: string | null = null

  private sessionId: string | null = null

  private onUnauthorized: (() => Promise<boolean>) | null = null

  constructor(baseURL: string) {
    // The axios-generated Api class expects configuration directly
    this.api = new Api({
      baseURL,
      headers: {
        'Content-Type': 'application/json',
      },
    })

    this.api.instance.interceptors.request.use((config) => {
      // A request marked ALL_ENVIRONMENTS goes without the session, so the server applies no
      // environment to it; the marker itself is not sent.
      if (config.headers[ALL_ENVIRONMENTS]) {
        config.headers.delete(ALL_ENVIRONMENTS)
      } else if (this.sessionId) {
        config.headers['X-Session-Id'] = this.sessionId
      }
      if (this.accessToken) {
        config.headers['Authorization'] = `Bearer ${this.accessToken}`
      }
      return config
    })

    this.api.instance.interceptors.response.use(
      response => response,
      async (error) => {
        const status = error?.response?.status
        const requestConfig = (error?.config ?? {}) as AxiosRequestConfig & { __isRetryRequest?: boolean }

        // A refused refresh must not try to refresh again: with a dead refresh token that
        // would call /api/auth/refresh without end.
        const isRefresh = String(requestConfig.url ?? '').includes('/api/auth/refresh')
        if (status === 401 && this.onUnauthorized && !requestConfig.__isRetryRequest && !isRefresh) {
          requestConfig.__isRetryRequest = true
          const refreshed = await this.onUnauthorized()
          if (refreshed) {
            return this.api.instance.request(requestConfig)
          }
        }

        return Promise.reject(error)
      },
    )
  }

  setAuthContext(accessToken: string | null, sessionId: string | null) {
    this.accessToken = accessToken
    this.sessionId = sessionId
  }

  clearAuthContext() {
    this.accessToken = null
    this.sessionId = null
  }

  registerUnauthorizedHandler(handler: (() => Promise<boolean>) | null) {
    this.onUnauthorized = handler
  }

  getSessionId(): string | null {
    return this.sessionId
  }

  getAccessToken(): string | null {
    return this.accessToken
  }

  // Configuration endpoints
  async getAppConfig(): Promise<AppConfigSnapshot> {
    return (await this.api.api.getConfigSnapshotApiConfigGet()).data
  }

  async listSettings(): Promise<AppSetting[]> {
    return (await this.api.api.listSettingsApiConfigSettingsGet()).data
  }

  async upsertSetting(key: string, payload: AppSettingUpdate): Promise<AppSetting> {
    return (await this.api.api.upsertSettingApiConfigSettingsKeyPut(segment(key), payload)).data
  }

  async deleteSetting(key: string): Promise<void> {
    await this.api.api.deleteSettingApiConfigSettingsKeyDelete(segment(key))
  }

  async getRetentionConfig(): Promise<DataRetentionConfig> {
    return (await this.api.api.getRetentionPolicyApiConfigRetentionGet()).data
  }

  async runRetentionCleanup(dryRun = true): Promise<RetentionCleanupResponse> {
    return (await this.api.api.runRetentionCleanupApiConfigRetentionCleanupPost({ dry_run: dryRun })).data
  }

  // Authentication
  async getAuthConfig(): Promise<AuthConfigResponse> {
    return (await this.api.api.fetchAuthConfigApiAuthConfigGet()).data
  }

  async loginWithBasic(username: string, password: string, sessionId?: string): Promise<LoginResponse> {
    return (await this.api.api.basicLoginApiAuthBasicLoginPost({
      username,
      password,
      session_id: sessionId,
    })).data
  }

  async refreshAuthToken(refreshToken: string): Promise<LoginResponse> {
    return (await this.api.api.refreshTokensApiAuthRefreshPost({ refresh_token: refreshToken })).data
  }

  async logout(sessionId?: string): Promise<void> {
    await this.api.api.logoutApiAuthLogoutPost({ session_id: sessionId })
  }

  async getCurrentUser(): Promise<UserInfo> {
    return (await this.api.api.getCurrentUserApiAuthMeGet()).data
  }

  async getOAuthAuthorizationUrl(
    provider: AuthProvider,
    params?: { redirectTo?: string, sessionId?: string },
  ): Promise<OAuthAuthorization> {
    const response = await this.api.api.oauthAuthorizeApiAuthOauthProviderAuthorizeGet(provider, {
      redirect_to: params?.redirectTo,
      session_id: params?.sessionId,
    })
    return response.data as OAuthAuthorization
  }

  // Tasks
  async getRecentEvents(params?: TaskListQuery): Promise<TaskListResponse> {
    return (await this.api.api.getRecentEventsApiEventsRecentGet(params)).data
  }

  async getTaskEvents(taskId: string): Promise<TaskEvent[]> {
    return (await this.api.api.getTaskEventsApiEventsTaskIdGet(segment(taskId))).data
  }

  async getTaskProgress(taskId: string): Promise<TaskProgressSnapshot> {
    return (await this.api.api.getTaskProgressApiTasksTaskIdProgressGet(segment(taskId))).data
  }

  async getActiveTasks(): Promise<TaskEvent[]> {
    return (await this.api.api.getActiveTasksApiTasksActiveGet()).data
  }

  async resolveTask(taskId: string, resolvedBy?: string | null): Promise<TaskResolution> {
    const response = await this.api.api.resolveTaskApiTasksTaskIdResolvePost(
      segment(taskId),
      resolvedBy ? { resolved_by: resolvedBy } : null,
    )
    return response.data as TaskResolution
  }

  async clearTaskResolution(taskId: string): Promise<TaskResolution> {
    const response = await this.api.api.clearTaskResolutionApiTasksTaskIdResolveDelete(segment(taskId))
    return response.data as TaskResolution
  }

  /** The dashboard's measurements for one range, each beside its usual range. */
  /** The overview's buckets follow this browser's clock: round local times, local days. */
  async getTaskOverview(range: DashboardOverview['range']): Promise<DashboardOverview> {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || undefined
    return (await this.api.api.getTaskOverviewApiTasksOverviewGet({ range, tz })).data
  }

  async getOrphanedTasks(): Promise<TaskEvent[]> {
    return (await this.api.api.getOrphanedTasksApiTasksOrphanedGet()).data
  }

  async getRecentFailedTasks(params?: { hours?: number, limit?: number, include_retried?: boolean }): Promise<TaskEvent[]> {
    return (await this.api.api.getRecentFailedTasksApiTasksFailedRecentGet(params)).data
  }

  async getTaskFailures(taskName: string, hours: number = 24, limit: number = 10): Promise<TaskEvent[]> {
    const startTime = new Date(Date.now() - hours * 3600000).toISOString()
    const response = await this.getRecentEvents({
      filters: `task:is:${taskName};state:is:FAILED`,
      start_time: startTime,
      sort_by: 'timestamp',
      sort_order: 'desc',
      limit,
      aggregate: false,
    })
    return response.data
  }

  // Task actions (rerun, resolve, unresolve)
  async preflightTaskActionRerun(taskIds: string[]): Promise<RerunPreflightResponse> {
    return (await this.api.api.preflightRerunReviewApiTaskActionsRerunPreflightPost({ task_ids: taskIds })).data
  }

  async submitRerunReview(items: RerunSubmitItem[]): Promise<TaskActionDetail> {
    return (await this.api.api.submitRerunReviewApiTaskActionsRerunPost({ items })).data
  }

  async createTaskAction(actionType: TaskActionType, taskIds: string[]): Promise<TaskActionDetail> {
    return (await this.api.api.createTaskActionApiTaskActionsPost({ action_type: actionType, task_ids: taskIds })).data
  }

  async listTaskActions(params?: { limit?: number }): Promise<TaskActionListResponse> {
    return (await this.api.api.listTaskActionsApiTaskActionsGet(params)).data
  }

  async getTaskAction(actionId: string): Promise<TaskActionDetail> {
    return (await this.api.api.getTaskActionApiTaskActionsActionIdGet(segment(actionId))).data
  }

  async getTaskActionConfig(): Promise<{ max_selection_size: number }> {
    return (await this.api.api.getTaskActionConfigApiTaskActionsConfigGet()).data
  }

  /** Rerun one task as it ran, without review (POST /api/tasks/{task_id}/rerun). */
  async rerunTask(taskId: string): Promise<TaskActionDetail> {
    return (await this.api.api.rerunSingleTaskApiTasksTaskIdRerunPost(segment(taskId))).data
  }

  // Workers
  async getWorkers(): Promise<WorkerInfo[]> {
    return (await this.api.api.getWorkersApiWorkersGet()).data
  }

  async getWorker(hostname: string): Promise<WorkerInfo> {
    return (await this.api.api.getWorkerApiWorkersHostnameGet(segment(hostname))).data
  }

  // Queues (depth as the ingesting process last read it from the broker)
  async getQueues(): Promise<QueueListResponse> {
    return (await this.api.api.listQueuesApiQueuesGet()).data
  }

  /** Every queue Kanchi knows, whichever environment this browser shows (the environment editor matches patterns against all of them). */
  async getAllQueues(): Promise<QueueListResponse> {
    return (await this.api.api.listQueuesApiQueuesGet({ headers: { [ALL_ENVIRONMENTS]: '1' } })).data
  }

  async getQueue(name: string): Promise<QueueDetail> {
    return (await this.api.api.getQueueApiQueuesNameGet(segment(name))).data
  }

  // Health (the backend declares no response model; see stores/health.ts)
  async healthCheck(): Promise<HealthData> {
    return (await this.api.api.healthCheckApiHealthGet()).data as HealthData
  }

  async healthDetailsCheck(): Promise<HealthData> {
    return (await this.api.api.healthDetailsApiHealthDetailsGet()).data as HealthData
  }

  // Task registry
  async getRegistryTasks(params?: { tag?: string, name?: string }): Promise<TaskRegistryResponse[]> {
    return (await this.api.api.listTasksApiRegistryTasksGet(params)).data
  }

  async getRegistryTask(taskName: string): Promise<TaskRegistryResponse> {
    return (await this.api.api.getTaskApiRegistryTasksTaskNameGet(segment(taskName))).data
  }

  async updateRegistryTask(taskName: string, update: TaskRegistryUpdate): Promise<TaskRegistryResponse> {
    return (await this.api.api.updateTaskApiRegistryTasksTaskNamePut(segment(taskName), update)).data
  }

  async getRegistryTaskStats(taskName: string, hours: number = 24): Promise<TaskRegistryStats> {
    return (await this.api.api.getTaskStatsApiRegistryTasksTaskNameStatsGet(segment(taskName), { hours })).data
  }

  async getRegistryTaskTimeline(taskName: string, hours: number = 24, bucketSizeMinutes: number = 60): Promise<TaskTimelineResponse> {
    const response = await this.api.api.getTaskTimelineApiRegistryTasksTaskNameTimelineGet(segment(taskName), {
      hours,
      bucket_size_minutes: bucketSizeMinutes,
    })
    return response.data
  }

  async getRegistryTaskDailyStats(taskName: string, params?: { start_date?: string, end_date?: string, days?: number }): Promise<TaskDailyStatsResponse[]> {
    return (await this.api.api.getTaskDailyStatsApiRegistryTasksTaskNameDailyStatsGet(segment(taskName), params)).data
  }

  async getRegistryTaskTrend(taskName: string, days: number = 7): Promise<TaskTrendSummary> {
    const response = await this.api.api.getTaskTrendApiRegistryTasksTaskNameTrendGet(segment(taskName), { days })
    return response.data as TaskTrendSummary
  }

  async getRegistryTags(): Promise<string[]> {
    return (await this.api.api.getAllTagsApiRegistryTagsGet()).data
  }

  // Environments
  async getEnvironments(): Promise<EnvironmentResponse[]> {
    return (await this.api.api.listEnvironmentsApiEnvironmentsGet()).data
  }

  async createEnvironment(data: EnvironmentCreate): Promise<EnvironmentResponse> {
    return (await this.api.api.createEnvironmentApiEnvironmentsPost(data)).data
  }

  async updateEnvironment(id: string, data: EnvironmentUpdate): Promise<EnvironmentResponse> {
    return (await this.api.api.updateEnvironmentApiEnvironmentsEnvIdPatch(segment(id), data)).data
  }

  async deleteEnvironment(id: string): Promise<void> {
    await this.api.api.deleteEnvironmentApiEnvironmentsEnvIdDelete(segment(id))
  }

  // Sessions (the session ID header is sent explicitly: these run before setAuthContext knows it)
  async initializeSession(sessionId: string): Promise<UserSessionResponse> {
    return (await this.api.api.initializeSessionApiSessionsInitPost({ headers: { 'X-Session-Id': sessionId } })).data
  }

  async getCurrentSession(sessionId: string): Promise<UserSessionResponse> {
    return (await this.api.api.getCurrentSessionApiSessionsMeGet({ headers: { 'X-Session-Id': sessionId } })).data
  }

  async updateSession(sessionId: string, data: UserSessionUpdate): Promise<UserSessionResponse> {
    return (await this.api.api.updateCurrentSessionApiSessionsMePatch(data, { headers: { 'X-Session-Id': sessionId } })).data
  }

  async setSessionEnvironment(sessionId: string, environmentId: string): Promise<UserSessionResponse> {
    const response = await this.api.api.setSessionEnvironmentApiSessionsMeEnvironmentEnvironmentIdPost(
      segment(environmentId),
      { headers: { 'X-Session-Id': sessionId } },
    )
    return response.data
  }

  async clearSessionEnvironment(sessionId: string): Promise<UserSessionResponse> {
    return (await this.api.api.clearSessionEnvironmentApiSessionsMeEnvironmentDelete({ headers: { 'X-Session-Id': sessionId } })).data
  }

  // Workflow endpoints
  async getWorkflows(params?: {
    enabled_only?: boolean
    trigger_type?: string
    limit?: number
    offset?: number
  }): Promise<any[]> {
    const response = await this.api.request({
      path: '/api/workflows',
      method: 'GET',
      query: params,
    })
    return response.data
  }

  async getWorkflowMetadata(): Promise<any> {
    const response = await this.api.request({
      path: '/api/workflows/metadata',
      method: 'GET',
    })
    return response.data
  }

  async getWorkflow(workflowId: string): Promise<any> {
    const response = await this.api.request({
      path: `/api/workflows/${workflowId}`,
      method: 'GET',
    })
    return response.data
  }

  async createWorkflow(data: any): Promise<any> {
    const response = await this.api.request({
      path: '/api/workflows',
      method: 'POST',
      body: data,
    })
    return response.data
  }

  async updateWorkflow(workflowId: string, data: any): Promise<any> {
    const response = await this.api.request({
      path: `/api/workflows/${workflowId}`,
      method: 'PUT',
      body: data,
    })
    return response.data
  }

  async deleteWorkflow(workflowId: string): Promise<void> {
    await this.api.request({
      path: `/api/workflows/${workflowId}`,
      method: 'DELETE',
    })
  }

  async getWorkflowExecutions(workflowId: string, params?: {
    limit?: number
    offset?: number
  }): Promise<any[]> {
    const response = await this.api.request({
      path: `/api/workflows/${workflowId}/executions`,
      method: 'GET',
      query: params,
    })
    return response.data
  }

  async getRecentWorkflowExecutions(params?: {
    status?: string
    limit?: number
    offset?: number
  }): Promise<any[]> {
    const response = await this.api.request({
      path: '/api/workflows/executions/recent',
      method: 'GET',
      query: params,
    })
    return response.data
  }

  async testWorkflow(workflowId: string, testContext: any, runActions = false): Promise<any> {
    const response = await this.api.request({
      path: `/api/workflows/${workflowId}/test`,
      method: 'POST',
      body: testContext,
      query: runActions ? { run_actions: true } : undefined,
    })
    return response.data
  }

  async testWorkflowAction(data: ActionTestRequest): Promise<ActionResult> {
    const response = await this.api.request({
      path: '/api/workflows/actions/test',
      method: 'POST',
      body: data,
    })
    return response.data
  }

  async testSlackWebhook(data: SlackWebhookTestRequest): Promise<ActionResult> {
    const response = await this.api.request({
      path: '/api/action-configs/test',
      method: 'POST',
      body: data,
    })
    return response.data
  }

  async getActionConfigs(params?: {
    action_type?: string
    limit?: number
    offset?: number
  }): Promise<any[]> {
    const response = await this.api.request({
      path: '/api/action-configs',
      method: 'GET',
      query: params,
    })
    return response.data
  }

  async getActionConfig(configId: string): Promise<any> {
    const response = await this.api.request({
      path: `/api/action-configs/${configId}`,
      method: 'GET',
    })
    return response.data
  }

  async createActionConfig(data: any): Promise<any> {
    const response = await this.api.request({
      path: '/api/action-configs',
      method: 'POST',
      body: data,
    })
    return response.data
  }

  async updateActionConfig(configId: string, data: any): Promise<any> {
    const response = await this.api.request({
      path: `/api/action-configs/${configId}`,
      method: 'PUT',
      body: data,
    })
    return response.data
  }

  async deleteActionConfig(configId: string): Promise<void> {
    await this.api.request({
      path: `/api/action-configs/${configId}`,
      method: 'DELETE',
    })
  }
}

let apiService: ApiService | null = null

export function useApiService(): ApiService {
  if (!apiService) {
    const { apiUrl } = useBackendUrls()
    apiService = new ApiService(apiUrl)
  }
  return apiService
}
