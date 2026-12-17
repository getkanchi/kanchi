<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useDebounceFn } from '@vueuse/core'
import { Activity, ExternalLink, Pause, RotateCcw } from 'lucide-vue-next'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '~/components/ui/command'
import TaskStatus from '~/components/TaskStatus.vue'
import KIcon from '~/components/icons/KIcon.vue'
import { paletteItems } from '~/components/shell/navigation'
import { useTheme } from '~/composables/useTheme'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import { useApiService, type RerunPreflightResponse, type TaskEvent } from '~/services/apiClient'
import { describeRequestError } from '~/utils/requestError'

/**
 * ⌘K / Ctrl+K on every page (mounted once in the layout). Commands are real
 * command items, so typing filters them; a task is looked up by its ID through
 * the API client (with the session's auth headers), one debounced request at a
 * time.
 */
type LookupPurpose = 'open' | 'rerun'

const route = useRoute()
const router = useRouter()
const apiService = useApiService()
const tasksStore = useTasksStore()
const taskActionsStore = useTaskActionsStore()
const { eventTypeToStatus } = useTaskStatus()
const { resolvedTheme, toggleTheme } = useTheme()

const { open } = useCommandPalette()
const lookupPurpose = ref<LookupPurpose | null>(null)
const lookupInput = ref<HTMLInputElement | null>(null)
const taskIdQuery = ref('')
const lookupState = ref<'idle' | 'searching' | 'found' | 'missing' | 'error'>('idle')
const lookupError = ref('')
const foundTask = ref<TaskEvent | null>(null)

const rerunTask = ref<TaskEvent | null>(null)
const rerunDialogOpen = ref(false)
const rerunPreflight = ref<RerunPreflightResponse | null>(null)

const onDashboard = computed(() => route.path === '/')

function close() {
  open.value = false
  resetLookup()
}

function resetLookup() {
  lookupPurpose.value = null
  taskIdQuery.value = ''
  lookupState.value = 'idle'
  lookupError.value = ''
  foundTask.value = null
}

function startLookup(purpose: LookupPurpose) {
  lookupPurpose.value = purpose
  taskIdQuery.value = ''
  lookupState.value = 'idle'
  foundTask.value = null
  void nextTick(() => lookupInput.value?.focus())
}

async function goTo(path: string) {
  close()
  await router.push(path)
}

function switchTheme() {
  toggleTheme()
  close()
}

function toggleLiveMode() {
  tasksStore.toggleLiveMode()
  close()
}

let lookupSeq = 0
async function lookupTask(raw: string) {
  const taskId = raw.trim()
  const seq = ++lookupSeq
  if (taskId.length < 3) {
    lookupState.value = 'idle'
    foundTask.value = null
    return
  }
  lookupState.value = 'searching'
  try {
    const events = await apiService.getTaskEvents(taskId)
    if (seq !== lookupSeq) return
    const latest = [...events].sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp))[0] ?? null
    foundTask.value = latest
    lookupState.value = latest ? 'found' : 'missing'
  } catch (err) {
    if (seq !== lookupSeq) return
    const info = describeRequestError(err)
    foundTask.value = null
    if (info.status === 404) {
      lookupState.value = 'missing'
    } else {
      lookupState.value = 'error'
      lookupError.value = info.summary
    }
  }
}

const debouncedLookup = useDebounceFn(lookupTask, 250)

watch(taskIdQuery, (value) => {
  if (!lookupPurpose.value) return
  lookupState.value = value.trim().length >= 3 ? 'searching' : 'idle'
  void debouncedLookup(value)
})

async function confirmLookup() {
  const task = foundTask.value
  if (!task || !lookupPurpose.value) return
  if (lookupPurpose.value === 'open') {
    close()
    await router.push(`/tasks/${encodeURIComponent(task.task_id)}`)
    return
  }
  rerunTask.value = task
  rerunPreflight.value = null
  close()
  rerunDialogOpen.value = true
}

async function preflightRerun() {
  if (!rerunTask.value) return
  rerunPreflight.value = await taskActionsStore.preflightRerun([rerunTask.value.task_id])
}

function finishRerun() {
  rerunDialogOpen.value = false
  rerunPreflight.value = null
  rerunTask.value = null
}

// Opened by ⌘K here, or by the Search button in the sidebar through useCommandPalette.
watch(open, (isOpen) => {
  if (isOpen) resetLookup()
})

function handleKeydown(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    if (open.value) {
      close()
    } else {
      open.value = true
    }
    return
  }
  if (!open.value || event.key !== 'Escape') return
  event.preventDefault()
  if (lookupPurpose.value) {
    resetLookup()
  } else {
    close()
  }
}

function handleLookupKeydown(event: KeyboardEvent) {
  if (event.key === 'Enter') {
    event.preventDefault()
    void confirmLookup()
  }
}

onMounted(() => {
  document.addEventListener('keydown', handleKeydown)
})
onUnmounted(() => {
  document.removeEventListener('keydown', handleKeydown)
})

const lookupTitle = computed(() => lookupPurpose.value === 'rerun' ? 'Rerun a task' : 'Open a task')
</script>

