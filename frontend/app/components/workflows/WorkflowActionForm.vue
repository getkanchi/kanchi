<template>
  <div
    ref="root"
    role="group"
    :aria-label="title"
    class="space-y-4"
    data-testid="workflow-action-form"
    @keydown.esc="emit('cancel')"
  >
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
              :for="`${idPrefix}-continue-on-failure`"
              class="text-sm text-fg"
            >Run the next action if this one fails</label>
            <p class="text-xs text-fg-subtle">
              Off: a failure here stops the actions after it.
            </p>
          </div>
          <Switch
            :id="`${idPrefix}-continue-on-failure`"
            aria-label="Run the next action if this one fails"
            :model-value="localAction.continue_on_failure ?? true"
            @update:model-value="change({ continue_on_failure: $event })"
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

    <div class="flex flex-wrap items-center gap-2">
      <Button
        variant="primary"
        :disabled="!isValid"
        @click="done"
      >
        {{ adding ? 'Add action' : 'Done' }}
      </Button>
      <Button
        variant="ghost"
        @click="emit('cancel')"
      >
        Cancel
      </Button>
    </div>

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
/**
 * One action's parameters, open in its row of the actions list. Changes apply to the workflow
 * as they are made, so Save never loses what the row shows; Cancel (or Esc) puts the action back
 * as it was when the row opened.
 */
import { computed, onMounted, ref, toRaw, useId, watch } from 'vue'
import { ChevronRight, Send } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { Switch } from '~/components/ui/switch'
import WorkflowActionParamField from '~/components/workflows/WorkflowActionParamField.vue'
import WorkflowSlackConfigManager from '~/components/workflows/WorkflowSlackConfigManager.vue'
import type { ActionConfig, ActionParamMetadata } from '~/types/workflow'
import { useWorkflowsStore } from '~/stores/workflows'
import { isParamMissing, withDefaults } from '~/components/workflows/actionParams'
import { labelWords, triggerWords } from '~/utils/workflowRules'

const props = defineProps<{
  action: ActionConfig
  /** A new action: its button adds it; an existing one's says Done. */
  adding?: boolean
  triggerType?: string
}>()

const emit = defineEmits<{
  'update:action': [action: ActionConfig]
  'done': []
  'cancel': []
}>()

const workflowStore = useWorkflowsStore()
const idPrefix = useId()
const spec = computed(() => workflowStore.actionCatalog.find(entry => entry.type === props.action.type))
const title = computed(() => (spec.value ? labelWords(spec.value.label) : props.action.type))
const eventWords = computed(() => triggerWords(props.triggerType || 'task.failed', workflowStore.triggerCatalog))
const params = computed<ActionParamMetadata[]>(() => spec.value?.params ?? [])
const basicParams = computed(() => params.value.filter(param => !param.advanced))
const advancedParams = computed(() => params.value.filter(param => param.advanced))

function copy(action: ActionConfig): ActionConfig {
  return { ...action, params: withDefaults(params.value, action.params) }
}

const localAction = ref<ActionConfig>(copy(props.action))
// The list hands back what this form sent; only another value (Cancel, a reload) replaces it.
watch(() => props.action, (action) => {
  if (toRaw(action) !== toRaw(localAction.value)) localAction.value = copy(action)
})

const managedConfigType = ref<string | null>(null)
const testing = ref(false)
const testResult = ref<{ ok: boolean, message: string } | null>(null)

const isValid = computed(() =>
  params.value.every(param => !param.required || !isParamMissing(localAction.value.params[param.name])),
)

function change(patch: Partial<ActionConfig>) {
  localAction.value = { ...localAction.value, ...patch }
  testResult.value = null
  emit('update:action', localAction.value)
}

function setParam(name: string, value: unknown) {
  change({ params: { ...localAction.value.params, [name]: value } })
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

function done() {
  // The declared defaults go into the workflow too, as the form showed them.
  emit('update:action', localAction.value)
  emit('done')
}

const root = ref<HTMLElement | null>(null)

/** Puts the cursor in the first field, for a row that has just opened. */
function focus() {
  root.value?.querySelector<HTMLElement>('select, input, textarea')?.focus()
}

defineExpose({ focus })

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
