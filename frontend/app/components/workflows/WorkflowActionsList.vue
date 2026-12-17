<template>
  <div>
    <ol
      v-if="actions.length"
      class="-my-1 divide-y divide-line-subtle"
    >
      <li
        v-for="(row, index) in rows"
        :key="index"
        class="flex items-start gap-3 py-2.5"
        data-testid="workflow-action"
      >
        <component
          :is="row.icon"
          class="mt-0.5 size-4 shrink-0 text-fg-muted"
          aria-hidden="true"
        />
        <div class="min-w-0 flex-1 text-sm">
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
            variant="ghost"
            size="sm"
            :aria-label="`Change action ${index + 1}`"
            @click="editAction(index)"
          >
            Change
          </Button>
          <IconButton
            :icon="X"
            :aria-label="`Remove action ${index + 1}`"
            @click="removeAction(index)"
          />
        </div>
      </li>
    </ol>

    <Button
      variant="ghost"
      size="sm"
      class="-ml-2.5"
      :class="actions.length ? 'mt-2' : ''"
      @click="showActionSelector = true"
    >
      <Plus />
      Add an action
    </Button>

    <!-- Which kind of action: the catalog's actions, each with what it does. -->
    <Dialog
      :open="showActionSelector"
      @update:open="showActionSelector = $event"
    >
      <DialogContent class="max-w-md">
        <DialogHeader>
          <DialogTitle>Add an action</DialogTitle>
          <DialogDescription>
            It runs each time the workflow matches an event, after the actions above it.
          </DialogDescription>
        </DialogHeader>

        <div
          v-if="actionTypes.length"
          class="-mx-2 space-y-0.5"
        >
          <button
            v-for="actionType in actionTypes"
            :key="actionType.type"
            type="button"
            class="flex w-full items-start gap-3 rounded-lg px-2 py-2.5 text-left transition-colors duration-fast hover:bg-hover"
            @click="selectActionType(actionType.type)"
          >
            <component
              :is="getActionIcon(actionType.type)"
              class="mt-0.5 size-4 shrink-0 text-fg-muted"
              aria-hidden="true"
            />
            <span class="min-w-0 text-sm">
              <span class="block font-medium text-fg">{{ labelWords(actionType.label) }}</span>
              <span class="block text-fg-muted">{{ actionType.description }}</span>
            </span>
          </button>
        </div>
        <p
          v-else
          class="text-sm text-fg-muted"
        >
          Kanchi has not loaded its actions. Reload the page to try again.
        </p>
      </DialogContent>
    </Dialog>

    <!-- Action Configuration Dialog: rendered from the action's parameters in the catalog -->
    <WorkflowActionConfigDialog
      v-if="editingAction !== null && actions[editingAction]"
      :key="editingAction"
      :action="actions[editingAction]!"
      :open="editingAction !== null"
      :adding="addingAction"
      :trigger-type="triggerType"
      @update:action="updateAction(editingAction, $event)"
      @close="handleConfigClose"
    />
  </div>
</template>

<script setup lang="ts">
/**
 * The workflow's actions, in the order they run, each in words: "Slack #payments" and the
 * message it posts, "Retry after 30 s". Change opens the action's parameters; a new action opens
 * them at once and is dropped again when closed without its required ones.
 */
import { ref, nextTick, computed, onMounted } from 'vue'
import { Plus, X, Zap, MessageSquare, RotateCw } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import IconButton from '~/components/common/IconButton.vue'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog'
import WorkflowActionConfigDialog from './WorkflowActionConfigDialog.vue'
import type { ActionConfig } from '~/types/workflow'
import { useWorkflowsStore } from '~/stores/workflows'
import { actionDetail, labelWords } from '~/utils/workflowRules'
import { isParamMissing } from './actionParams'

const props = defineProps<{
  actions: ActionConfig[]
  /** The workflow's trigger, used for test sends. */
  triggerType?: string
}>()

const emit = defineEmits<{
  'update:actions': [actions: ActionConfig[]]
}>()

const showActionSelector = ref(false)
const editingAction = ref<number | null>(null)
const addingAction = ref(false)
const workflowStore = useWorkflowsStore()

const actionTypes = computed(() => workflowStore.actionCatalog)
const ACTION_ICONS: Record<string, typeof Zap> = {
  'slack.notify': MessageSquare,
  'task.retry': RotateCw,
}

/** The required parameters an action still lacks, e.g. a Slack webhook that was deleted. */
function missingParams(action: ActionConfig): string[] {
  const spec = actionTypes.value.find(entry => entry.type === action.type)
  return (spec?.params ?? [])
    .filter(param => param.required && isParamMissing(action.params?.[param.name]))
    // "Message" reads as "its message"; a name such as Slack keeps its capital.
    .map(param => (/^Slack\b/.test(param.label) ? param.label : param.label.charAt(0).toLowerCase() + param.label.slice(1)))
}

const rows = computed(() => props.actions.map((action) => {
  const { title, detail, mono } = actionDetail(action, workflowStore.actionConfigs)
  const missing = missingParams(action)
  return {
    icon: getActionIcon(action.type),
    title,
    detail,
    mono,
    needs: missing.length ? `Not set up yet: it needs its ${missing.join(' and ')}.` : null,
  }
}))

async function selectActionType(type: string) {
  const newAction: ActionConfig = {
    type,
    params: {},
    continue_on_failure: true,
  }

  emit('update:actions', [...props.actions, newAction])
  showActionSelector.value = false

  // Wait for the action to be added to the array before opening config dialog
  await nextTick()
  addingAction.value = true
  editingAction.value = props.actions.length - 1
}

function editAction(index: number) {
  addingAction.value = false
  editingAction.value = index
}

function removeAction(index: number) {
  const updated = props.actions.filter((_, i) => i !== index)
  emit('update:actions', updated)
}

function updateAction(index: number, action: ActionConfig) {
  const updated = [...props.actions]
  updated[index] = action
  emit('update:actions', updated)
  editingAction.value = null
  addingAction.value = false
}

function handleConfigClose() {
  // A newly added action closed without its required parameters is removed again. One that
  // was already there stays, and says what it lacks.
  if (editingAction.value !== null && addingAction.value) {
    const action = props.actions[editingAction.value]
    if (action && missingParams(action).length) {
      removeAction(editingAction.value)
    }
  }
  editingAction.value = null
  addingAction.value = false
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
