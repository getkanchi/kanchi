<template>
  <div>
    <header class="mb-3 min-h-[52px] first:-mt-6">
      <div class="flex min-h-[52px] flex-wrap items-center justify-between gap-3">
        <h1 class="text-base font-semibold tracking-title text-fg">
          Tasks
        </h1>
        <div class="flex items-center gap-2">
          <TasksNav />
          <LiveToggle disabled />
        </div>
      </div>
      <p class="mt-3 text-sm text-fg-muted">
        {{ headline }}
      </p>
    </header>

    <div class="mb-3 flex flex-wrap items-center gap-2">
      <SearchField
        v-model="searchQuery"
        placeholder="Filter by name or description"
        class="w-full max-w-[360px] flex-1"
      />

      <DropdownMenu v-if="taskRegistryStore.tags.length > 0">
        <DropdownMenuTrigger as-child>
          <Button
            variant="ghost"
            size="sm"
          >
            {{ selectedTags.length ? `${selectedTags.length} tag${selectedTags.length > 1 ? 's' : ''}` : 'Tags' }}
            <ChevronDown class="text-fg-subtle" />
          </Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent
          align="start"
          class="max-h-[400px] w-[240px] overflow-y-auto"
        >
          <DropdownMenuLabel>Show task types with every chosen tag</DropdownMenuLabel>
          <DropdownMenuItem
            v-for="tag in taskRegistryStore.tags"
            :key="tag"
            @click.prevent="toggleTag(tag)"
            @select.prevent
          >
            <span class="flex-1 truncate">{{ tag }}</span>
            <Check
              v-if="selectedTags.includes(tag)"
              class="text-fg"
            />
          </DropdownMenuItem>
          <template v-if="selectedTags.length > 0">
            <DropdownMenuSeparator />
            <DropdownMenuItem
              @click.prevent="clearTags"
              @select.prevent
            >
              Clear tags
            </DropdownMenuItem>
          </template>
        </DropdownMenuContent>
      </DropdownMenu>
      <span
        v-for="tag in selectedTags"
        :key="tag"
      >
        <Tag
          removable
          size="sm"
          @remove="toggleTag(tag)"
        >{{ tag }}</Tag>
      </span>
    </div>

    <div ref="listEl">
      <p
        v-if="taskRegistryStore.isLoading"
        class="py-10 text-sm text-fg-subtle"
      >
        Loading task types…
      </p>

      <p
        v-else-if="filteredTasks.length === 0"
        class="py-10 text-sm text-fg-muted"
      >
        {{ taskRegistryStore.tasks.length ? 'No task types match this filter.' : 'Kanchi has not seen a task yet. Task types appear here after their first run.' }}
      </p>

      <table
        v-else
        class="w-full table-fixed border-collapse"
        aria-label="Task types"
      >
        <colgroup>
          <col>
          <col
            v-if="showTags"
            class="w-[168px]"
          >
          <col
            v-if="showActivity"
            class="w-[168px]"
          >
          <col :class="showActivity ? 'w-[84px]' : 'w-[64px]'">
          <col :class="showActivity ? 'w-[76px]' : 'w-[64px]'">
          <col
            v-if="showActivity"
            class="w-[104px]"
          >
          <col
            v-if="showLastSeen"
            class="w-[88px]"
          >
        </colgroup>
        <thead>
          <tr class="h-row-header text-left text-xs text-fg-subtle">
            <th
              scope="col"
              class="pl-4 pr-3 font-normal"
            >
              Task
            </th>
            <th
              v-if="showTags"
              scope="col"
              class="pr-3 font-normal"
            >
              Tags
            </th>
            <th
              v-if="showActivity"
              scope="col"
              class="pr-4 font-normal"
            >
              Last 24 hours
            </th>
            <th
              scope="col"
              class="pr-4 text-right font-normal"
            >
              Runs
            </th>
            <th
              scope="col"
              class="pr-4 text-right font-normal"
            >
              Failed
            </th>
            <th
              v-if="showActivity"
              scope="col"
              class="pr-4 text-right font-normal"
            >
              Avg runtime
            </th>
            <th
              v-if="showLastSeen"
              scope="col"
              class="pr-4 text-right font-normal"
            >
              Last seen
            </th>
          </tr>
        </thead>
        <tbody>
          <TaskTypeRow
            v-for="task in filteredTasks"
            :key="task.id"
            :task="task"
            :selected="selectedTask?.name === task.name"
            :show-activity="showActivity"
            :show-tags="showTags"
            :show-last-seen="showLastSeen"
            @open="handleTaskClick(task)"
            @stats="(name, data) => (statsByName[name] = data)"
          />
        </tbody>
      </table>
    </div>

    <TaskDetailSheet
      :is-open="!!selectedTask"
      :task="selectedTask"
      @close="selectedTask = null"
      @update="handleTaskUpdate"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted, reactive, watch } from 'vue'
import { ChevronDown, Check } from 'lucide-vue-next'
import { useResizeObserver } from '@vueuse/core'
import TaskTypeRow from '~/components/tasks/TaskTypeRow.vue'
import TaskDetailSheet from '~/components/tasks/TaskDetailSheet.vue'
import LiveToggle from '~/components/tasks/LiveToggle.vue'
import TasksNav from '~/components/tasks/TasksNav.vue'
import Tag from '~/components/common/Tag.vue'
import SearchField from '~/components/common/SearchField.vue'
import { Button } from '~/components/ui/button'
import type { TaskRegistryResponse, TaskRegistryStats } from '~/services/apiClient'
import { splitModule } from '~/utils/taskFormat'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '~/components/ui/dropdown-menu'

