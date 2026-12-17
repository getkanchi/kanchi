<script setup lang="ts">
/**
 * What a workflow does, in words: When, If, Then, Limits. The workflow's page shows it for the
 * saved workflow; the editor shows the same words for the one being written, so what you read
 * while editing is what the page will say after saving.
 */
import { computed } from 'vue'
import { formatFullTime } from '~/utils/taskFormat'
import {
  actionDetail,
  conditionFullWords,
  limitsWords,
  triggerWords,
  type WorkflowDraft,
} from '~/utils/workflowRules'

const props = defineProps<{
  workflow: WorkflowDraft & { created_at?: string, updated_at?: string }
  /** A workflow being written: an unset trigger or no action says so instead of leaving a gap. */
  draft?: boolean
}>()

const store = useWorkflowsStore()

/** Long dotted or snake_case names wrap after a dot or an underscore, never inside a word. */
function breakable(text: string) {
  return text.split(/(?<=[._])/)
}

const definition = computed(() => {
  const w = props.workflow
  const conditions = w.conditions?.conditions ?? []
  return {
    when: w.trigger.type ? triggerWords(w.trigger.type, store.triggerCatalog) : null,
    joiner: w.conditions?.operator === 'OR' ? 'Any of these' : 'All of these',
    conditions: conditions.map(conditionFullWords),
    actions: w.actions.map(action => actionDetail(action, store.actionConfigs)),
    limits: limitsWords(w),
    created: !props.draft && w.created_at ? formatFullTime(w.created_at) : null,
    changed: !props.draft && w.updated_at && w.updated_at !== w.created_at ? formatFullTime(w.updated_at) : null,
  }
})
</script>

<template>
  <dl class="grid grid-cols-[64px_minmax(0,1fr)] gap-x-3 gap-y-3 text-sm">
    <dt class="text-fg-subtle">
      When
    </dt>
    <dd :class="definition.when ? 'text-fg' : 'text-fg-subtle'">
      {{ definition.when ?? 'Not chosen yet' }}
    </dd>
    <template v-if="definition.conditions.length">
      <dt class="text-fg-subtle">
        If
      </dt>
      <dd class="min-w-0">
        <span
          v-if="definition.conditions.length > 1"
          class="mb-1 block text-fg-subtle"
        >{{ definition.joiner }}:</span>
        <ul class="space-y-1">
          <li
            v-for="(condition, i) in definition.conditions"
            :key="i"
            class="break-words text-fg-muted"
          >
            <template
              v-for="(part, j) in breakable(condition)"
              :key="j"
            >
              {{ part }}<wbr>
            </template>
          </li>
        </ul>
      </dd>
    </template>
    <dt class="text-fg-subtle">
      Then
    </dt>
    <dd class="min-w-0">
      <ol
        v-if="definition.actions.length"
        class="space-y-2"
      >
        <li
          v-for="(action, i) in definition.actions"
          :key="i"
        >
          <span class="text-fg">{{ action.title }}</span>
          <span
            v-if="action.detail"
            class="mt-0.5 block break-words text-fg-muted"
            :class="action.mono && 'font-mono text-xs tracking-mono'"
          >{{ action.detail }}</span>
        </li>
      </ol>
      <span
        v-else
        class="text-fg-subtle"
      >Nothing yet</span>
    </dd>
    <dt class="text-fg-subtle">
      Limits
    </dt>
    <dd class="min-w-0 text-fg-muted">
      <ul
        v-if="definition.limits.length"
        class="space-y-1"
      >
        <li
          v-for="(limit, i) in definition.limits"
          :key="i"
        >
          {{ limit }}
        </li>
      </ul>
      <span v-else>None: it runs on every matching event.</span>
    </dd>
    <template v-if="definition.created">
      <dt class="text-fg-subtle">
        Made
      </dt>
      <dd class="tabular-nums text-fg-muted">
        {{ definition.created }}
      </dd>
    </template>
    <template v-if="definition.changed">
      <dt class="text-fg-subtle">
        Changed
      </dt>
      <dd class="tabular-nums text-fg-muted">
        {{ definition.changed }}
      </dd>
    </template>
  </dl>
</template>
