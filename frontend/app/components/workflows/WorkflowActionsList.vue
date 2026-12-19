<template>
  <div>
    <ol
      v-if="actions.length"
      ref="listEl"
      class="-my-1 divide-y divide-line-subtle"
    >
      <li
        v-for="(row, index) in rows"
        :key="index"
        class="py-2.5"
        data-testid="workflow-action"
        :data-open="openIndex === index ? '' : undefined"
      >
        <div class="flex items-start gap-3">
          <component
            :is="row.icon"
            class="mt-0.5 size-4 shrink-0 text-fg-muted"
            aria-hidden="true"
          />
          <!-- Open: what kind of action it is; closed: what it does, in words. -->
          <div
            v-if="openIndex === index"
            class="min-w-0 flex-1 text-sm"
          >
            <p class="font-medium text-fg">
              {{ row.kind }}
            </p>
            <p
              v-if="row.description"
              class="mt-0.5 text-fg-muted"
            >
              {{ row.description }}
            </p>
          </div>
          <div
            v-else
            class="min-w-0 flex-1 text-sm"
          >
            <p class="text-fg">
              {{ row.title }}
            </p>
            <p
              v-if="row.detail"
              class="mt-0.5 line-clamp-3 break-words text-fg-muted"
              :class="row.mono && 'font-mono text-xs tracking-mono'"
            >
              {{ row.detail }}
            </p>
            <p
              v-if="row.needs"
              class="mt-0.5 text-fg-muted"
            >
              {{ row.needs }}
            </p>
          </div>
          <div class="-my-1 flex shrink-0 items-center gap-0.5">
            <Button
              v-if="openIndex !== index"
              variant="ghost"
              size="sm"
              data-change
              :aria-label="`Change action ${index + 1}`"
              @click="openRow(index)"
            >
              Change
            </Button>
            <IconButton
              :icon="X"
              :aria-label="`Remove action ${index + 1}`"
              @click="removeAction(index)"
            />
          </div>
        </div>

        <WorkflowActionForm
          v-if="openIndex === index && actions[index]"
          ref="formRef"
          class="mb-1.5 mt-4 sm:pl-7"
          :action="actions[index]!"
          :adding="openIsNew"
          :trigger-type="triggerType"
          @update:action="updateAction(index, $event)"
          @done="close(false)"
          @cancel="close(true)"
        />
      </li>
    </ol>

    <!-- Which kind of action: a menu of the catalog's actions, each with what it does. -->
    <DropdownMenu>
      <DropdownMenuTrigger as-child>
        <Button
          ref="addButton"
          variant="ghost"
          size="sm"
          class="-ml-2.5"
          :class="actions.length ? 'mt-2' : ''"
        >
          <Plus />
          Add an action
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent
        align="start"
        :collision-padding="16"
        class="w-80 max-w-[calc(100vw-2rem)]"
        @close-auto-focus="onMenuClosed"
      >
        <DropdownMenuItem
          v-for="actionType in actionTypes"
          :key="actionType.type"
          class="!h-auto items-start py-2"
          @select="addAction(actionType.type)"
        >
          <component
            :is="getActionIcon(actionType.type)"
            class="mt-0.5"
            aria-hidden="true"
          />
          <span class="min-w-0">
            <span class="block font-medium text-fg">{{ labelWords(actionType.label) }}</span>
            <span class="block text-fg-muted">{{ actionType.description }}</span>
          </span>
        </DropdownMenuItem>
        <DropdownMenuItem
          v-if="!actionTypes.length"
          disabled
          class="!h-auto py-2"
        >
          Kanchi has not loaded its actions. Reload the page to try again.
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  </div>
</template>

<script setup lang="ts">
/**
 * The workflow's actions, in the order they run, each in words: "Slack #payments" and the
 * message it posts, "Retry after 30 s". Change opens the action's parameters in its row, one row
 * at a time; Add an action picks a kind from a menu and opens the new row. A new action closed
 * without its required parameters is dropped again.
 */
import { ref, nextTick, computed, onMounted, watch, type ComponentPublicInstance } from 'vue'
import { Plus, X, Zap, MessageSquare, RotateCw } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import IconButton from '~/components/common/IconButton.vue'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '~/components/ui/dropdown-menu'
import WorkflowActionForm from './WorkflowActionForm.vue'
import type { ActionConfig } from '~/types/workflow'
import { useWorkflowsStore } from '~/stores/workflows'
import { actionDetail, labelWords } from '~/utils/workflowRules'
import { missingParamWords } from './actionParams'

const props = defineProps<{
  actions: ActionConfig[]
  /** The workflow's trigger, used for test sends. */
  triggerType?: string
}>()

const emit = defineEmits<{
  'update:actions': [actions: ActionConfig[]]
}>()

const workflowStore = useWorkflowsStore()

