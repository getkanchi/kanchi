<script setup lang="ts">
/**
 * Writing a workflow, new or existing: its name, the event that sets it off, conditions, actions
 * and limits on the left; on the right, what it will do in the words the workflow's page uses,
 * what it still needs, and Save. Reading it back before saving is the check (rule 13): nothing
 * asks whether you are sure.
 */
import { computed } from 'vue'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { Switch } from '~/components/ui/switch'
import Select from '~/components/common/Select.vue'
import WorkflowConditionBuilder from '~/components/workflows/WorkflowConditionBuilder.vue'
import WorkflowActionsList from '~/components/workflows/WorkflowActionsList.vue'
import WorkflowCircuitBreakerConfig from '~/components/workflows/WorkflowCircuitBreakerConfig.vue'
import WorkflowDefinitionList from '~/components/workflows/WorkflowDefinitionList.vue'
import { missingParamWords } from '~/components/workflows/actionParams'
import { missingWords, triggerWords, type WorkflowDraft } from '~/utils/workflowRules'

const props = defineProps<{
  /** "Create workflow" or "Save changes". */
  saveLabel: string
  saving?: boolean
  /** Why the last save was refused, from the API. */
  error?: string | null
  /** Where Cancel goes. */
  cancelTo: string
}>()

const emit = defineEmits<{
  save: []
}>()

const draft = defineModel<WorkflowDraft>({ required: true })
const store = useWorkflowsStore()

const groups = computed(() => [
  { label: 'Task events', triggers: store.triggerCatalog.filter(t => t.category === 'task') },
  { label: 'Worker events', triggers: store.triggerCatalog.filter(t => t.category === 'worker') },
].filter(group => group.triggers.length))
const triggerHelp = computed(() => store.triggerCatalog.find(t => t.type === draft.value.trigger.type)?.description ?? null)

// What the API would refuse: the form's own gaps, then each action's required parameters.
const missing = computed(() => [
  ...missingWords(draft.value),
  ...draft.value.actions.flatMap((action, index) => {
    const words = missingParamWords(action, store.actionCatalog)
    return words.length ? [`Action ${index + 1}: its ${words.join(' and ')}`] : []
  }),
])

function set<K extends keyof WorkflowDraft>(key: K, value: WorkflowDraft[K]) {
  draft.value = { ...draft.value, [key]: value }
}

/** An empty box means no limit; the API leaves the field out. */
function optionalNumber(raw: string): number | undefined {
  const value = Number(raw)
  return raw.trim() === '' || Number.isNaN(value) ? undefined : value
}

function save() {
  if (!missing.value.length && !props.saving) emit('save')
}
</script>

