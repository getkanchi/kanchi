<template>
  <Sheet
    :open="isOpen"
    @update:open="handleClose"
  >
    <SheetContent
      side="right"
      class="w-[800px] max-w-[95vw] p-0 border-l border-border-subtle bg-background-base"
      :aria-describedby="undefined"
    >
      <SheetTitle class="sr-only">
        {{ task ? (task.human_readable_name || task.name) : 'Task type' }}
      </SheetTitle>
      <div
        v-if="task"
        class="h-full flex flex-col"
      >
        <!-- Header -->
        <div class="flex items-start justify-between p-5 border-b border-border-subtle bg-background-surface">
          <div class="flex-1 min-w-0 pr-4">
            <!-- Edit mode: human readable name -->
            <div
              v-if="isEditing"
              class="mb-2"
            >
              <label class="text-[10px] font-mono text-text-muted uppercase tracking-wider mb-1 block">Display Name</label>
              <input
                v-model="editForm.human_readable_name"
                type="text"
                class="w-full px-2 py-1 text-sm font-mono bg-background-base border border-border-subtle rounded text-text-primary focus:outline-none focus:border-primary"
                placeholder="Task display name"
              >
            </div>
            <h2
              v-else
              class="text-base font-mono font-semibold text-text-primary mb-1 truncate"
              :title="task.human_readable_name || task.name"
            >
              {{ task.human_readable_name || task.name }}
            </h2>

            <!-- Edit mode: description -->
            <div
              v-if="isEditing"
              class="mb-2"
            >
              <label class="text-[10px] font-mono text-text-muted uppercase tracking-wider mb-1 block">Description</label>
              <textarea
                v-model="editForm.description"
                rows="2"
                class="w-full px-2 py-1 text-xs bg-background-base border border-border-subtle rounded text-text-secondary leading-relaxed focus:outline-none focus:border-primary resize-none"
                placeholder="Task description"
              />
            </div>
            <p
              v-else-if="task.description"
              class="text-xs text-text-secondary leading-relaxed mb-2"
            >
              {{ task.description }}
            </p>

            <!-- Edit mode: tags -->
            <div
              v-if="isEditing"
              class="mb-2"
            >
              <label class="text-[10px] font-mono text-text-muted uppercase tracking-wider mb-1 block">Tags</label>
              <div class="flex flex-wrap gap-1.5 mb-2">
                <Tag
                  v-for="(tag, index) in editForm.tags"
                  :key="index"
                  size="xs"
                  colored
                  :text="tag"
                  removable
                  @remove="removeTag(index)"
                >
                  {{ tag }}
                </Tag>
              </div>
              <div class="flex gap-2">
                <input
                  v-model="newTag"
                  type="text"
                  class="flex-1 px-2 py-1 text-xs font-mono bg-background-base border border-border-subtle rounded text-text-primary focus:outline-none focus:border-primary"
                  placeholder="Add tag..."
                  @keyup.enter="addTag"
                >
                <Button
                  variant="outline"
                  size="sm"
                  class="text-xs"
                  @click="addTag"
                >
                  Add
                </Button>
              </div>
            </div>
            <div
              v-else-if="task.tags && task.tags.length > 0"
              class="flex flex-wrap gap-1.5"
            >
              <Tag
                v-for="tag in task.tags"
                :key="tag"
                size="xs"
                colored
                :text="tag"
              >
                {{ tag }}
              </Tag>
            </div>

            <!-- Edit mode: action buttons -->
            <div
              v-if="isEditing"
              class="flex gap-2 mt-3"
            >
              <Button
                :disabled="isSaving"
                variant="primary"
                size="sm"
                @click="saveChanges"
              >
                {{ isSaving ? 'Saving...' : 'Save' }}
              </Button>
              <Button
                :disabled="isSaving"
                variant="outline"
                size="sm"
                @click="cancelEdit"
              >
                Cancel
              </Button>
            </div>
          </div>
          <div class="flex gap-1">
            <IconButton
              v-if="!isEditing"
              :icon="Pencil"
              size="sm"
              @click="startEdit"
            />
            <IconButton
              :icon="X"
              size="sm"
              variant="ghost"
              @click="handleClose"
            />
          </div>
        </div>

        <!-- Content -->
        <div class="flex-1 overflow-y-auto p-5 space-y-4">
          <!-- Stats Grid -->
          <div class="grid grid-cols-2 gap-3">
            <!-- 24H Stats -->
            <div class="bg-background-surface border border-border-subtle rounded-lg p-3">
              <div class="text-[10px] font-mono font-bold text-text-muted uppercase tracking-wider mb-3">
                24H Activity
              </div>
              <div
                v-if="stats"
                class="grid grid-cols-2 gap-3"
              >
                <div>
                  <div class="text-[10px] text-text-muted uppercase tracking-wide mb-0.5">
                    Exec
                  </div>
                  <div class="text-xl font-mono font-bold text-text-primary">
                    {{ stats.total_executions }}
                  </div>
                </div>
                <div>
                  <div class="text-[10px] text-text-muted uppercase tracking-wide mb-0.5">
                    Success
                  </div>
                  <div class="text-xl font-mono font-bold text-status-success">
                    {{ calculateSuccessRate(stats) }}%
                  </div>
                </div>
                <div>
                  <div class="text-[10px] text-text-muted uppercase tracking-wide mb-0.5">
                    Failed
                  </div>
                  <div class="text-xl font-mono font-bold text-status-error">
                    {{ stats.failed }}
                  </div>
                </div>
                <div>
                  <div class="text-[10px] text-text-muted uppercase tracking-wide mb-0.5">
                    Avg Time
                  </div>
                  <div class="text-xl font-mono font-bold text-text-primary">
                    {{ formatRuntime(stats.avg_runtime) }}
                  </div>
                </div>
              </div>
              <div
                v-else
                class="h-24 bg-background-base animate-pulse rounded"
              />
            </div>

            <!-- 7D Trend -->
            <div class="bg-background-surface border border-border-subtle rounded-lg p-3">
              <div class="text-[10px] font-mono font-bold text-text-muted uppercase tracking-wider mb-3">
                7-Day Trend
              </div>
              <div
                v-if="trend"
                class="space-y-2"
              >
                <div>
                  <div class="text-[10px] text-text-muted uppercase tracking-wide mb-0.5">
                    Total Exec
                  </div>
                  <div class="text-xl font-mono font-bold text-text-primary">
                    {{ trend.total_executions }}
                  </div>
                </div>
                <div class="grid grid-cols-2 gap-3">
                  <div>
                    <div class="text-[10px] text-text-muted uppercase tracking-wide mb-0.5">
                      Avg Success
                    </div>
                    <div class="text-lg font-mono font-bold text-status-success">
                      {{ trend.avg_success_rate }}%
                    </div>
                  </div>
                  <div>
                    <div class="text-[10px] text-text-muted uppercase tracking-wide mb-0.5">
                      Avg Time
                    </div>
                    <div class="text-lg font-mono font-bold text-text-primary">
                      {{ formatRuntime(trend.avg_runtime) }}
                    </div>
                  </div>
                </div>
              </div>
              <div
                v-else
                class="h-24 bg-background-base animate-pulse rounded"
              />
            </div>
          </div>

          <!-- Failures Section (Compact) -->
          <div
            v-if="failures && failures.length > 0"
            class="bg-status-error-bg border border-status-error-border rounded-lg p-2.5"
          >
            <div class="flex items-center justify-between mb-2">
              <div class="flex items-center gap-1.5">
                <AlertTriangle class="h-3.5 w-3.5 text-status-error" />
                <h3 class="text-[10px] font-mono font-bold text-status-error uppercase tracking-wider">
                  Failures (24H)
                </h3>
                <Badge
                  variant="destructive"
                  class="text-[10px] px-1 py-0"
                >
                  {{ failures.length }}
                </Badge>
              </div>
              <Button
                variant="ghost"
                size="sm"
                class="text-[10px] text-status-error hover:text-status-error font-mono h-auto py-0 px-2"
                @click="failuresExpanded = !failuresExpanded"
              >
                {{ failuresExpanded ? 'Hide' : 'Show' }}
              </Button>
            </div>

            <!-- Collapsed: Show only count and last error -->
            <div
              v-if="!failuresExpanded"
              class="text-[11px] text-status-error font-mono"
            >
              Last: {{ new Date(failures[0]!.timestamp).toLocaleTimeString() }}
            </div>

            <!-- Expanded: Show failure cards -->
            <div
              v-else
              class="space-y-1.5"
            >
              <FailureCard
                v-for="failure in (showAllFailures ? failures : failures.slice(0, 3))"
                :key="failure.task_id"
                :failure="failure"
                @rerun="handleRerunFailure"
              />

              <Button
                v-if="failures.length > 3 && !showAllFailures"
                variant="outline"
                size="sm"
                class="w-full text-[10px] text-status-error hover:text-status-error border-status-error-border hover:bg-status-error-hover font-mono"
                @click="showAllFailures = true"
              >
                Show {{ failures.length - 3 }} more →
              </Button>
            </div>
          </div>

          <!-- Frequency Timeline -->
          <div class="bg-background-surface border border-border-subtle rounded-lg p-3">
            <div class="text-[10px] font-mono font-bold text-text-muted uppercase tracking-wider mb-3">
              24H Frequency
            </div>
            <TaskFrequencyTimeline
              v-if="timeline && timeline.buckets"
              :buckets="timeline.buckets"
            />
            <div
              v-else
              class="h-16 bg-background-base animate-pulse rounded"
            />
          </div>

          <!-- Metadata -->
          <div class="bg-background-surface border border-border-subtle rounded-lg p-3">
            <div class="text-[10px] font-mono font-bold text-text-muted uppercase tracking-wider mb-2">
              Metadata
            </div>
            <div class="space-y-1.5 text-xs font-mono">
              <div class="flex justify-between items-center gap-4 py-1">
                <span class="shrink-0 text-text-muted">Task Name</span>
                <span class="min-w-0 text-right text-text-primary font-medium [overflow-wrap:anywhere]">{{ task.name }}</span>
              </div>
              <div class="flex justify-between items-center py-1 border-t border-border-subtle">
                <span class="text-text-muted">First Seen</span>
                <span class="text-text-secondary">{{ formatDate(task.first_seen) }}</span>
              </div>
              <div class="flex justify-between items-center py-1 border-t border-border-subtle">
                <span class="text-text-muted">Last Seen</span>
                <span class="text-text-secondary">{{ formatDate(task.last_seen) }}</span>
              </div>
              <div class="flex justify-between items-center py-1 border-t border-border-subtle">
                <span class="text-text-muted">Updated</span>
                <span class="text-text-secondary">{{ formatDate(task.updated_at) }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>
    </SheetContent>
  </Sheet>

  <RerunReviewDrawer
    v-model:open="rerunDialogOpen"
    :task-ids="currentRerunTaskId ? [currentRerunTaskId] : []"
    :tasks="currentRerunTask ? [currentRerunTask] : []"
    :preflight="rerunPreflight"
    :is-loading="taskActionsStore.isCreating && !!currentRerunTaskId"
    :is-preflighting="taskActionsStore.isPreflighting"
    @preflight="handleRerunPreflight"
    @submitted="handleRerunSubmitted"
    @cancel="handleRerunCancel"
  />
</template>

<script setup lang="ts">
import { ref, watch, computed } from 'vue'
import { Pencil, AlertTriangle, X } from 'lucide-vue-next'
import { Sheet, SheetContent, SheetTitle } from '~/components/ui/sheet'
import { Button } from '~/components/ui/button'
import TaskFrequencyTimeline from './TaskFrequencyTimeline.vue'
import Tag from '~/components/common/Tag.vue'
import { Badge } from '~/components/ui/badge'
import IconButton from '~/components/common/IconButton.vue'
import FailureCard from '~/components/FailureCard.vue'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import type { RerunPreflightResponse, TaskRegistryResponse, TaskRegistryStats, TaskTimelineResponse, TaskRegistryUpdate, TaskEvent } from '~/services/apiClient'

interface Props {
  isOpen: boolean
  task: TaskRegistryResponse | null
}

const props = defineProps<Props>()
const emit = defineEmits(['close', 'update'])

const taskRegistryStore = useTaskRegistryStore()
const taskActionsStore = useTaskActionsStore()
const { useApiService } = await import('~/services/apiClient')
const apiService = useApiService()

const stats = ref<TaskRegistryStats | null>(null)
const timeline = ref<TaskTimelineResponse | null>(null)
const trend = ref<any | null>(null)
const failures = ref<TaskEvent[]>([])
const failuresExpanded = ref(true)
const showAllFailures = ref(false)

// Rerun dialog state
const currentRerunTaskId = ref<string | null>(null)
const rerunDialogOpen = ref(false)
const rerunPreflight = ref<RerunPreflightResponse | null>(null)
const currentRerunTask = computed(() => {
  if (!currentRerunTaskId.value) return null
  return failures.value.find(failure => failure.task_id === currentRerunTaskId.value) ?? null
})

// Edit mode state
const isEditing = ref(false)
const isSaving = ref(false)
const newTag = ref('')
const editForm = ref<TaskRegistryUpdate>({
  human_readable_name: null,
  description: null,
  tags: null,
})

watch(() => props.task, async (newTask) => {
  if (newTask) {
    await loadTaskData(newTask)
  }
}, { immediate: true })

// Reload data when environment changes
const environmentStore = useEnvironmentStore()
watch(() => environmentStore.activeEnvironment, async () => {
  if (props.task) {
    await loadTaskData(props.task)
  }
})

async function loadTaskData(task: TaskRegistryResponse) {
  stats.value = null
  timeline.value = null
  trend.value = null
  failures.value = []
  isEditing.value = false
  failuresExpanded.value = true
  showAllFailures.value = false

  const [statsData, timelineData, trendData, failuresData] = await Promise.all([
    taskRegistryStore.fetchTaskStats(task.name, 24),
    taskRegistryStore.fetchTaskTimeline(task.name, 24, 60),
    taskRegistryStore.fetchTrend(task.name, 7),
    apiService.getTaskFailures(task.name, 24, 10),
  ])

  stats.value = statsData
  timeline.value = timelineData
  trend.value = trendData
  failures.value = failuresData
}

function handleClose() {
  isEditing.value = false
  emit('close')
}

function startEdit() {
  if (!props.task) return

  isEditing.value = true
  editForm.value = {
    human_readable_name: props.task.human_readable_name || '',
    description: props.task.description || '',
    tags: [...(props.task.tags || [])],
  }
}

function cancelEdit() {
  isEditing.value = false
  newTag.value = ''
}

function addTag() {
  const tag = newTag.value.trim()
  if (tag && editForm.value.tags && !editForm.value.tags.includes(tag)) {
    editForm.value.tags.push(tag)
    newTag.value = ''
  }
}

function removeTag(index: number) {
  if (editForm.value.tags) {
    editForm.value.tags.splice(index, 1)
  }
}

async function saveChanges() {
  if (!props.task || isSaving.value) return

  isSaving.value = true
  try {
    const updated = await taskRegistryStore.updateTask(props.task.name, editForm.value)
    if (updated) {
      // Emit event to parent to update the task prop
      emit('update', updated)
      isEditing.value = false
      newTag.value = ''
    }
  } catch (error) {
    console.error('Failed to save changes:', error)
  } finally {
    isSaving.value = false
  }
}

function calculateSuccessRate(stats: TaskRegistryStats) {
  if (!stats || stats.total_executions === 0) return 0
  return Math.round((stats.succeeded / stats.total_executions) * 100)
}

function formatRuntime(runtime: number | null | undefined) {
  if (!runtime) return '-'
  if (runtime < 1) return `${Math.round(runtime * 1000)}ms`
  return `${runtime.toFixed(2)}s`
}

function formatDate(dateStr: string) {
  const date = new Date(dateStr)
  return date.toLocaleString('en-US', {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function handleRerunFailure(taskId: string) {
  currentRerunTaskId.value = taskId
  rerunPreflight.value = null
  rerunDialogOpen.value = true
}

async function handleRerunPreflight() {
  if (!currentRerunTaskId.value) return
  rerunPreflight.value = await taskActionsStore.preflightRerun([currentRerunTaskId.value])
}

function handleRerunSubmitted() {
  currentRerunTaskId.value = null
  rerunDialogOpen.value = false
  rerunPreflight.value = null
}

function handleRerunCancel() {
  currentRerunTaskId.value = null
  rerunPreflight.value = null
}
</script>
