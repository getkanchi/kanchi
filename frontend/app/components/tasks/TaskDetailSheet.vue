<script setup lang="ts">
/**
 * One task type, over the task types list: its name and notes, its last 24 hours and 7 days,
 * its failures of the last 24 hours (each with Rerun and a link to the run), and when Kanchi saw
 * it. Kanchi counts; whether to rerun is the developer's call.
 */
import { ref, watch, computed } from 'vue'
import { ArrowUpRight, Pencil, RotateCcw, X } from 'lucide-vue-next'
import { Sheet, SheetContent, SheetTitle } from '~/components/ui/sheet'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { Textarea } from '~/components/ui/textarea'
import TaskFrequencyTimeline from './TaskFrequencyTimeline.vue'
import Tag from '~/components/common/Tag.vue'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import type { RerunPreflightResponse, TaskRegistryResponse, TaskRegistryStats, TaskTimelineResponse, TaskRegistryUpdate, TaskEvent, TaskTrendSummary } from '~/services/apiClient'
import { formatFullTime, formatRowTime, formatRuntime, splitModule } from '~/utils/taskFormat'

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
const trend = ref<TaskTrendSummary | null>(null)
const failures = ref<TaskEvent[]>([])
const loaded = ref(false)
const showAllFailures = ref(false)

const name = computed(() => splitModule(props.task?.name))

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

watch(() => props.task?.name, async () => {
  if (props.task) await loadTaskData(props.task)
}, { immediate: true })

// Reload data when environment changes
const environmentStore = useEnvironmentStore()
watch(() => environmentStore.activeEnvironment, async () => {
  if (props.task) await loadTaskData(props.task)
})

async function loadTaskData(task: TaskRegistryResponse) {
  stats.value = null
  timeline.value = null
  trend.value = null
  failures.value = []
  loaded.value = false
  isEditing.value = false
  showAllFailures.value = false

  const [statsData, timelineData, trendData, failuresData] = await Promise.all([
    taskRegistryStore.fetchTaskStats(task.name, 24),
    taskRegistryStore.fetchTaskTimeline(task.name, 24, 60),
    taskRegistryStore.fetchTrend(task.name, 7),
    apiService.getTaskFailures(task.name, 24, 10).catch(() => [] as TaskEvent[]),
  ])

  stats.value = statsData
  timeline.value = timelineData
  trend.value = trendData
  failures.value = failuresData
  loaded.value = true
}

/** The last 24 hours as numbers; a share only when there were runs to share. */
const dayNumbers = computed(() => {
  const s = stats.value
  if (!s) return []
  const rate = s.total_executions ? `${Math.round((s.succeeded / s.total_executions) * 100)}%` : ''
  return [
    { label: 'Runs', value: s.total_executions.toLocaleString(), red: false },
    { label: 'Failed', value: s.failed.toLocaleString(), red: s.failed > 0 },
    { label: 'Succeeded', value: rate || '—', red: false },
    { label: 'Avg runtime', value: formatRuntime(s.avg_runtime) || '—', red: false },
  ]
})

const shownFailures = computed(() => showAllFailures.value ? failures.value : failures.value.slice(0, 5))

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
  if (editForm.value.tags) editForm.value.tags.splice(index, 1)
}

