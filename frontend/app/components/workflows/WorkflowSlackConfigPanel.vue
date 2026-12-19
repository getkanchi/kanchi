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
      <SlackWebhookForm
        v-if="mode === 'form'"
        :key="editingConfig?.id ?? 'new'"
        :config="editingConfig"
        class="border-t border-line-subtle px-[18px] py-4 first:border-t-0"
        @saved="closeForm"
        @cancel="closeForm"
      />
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
 * The Slack webhooks workflows post through, in Settings: each says which workflows use it and
 * when it last sent, never the stored URL (the API returns it masked). Adding, changing and
 * deleting happen in the list. A workflow's Slack action picks one, or adds one in place.
 */
import { computed, onMounted, ref } from 'vue'
import { Plus } from 'lucide-vue-next'

import { Button } from '~/components/ui/button'
import SlackWebhookForm from '~/components/workflows/SlackWebhookForm.vue'
import type { ActionConfigDefinition, WorkflowDefinition } from '~/types/workflow'
import { useWorkflowsStore } from '~/stores/workflows'
import { formatShortTime } from '~/utils/taskFormat'
import { namesWords } from '~/utils/workflowRules'

const workflowStore = useWorkflowsStore()
const slackConfigs = computed(() =>
  workflowStore.actionConfigs.filter(config => config.action_type === 'slack.notify'),
)

const mode = ref<'list' | 'form'>('list')
const editingConfig = ref<ActionConfigDefinition | null>(null)
const configToDelete = ref<ActionConfigDefinition | null>(null)
const deletingId = ref<string | null>(null)
const problem = ref<string | null>(null)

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

function failed(err: unknown, fallback: string) {
  problem.value = workflowStore.error || (err instanceof Error ? err.message : fallback)
  workflowStore.clearError()
}

onMounted(async () => {
  try {
    if (!slackConfigs.value.length) await workflowStore.fetchActionConfigs({ action_type: 'slack.notify' })
    // Which workflows use each webhook.
    if (!workflowStore.workflows.length) await workflowStore.fetchWorkflows()
  } catch (err) {
    failed(err, 'Kanchi could not load the Slack webhooks.')
  }
})

function startCreate() {
  editingConfig.value = null
  configToDelete.value = null
  mode.value = 'form'
  problem.value = null
}

function startEdit(config: ActionConfigDefinition) {
  editingConfig.value = config
  configToDelete.value = null
  mode.value = 'form'
  problem.value = null
}

function closeForm() {
  mode.value = 'list'
  editingConfig.value = null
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
    if (editingConfig.value?.id === id) closeForm()
    configToDelete.value = null
  } catch (err) {
    configToDelete.value = null
    failed(err, 'Kanchi could not delete the webhook.')
  } finally {
    deletingId.value = null
  }
}
</script>
