<script setup lang="ts">
/** A new workflow: the editor, then its own page once it is saved. */
import { computed, onMounted, ref } from 'vue'
import { ChevronLeft } from 'lucide-vue-next'
import WorkflowEditor from '~/components/workflows/WorkflowEditor.vue'
import UnsavedChangesDialog from '~/components/common/UnsavedChangesDialog.vue'
import { useUnsavedChanges } from '~/composables/useUnsavedChanges'
import type { WorkflowDraft } from '~/utils/workflowRules'

const store = useWorkflowsStore()
const saving = ref(false)
const error = ref<string | null>(null)

const blank = (): WorkflowDraft => ({
  name: '',
  description: '',
  enabled: true,
  trigger: { type: '', config: {} },
  conditions: null,
  actions: [],
  priority: 100,
  max_executions_per_hour: undefined,
  cooldown_seconds: 0,
})
const draft = ref<WorkflowDraft>(blank())

// A new workflow is unsaved once it differs from the blank form; leaving then asks first.
const untouched = JSON.stringify(blank())
const leaveGuard = useUnsavedChanges(() => JSON.stringify(draft.value) !== untouched)
const lostWords = computed(() => draft.value.name.trim()
  ? `The new workflow “${draft.value.name.trim()}” will be lost.`
  : 'The new workflow will be lost.')

async function save() {
  saving.value = true
  error.value = null
  try {
    const { circuit_breaker, ...rest } = draft.value
    const created = await store.createWorkflow(circuit_breaker ? { ...rest, circuit_breaker } : rest)
    leaveGuard.allowLeave()
    await navigateTo(`/workflows/${created.id}`)
  } catch (err) {
    error.value = store.error ?? (err instanceof Error ? err.message : 'The request failed.')
  } finally {
    saving.value = false
  }
}

onMounted(() => {
  store.clearError()
  store.fetchWorkflowMetadata().catch(() => {})
  store.fetchActionConfigs().catch(() => {})
})
</script>

<template>
  <div class="mx-auto max-w-screen-xl">
    <NuxtLink
      to="/workflows"
      class="-ml-1 mb-4 inline-flex items-center gap-1 rounded-md px-1 text-sm text-fg-muted hover:text-fg"
    >
      <ChevronLeft class="size-4" />
      Workflows
    </NuxtLink>
    <h1 class="mb-6 text-xl font-semibold tracking-heading text-fg sm:text-2xl">
      New workflow
    </h1>
    <WorkflowEditor
      v-model="draft"
      save-label="Create workflow"
      cancel-to="/workflows"
      :saving="saving"
      :error="error"
      @save="save"
    />
    <UnsavedChangesDialog
      :open="leaveGuard.asking.value"
      :lost="lostWords"
      @decide="leaveGuard.decide"
    />
  </div>
</template>
