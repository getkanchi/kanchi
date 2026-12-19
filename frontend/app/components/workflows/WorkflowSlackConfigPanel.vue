<template>
  <div>
    <div class="overflow-hidden rounded-2xl bg-raised shadow-raised">
      <ul
        v-if="rows.length"
        class="divide-y divide-line-subtle"
      >
        <li
          v-for="row in rows"
          :key="row.config.id"
          class="flex flex-wrap items-start gap-x-4 gap-y-2 px-[18px] py-3"
          data-testid="slack-webhook"
        >
          <!-- Deleting asks in the row, by name: the workflows that post through it. -->
          <template v-if="configToDelete?.id === row.config.id">
            <p
              class="min-w-0 flex-[1_1_280px] text-sm text-fg"
              role="group"
              :aria-label="`Delete ${row.config.name}`"
            >
              Delete {{ row.config.name }}?
              <span class="text-fg-muted">
                <template v-if="deleteUsers.length">
                  {{ deleteUsers.length === 1 ? 'One workflow posts' : `${deleteUsers.length} workflows post` }} through it: {{ namesWords(deleteUsers.map(w => `“${w.name}”`)) }}. Their Slack action fails until it gets another webhook.
                </template>
                <template v-else>
                  No workflow posts through it. It cannot be brought back.
                </template>
              </span>
            </p>
            <div class="-my-0.5 flex shrink-0 items-center gap-1">
              <Button
                variant="destructive"
                size="sm"
                :disabled="!!deletingId"
                @click="deleteConfig"
              >
                {{ deletingId ? 'Deleting…' : 'Delete webhook' }}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                :disabled="!!deletingId"
                @click="configToDelete = null"
              >
                Keep it
              </Button>
            </div>
          </template>
          <template v-else>
            <div class="min-w-0 flex-[1_1_240px] text-sm">
              <p class="font-medium text-fg">
                {{ row.config.name }}
              </p>
              <p
                v-if="row.config.description"
                class="mt-0.5 text-fg-muted"
              >
                {{ row.config.description }}
              </p>
              <p class="mt-0.5 text-fg-muted">
                {{ row.usedBy }}<template v-if="row.lastSent">
                  · Last sent {{ row.lastSent }}
                </template>
              </p>
              <p class="mt-0.5 break-all font-mono text-xs tracking-mono text-fg-subtle">
                {{ row.config.config?.webhook_url_set ? row.config.config.webhook_url : 'No webhook URL set' }}
              </p>
            </div>
            <div class="-my-0.5 flex shrink-0 items-center gap-1">
              <Button
                v-if="selectionEnabled"
                variant="default"
                size="sm"
                @click="selectConfig(row.config)"
              >
                Use
              </Button>
              <Button
                variant="ghost"
                size="sm"
                @click="startEdit(row.config)"
              >
                Edit
              </Button>
              <Button
                variant="ghost"
                size="sm"
                :disabled="deletingId === row.config.id"
                @click="confirmDelete(row.config)"
              >
                Delete
              </Button>
            </div>
          </template>
        </li>
      </ul>
      <p
        v-else-if="mode !== 'form'"
        class="px-[18px] py-3 text-sm text-fg-muted"
      >
        No Slack webhooks yet. A workflow's Slack action posts through one.
      </p>

      <!-- Add or change one, in place. -->
      <form
        v-if="mode === 'form'"
        class="space-y-4 border-t border-line-subtle px-[18px] py-4 first:border-t-0"
        :aria-label="editingConfig?.id ? `Edit ${editingConfig.name}` : 'New Slack webhook'"
        @submit.prevent="saveForm"
      >
        <p class="text-sm font-medium text-fg">
          {{ editingConfig?.id ? `Edit ${editingConfig.name}` : 'New Slack webhook' }}
        </p>
        <div>
          <label
            for="slack-webhook-name"
            class="mb-1.5 block text-sm text-fg"
          >Name</label>
          <Input
            id="slack-webhook-name"
            :value="form.name"
            placeholder="#payments"
            @input="form.name = ($event.target as HTMLInputElement).value"
          />
          <p class="mt-1 text-xs text-fg-subtle">
            Workflows show it as “Slack <span class="text-fg-muted">{{ form.name.trim() || '#payments' }}</span>”: the channel it posts to is a good name.
          </p>
        </div>
        <div>
          <label
            for="slack-webhook-description"
            class="mb-1.5 block text-sm text-fg"
          >Description <span class="text-fg-subtle">(optional)</span></label>
          <Textarea
            id="slack-webhook-description"
            v-model="form.description"
            rows="2"
            placeholder="Who reads this channel"
          />
        </div>
        <div>
          <label
            for="slack-webhook-url"
            class="mb-1.5 block text-sm text-fg"
          >Webhook URL<span
            v-if="keepsCurrentUrl"
            class="text-fg-subtle"
          > (optional)</span></label>
          <Input
            id="slack-webhook-url"
            :value="form.webhook_url"
            type="url"
            :placeholder="keepsCurrentUrl ? 'Leave empty to keep the current webhook' : 'https://hooks.slack.com/services/...'"
            @input="form.webhook_url = ($event.target as HTMLInputElement).value"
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
        <div class="flex flex-wrap items-center gap-2">
          <Button
            type="submit"
            variant="primary"
            :disabled="!isFormValid || saving"
          >
            {{ saving ? 'Saving…' : editingConfig?.id ? 'Save webhook' : 'Add webhook' }}
          </Button>
          <Button
            type="button"
            variant="ghost"
            :disabled="saving"
            @click="cancelForm"
          >
            Cancel
          </Button>
        </div>
      </form>
    </div>

    <p
      v-if="problem"
      class="mt-2 break-words text-sm text-danger"
      role="alert"
    >
      {{ problem }}
    </p>

    <Button
      v-if="mode !== 'form'"
      variant="ghost"
      size="sm"
      class="-ml-2.5 mt-2"
      @click="startCreate"
    >
      <Plus />
      New webhook
    </Button>
  </div>
