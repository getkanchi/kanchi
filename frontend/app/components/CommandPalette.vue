<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useDebounceFn } from '@vueuse/core'
import { ListboxFilter } from 'reka-ui'
import { Search } from 'lucide-vue-next'
import {
  Command,
  CommandGroup,
  CommandItem,
  CommandList,
} from '~/components/ui/command'
import StatusIcon from '~/components/StatusIcon.vue'
import KIcon, { type KIconName } from '~/components/icons/KIcon.vue'
import { paletteItems, taskListPath } from '~/components/shell/navigation'
import { useTheme } from '~/composables/useTheme'
import { taskStatusFrom, type TaskStatusKey } from '~/composables/useTaskStatus'
import { useApiService, type TaskEvent } from '~/services/apiClient'
import { describeRequestError } from '~/utils/requestError'

/**
 * ⌘K / Ctrl+K on every page (mounted once in the layout), as the design has it: one box finds
 * pages and actions, the task types Kanchi has seen, and a run by its ID. A task type opens its
 * latest run in the task list; a run opens there too. The registry is read when the palette
 * opens; an ID is looked up through the API client (with the session's auth headers), one
 * debounced request at a time. The registry has no latest state per type, so a type shows the
 * Tasks icon where the design shows its latest run's state.
 */
const router = useRouter()
const apiService = useApiService()
const { resolvedTheme, toggleTheme } = useTheme()
const { open } = useCommandPalette()

const query = ref('')
const needle = computed(() => query.value.trim().toLowerCase())
const has = (text: string) => text.toLowerCase().includes(needle.value)

interface Action {
  key: string
  label: string
  icon?: KIconName
  status?: TaskStatusKey
  run: () => void
}

const actions = computed<Action[]>(() => [
  ...paletteItems.map(item => ({ key: `go-${item.path}`, label: `Go to ${item.label}`, icon: item.icon, run: () => go(item.path) })),
  { key: 'failed', label: 'Show failed tasks', status: 'failed' as const, run: () => go({ path: taskListPath, query: { filters: 'state:FAILED' } }) },
  {
    key: 'theme',
    label: `Switch to ${resolvedTheme.value === 'dark' ? 'light' : 'dark'} theme`,
    icon: (resolvedTheme.value === 'dark' ? 'sun' : 'moon') as KIconName,
    run: switchTheme,
  },
].filter(action => has(action.label)))

/** The task types, most recently seen first; read each time the palette opens. */
const types = ref<{ name: string, lastSeen: number }[]>([])
async function loadTypes() {
  try {
    const rows = await apiService.getRegistryTasks()
    types.value = (Array.isArray(rows) ? rows : [])
      .filter(row => row.name)
      .map(row => ({ name: row.name, lastSeen: Date.parse(row.last_seen) || 0 }))
      .sort((a, b) => b.lastSeen - a.lastSeen)
  } catch {
    // Pages and actions still work; the task types are left out.
    types.value = []
  }
}

const TASKS_SHOWN = 6
const shortName = (name: string) => name.split('.').pop() || name
const moduleRoot = (name: string) => name.includes('.') ? name.split('.')[0] : ''
const typeHits = computed(() => types.value.filter(type => has(type.name)).slice(0, TASKS_SHOWN))

/* A run by its ID: only an exact ID finds one, so look it up when the text could be one. */
const looksLikeId = (text: string) => text.length >= 8 && !/\s/.test(text) && /\d/.test(text)
const lookup = ref<{ state: 'idle' | 'searching' | 'found' | 'missing' | 'error', run: TaskEvent | null, error: string }>({ state: 'idle', run: null, error: '' })
let lookupSeq = 0
async function lookupRun(taskId: string) {
  const seq = ++lookupSeq
  try {
    const events = await apiService.getTaskEvents(taskId)
    if (seq !== lookupSeq) return
    const latest = [...events].sort((a, b) => Date.parse(b.timestamp) - Date.parse(a.timestamp))[0] ?? null
    lookup.value = { state: latest ? 'found' : 'missing', run: latest, error: '' }
  } catch (err) {
    if (seq !== lookupSeq) return
    const info = describeRequestError(err)
    lookup.value = info.status === 404
      ? { state: 'missing', run: null, error: '' }
      : { state: 'error', run: null, error: info.summary }
  }
}
const debouncedLookup = useDebounceFn(lookupRun, 250)

watch(query, () => {
  const text = query.value.trim()
  lookupSeq++
  if (!looksLikeId(text) || typeHits.value.length) {
    lookup.value = { state: 'idle', run: null, error: '' }
    return
  }
  lookup.value = { state: 'searching', run: null, error: '' }
  void debouncedLookup(text)
})

const runHit = computed(() => lookup.value.state === 'found' ? lookup.value.run : null)
const nothing = computed(() => !actions.value.length && !typeHits.value.length && !runHit.value)

