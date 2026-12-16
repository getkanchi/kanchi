<template>
  <div class="space-y-5">
    <div class="flex flex-wrap items-start justify-between gap-4">
      <p class="text-xs text-text-muted max-w-prose">
        Kanchi POSTs each event as JSON. With a signing secret, every request carries
        <code class="font-mono">X-Kanchi-Signature: v1=HMAC-SHA256(secret, timestamp + "." + body)</code>
        and <code class="font-mono">X-Kanchi-Timestamp</code>.
      </p>
      <Button
        variant="outline"
        size="sm"
        class="shrink-0"
        @click="startCreate"
      >
        <Plus class="h-3.5 w-3.5 mr-1" />
        New Endpoint
      </Button>
    </div>

    <div
      v-if="webhookConfigs.length === 0 && mode !== 'form'"
      class="text-sm text-text-muted"
    >
      No webhook endpoints yet.
    </div>

    <div
      v-for="config in webhookConfigs"
      :key="config.id"
      class="rounded-xl border border-border-subtle bg-background-base px-4 py-4"
    >
      <div class="flex flex-wrap items-start justify-between gap-3">
        <div class="space-y-1">
          <h3 class="text-sm font-medium text-text-primary">
            {{ config.name }}
          </h3>
          <p
            v-if="config.description"
            class="text-xs text-text-muted"
          >
            {{ config.description }}
          </p>
          <p class="text-[11px] text-text-secondary font-mono">
            {{ config.config?.webhook_url_set ? config.config.webhook_url : 'No URL set' }}
          </p>
          <p class="text-[11px] text-text-muted">
            {{ config.config?.secret_set ? 'Signed' : 'Not signed' }}
          </p>
        </div>
        <div class="flex flex-col items-end gap-2 shrink-0">
          <Button
            variant="outline"
            size="xs"
            @click="startEdit(config)"
          >
            <Pencil class="h-3.5 w-3.5 mr-1" />
            Edit
          </Button>
          <Button
            variant="ghost"
            size="xs"
            class="text-status-error hover:text-status-error-hover"
            :disabled="deletingId === config.id"
            @click="deleteConfig(config)"
          >
            <Trash2 class="h-3.5 w-3.5 mr-1" />
            Delete
          </Button>
          <Button
            v-if="enableSelection"
            variant="secondary"
            size="xs"
            @click="config.id && emit('select', config.id)"
          >
            Use
          </Button>
        </div>
      </div>
    </div>

    <div
      v-if="mode === 'form'"
      class="rounded-xl border border-border-subtle bg-background-base px-5 py-5 space-y-4"
    >
      <span class="text-sm font-medium text-text-primary">
        {{ editing?.id ? 'Edit Webhook Endpoint' : 'Create Webhook Endpoint' }}
      </span>
      <div>
        <label
          for="webhook-name"
          class="text-[11px] font-medium text-text-secondary mb-1 block"
        >Name *</label>
        <Input
          id="webhook-name"
          :value="form.name"
          placeholder="e.g., Incident bot"
          @input="form.name = ($event.target as HTMLInputElement).value"
        />
      </div>
      <div>
        <label
          for="webhook-description"
          class="text-[11px] font-medium text-text-secondary mb-1 block"
        >Description</label>
        <Input
          id="webhook-description"
          :value="form.description"
          @input="form.description = ($event.target as HTMLInputElement).value"
        />
      </div>
      <div>
        <label
          for="webhook-url"
          class="text-[11px] font-medium text-text-secondary mb-1 block"
        >{{ keepsUrl ? 'URL' : 'URL *' }}</label>
        <Input
          id="webhook-url"
          :value="form.url"
          type="url"
          :placeholder="keepsUrl ? 'Leave empty to keep the current URL' : 'https://example.com/hooks/kanchi'"
          @input="form.url = ($event.target as HTMLInputElement).value"
        />
        <p
          v-if="keepsUrl"
          class="mt-1 text-[11px] text-text-muted"
        >
          Current: <span class="font-mono">{{ editing?.config?.webhook_url }}</span>. The full URL is never shown again.
        </p>
        <p class="mt-1 text-[11px] text-text-muted">
          Must use https. Private, loopback and cloud metadata addresses are refused.
        </p>
      </div>
      <div>
        <label
          for="webhook-secret"
          class="text-[11px] font-medium text-text-secondary mb-1 block"
        >Signing secret</label>
        <div class="flex gap-2">
          <Input
            id="webhook-secret"
            :value="form.secret"
            type="password"
            autocomplete="off"
            :disabled="form.removeSecret"
            :placeholder="editing?.config?.secret_set ? 'Leave empty to keep the current secret' : '16 to 256 characters (optional)'"
            @input="form.secret = ($event.target as HTMLInputElement).value"
          />
          <Button
            variant="outline"
            size="sm"
            :disabled="form.removeSecret"
            @click="generateSecret"
          >
            Generate
          </Button>
        </div>
        <p
          v-if="generated"
          class="mt-1 text-[11px] text-text-muted"
        >
          Copy it now and give it to the receiver; it is not shown again: <span class="font-mono break-all">{{ form.secret }}</span>
        </p>
        <label
          v-if="editing?.config?.secret_set"
          class="mt-2 flex items-center gap-2 text-[11px] text-text-secondary"
        >
          <input
            v-model="form.removeSecret"
            type="checkbox"
          >
          Remove the signing secret
        </label>
      </div>
      <div class="flex justify-end gap-2">
        <Button
          variant="outline"
          size="sm"
          :disabled="saving"
          @click="cancelForm"
        >
          Cancel
        </Button>
        <Button
          size="sm"
          :disabled="!isFormValid || saving"
          @click="saveForm"
        >
          {{ saving ? 'Saving...' : 'Save' }}
        </Button>
      </div>
    </div>

    <div
      v-if="error"
      class="rounded-lg border border-status-error/40 bg-status-error/5 px-4 py-3 text-xs text-status-error"
    >
      {{ error }}
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { Pencil, Plus, Trash2 } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import type { ActionConfigDefinition } from '~/types/workflow'
import { useWorkflowsStore } from '~/stores/workflows'

