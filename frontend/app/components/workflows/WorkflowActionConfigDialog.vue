<template>
  <div>
    <Dialog
      :open="open"
      @update:open="(value) => { if (!value) $emit('close') }"
    >
      <DialogContent class="max-w-2xl">
        <DialogHeader>
          <DialogTitle>Configure {{ spec?.label || action.type }}</DialogTitle>
          <DialogDescription>
            {{ spec?.description || 'Set the parameters of this action' }}
          </DialogDescription>
        </DialogHeader>

        <div class="space-y-4 py-4">
          <WorkflowActionParamField
            v-for="param in basicParams"
            :key="param.name"
            :param="param"
            :model-value="localAction.params[param.name]"
            :configs="configsFor(param)"
            :trigger-type="triggerType"
            @update:model-value="setParam(param.name, $event)"
            @manage="managedConfigType = param.config_type || null"
          />

          <details class="border border-border-subtle rounded-lg">
            <summary class="p-3 cursor-pointer text-xs font-medium text-text-primary hover:bg-background-hover-subtle">
              Advanced Options
            </summary>
            <div class="p-3 border-t border-border-subtle space-y-3">
              <div class="flex items-center justify-between">
                <div>
                  <label class="text-xs font-medium text-text-primary">Continue on Failure</label>
                  <p class="text-xs text-text-muted">
                    Run the next action even if this one fails
                  </p>
                </div>
                <Switch
                  aria-label="Continue on Failure"
                  :model-value="localAction.continue_on_failure ?? true"
                  @update:model-value="localAction.continue_on_failure = $event"
                />
              </div>
              <WorkflowActionParamField
                v-for="param in advancedParams"
                :key="param.name"
                :param="param"
                :model-value="localAction.params[param.name]"
                :configs="configsFor(param)"
                :trigger-type="triggerType"
                @update:model-value="setParam(param.name, $event)"
                @manage="managedConfigType = param.config_type || null"
              />
            </div>
          </details>

          <div
            v-if="spec?.testable"
            class="rounded-lg border border-border-subtle bg-background-base p-3 space-y-2"
          >
            <div class="flex items-center justify-between gap-3">
              <p class="text-xs text-text-muted">
                Send this action once with a sample {{ triggerType || 'task.failed' }} event.
              </p>
              <Button
                variant="outline"
                size="sm"
                :disabled="!isValid || testing"
                @click="sendTest"
              >
                <Send class="h-3.5 w-3.5 mr-1.5" />
                {{ testing ? 'Sending...' : 'Send test' }}
              </Button>
            </div>
            <p
              v-if="testResult"
              role="status"
              class="text-xs"
              :class="testResult.ok ? 'text-status-success' : 'text-status-error'"
            >
              {{ testResult.message }}
            </p>
          </div>
        </div>

        <DialogFooter>
          <Button
            variant="outline"
            @click="$emit('close')"
          >
            Cancel
          </Button>
          <Button
            :disabled="!isValid"
            @click="save"
          >
            Save
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>

    <WorkflowSlackConfigManager
      v-if="managedConfigType === 'slack.notify'"
      :open="true"
      :enable-selection="true"
      @close="managedConfigType = null"
      @select="selectManagedConfig"
    />
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { Send } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { Switch } from '~/components/ui/switch'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog'
import WorkflowActionParamField from '~/components/workflows/WorkflowActionParamField.vue'
import WorkflowSlackConfigManager from '~/components/workflows/WorkflowSlackConfigManager.vue'
import type { ActionConfig, ActionParamMetadata } from '~/types/workflow'
import { useWorkflowsStore } from '~/stores/workflows'
import { isParamMissing, withDefaults } from '~/components/workflows/actionParams'

const props = defineProps<{
  action: ActionConfig
  open: boolean
  triggerType?: string
}>()

const emit = defineEmits<{
  'update:action': [action: ActionConfig]
  'close': []
}>()

const workflowStore = useWorkflowsStore()
const spec = computed(() => workflowStore.actionCatalog.find(entry => entry.type === props.action.type))
const params = computed<ActionParamMetadata[]>(() => spec.value?.params ?? [])
const basicParams = computed(() => params.value.filter(param => !param.advanced))
const advancedParams = computed(() => params.value.filter(param => param.advanced))

function copy(action: ActionConfig): ActionConfig {
  return { ...action, params: withDefaults(params.value, action.params) }
}

const localAction = ref<ActionConfig>(copy(props.action))
watch(() => props.action, (action) => {
  localAction.value = copy(action)
}, { deep: true })

const managedConfigType = ref<string | null>(null)
const testing = ref(false)
const testResult = ref<{ ok: boolean, message: string } | null>(null)

const isValid = computed(() =>
  params.value.every(param => !param.required || !isParamMissing(localAction.value.params[param.name])),
)

function setParam(name: string, value: unknown) {
  localAction.value.params = { ...localAction.value.params, [name]: value }
  testResult.value = null
}

function configsFor(param: ActionParamMetadata) {
  if (param.kind !== 'config') return []
  return workflowStore.actionConfigs.filter(config => config.action_type === param.config_type)
}

function selectManagedConfig(configId: string) {
  const param = params.value.find(entry => entry.kind === 'config' && entry.config_type === managedConfigType.value)
  managedConfigType.value = null
  if (param && configId) setParam(param.name, configId)
}

async function sendTest() {
  testing.value = true
  testResult.value = null
  try {
    const result = await workflowStore.testAction({
      type: localAction.value.type,
      params: localAction.value.params,
      trigger_type: props.triggerType || undefined,
    })
    const status = result.result?.status_code ? ` (HTTP ${result.result.status_code})` : ''
    testResult.value = result.status === 'success'
      ? { ok: true, message: `Delivered${status}` }
      : { ok: false, message: result.error_message || 'The test was not delivered' }
  } catch (err) {
    testResult.value = { ok: false, message: err instanceof Error ? err.message : 'The test failed' }
  } finally {
    testing.value = false
  }
}

function save() {
  emit('update:action', localAction.value)
}

onMounted(async () => {
  const configTypes = new Set(params.value.filter(p => p.kind === 'config').map(p => p.config_type))
  for (const configType of configTypes) {
    if (!configType || workflowStore.actionConfigs.some(config => config.action_type === configType)) continue
    try {
      await workflowStore.fetchActionConfigs({ action_type: configType })
    } catch (err) {
      console.error('Failed to load action configs:', err)
    }
  }
})
</script>