</template>

<script setup lang="ts">
/**
 * The Slack webhooks workflows post through: each says which workflows use it and when it last
 * sent, never the stored URL (the API returns it masked). Settings shows it; the Slack action's
 * Manage opens it in a sheet, where Use picks one.
 */
import { computed, reactive, ref, watch } from 'vue'
import { Plus } from 'lucide-vue-next'

import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { Textarea } from '~/components/ui/textarea'
import type {
  ActionConfigDefinition,
  ActionConfigCreateRequest,
  ActionConfigUpdateRequest,
  WorkflowDefinition,
} from '~/types/workflow'
import { useWorkflowsStore } from '~/stores/workflows'
import { formatShortTime } from '~/utils/taskFormat'
import { namesWords } from '~/utils/workflowRules'

const props = defineProps<{
  active?: boolean
  enableSelection?: boolean
}>()

const emit = defineEmits<{
  select: [configId: string]
  requestClose: []
}>()

const workflowStore = useWorkflowsStore()
const slackConfigs = computed(() =>
  workflowStore.actionConfigs.filter(config => config.action_type === 'slack.notify'),
)
const selectionEnabled = computed(() => props.enableSelection !== false)

const mode = ref<'list' | 'form'>('list')
const editingConfig = ref<ActionConfigDefinition | null>(null)
const configToDelete = ref<ActionConfigDefinition | null>(null)
const deletingId = ref<string | null>(null)
const saving = ref(false)
const problem = ref<string | null>(null)

const form = reactive({
  name: '',
  description: '',
  webhook_url: '',
})

/** The workflows whose Slack action posts through a webhook. */
function usersOf(configId: string | undefined): WorkflowDefinition[] {
  if (!configId) return []
  return workflowStore.workflows.filter(w => w.actions.some(a =>
    a.type === 'slack.notify' && (a.params?.config_id ?? a.config_id) === configId))
}

const rows = computed(() => slackConfigs.value.map((config) => {
  const users = usersOf(config.id)
  const usedBy = users.length
    ? `Used by ${namesWords(users.map(w => `“${w.name}”`))}`
    : 'No workflow uses it'
  return {
    config,
    usedBy,
    lastSent: config.last_used_at ? formatShortTime(config.last_used_at) : null,
  }
}))
const deleteUsers = computed(() => usersOf(configToDelete.value?.id))

