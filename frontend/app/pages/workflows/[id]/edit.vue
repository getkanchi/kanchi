<script setup lang="ts">
/**
 * Changing a workflow: the editor, plus "Try it on an event", which checks the saved workflow's
 * conditions against an event (its latest run's, when it has one) without recording a run.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { ChevronLeft } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { Textarea } from '~/components/ui/textarea'
import { Switch } from '~/components/ui/switch'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog'
import WorkflowEditor from '~/components/workflows/WorkflowEditor.vue'
import UnsavedChangesDialog from '~/components/common/UnsavedChangesDialog.vue'
import { useUnsavedChanges } from '~/composables/useUnsavedChanges'
import type { WorkflowDefinition, WorkflowTestResponse } from '~/types/workflow'
import { describeRequestError } from '~/utils/requestError'
import { actionWords, type WorkflowDraft } from '~/utils/workflowRules'

/** Used when the workflow has not run yet: the fields a failed task's event carries. */
const SAMPLE_EVENT = {
  task_id: 'example-task',
  task_name: 'process_payment',
  event_type: 'task-failed',
  exception: 'TimeoutError()',
  retries: 0,
  queue: 'default',
}

const route = useRoute()
const store = useWorkflowsStore()
const id = computed(() => String(route.params.id))

const saved = ref<WorkflowDefinition | null>(null)
const draft = ref<WorkflowDraft | null>(null)
const loaded = ref(false)
const loadProblem = ref<string | null>(null)
const saving = ref(false)
const error = ref<string | null>(null)

function toDraft(w: WorkflowDefinition): WorkflowDraft {
  return {
    name: w.name,
    description: w.description ?? '',
    enabled: w.enabled,
    trigger: w.trigger,
    conditions: w.conditions ?? null,
    actions: w.actions,
    priority: w.priority,
    max_executions_per_hour: w.max_executions_per_hour ?? undefined,
    cooldown_seconds: w.cooldown_seconds,
    circuit_breaker: w.circuit_breaker ?? undefined,
  }
}

/** Unsaved changes: the try-out runs the saved workflow, so it says so. */
const changed = computed(() => !!saved.value && !!draft.value && JSON.stringify(toDraft(saved.value)) !== JSON.stringify(draft.value))

// Leaving with unsaved changes asks first; after a save it does not.
const leaveGuard = useUnsavedChanges(() => changed.value)
const lostWords = computed(() => `Your changes to “${saved.value?.name ?? 'this workflow'}” will be lost.`)

async function save() {
  if (!draft.value) return
  saving.value = true
  error.value = null
  try {
    // An unset breaker is sent as null, which turns off one the workflow had.
    await store.updateWorkflow(id.value, { ...draft.value, circuit_breaker: draft.value.circuit_breaker ?? (null as never) })
    leaveGuard.allowLeave()
    await navigateTo(`/workflows/${id.value}`)
  } catch (err) {
    error.value = store.error ?? (err instanceof Error ? err.message : 'The request failed.')
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  store.clearError()
  store.fetchWorkflowMetadata().catch(() => {})
  store.fetchActionConfigs().catch(() => {})
  try {
    const loadedWorkflow = await store.fetchWorkflow(id.value)
    if (loadedWorkflow) {
      saved.value = loadedWorkflow
      draft.value = toDraft(loadedWorkflow)
    }
  } catch (err) {
    const info = describeRequestError(err)
    loadProblem.value = info.status === 404 ? 'missing' : info.summary
  } finally {
    loaded.value = true
  }
})

// ==================== Try it on an event ====================

const trying = ref(false)
const tryOpen = ref(false)
const tryEvent = ref('')
const tryFromRun = ref(false)
const sendMessages = ref(false)
const tryResult = ref<WorkflowTestResponse | null>(null)
const tryError = ref<string | null>(null)

async function openTry() {
  tryResult.value = null
  tryError.value = null
  tryOpen.value = true
  if (tryEvent.value) return
  try {
    await store.fetchWorkflowExecutions(id.value, { limit: 1 })
    const event = store.executions[0]?.trigger_event
    tryFromRun.value = !!event
    tryEvent.value = JSON.stringify(event ?? SAMPLE_EVENT, null, 2)
  } catch {
    tryEvent.value = JSON.stringify(SAMPLE_EVENT, null, 2)
  }
}

async function runTry() {
  tryResult.value = null
  tryError.value = null
  let context: Record<string, unknown>
  try {
    context = tryEvent.value.trim() ? JSON.parse(tryEvent.value) : {}
  } catch {
    tryError.value = 'The event is not valid JSON.'
    return
  }
  trying.value = true
  try {
    tryResult.value = await store.testWorkflow(id.value, context, sendMessages.value)
  } catch (err) {
    tryError.value = err instanceof Error ? err.message : 'Kanchi could not run the try-out.'
  } finally {
    trying.value = false
  }
}