/** The open row, whether it was just added, and its action as it was when it opened. */
const openIndex = ref<number | null>(null)
const openIsNew = ref(false)
let before: ActionConfig | null = null
/** A kind was picked from the menu: focus goes to the new row, not back to the button. */
let picked = false

const listEl = ref<HTMLElement | null>(null)
const addButton = ref<ComponentPublicInstance | null>(null)
const formRef = ref<InstanceType<typeof WorkflowActionForm>[] | InstanceType<typeof WorkflowActionForm> | null>(null)

const actionTypes = computed(() => workflowStore.actionCatalog)
const ACTION_ICONS: Record<string, typeof Zap> = {
  'slack.notify': MessageSquare,
  'task.retry': RotateCw,
}

function missingParams(action: ActionConfig): string[] {
  return missingParamWords(action, actionTypes.value)
}

const rows = computed(() => props.actions.map((action) => {
  const { title, detail, mono } = actionDetail(action, workflowStore.actionConfigs)
  const spec = actionTypes.value.find(entry => entry.type === action.type)
  const missing = missingParams(action)
  return {
    icon: getActionIcon(action.type),
    kind: spec ? labelWords(spec.label) : action.type,
    description: spec?.description ?? null,
    title,
    detail,
    mono,
    needs: missing.length ? `Not set up yet: it needs its ${missing.join(' and ')}.` : null,
  }
}))

/**
 * What this list last sent up. The parent's new array arrives as a prop only on its next render,
 * and Done sends the action and closes the row in one go.
 */
let sent: ActionConfig[] | null = null
watch(() => props.actions, () => {
  sent = null
})

function current(): ActionConfig[] {
  return sent ?? props.actions
}

function send(list: ActionConfig[]) {
  sent = list
  emit('update:actions', list)
}

/**
 * The list once the open row closes: as it is now, or put back as it was when the row opened.
 * A new action that then lacks a required parameter is left out.
 */
function withOpenRowClosed(list: ActionConfig[], restore: boolean): ActionConfig[] {
  const index = openIndex.value
  if (index === null || !list[index]) return list
  let next = list
  if (restore && before && list[index] !== before) {
    next = [...list]
    next[index] = before
  }
  if (openIsNew.value && missingParams(next[index]!).length) next = next.filter((_, i) => i !== index)
  return next
}

function form() {
  return Array.isArray(formRef.value) ? formRef.value[0] : formRef.value
}

async function focusOpenRow() {
  await nextTick()
  form()?.focus()
}

/** Opening a row closes the open one, keeping what it shows. */
function openRow(index: number) {
  const old = current()
  const list = withOpenRowClosed(old, false)
  if (list !== old) send(list)
  openIndex.value = index
  openIsNew.value = false
  before = list[index] ?? null
  void focusOpenRow()
}

function addAction(type: string) {
  const old = current()
  const list = withOpenRowClosed(old, false)
  const fresh: ActionConfig = { type, params: {}, continue_on_failure: true }
  send([...list, fresh])
  openIndex.value = list.length
  openIsNew.value = true
  before = fresh
  picked = true
}

function onMenuClosed(event: Event) {
  if (!picked) return
  picked = false
  event.preventDefault()
  void focusOpenRow()
}

/** Done keeps the action as it is; Cancel and Esc put it back. Focus returns to its row. */
async function close(restore: boolean) {
  const index = openIndex.value
  const old = current()
  const list = withOpenRowClosed(old, restore)
  if (list !== old) send(list)
  const kept = index !== null && list.length === old.length
  openIndex.value = null
  openIsNew.value = false
  before = null
  await nextTick()
  const target = kept
    ? listEl.value?.querySelectorAll<HTMLElement>('[data-change]')[index!]
    : (addButton.value?.$el as HTMLElement | undefined)
  target?.focus()
}

function removeAction(index: number) {
  if (openIndex.value === index) {
    openIndex.value = null
    before = null
  } else if (openIndex.value !== null && openIndex.value > index) {
    openIndex.value -= 1
  }
  send(current().filter((_, i) => i !== index))
}

function updateAction(index: number, action: ActionConfig) {
  const updated = [...current()]
  updated[index] = action
  send(updated)
}

function getActionIcon(type: string) {
  return ACTION_ICONS[type] || Zap
}

onMounted(async () => {
  if (!workflowStore.actionCatalog.length) {
    try {
      await workflowStore.fetchWorkflowMetadata()
    } catch (e) {
      console.error('Failed to load workflow metadata:', e)
    }
  }
  if (!workflowStore.actionConfigs.length) {
    try {
      // Names for the stored destinations shown in the summaries.
      await workflowStore.fetchActionConfigs()
    } catch (e) {
      console.error('Failed to load action configs:', e)
    }
  }
})
</script>