const ACTION_TYPE = 'webhook.post'

withDefaults(defineProps<{ enableSelection?: boolean }>(), { enableSelection: true })

const emit = defineEmits<{ select: [configId: string] }>()

const workflowStore = useWorkflowsStore()
const webhookConfigs = computed(() =>
  workflowStore.actionConfigs.filter(config => config.action_type === ACTION_TYPE),
)

const error = computed(() => workflowStore.error)
const mode = ref<'list' | 'form'>('list')
const editing = ref<ActionConfigDefinition | null>(null)
const saving = ref(false)
const generated = ref(false)
const deletingId = ref<string | null>(null)
const form = reactive({ name: '', description: '', url: '', secret: '', removeSecret: false })

// The API never returns a stored URL or secret; an empty field on edit keeps the stored one.
const keepsUrl = computed(() => Boolean(editing.value?.id && editing.value.config?.webhook_url_set))
const isFormValid = computed(() =>
  form.name.trim().length > 0 && (form.url.trim().length > 0 || keepsUrl.value),
)

function resetForm() {
  Object.assign(form, { name: '', description: '', url: '', secret: '', removeSecret: false })
  generated.value = false
}

function startCreate() {
  editing.value = null
  resetForm()
  mode.value = 'form'
  workflowStore.clearError()
}

function startEdit(config: ActionConfigDefinition) {
  editing.value = config
  resetForm()
  form.name = config.name
  form.description = config.description || ''
  mode.value = 'form'
  workflowStore.clearError()
}

function cancelForm() {
  mode.value = 'list'
  editing.value = null
  resetForm()
  workflowStore.clearError()
}

function generateSecret() {
  const bytes = new Uint8Array(32)
  crypto.getRandomValues(bytes)
  form.secret = Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')
  generated.value = true
}

async function saveForm() {
  if (!isFormValid.value) return
  saving.value = true
  try {
    const config: Record<string, string | null> = {}
    if (form.url.trim()) config.webhook_url = form.url.trim()
    if (form.removeSecret) config.secret = null
    else if (form.secret.trim()) config.secret = form.secret.trim()
    const base = { name: form.name.trim(), description: form.description.trim() || undefined }

    let saved: ActionConfigDefinition
    if (editing.value?.id) {
      saved = await workflowStore.updateActionConfig(
        editing.value.id,
        Object.keys(config).length ? { ...base, config } : base,
      )
    } else {
      saved = await workflowStore.createActionConfig({ ...base, action_type: ACTION_TYPE, config })
    }
    mode.value = 'list'
    editing.value = null
    resetForm()
    workflowStore.clearError()
    if (saved.id) emit('select', saved.id)
  } catch (err) {
    console.error('Failed to save webhook endpoint:', err)
  } finally {
    saving.value = false
  }
}

async function deleteConfig(config: ActionConfigDefinition) {
  if (!config.id || !window.confirm(`Delete "${config.name}"? Workflows using it will fail until updated.`)) return
  deletingId.value = config.id
  try {
    await workflowStore.deleteActionConfig(config.id)
  } catch (err) {
    console.error('Failed to delete webhook endpoint:', err)
  } finally {
    deletingId.value = null
  }
}

onMounted(async () => {
  if (!webhookConfigs.value.length) {
    try {
      await workflowStore.fetchActionConfigs({ action_type: ACTION_TYPE })
    } catch (err) {
      console.error('Failed to load webhook endpoints:', err)
    }
  }
})
</script>