// Back while the try-out is open asks about unsaved changes: that question replaces it.
watch(leaveGuard.asking, (asking) => {
  if (asking) tryOpen.value = false
})

const tryWords = computed(() => {
  const result = tryResult.value
  const w = saved.value
  if (!result || !w) return null
  if (!result.conditions_met) return 'The conditions do not match this event: it would not run.'
  const actions = w.actions.map(action => actionWords(action, store.actionConfigs)).join(', ')
  return `The conditions match: it would run ${actions || 'no action'}.`
})
</script>

<template>
  <div class="mx-auto max-w-screen-xl">
    <NuxtLink
      :to="`/workflows/${id}`"
      class="-ml-1 mb-4 inline-flex max-w-full items-center gap-1 rounded-md px-1 text-sm text-fg-muted hover:text-fg"
    >
      <ChevronLeft class="size-4 shrink-0" />
      <span class="truncate">{{ saved?.name ?? 'The workflow' }}</span>
    </NuxtLink>

    <p
      v-if="!loaded"
      class="py-6 text-sm text-fg-muted"
    >
      Loading the workflow…
    </p>

    <section
      v-else-if="!draft"
      class="py-10"
    >
      <h1 class="text-xl font-semibold tracking-heading text-fg">
        {{ loadProblem === 'missing' ? 'No workflow with this ID' : 'Kanchi could not load this workflow' }}
      </h1>
      <p class="mt-1.5 text-sm text-fg-muted">
        {{ loadProblem === 'missing' ? 'It may have been deleted. The list shows every workflow there is.' : loadProblem }}
      </p>
      <Button
        as-child
        class="mt-4"
      >
        <NuxtLink to="/workflows">Show the workflows</NuxtLink>
      </Button>
    </section>

    <template v-else>
      <h1 class="mb-6 text-xl font-semibold tracking-heading text-fg sm:text-2xl">
        Edit workflow
      </h1>
      <WorkflowEditor
        v-model="draft"
        save-label="Save changes"
        :cancel-to="`/workflows/${id}`"
        :saving="saving"
        :error="error"
        @save="save"
      >
        <template #check>
          <Button
            variant="outline"
            size="sm"
            @click="openTry"
          >
            Try it on an event
          </Button>
        </template>
      </WorkflowEditor>

      <Dialog v-model:open="tryOpen">
        <DialogContent class="max-w-xl">
          <DialogHeader>
            <DialogTitle>Try it on an event</DialogTitle>
            <DialogDescription>
              Kanchi checks the saved workflow's conditions against this event. Nothing is recorded as a run, and retries never run.
            </DialogDescription>
          </DialogHeader>
          <div class="space-y-4">
            <p
              v-if="changed"
              class="text-sm text-fg-muted"
            >
              Your changes are not saved yet, so this tries the workflow as it was saved.
            </p>
            <div>
              <label
                for="try-event"
                class="mb-1.5 block text-sm text-fg"
              >The event <span class="text-fg-subtle">{{ tryFromRun ? '(from its latest run, as JSON)' : '(as JSON)' }}</span></label>
              <Textarea
                id="try-event"
                v-model="tryEvent"
                :rows="9"
                class="font-mono text-xs tracking-mono"
              />
            </div>
            <div class="flex items-start gap-3">
              <Switch
                id="try-send"
                class="mt-0.5"
                :model-value="sendMessages"
                @update:model-value="sendMessages = $event"
              />
              <label
                for="try-send"
                class="text-sm text-fg-muted"
              >Also send its Slack messages if the conditions match</label>
            </div>
            <p
              v-if="tryError"
              class="break-words text-sm text-danger"
              role="alert"
            >
              {{ tryError }}
            </p>
            <div
              v-if="tryResult"
              role="status"
              class="space-y-1.5 rounded-xl bg-sunken px-3.5 py-3 text-sm"
            >
              <p class="text-fg">
                {{ tryWords }}
              </p>
              <ul
                v-if="tryResult.action_results?.length"
                class="space-y-1"
              >
                <li
                  v-for="(result, index) in tryResult.action_results"
                  :key="index"
                  :class="result.status === 'failed' ? 'text-danger' : 'text-fg-muted'"
                >
                  {{ saved && saved.actions[index] ? actionWords(saved.actions[index]!, store.actionConfigs) : result.action_type }}:
                  {{ result.status === 'success' ? 'delivered' : result.status === 'failed' ? (result.error_message || 'failed') : 'not run in a try-out' }}<span v-if="result.result?.status_code"> (HTTP {{ result.result.status_code }})</span>
                </li>
              </ul>
            </div>
          </div>
          <DialogFooter>
            <Button
              variant="primary"
              :disabled="trying"
              @click="runTry"
            >
              {{ trying ? 'Trying…' : 'Try it' }}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </template>
    <UnsavedChangesDialog
      :open="leaveGuard.asking.value"
      :lost="lostWords"
      @decide="leaveGuard.decide"
    />
  </div>
</template>