<template>
  <Teleport to="body">
    <Transition name="command-palette">
      <div
        v-if="open"
        class="fixed inset-0 z-overlay grid items-start justify-items-center bg-backdrop pt-[12vh]"
        @click.self="close"
      >
        <div
          class="command-palette-panel w-[min(560px,calc(100%-32px))]"
          role="dialog"
          aria-modal="true"
          aria-label="Command palette"
          data-testid="command-palette"
        >
          <!-- Commands -->
          <Command v-if="!lookupPurpose">
            <CommandInput placeholder="Search pages and actions" />
            <CommandList class="max-h-[330px] p-1.5">
              <CommandEmpty>
                No matching command.
              </CommandEmpty>
              <CommandGroup heading="Tasks">
                <CommandItem
                  value="open-task"
                  @select="startLookup('open')"
                >
                  <ExternalLink />
                  <span>Open task by ID…</span>
                </CommandItem>
                <CommandItem
                  value="rerun-task"
                  @select="startLookup('rerun')"
                >
                  <RotateCcw />
                  <span>Rerun task by ID…</span>
                </CommandItem>
                <CommandItem
                  v-if="onDashboard"
                  value="toggle-live"
                  @select="toggleLiveMode"
                >
                  <Pause v-if="tasksStore.isLiveMode" />
                  <Activity v-else />
                  <span>{{ tasksStore.isLiveMode ? 'Pause live table' : 'Follow live events in the table' }}</span>
                </CommandItem>
              </CommandGroup>
              <CommandGroup heading="Go to">
                <CommandItem
                  v-for="item in paletteItems"
                  :key="item.path"
                  :value="`go-${item.label}`"
                  @select="goTo(item.path)"
                >
                  <KIcon :name="item.icon" />
                  <span>{{ item.label }}</span>
                </CommandItem>
                <CommandItem
                  value="theme"
                  @select="switchTheme"
                >
                  <KIcon :name="resolvedTheme === 'dark' ? 'sun' : 'moon'" />
                  <span>Switch to {{ resolvedTheme === 'dark' ? 'light' : 'dark' }} theme</span>
                </CommandItem>
              </CommandGroup>
            </CommandList>
          </Command>

          <!-- Task lookup -->
          <div
            v-else
            class="overflow-hidden rounded-2xl bg-overlay shadow-overlay"
          >
            <div class="border-b border-line-subtle px-4 pb-2 pt-3">
              <p class="text-sm text-fg-subtle">
                {{ lookupTitle }} · Esc to go back
              </p>
              <input
                ref="lookupInput"
                v-model="taskIdQuery"
                type="text"
                aria-label="Task ID"
                placeholder="Paste a task ID"
                class="mt-1 h-9 w-full bg-transparent font-mono text-sm tracking-mono text-fg outline-none placeholder:text-fg-subtle"
                @keydown="handleLookupKeydown"
              >
            </div>
            <div
              class="p-1.5 text-sm"
              aria-live="polite"
            >
              <p
                v-if="lookupState === 'idle'"
                class="px-2.5 py-2 text-fg-muted"
              >
                Paste the full task ID.
              </p>
              <p
                v-else-if="lookupState === 'searching'"
                class="px-2.5 py-2 text-fg-muted"
              >
                Looking up the task…
              </p>
              <p
                v-else-if="lookupState === 'missing'"
                class="px-2.5 py-2 text-fg-muted"
              >
                No task with ID “{{ taskIdQuery.trim() }}”.
              </p>
              <p
                v-else-if="lookupState === 'error'"
                class="px-2.5 py-2 text-danger"
              >
                {{ lookupError }}
              </p>
              <button
                v-else-if="foundTask"
                type="button"
                class="w-full rounded-lg bg-selected px-2.5 py-2 text-left"
                data-testid="command-palette-task"
                @click="confirmLookup"
              >
                <span class="flex items-center gap-2">
                  <TaskStatus :status="eventTypeToStatus(foundTask.event_type)" />
                  <span class="truncate text-fg">{{ foundTask.task_name || 'Unknown task' }}</span>
                </span>
                <span class="mt-0.5 block text-xs text-fg-subtle">
                  {{ foundTask.hostname || 'No worker recorded' }} · Enter to {{ lookupPurpose === 'rerun' ? 'review the rerun' : 'open' }}
                </span>
              </button>
            </div>
          </div>
        </div>
      </div>
    </Transition>
  </Teleport>

  <RerunReviewDrawer
    v-model:open="rerunDialogOpen"
    :task-ids="rerunTask ? [rerunTask.task_id] : []"
    :tasks="rerunTask ? [rerunTask] : []"
    :preflight="rerunPreflight"
    :is-loading="taskActionsStore.isCreating"
    :is-preflighting="taskActionsStore.isPreflighting"
    @preflight="preflightRerun"
    @submitted="finishRerun"
    @cancel="rerunPreflight = null"
  />
</template>

<style scoped>
.command-palette-enter-active,
.command-palette-leave-active {
  transition: opacity var(--duration-fast);
}

.command-palette-enter-active .command-palette-panel {
  transition: transform var(--duration-base) var(--ease-out);
}

.command-palette-enter-from,
.command-palette-leave-to {
  opacity: 0;
}

.command-palette-enter-from .command-palette-panel {
  transform: scale(.97) translateY(-6px);
}
</style>
