<template>
  <div>
    <div
      v-if="actions.length === 0"
      class="border-2 border-dashed border-border-subtle rounded-lg p-6 text-center"
    >
      <Zap class="h-8 w-8 text-text-muted mx-auto mb-2" />
      <p class="text-sm text-text-secondary mb-3">
        No actions configured
      </p>
      <Button
        size="sm"
        variant="outline"
        @click="showActionSelector = true"
      >
        <Plus class="h-3.5 w-3.5 mr-1.5" />
        Add Action
      </Button>
    </div>

    <div
      v-else
      class="space-y-3"
    >
      <!-- Actions List -->
      <div
        v-for="(action, index) in actions"
        :key="index"
        class="border border-border-subtle rounded-lg p-4 bg-background-raised"
      >
        <div class="flex items-start justify-between gap-3 mb-3">
          <div class="flex items-start gap-3 flex-1 min-w-0">
            <div class="text-sm font-mono text-text-muted">
              {{ index + 1 }}.
            </div>
            <div class="flex-1 min-w-0">
              <div class="flex items-center gap-2 mb-1">
                <component
                  :is="getActionIcon(action.type)"
                  class="h-4 w-4 text-primary flex-shrink-0"
                />
                <span class="text-sm font-medium text-text-primary">
                  {{ getActionLabel(action.type) }}
                </span>
              </div>
              <p class="text-xs text-text-muted">
                {{ getActionDescription(action.type) }}
              </p>
            </div>
          </div>
          <div class="flex items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              class="h-7 w-7 p-0"
              :aria-label="`Configure action ${index + 1}`"
              @click="editAction(index)"
            >
              <Settings class="h-3.5 w-3.5" />
            </Button>
            <Button
              variant="ghost"
              size="sm"
              class="h-7 w-7 p-0"
              :aria-label="`Remove action ${index + 1}`"
              @click="removeAction(index)"
            >
              <X class="h-3.5 w-3.5 text-status-error" />
            </Button>
          </div>
        </div>

        <!-- Action Configuration Summary -->
        <div
          v-if="summaryOf(action).length"
          class="text-xs text-text-muted pl-7 space-y-1"
        >
          <div
            v-for="line in summaryOf(action)"
            :key="line"
          >
            {{ line }}
          </div>
        </div>
      </div>

      <!-- Add Action Button -->
      <Button
        size="sm"
        variant="outline"
        class="w-full"
        @click="showActionSelector = true"
      >
        <Plus class="h-3.5 w-3.5 mr-1.5" />
        Add Action
      </Button>
    </div>

    <!-- Action Type Selector Dialog -->
    <Dialog
      :open="showActionSelector"
      @update:open="showActionSelector = $event"
    >
      <DialogContent class="max-w-lg">
        <DialogHeader>
          <DialogTitle>Add Action</DialogTitle>
          <DialogDescription>
            Choose what to do when this workflow triggers
          </DialogDescription>
        </DialogHeader>

        <div
          v-if="actionTypes.length"
          class="grid grid-cols-2 gap-3"
        >
          <button
            v-for="actionType in actionTypes"
            :key="actionType.type"
            class="p-4 rounded-lg border border-border-subtle hover:border-primary hover:bg-background-hover transition-colors text-left"
            @click="selectActionType(actionType.type)"
          >
            <component
              :is="getActionIcon(actionType.type)"
              class="h-6 w-6 text-primary mb-2"
            />
            <div class="text-sm font-medium text-text-primary mb-1">
              {{ actionType.label }}
            </div>
            <div class="text-xs text-text-muted">
              {{ actionType.description }}
            </div>
          </button>
        </div>
        <div
          v-else
          class="text-sm text-text-muted"
        >
          No actions available. Configure action metadata on the backend.
        </div>
      </DialogContent>
    </Dialog>

    <!-- Action Configuration Dialog: rendered from the action's parameters in the catalog -->
    <WorkflowActionConfigDialog
      v-if="editingAction !== null && actions[editingAction]"
      :key="editingAction"
      :action="actions[editingAction]!"
      :open="editingAction !== null"
      :trigger-type="triggerType"
      @update:action="updateAction(editingAction, $event)"
      @close="handleConfigClose"
    />
  </div>
</template>

<script setup lang="ts">
import { ref, nextTick, computed, onMounted } from 'vue'
import { Plus, X, Settings, Zap, MessageSquare, RotateCw } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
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
const workflowStore = useWorkflowsStore()

const actionTypes = computed(() => workflowStore.actionCatalog)
const ACTION_ICONS: Record<string, any> = {
  'slack.notify': MessageSquare,
  'task.retry': RotateCw,
}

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
  editingAction.value = props.actions.length - 1
}

function editAction(index: number) {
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
}

function handleConfigClose() {
  // A newly added action closed without its required parameters is removed again.
  if (editingAction.value !== null) {
    const action = props.actions[editingAction.value]
    const spec = actionTypes.value.find(entry => entry.type === action?.type)
    const incomplete = (spec?.params ?? []).some(
      param => param.required && isParamMissing(action?.params[param.name]),
    )
    if (action && incomplete) {
      removeAction(editingAction.value)
    }
  }
  editingAction.value = null
}

/** "Label: value" lines for the basic parameters that are set. */
function summaryOf(action: ActionConfig): string[] {
  const spec = actionTypes.value.find(entry => entry.type === action.type)
  const lines: string[] = []
  for (const param of spec?.params ?? []) {
    const value = action.params?.[param.name]
    if (param.advanced || isParamMissing(value)) continue
    let shown: string
    if (param.kind === 'config') {
      shown = workflowStore.actionConfigs.find(config => config.id === value)?.name ?? String(value)
    } else if (param.kind === 'boolean') {
      shown = value ? 'yes' : 'no'
    } else if (param.kind === 'select') {
      shown = param.options?.find(option => option.value === value)?.label ?? String(value)
    } else {
      shown = truncate(String(value), 60)
    }
    lines.push(`${param.label}: ${shown}`)
  }
  return lines
}

function getActionIcon(type: string) {
  return ACTION_ICONS[type] || Zap
}

function getActionLabel(type: string): string {
  const catalog = actionTypes.value.find(a => a.type === type)
  return catalog?.label || type
}

function getActionDescription(type: string): string {
  const catalog = actionTypes.value.find(a => a.type === type)
  return catalog?.description || ''
}

function truncate(text: string, length: number): string {
  return text.length > length ? text.substring(0, length) + '...' : text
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