<template>
  <div class="grid gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,1fr)_320px]">
    <div class="min-w-0 space-y-4">
      <section class="rounded-2xl bg-raised p-[18px] shadow-raised">
        <label
          for="workflow-name"
          class="mb-2.5 block text-sm font-medium text-fg"
        >Name</label>
        <Input
          id="workflow-name"
          :value="draft.name"
          placeholder="Alert on failed charges"
          @input="set('name', ($event.target as HTMLInputElement).value)"
        />
        <label
          for="workflow-description"
          class="mb-1.5 mt-4 block text-sm text-fg"
        >Description <span class="text-fg-subtle">(optional)</span></label>
        <Input
          id="workflow-description"
          :value="draft.description ?? ''"
          placeholder="Why it exists, for whoever reads it next"
          @input="set('description', ($event.target as HTMLInputElement).value)"
        />
        <p class="mt-1 text-xs text-fg-subtle">
          Shown when you point at its name in the list.
        </p>
      </section>

      <section
        aria-labelledby="editor-when"
        class="rounded-2xl bg-raised p-[18px] shadow-raised"
      >
        <h2
          id="editor-when"
          class="mb-2.5 text-sm font-medium text-fg"
        >
          When
        </h2>
        <Select
          class="w-full sm:w-72"
          aria-label="The event that sets it off"
          :model-value="draft.trigger.type"
          @update:model-value="set('trigger', { type: String($event), config: {} })"
        >
          <option
            value=""
            disabled
          >
            Choose an event
          </option>
          <optgroup
            v-for="group in groups"
            :key="group.label"
            :label="group.label"
          >
            <option
              v-for="trigger in group.triggers"
              :key="trigger.type"
              :value="trigger.type"
            >
              {{ triggerWords(trigger.type, store.triggerCatalog) }}
            </option>
          </optgroup>
        </Select>
        <p
          v-if="triggerHelp"
          class="mt-1.5 text-xs text-fg-subtle"
        >
          {{ triggerHelp }}.
        </p>
      </section>

      <section
        aria-labelledby="editor-if"
        class="rounded-2xl bg-raised p-[18px] shadow-raised"
      >
        <h2
          id="editor-if"
          class="mb-2.5 text-sm font-medium text-fg"
        >
          If
        </h2>
        <WorkflowConditionBuilder
          :conditions="draft.conditions"
          :trigger-type="draft.trigger.type || undefined"
          @update:conditions="set('conditions', $event)"
        />
      </section>

      <section
        aria-labelledby="editor-then"
        class="rounded-2xl bg-raised p-[18px] shadow-raised"
      >
        <h2
          id="editor-then"
          class="mb-2.5 text-sm font-medium text-fg"
        >
          Then
        </h2>
        <WorkflowActionsList
          :actions="draft.actions"
          :trigger-type="draft.trigger.type || undefined"
          @update:actions="set('actions', $event)"
        />
      </section>

      <section
        aria-labelledby="editor-limits"
        class="rounded-2xl bg-raised p-[18px] shadow-raised"
      >
        <h2
          id="editor-limits"
          class="mb-3 text-sm font-medium text-fg"
        >
          Limits
        </h2>
        <div class="space-y-4">
          <div>
            <div class="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
              <span>At most</span>
              <Input
                :value="draft.max_executions_per_hour ?? ''"
                type="number"
                min="1"
                class="w-20"
                placeholder="any"
                aria-label="Most runs an hour"
                @input="set('max_executions_per_hour', optionalNumber(($event.target as HTMLInputElement).value))"
              />
              <span>runs an hour</span>
            </div>
            <p class="mt-1 text-xs text-fg-subtle">
              Empty: no hourly limit. Events over it are skipped, and skips are not listed as runs.
            </p>
          </div>
          <div>
            <div class="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
              <span>Wait</span>
              <Input
                :value="draft.cooldown_seconds ?? 0"
                type="number"
                min="0"
                class="w-20"
                aria-label="Seconds to wait after a run"
                @input="set('cooldown_seconds', optionalNumber(($event.target as HTMLInputElement).value) ?? 0)"
              />
              <span>seconds after each run</span>
            </div>
            <p class="mt-1 text-xs text-fg-subtle">
              Events in that time are skipped, and skips are not listed as runs.
            </p>
          </div>
          <WorkflowCircuitBreakerConfig
            :config="draft.circuit_breaker"
            :trigger-type="draft.trigger.type || undefined"
            @update:config="set('circuit_breaker', $event)"
          />
          <div>
            <div class="flex flex-wrap items-center gap-2 text-sm text-fg-muted">
              <label for="workflow-priority">Priority</label>
              <Input
                id="workflow-priority"
                :value="draft.priority ?? 100"
                type="number"
                min="0"
                max="999"
                class="w-20"
                @input="set('priority', optionalNumber(($event.target as HTMLInputElement).value) ?? 100)"
              />
            </div>
            <p class="mt-1 text-xs text-fg-subtle">
              When several workflows match one event, the higher number runs first. Usually 100.
            </p>
          </div>
        </div>
      </section>
    </div>

    <!-- Read it back, then save. -->
    <aside
      aria-labelledby="editor-summary"
      class="self-start lg:sticky lg:top-6"
      data-testid="workflow-editor-summary"
    >
      <h2
        id="editor-summary"
        class="mb-2.5 text-sm font-medium text-fg"
      >
        What it will do
      </h2>
      <WorkflowDefinitionList
        :workflow="draft"
        draft
      />
      <div
        v-if="$slots.check"
        class="mt-4"
      >
        <slot name="check" />
      </div>

      <div class="mt-5 space-y-4 border-t border-line-subtle pt-4">
        <div class="flex items-start gap-3">
          <Switch
            id="workflow-enabled"
            class="mt-0.5"
            aria-label="On"
            :model-value="draft.enabled"
            @update:model-value="set('enabled', $event)"
          />
          <label
            for="workflow-enabled"
            class="text-sm text-fg-muted"
          >{{ draft.enabled ? 'On: it runs from the moment it is saved.' : 'Off: it is saved, but does not run until switched on.' }}</label>
        </div>

        <div
          v-if="missing.length"
          class="text-sm"
          data-testid="workflow-editor-missing"
        >
          <p class="text-fg-muted">
            Before it can be saved:
          </p>
          <ul class="mt-1 list-inside list-disc text-fg-subtle marker:text-fg-subtle">
            <li
              v-for="item in missing"
              :key="item"
            >
              {{ item }}
            </li>
          </ul>
        </div>

        <p
          v-if="error"
          class="break-words text-sm text-danger"
          role="alert"
        >
          Kanchi could not save it: {{ error }}
        </p>

        <div class="flex flex-wrap items-center gap-2">
          <Button
            variant="primary"
            :disabled="missing.length > 0 || saving"
            @click="save"
          >
            {{ saving ? 'Saving…' : saveLabel }}
          </Button>
          <Button
            variant="ghost"
            as-child
          >
            <NuxtLink :to="cancelTo">Cancel</NuxtLink>
          </Button>
        </div>
      </div>
    </aside>
  </div>
</template>