const taskRegistryStore = useTaskRegistryStore()
const environmentStore = useEnvironmentStore()

// URL query sync
const urlQuerySync = useUrlQuerySync()

const searchQuery = ref('')
const selectedTags = ref<string[]>([])
const selectedTask = ref<TaskRegistryResponse | null>(null)

// Columns by the list's own width: last seen from 520 px, the bars and runtime from 760 px,
// tags from 1100 px.
const listEl = ref<HTMLElement | null>(null)
const listWidth = ref(1200)
useResizeObserver(listEl, (entries) => {
  listWidth.value = entries[0]?.contentRect.width ?? listWidth.value
})
const showActivity = computed(() => listWidth.value >= 760)
const showLastSeen = computed(() => listWidth.value >= 520)
const showTags = computed(() => listWidth.value >= 1100 && taskRegistryStore.tasks.some(task => task.tags?.length))

/** Each row's last 24 hours, as the rows load them. */
const statsByName = reactive<Record<string, TaskRegistryStats | null>>({})

/**
 * The page's sentence. Rule: count the task types shown; once every row's last 24 hours is in,
 * say how many of them failed and name the first two (rule 9: calm only with every count in).
 * Until then, or when a count could not be loaded, say only how many there are.
 */
const headline = computed(() => {
  const shown = filteredTasks.value
  const all = taskRegistryStore.tasks.length
  if (!all) return 'Every task Kanchi has seen run, with its last 24 hours.'
  const count = shown.length === all
    ? `${all} task type${all === 1 ? '' : 's'}`
    : `${shown.length} matching task type${shown.length === 1 ? '' : 's'}`
  const known = shown.map(task => statsByName[task.name])
  if (!shown.length || known.some(stats => !stats)) return shown.length === all ? `${count}.` : `${count}, of ${all}.`
  const failing = shown.filter(task => (statsByName[task.name]?.failed ?? 0) > 0)
  if (!failing.length) return `${count}, none failed in the last 24 hours.`
  const names = failing.slice(0, 2).map(task => task.human_readable_name || splitModule(task.name).short)
  const more = failing.length > 2 ? ` and ${failing.length - 2} more` : ''
  return `${failing.length} of ${count} failed in the last 24 hours: ${names.join(failing.length === 2 && !more ? ' and ' : ', ')}${more}.`
})

// Track if we're initializing from URL
const isInitializing = ref(true)

const filteredTasks = computed(() => {
  let tasks = taskRegistryStore.tasks

  if (searchQuery.value) {
    const query = searchQuery.value.toLowerCase()
    tasks = tasks.filter(task =>
      task.name.toLowerCase().includes(query)
      || (task.human_readable_name && task.human_readable_name.toLowerCase().includes(query))
      || (task.description && task.description.toLowerCase().includes(query)),
    )
  }

  if (selectedTags.value.length > 0) {
    tasks = tasks.filter(task =>
      task.tags && selectedTags.value.every(selectedTag => task.tags.includes(selectedTag)),
    )
  }

  return tasks
})

function handleTaskClick(task: TaskRegistryResponse) {
  selectedTask.value = task
}

function handleTaskUpdate(updatedTask: TaskRegistryResponse) {
  selectedTask.value = updatedTask
}

function toggleTag(tag: string) {
  const index = selectedTags.value.indexOf(tag)
  if (index > -1) {
    // Tag is selected, remove it
    selectedTags.value.splice(index, 1)
  } else {
    // Tag is not selected, add it
    selectedTags.value.push(tag)
  }
}

function clearTags() {
  selectedTags.value = []
}

const getCurrentState = computed(() => ({
  search: searchQuery.value || null,
  filters: selectedTags.value.length > 0 ? selectedTags.value.join(',') : null,
  environment: environmentStore.activeEnvironment?.id || null,
}))

// Apply state from URL
function applyStateFromUrl(state: any) {
  // Apply environment first if specified
  if (state.environment && state.environment !== environmentStore.activeEnvironment?.id) {
    environmentStore.activateEnvironment(state.environment)
  }

  // Apply search
  if (state.search) {
    searchQuery.value = state.search
  }

  // Apply tags (stored as comma-separated in filters param)
  if (state.filters) {
    selectedTags.value = state.filters.split(',').filter((t: string) => t.trim())
  }
}

urlQuerySync.initializeFromUrl((state) => {
  applyStateFromUrl(state)
})

// Watch state changes and sync to URL
let syncTimeout: ReturnType<typeof setTimeout> | null = null
watch(getCurrentState, (newState) => {
  if (isInitializing.value) return

  if (syncTimeout) clearTimeout(syncTimeout)
  syncTimeout = setTimeout(() => {
    urlQuerySync.updateQueryParams(newState as any, true)
  }, 300)
}, { deep: true })

// Lifecycle
onMounted(async () => {
  await Promise.all([
    taskRegistryStore.fetchTasks(),
    taskRegistryStore.fetchAllTags(),
  ])

  // Mark initialization as complete
  isInitializing.value = false
})

// Watch for environment changes and refresh data
watch(() => environmentStore.activeEnvironment, async () => {
  await Promise.all([
    taskRegistryStore.fetchTasks(),
    taskRegistryStore.fetchAllTags(),
  ])
})
</script>
