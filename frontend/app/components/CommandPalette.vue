<script setup lang="ts">
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { useDebounceFn } from '@vueuse/core'
import { Activity, ExternalLink, Loader2, Pause, RotateCcw } from 'lucide-vue-next'
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from '~/components/ui/command'
import { Badge } from '~/components/ui/badge'
import RerunReviewDrawer from '~/components/tasks/RerunReviewDrawer.vue'
import { useApiService, type RerunPreflightResponseDTO, type TaskEventResponse } from '~/services/apiClient'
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
const { eventTypeToStatus, getStatusVariant, formatStatus } = useTaskStatus()

const open = ref(false)
// The border glow that follows the cursor, as on the dashboard cards.
const commandRef = ref<{ $el: HTMLElement } | null>(null)
const lookupRef = ref<HTMLElement | null>(null)
const justOpened = ref(false)
const lookupPurpose = ref<LookupPurpose | null>(null)
const lookupInput = ref<HTMLInputElement | null>(null)
const taskIdQuery = ref('')
const lookupState = ref<'idle' | 'searching' | 'found' | 'missing' | 'error'>('idle')
const lookupError = ref('')
const foundTask = ref<TaskEventResponse | null>(null)

const rerunTask = ref<TaskEventResponse | null>(null)
const rerunDialogOpen = ref(false)
const rerunPreflight = ref<RerunPreflightResponseDTO | null>(null)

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

function handleKeydown(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    if (open.value) {
      close()
    } else {
      resetLookup()
      open.value = true
      justOpened.value = true
      setTimeout(() => {
        justOpened.value = false
      }, 300)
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

function handleMouseMove(event: MouseEvent) {
  const el = commandRef.value?.$el ?? lookupRef.value
  if (!el) return
  const rect = el.getBoundingClientRect()
  el.style.setProperty('--mouse-x', `${event.clientX - rect.left}px`)
  el.style.setProperty('--mouse-y', `${event.clientY - rect.top}px`)
}

onMounted(() => {
  document.addEventListener('keydown', handleKeydown)
  document.addEventListener('mousemove', handleMouseMove)
})
onUnmounted(() => {
  document.removeEventListener('keydown', handleKeydown)
  document.removeEventListener('mousemove', handleMouseMove)
})

const lookupTitle = computed(() => lookupPurpose.value === 'rerun' ? 'Rerun a task' : 'Open a task')
</script>

<template>
  <Teleport to="body">
    <Transition name="command-palette">
      <div
        v-if="open"
        class="fixed inset-0 z-50 bg-black/30"
        @click.self="close"
      >
        <div
          class="absolute left-1/2 top-[20vh] w-full max-w-md -translate-x-1/2 px-4"
          role="dialog"
          aria-modal="true"
          aria-label="Command palette"
          data-testid="command-palette"
        >
          <!-- Commands -->
          <Command
            v-if="!lookupPurpose"
            ref="commandRef"
            :class="[
              'command-palette-container rounded-xl border border-border-subtle bg-background-surface shadow-2xl',
              justOpened ? 'glow-border-animate' : 'glow-border',
            ]"
          >
            <CommandInput
              placeholder="Type a command…"
              class="text-text-primary"
            />
            <CommandList class="max-h-[350px] p-1">
              <CommandEmpty class="py-4 text-center text-sm text-text-secondary">
                No matching command.
              </CommandEmpty>
              <CommandGroup heading="Tasks">
                <CommandItem
                  value="open-task"
                  class="gap-3 px-3 py-2.5"
                  @select="startLookup('open')"
                >
                  <ExternalLink class="text-text-secondary" />
                  <span>Open task by ID…</span>
                </CommandItem>
                <CommandItem
                  value="rerun-task"
                  class="gap-3 px-3 py-2.5"
                  @select="startLookup('rerun')"
                >
                  <RotateCcw class="text-text-secondary" />
                  <span>Rerun task by ID…</span>
                </CommandItem>
                <CommandItem
                  v-if="onDashboard"
                  value="toggle-live"
                  class="gap-3 px-3 py-2.5"
                  @select="toggleLiveMode"
                >
                  <Pause
                    v-if="tasksStore.isLiveMode"
                    class="text-text-secondary"
                  />
                  <Activity
                    v-else
                    class="text-text-secondary"
                  />
                  <span>{{ tasksStore.isLiveMode ? 'Pause live table' : 'Follow live events in the table' }}</span>
                </CommandItem>
              </CommandGroup>
            </CommandList>
          </Command>

          <!-- Task lookup -->
          <div
            v-else
            ref="lookupRef"
            class="command-palette-container glow-border overflow-hidden rounded-xl border border-border-subtle bg-background-surface shadow-2xl"
          >
            <div class="border-b border-border-subtle px-3 py-2">
              <p class="text-xs font-medium text-text-muted">
                {{ lookupTitle }} · Esc to go back
              </p>
              <input
                ref="lookupInput"
                v-model="taskIdQuery"
                type="text"
                aria-label="Task ID"
                placeholder="Paste a task ID"
                class="mt-1 h-9 w-full bg-transparent font-mono text-sm text-text-primary outline-none placeholder:text-text-muted"
                @keydown="handleLookupKeydown"
              >
            </div>
            <div
              class="px-4 py-3 text-sm"
              aria-live="polite"
            >
              <p
                v-if="lookupState === 'idle'"
                class="text-text-secondary"
              >
                Paste the full task ID.
              </p>
              <p
                v-else-if="lookupState === 'searching'"
                class="flex items-center gap-2 text-text-secondary"
              >
                <Loader2 class="h-4 w-4 animate-spin" />
                Looking up the task…
              </p>
              <p
                v-else-if="lookupState === 'missing'"
                class="text-text-secondary"
              >
                No task with ID “{{ taskIdQuery.trim() }}”.
              </p>
              <p
                v-else-if="lookupState === 'error'"
                class="text-status-warning"
              >
                {{ lookupError }}
              </p>
              <button
                v-else-if="foundTask"
                type="button"
                class="w-full rounded-md border border-border-subtle px-3 py-2 text-left hover:bg-background-hover focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                data-testid="command-palette-task"
                @click="confirmLookup"
              >
                <span class="flex items-center gap-2">
                  <Badge
                    :variant="getStatusVariant(eventTypeToStatus(foundTask.event_type))"
                    class="text-xs"
                  >
                    {{ formatStatus(eventTypeToStatus(foundTask.event_type)) }}
                  </Badge>
                  <span class="truncate text-text-primary">{{ foundTask.task_name || 'Unknown task' }}</span>
                </span>
                <span class="mt-1 block text-xs text-text-muted">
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
  transition: opacity 150ms ease;
}

.command-palette-enter-from,
.command-palette-leave-to {
  opacity: 0;
}
</style>