const commandRef = ref<InstanceType<typeof Command> | null>(null)
// A run found after typing stopped becomes the first option: highlight it, as typing does.
watch(runHit, (run) => {
  if (run && !actions.value.length) commandRef.value?.highlightFirstItem()
})

function close() {
  open.value = false
}

async function go(to: Parameters<typeof router.push>[0]) {
  close()
  await router.push(to)
}

function switchTheme() {
  toggleTheme()
  close()
}

function openRun(taskId: string) {
  return go({ path: taskListPath, query: { task: taskId } })
}

/** A task type opens its latest run; with none (cleaned up), the list filtered to the type. */
async function openType(name: string) {
  close()
  try {
    const page = await apiService.getRecentEvents({ limit: 1, filters: `task:${name}` })
    const latest = page.data?.[0]
    if (latest) {
      await router.push({ path: taskListPath, query: { task: latest.task_id } })
      return
    }
  } catch {
    // The list filtered to the type is the next best place.
  }
  await router.push({ path: taskListPath, query: { filters: `task:${name}` } })
}

watch(open, (isOpen) => {
  if (!isOpen) return
  query.value = ''
  lookup.value = { state: 'idle', run: null, error: '' }
  void loadTypes()
})

/**
 * A dialog, sheet or alert covers the page: the palette does not open over it. Menus and
 * popovers do not count; they close when the palette takes the focus.
 */
function overlayOpen() {
  return [...document.querySelectorAll('[role="dialog"][data-state="open"], [role="alertdialog"][data-state="open"]')]
    .some(element => !element.closest('[data-reka-popper-content-wrapper]'))
}

function handleKeydown(event: KeyboardEvent) {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault()
    if (!open.value && overlayOpen()) return
    open.value = !open.value
    return
  }
  if (!open.value || event.key !== 'Escape') return
  event.preventDefault()
  close()
}

onMounted(() => {
  document.addEventListener('keydown', handleKeydown)
})
onUnmounted(() => {
  document.removeEventListener('keydown', handleKeydown)
})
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
          aria-label="Search"
          data-testid="command-palette"
        >
          <Command ref="commandRef">
            <div class="flex h-12 items-center gap-2.5 border-b border-line-subtle px-4 text-fg-subtle">
              <Search class="size-4 shrink-0" />
              <ListboxFilter
                v-model="query"
                auto-focus
                aria-label="Search"
                placeholder="Search tasks, pages and actions"
                autocomplete="off"
                class="flex h-full w-full bg-transparent text-base text-fg outline-none placeholder:text-fg-subtle"
              />
            </div>
            <CommandList class="max-h-[330px] p-1.5">
              <p
                v-if="nothing"
                class="px-2.5 py-3 text-sm text-fg-subtle"
                aria-live="polite"
              >
                <template v-if="lookup.state === 'searching'">
                  Looking up “{{ query.trim() }}”…
                </template>
                <span
                  v-else-if="lookup.state === 'error'"
                  class="text-danger"
                >{{ lookup.error }}</span>
                <template v-else>
                  Nothing found
                </template>
              </p>
              <CommandGroup
                v-if="actions.length"
                heading="Actions"
              >
                <CommandItem
                  v-for="action in actions"
                  :key="action.key"
                  :value="action.key"
                  @select="action.run"
                >
                  <StatusIcon
                    v-if="action.status"
                    :status="action.status"
                  />
                  <KIcon
                    v-else-if="action.icon"
                    :name="action.icon"
                  />
                  <span>{{ action.label }}</span>
                </CommandItem>
              </CommandGroup>
              <CommandGroup
                v-if="typeHits.length || runHit"
                heading="Tasks"
              >
                <CommandItem
                  v-if="runHit"
                  :value="`run-${runHit.task_id}`"
                  data-testid="command-palette-task"
                  @select="openRun(runHit.task_id)"
                >
                  <StatusIcon :status="runHit.is_orphan ? 'orphaned' : taskStatusFrom(runHit.event_type)" />
                  <span class="truncate">{{ shortName(runHit.task_name || 'Unknown task') }}</span>
                  <span class="ml-auto shrink-0 text-fg-subtle">{{ moduleRoot(runHit.task_name || '') }}</span>
                </CommandItem>
                <CommandItem
                  v-for="type in typeHits"
                  :key="type.name"
                  :value="`type-${type.name}`"
                  @select="openType(type.name)"
                >
                  <KIcon name="tasks" />
                  <span class="truncate">{{ shortName(type.name) }}</span>
                  <span class="ml-auto shrink-0 text-fg-subtle">{{ moduleRoot(type.name) }}</span>
                </CommandItem>
              </CommandGroup>
            </CommandList>
          </Command>
        </div>
      </div>
    </Transition>
  </Teleport>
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