// The API never returns a stored webhook URL, only a masked form and webhook_url_set.
// Saving an edit with the URL field empty keeps the stored URL.
const currentMaskedUrl = computed<string | null>(() => {
  const config = editingConfig.value?.config
  return config?.webhook_url_set ? (config.webhook_url as string) : null
})

const keepsCurrentUrl = computed(() => Boolean(editingConfig.value?.id && currentMaskedUrl.value))

const isFormValid = computed(() => {
  const hasUrl = form.webhook_url.trim().length > 0 || keepsCurrentUrl.value
  return form.name.trim().length > 0 && hasUrl
})

function failed(err: unknown, fallback: string) {
  problem.value = workflowStore.error || (err instanceof Error ? err.message : fallback)
  workflowStore.clearError()
}

async function ensureLoaded() {
  try {
    if (!slackConfigs.value.length) await workflowStore.fetchActionConfigs({ action_type: 'slack.notify' })
    // Which workflows use each webhook.
    if (!workflowStore.workflows.length) await workflowStore.fetchWorkflows()
  } catch (err) {
    failed(err, 'Kanchi could not load the Slack webhooks.')
  }
}

const isActive = computed(() => props.active !== false)

watch(
  () => isActive.value,
  async (active) => {
    if (active) {
      await ensureLoaded()
    } else {
      resetState()
    }
  },
  { immediate: true },
)

function startCreate() {
  editingConfig.value = null
  mode.value = 'form'
  problem.value = null
  resetForm()
}

function startEdit(config: ActionConfigDefinition) {
  editingConfig.value = config
  mode.value = 'form'
  problem.value = null
  form.name = config.name
  form.description = config.description || ''
  form.webhook_url = ''
}

function cancelForm() {
  mode.value = 'list'
  editingConfig.value = null
  problem.value = null
  resetForm()
}

function resetForm() {
  form.name = ''
  form.description = ''
  form.webhook_url = ''
}

async function saveForm() {
  if (!isFormValid.value) return

  saving.value = true
  problem.value = null
  try {
    const webhookUrl = form.webhook_url.trim()
    const payload = {
      name: form.name.trim(),
      description: form.description.trim() || undefined,
    }

    let result: ActionConfigDefinition
    if (editingConfig.value && editingConfig.value.id) {
      const updatePayload: ActionConfigUpdateRequest = webhookUrl
        ? { ...payload, config: { webhook_url: webhookUrl } }
        : payload
      result = await workflowStore.updateActionConfig(editingConfig.value.id, updatePayload)
    } else {
      const createPayload: ActionConfigCreateRequest = {
        ...payload,
        config: { webhook_url: webhookUrl },
        action_type: 'slack.notify',
      }
      result = await workflowStore.createActionConfig(createPayload)
    }

    mode.value = 'list'
    editingConfig.value = null
    resetForm()
    if (selectionEnabled.value) {
      emit('select', result.id!)
    }
  } catch (err) {
    failed(err, 'Kanchi could not save the webhook.')
  } finally {
    saving.value = false
  }
}

function confirmDelete(config: ActionConfigDefinition) {
  problem.value = null
  configToDelete.value = config
}

async function deleteConfig() {
  if (!configToDelete.value?.id) return

  const id = configToDelete.value.id
  deletingId.value = id
  try {
    await workflowStore.deleteActionConfig(id)
    if (editingConfig.value?.id === id) {
      cancelForm()
    }
    configToDelete.value = null
    if (selectionEnabled.value) {
      emit('select', '')
    }
  } catch (err) {
    configToDelete.value = null
    failed(err, 'Kanchi could not delete the webhook.')
  } finally {
    deletingId.value = null
  }
}

function selectConfig(config: ActionConfigDefinition) {
  if (!selectionEnabled.value) {
    return
  }
  if (config.id) {
    emit('select', config.id)
    emit('requestClose')
  }
}

function resetState() {
  mode.value = 'list'
  editingConfig.value = null
  configToDelete.value = null
  deletingId.value = null
  saving.value = false
  problem.value = null
  resetForm()
}
</script>