async function saveChanges() {
  if (!props.task || isSaving.value) return
  isSaving.value = true
  try {
    const updated = await taskRegistryStore.updateTask(props.task.name, editForm.value)
    if (updated) {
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

<template>
  <Sheet
    :open="isOpen"
    @update:open="handleClose"
  >
    <SheetContent
      side="right"
      class="w-full max-w-[560px] overflow-y-auto p-0 [&>button.absolute]:hidden"
      :aria-describedby="undefined"
    >
      <SheetTitle class="sr-only">
        {{ task ? (task.human_readable_name || task.name) : 'Task type' }}
      </SheetTitle>
      <div
        v-if="task"
        class="flex min-h-full flex-col"
        data-testid="task-type-sheet"
      >
        <header class="px-6 pb-5 pt-4">
          <div class="flex items-center justify-end gap-1">
            <Button
              v-if="!isEditing"
              variant="ghost"
              size="sm"
              @click="startEdit"
            >
              <Pencil />
              Edit
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Close"
              @click="handleClose"
            >
              <X />
            </Button>
          </div>

          <form
            v-if="isEditing"
            class="mt-1 space-y-3"
            @submit.prevent="saveChanges"
          >
            <label class="block space-y-1">
              <span class="text-sm text-fg-muted">Display name</span>
              <Input
                v-model="editForm.human_readable_name as string"
                :placeholder="name.short"
              />
            </label>
            <label class="block space-y-1">
              <span class="text-sm text-fg-muted">Description</span>
              <Textarea
                v-model="editForm.description as string"
                rows="2"
                placeholder="What this task does"
              />
            </label>
            <div class="space-y-1">
              <span class="text-sm text-fg-muted">Tags</span>
              <div
                v-if="editForm.tags?.length"
                class="flex flex-wrap gap-1.5"
              >
                <Tag
                  v-for="(tag, index) in editForm.tags"
                  :key="tag"
                  removable
                  @remove="removeTag(index)"
                >
                  {{ tag }}
                </Tag>
              </div>
              <div class="flex gap-2">
                <Input
                  v-model="newTag"
                  placeholder="Add a tag"
                  aria-label="New tag"
                  @keydown.enter.prevent="addTag"
                />
                <Button
                  type="button"
                  @click="addTag"
                >
                  Add
                </Button>
              </div>
            </div>
            <div class="flex gap-2 pt-1">
              <Button
                type="submit"
                variant="primary"
                :disabled="isSaving"
              >
                Save
              </Button>
              <Button
                type="button"
                variant="ghost"
                :disabled="isSaving"
                @click="cancelEdit"
              >
                Cancel
              </Button>
            </div>
          </form>

          <template v-else>
            <h2 class="mt-1 break-words text-xl font-semibold tracking-heading text-fg">
              {{ task.human_readable_name || name.short }}
            </h2>
            <p class="mt-0.5 break-all font-mono text-xs tracking-mono text-fg-subtle">
              {{ task.name }}
            </p>
            <p
              v-if="task.description"
              class="mt-2 text-sm text-fg-muted"
            >
              {{ task.description }}
            </p>
            <div
              v-if="task.tags?.length"
              class="mt-3 flex flex-wrap gap-1.5"
            >
              <Tag
                v-for="tag in task.tags"
                :key="tag"
              >
                {{ tag }}
              </Tag>
            </div>
          </template>
        </header>

        <div class="flex-1 space-y-8 border-t border-line-subtle px-6 pb-8 pt-5">
          <section aria-labelledby="type-day">
            <h3
              id="type-day"
              class="mb-3 text-sm font-medium text-fg"
            >
              Last 24 hours
            </h3>
            <p
              v-if="!loaded"
              class="text-sm text-fg-subtle"
            >
              Loading…
            </p>
            <template v-else>
              <dl
                v-if="dayNumbers.length"
                class="mb-4 grid grid-cols-4 gap-3"
              >
                <div
                  v-for="item in dayNumbers"
                  :key="item.label"
                >
                  <dt class="text-xs text-fg-subtle">
                    {{ item.label }}
                  </dt>
                  <dd
                    class="mt-0.5 text-lg font-semibold tabular-nums"
                    :class="item.red ? 'text-danger' : 'text-fg'"
                  >
                    {{ item.value }}
                  </dd>
                </div>
              </dl>
              <p
                v-else
                class="mb-4 text-sm text-fg-muted"
              >
                Kanchi could not load the counts for this task.
              </p>
              <TaskFrequencyTimeline
                v-if="timeline?.buckets"
                :buckets="timeline.buckets"
              />
            </template>
          </section>

          <section
            v-if="failures.length"
            aria-labelledby="type-failures"
          >
            <h3
              id="type-failures"
              class="mb-2 text-sm font-medium text-fg"
            >
              Failures in the last 24 hours
            </h3>
            <ul>
              <li
                v-for="failure in shownFailures"
                :key="failure.task_id"
                class="flex items-center gap-3 border-t border-line-subtle py-2 text-sm first:border-t-0"
              >
                <span class="w-[72px] shrink-0 tabular-nums text-fg-subtle">{{ formatRowTime(failure.timestamp) }}</span>
                <span
                  class="min-w-0 flex-1 truncate font-mono text-xs tracking-mono text-fg"
                  :title="failure.exception || ''"
                >{{ failure.exception || 'No exception reported' }}</span>
                <Button
                  size="sm"
                  variant="ghost"
                  @click="handleRerunFailure(failure.task_id)"
                >
                  <RotateCcw />
                  Rerun
                </Button>
                <Button
                  as-child
                  size="icon"
                  variant="ghost"
                >
                  <NuxtLink
                    :to="`/tasks/${failure.task_id}`"
                    :aria-label="`Open the run from ${formatRowTime(failure.timestamp)}`"
                  >
                    <ArrowUpRight />
                  </NuxtLink>
                </Button>
              </li>
            </ul>
            <Button
              v-if="failures.length > 5 && !showAllFailures"
              variant="ghost"
              size="sm"
              class="mt-1"
              @click="showAllFailures = true"
            >
              Show {{ failures.length - 5 }} more
            </Button>
            <p
              v-if="failures.length >= 10 && showAllFailures"
              class="mt-1 text-xs text-fg-subtle"
            >
              The latest 10 failures.
            </p>
          </section>

          <section
            v-if="trend"
            aria-labelledby="type-week"
          >
            <h3
              id="type-week"
              class="mb-3 text-sm font-medium text-fg"
            >
              Last 7 days
            </h3>
            <dl class="grid grid-cols-4 gap-3">
              <div>
                <dt class="text-xs text-fg-subtle">
                  Runs
                </dt>
                <dd class="mt-0.5 text-lg font-semibold tabular-nums text-fg">
                  {{ trend.total_executions.toLocaleString() }}
                </dd>
              </div>
              <div>
                <dt class="text-xs text-fg-subtle">
                  Succeeded
                </dt>
                <dd class="mt-0.5 text-lg font-semibold tabular-nums text-fg">
                  {{ trend.total_executions ? `${Math.round(trend.avg_success_rate)}%` : '—' }}
                </dd>
              </div>
              <div class="col-span-2">
                <dt class="text-xs text-fg-subtle">
                  Avg runtime
                </dt>
                <dd class="mt-0.5 text-lg font-semibold tabular-nums text-fg">
                  {{ formatRuntime(trend.avg_runtime) || '—' }}
                </dd>
              </div>
            </dl>
          </section>

          <section aria-labelledby="type-seen">
            <h3
              id="type-seen"
              class="mb-2.5 text-sm font-medium text-fg"
            >
              Seen
            </h3>
            <dl class="grid grid-cols-[96px_minmax(0,1fr)] gap-x-3 gap-y-2 text-sm">
              <dt class="text-fg-subtle">
                First
              </dt>
              <dd class="tabular-nums text-fg-muted">
                {{ formatFullTime(task.first_seen) }}
              </dd>
              <dt class="text-fg-subtle">
                Last
              </dt>
              <dd class="tabular-nums text-fg-muted">
                {{ formatFullTime(task.last_seen) }}
              </dd>
              <dt class="text-fg-subtle">
                Edited
              </dt>
              <dd class="tabular-nums text-fg-muted">
                {{ formatFullTime(task.updated_at) }}
              </dd>
            </dl>
          </section>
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
