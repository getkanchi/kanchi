<template>
  <form
    :aria-label="title"
    class="space-y-4"
    data-testid="slack-webhook-form"
    @submit.prevent="save"
    @keydown.esc.stop="emit('cancel')"
  >
    <p
      v-if="!compact"
      class="text-sm font-medium text-fg"
    >
      {{ title }}
    </p>
    <div>
      <label
        :for="ids.name"
        class="mb-1.5 block text-sm text-fg"
      >Name</label>
      <Input
        :id="ids.name"
        ref="nameInput"
        :value="form.name"
        placeholder="#payments"
        @input="updateName(($event.target as HTMLInputElement).value)"
      />
      <p class="mt-1 text-xs text-fg-subtle">
        Workflows show it as “Slack <span class="text-fg-muted">{{ form.name.trim() || '#payments' }}</span>”: the channel it posts to is a good name.
      </p>
    </div>
    <div v-if="!compact">
      <label
        :for="ids.description"
        class="mb-1.5 block text-sm text-fg"
      >Description <span class="text-fg-subtle">(optional)</span></label>
      <Textarea
        :id="ids.description"
        v-model="form.description"
        rows="2"
        placeholder="Who reads this channel"
      />
    </div>
    <div>
      <label
        :for="ids.url"
        class="mb-1.5 block text-sm text-fg"
      >Webhook URL<span
        v-if="keepsCurrentUrl"
        class="text-fg-subtle"
      > (optional)</span></label>
      <Input
        :id="ids.url"
        :value="form.webhook_url"
        type="url"
        :placeholder="urlPlaceholder"
        @input="updateWebhookUrl(($event.target as HTMLInputElement).value)"
      />
      <p class="mt-1 text-xs text-fg-subtle">
        <template v-if="keepsCurrentUrl">
          Now: <span class="font-mono tracking-mono">{{ currentMaskedUrl }}</span>. Kanchi never shows a stored URL again; paste a new one to replace it.
        </template>
        <template v-else>
          From the Slack app's Incoming Webhooks page. Once saved, Kanchi shows only its end.
        </template>
      </p>
    </div>
    <p
      v-if="problem"
      class="break-words text-sm text-danger"
      role="alert"
    >
      {{ problem }}
    </p>
    <div class="flex flex-wrap items-center gap-2">
      <Button
        type="submit"
        variant="primary"
        :size="compact ? 'sm' : 'default'"
        :disabled="!isValid || saving || testing"
      >
        {{ saving ? 'Saving…' : config?.id ? 'Save webhook' : 'Add webhook' }}
      </Button>
      <Button
        type="button"
        variant="outline"
        :size="compact ? 'sm' : 'default'"
        :disabled="!isValid || saving || testing"
        @click="sendTest"
      >
        {{ testing ? 'Testing…' : 'Test' }}
      </Button>
      <Button
        type="button"
        variant="ghost"
        :size="compact ? 'sm' : 'default'"
        :disabled="saving || testing"
        @click="emit('cancel')"
      >
        Cancel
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
  </form>
</template>

<script setup lang="ts">
/**
 * Adds or changes one Slack webhook: its name and URL (and, in Settings, a description). Settings
 * opens it in the list; a workflow's Slack action opens the compact form under its webhook
 * field, for a new one. The API never returns a stored URL, only a masked form, so an edit with
 * the URL left empty keeps the stored one.
 */
import { computed, nextTick, onMounted, reactive, ref, useId } from 'vue'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { Textarea } from '~/components/ui/textarea'
import type {
  ActionConfigDefinition,
  ActionConfigCreateRequest,
  ActionConfigUpdateRequest,
  SlackWebhookTestRequest,
} from '~/types/workflow'
import { useWorkflowsStore } from '~/stores/workflows'

const props = defineProps<{
  /** The webhook to change; none adds one. */
  config?: ActionConfigDefinition | null
  /** Name and URL only, without its own title: inside a workflow's Slack action. */
  compact?: boolean
}>()

const emit = defineEmits<{
  saved: [config: ActionConfigDefinition]
  cancel: []
}>()

const workflowStore = useWorkflowsStore()
const id = useId()
const ids = { name: `${id}-name`, description: `${id}-description`, url: `${id}-url` }

const form = reactive({
  name: props.config?.name ?? '',
  description: props.config?.description ?? '',
  webhook_url: '',
})
const saving = ref(false)
const testing = ref(false)
const problem = ref<string | null>(null)
const testResult = ref<{ ok: boolean, message: string } | null>(null)
const nameInput = ref<InstanceType<typeof Input> | null>(null)
const testRevision = ref(0)

const title = computed(() => (props.config?.id ? `Edit ${props.config.name}` : 'New Slack webhook'))
const currentMaskedUrl = computed<string | null>(() => {
  const config = props.config?.config
  return config?.webhook_url_set ? (config.webhook_url as string) : null
})
const keepsCurrentUrl = computed(() => Boolean(props.config?.id && currentMaskedUrl.value))
const urlPlaceholder = computed(() => (keepsCurrentUrl.value ? 'Leave empty to keep the current webhook' : 'https://hooks.slack.com/services/...'))
const isValid = computed(() => {
  const hasUrl = form.webhook_url.trim().length > 0 || keepsCurrentUrl.value
  return form.name.trim().length > 0 && hasUrl
})

function updateName(value: string) {
  form.name = value
  testResult.value = null
}

function updateWebhookUrl(value: string) {
  form.webhook_url = value
  testRevision.value += 1
  testResult.value = null
}

async function save() {
  if (!isValid.value || saving.value || testing.value) return
  saving.value = true
  problem.value = null
  testResult.value = null
  try {
    const webhookUrl = form.webhook_url.trim()
    const payload = {
      name: form.name.trim(),
      description: form.description.trim() || undefined,
    }
    let result: ActionConfigDefinition
    if (props.config?.id) {
      const updatePayload: ActionConfigUpdateRequest = webhookUrl
        ? { ...payload, config: { webhook_url: webhookUrl } }
        : payload
      result = await workflowStore.updateActionConfig(props.config.id, updatePayload)
    } else {
      const createPayload: ActionConfigCreateRequest = {
        ...payload,
        config: { webhook_url: webhookUrl },
        action_type: 'slack.notify',
      }
      result = await workflowStore.createActionConfig(createPayload)
    }
    emit('saved', result)
  } catch (err) {
    problem.value = workflowStore.error || (err instanceof Error ? err.message : 'Kanchi could not save the webhook.')
    workflowStore.clearError()
  } finally {
    saving.value = false
  }
}

async function sendTest() {
  if (!isValid.value || saving.value || testing.value) return
  const webhookUrl = form.webhook_url.trim()
  let request: SlackWebhookTestRequest | null = null
  if (webhookUrl) {
    request = { webhook_url: webhookUrl }
  } else if (props.config?.id) {
    request = { config_id: props.config.id }
  }
  if (!request) return

  const revision = testRevision.value
  testing.value = true
  testResult.value = null
  problem.value = null
  try {
    const result = await workflowStore.testSlackWebhook(request)
    if (revision !== testRevision.value) return
    testResult.value = result.status === 'success'
      ? { ok: true, message: 'Delivered' }
      : { ok: false, message: result.error_message || 'It was not delivered.' }
  } catch (err) {
    if (revision !== testRevision.value) return
    testResult.value = { ok: false, message: err instanceof Error ? err.message : 'The test failed' }
  } finally {
    testing.value = false
  }
}

onMounted(async () => {
  await nextTick()
  ;(nameInput.value?.$el as HTMLInputElement | undefined)?.focus()
})
</script>
