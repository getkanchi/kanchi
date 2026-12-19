<template>
  <div>
    <p
      v-if="!rows.length"
      class="text-sm text-fg-muted"
    >
      {{ triggerType ? `No conditions: it runs on every “${eventWords}” event.` : 'Choose the event first: conditions test its fields.' }}
    </p>

    <template v-else>
      <SegmentedControl
        v-if="rows.length > 1"
        class="mb-3"
        size="sm"
        label="Which conditions must hold"
        :options="JOINERS"
        :model-value="conditions!.operator"
        @update:model-value="updateOperator"
      />
      <ul class="space-y-3">
        <li
          v-for="(condition, index) in rows"
          :key="index"
          data-testid="workflow-condition"
        >
          <!-- Phone: the field and Remove on one line, the operator and value below. -->
          <div class="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)_32px] items-center gap-2 sm:grid-cols-[minmax(0,1fr)_136px_minmax(0,1.2fr)_32px]">
            <Select
              class="col-span-2 w-full sm:col-span-1"
              :model-value="condition.field"
              aria-label="Condition field"
              @update:model-value="updateConditionField(index, String($event))"
            >
              <option
                v-for="field in availableFields"
                :key="field.field"
                :value="field.field"
              >
                {{ field.label }}
              </option>
              <option
                v-if="!fieldInfo(condition.field)"
                :value="condition.field"
                disabled
              >
                {{ condition.field }} (not in these events)
              </option>
            </Select>
            <IconButton
              :icon="X"
              class="sm:order-4"
              :aria-label="`Remove condition ${index + 1}`"
              @click="removeCondition(index)"
            />
            <Select
              class="w-full sm:order-2"
              :model-value="condition.operator"
              aria-label="Condition operator"
              @update:model-value="updateConditionOperator(index, String($event))"
            >
              <option
                v-for="op in operatorsFor(condition.field)"
                :key="op"
                :value="op"
              >
                {{ OPERATOR_LABELS[op] || op }}
              </option>
            </Select>
            <Input
              :value="Array.isArray(condition.value) ? condition.value.join(', ') : condition.value"
              :placeholder="valuePlaceholder(condition)"
              :aria-label="`Value for ${fieldInfo(condition.field)?.label || condition.field}`"
              class="col-span-2 sm:order-3 sm:col-span-1"
              @input="updateConditionValue(index, ($event.target as HTMLInputElement).value)"
            />
          </div>
          <p
            v-if="fieldInfo(condition.field)?.note"
            class="mt-1.5 text-xs text-fg-subtle"
          >
            {{ fieldInfo(condition.field)?.note }}
          </p>
        </li>
      </ul>
    </template>

    <Button
      v-if="triggerType"
      variant="ghost"
      size="sm"
      class="-ml-2.5 mt-2"
      :disabled="!availableFields.length"
      @click="addCondition"
    >
      <Plus />
      Add a condition
    </Button>
  </div>
</template>

<script setup lang="ts">
/**
 * The workflow's conditions: each tests one field of the event that sets it off. Only the fields
 * that event carries are offered (GET /api/workflows/metadata). With two or more, "All of these"
 * or "Any of these" decides how they combine.
 */
import { computed } from 'vue'
import { Plus, X } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import Select from '~/components/common/Select.vue'
import IconButton from '~/components/common/IconButton.vue'
import SegmentedControl from '~/components/common/SegmentedControl.vue'
import type { ConditionGroup, Condition, ConditionFieldMetadata, ConditionOperator } from '~/types/workflow'
import { useWorkflowsStore } from '~/stores/workflows'
import { triggerWords } from '~/utils/workflowRules'

const props = defineProps<{
  conditions?: ConditionGroup | null
  /** The workflow's trigger; the builder offers only the fields its events provide. */
  triggerType?: string
}>()

const emit = defineEmits<{
  'update:conditions': [conditions: ConditionGroup | null]
}>()

const workflowStore = useWorkflowsStore()

const rows = computed(() => props.conditions?.conditions ?? [])
const eventWords = computed(() => triggerWords(props.triggerType ?? '', workflowStore.triggerCatalog))

// Only the fields the selected trigger's events provide (from GET /api/workflows/metadata).
const availableFields = computed(() => workflowStore.conditionFieldsFor(props.triggerType))

const JOINERS = [
  { value: 'AND' as const, label: 'All of these' },
  { value: 'OR' as const, label: 'Any of these' },
]

/** In words, as the workflow's page reads them back ("name is charge_subscription"). */
const OPERATOR_LABELS: Record<string, string> = {
  equals: 'is',
  not_equals: 'is not',
  contains: 'contains',
  matches: 'matches (regular expression)',
  starts_with: 'starts with',
  ends_with: 'ends with',
  gt: 'is more than',
  gte: 'is at least',
  lt: 'is less than',
  lte: 'is at most',
  in: 'is one of',
  not_in: 'is not one of',
}
const NUMERIC_OPERATORS = ['gt', 'gte', 'lt', 'lte']

function fieldInfo(field: string): ConditionFieldMetadata | undefined {
  return availableFields.value.find(candidate => candidate.field === field)
}

function operatorsFor(field: string): ConditionOperator[] {
  const type = fieldInfo(field)?.type ?? 'string'
  const operators = workflowStore.conditionOperators[type]
  return operators?.length ? operators : (Object.keys(OPERATOR_LABELS) as ConditionOperator[])
}

function valuePlaceholder(condition: Condition): string {
  if (condition.operator === 'in' || condition.operator === 'not_in') return 'a, b, c'
  if (condition.operator === 'matches') return 'A regular expression'
  return fieldInfo(condition.field)?.type === 'number' ? 'A number' : 'Value'
}

function emitRows(conditions: Condition[], operator = props.conditions?.operator ?? 'AND') {
  emit('update:conditions', conditions.length ? { operator, conditions } : null)
}

function addCondition() {
  const first = availableFields.value[0]
  if (!first) return
  emitRows([...rows.value, { field: first.field, operator: 'equals', value: '' }])
}

function removeCondition(index: number) {
  emitRows(rows.value.filter((_, i) => i !== index))
}

function updateOperator(operator: 'AND' | 'OR') {
  emitRows(rows.value, operator)
}

function update(index: number, change: Partial<Condition>) {
  emitRows(rows.value.map((condition, i) => (i === index ? { ...condition, ...change } : condition)))
}

function updateConditionField(index: number, field: string) {
  const current = rows.value[index]!
  // Keep the operator only if it applies to the new field's type.
  const operator = operatorsFor(field).includes(current.operator) ? current.operator : 'equals'
  update(index, { field, operator })
}

function updateConditionOperator(index: number, operator: string) {
  update(index, { operator: operator as ConditionOperator })
}

function updateConditionValue(index: number, value: string) {
  const condition = rows.value[index]!
  const isNumber = fieldInfo(condition.field)?.type === 'number' || NUMERIC_OPERATORS.includes(condition.operator)
  // Lists stay text ("a, b"); the server splits them on commas.
  const parsedValue = isNumber && !['in', 'not_in'].includes(condition.operator) && value.trim() !== '' && !isNaN(Number(value))
    ? Number(value)
    : value
  update(index, { value: parsedValue })
}
</script>
