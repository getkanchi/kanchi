<template>
  <div>
    <Dialog
      :open="open"
      @update:open="(value) => { if (!value) $emit('close') }"
    >
      <DialogContent class="max-w-xl">
        <DialogHeader>
          <DialogTitle>{{ spec ? labelWords(spec.label) : action.type }}</DialogTitle>
          <DialogDescription>
            {{ spec?.description || 'Set the parameters of this action.' }}
          </DialogDescription>
        </DialogHeader>

        <div class="space-y-4">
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

          <details class="group">
            <summary class="flex cursor-pointer list-none items-center gap-1.5 text-sm text-fg-muted hover:text-fg [&::-webkit-details-marker]:hidden">
              <ChevronRight
                class="size-4 transition-transform duration-base group-open:rotate-90"
                aria-hidden="true"
              />
              More options
            </summary>
            <div class="mt-3 space-y-4 pl-[22px]">
              <div class="flex items-start justify-between gap-3">
                <div>
                  <label
                    for="action-continue-on-failure"
                    class="text-sm text-fg"
                  >Run the next action if this one fails</label>
                  <p class="text-xs text-fg-subtle">
                    Off: a failure here stops the actions after it.
                  </p>
                </div>
                <Switch
                  id="action-continue-on-failure"
                  aria-label="Run the next action if this one fails"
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

          <!-- Try it on one: send this action once, before the workflow sends it for real (rule 13). -->
          <div
            v-if="spec?.testable"
            class="flex flex-wrap items-center gap-x-3 gap-y-2 rounded-xl bg-sunken px-3.5 py-3"
          >
            <p class="min-w-0 flex-1 text-sm text-fg-muted">
              Send it once with a sample “{{ eventWords }}” event.
            </p>
            <Button
              variant="outline"
              size="sm"
              :disabled="!isValid || testing"
              @click="sendTest"
            >
              <Send />
              {{ testing ? 'Sending…' : 'Send test' }}
            </Button>
            <p
              v-if="testResult"
              role="status"
              class="w-full text-sm"
              :class="testResult.ok ? 'text-fg' : 'text-danger'"
            >
              {{ testResult.message }}
            </p>
          </div>
        </div>

        <DialogFooter>
          <Button
            variant="ghost"
            @click="$emit('close')"
          >
            Cancel
          </Button>
          <Button
            variant="primary"
            :disabled="!isValid"
            @click="save"
          >
            {{ adding ? 'Add action' : 'Done' }}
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
import { ChevronRight, Send } from 'lucide-vue-next'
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
import { labelWords, triggerWords } from '~/utils/workflowRules'

const props = defineProps<{
  action: ActionConfig
  open: boolean
  /** A new action: its button adds it; an existing one's says Done. */
  adding?: boolean
  triggerType?: string
}>()

const emit = defineEmits<{
  'update:action': [action: ActionConfig]
  'close': []
}>()

const workflowStore = useWorkflowsStore()
const spec = computed(() => workflowStore.actionCatalog.find(entry => entry.type === props.action.type))
const eventWords = computed(() => triggerWords(props.triggerType || 'task.failed', workflowStore.triggerCatalog))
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
      : { ok: false, message: result.error_message || 'It was not delivered.' }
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
