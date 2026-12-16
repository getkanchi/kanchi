<template>
  <div>
    <div
      v-if="!conditions || conditions.conditions.length === 0"
      class="border-2 border-dashed border-border-subtle rounded-lg p-6 text-center"
    >
      <Filter class="h-8 w-8 text-text-muted mx-auto mb-2" />
      <p class="text-sm text-text-secondary mb-3">
        {{ triggerType ? 'No conditions (workflow will always execute)' : 'Choose a trigger to filter its events' }}
      </p>
      <Button
        size="sm"
        variant="outline"
        :disabled="!availableFields.length"
        @click="addCondition"
      >
        <Plus class="h-3.5 w-3.5 mr-1.5" />
        Add Condition
      </Button>
    </div>

    <div
      v-else
      class="space-y-3"
    >
      <!-- Operator Toggle -->
      <div class="flex items-center gap-2 mb-2">
        <span class="text-xs text-text-muted">Match</span>
        <Select
          :model-value="conditions.operator"
          class="w-20 h-7 text-xs"
          size="sm"
          @update:model-value="(value) => updateOperator(value as 'AND' | 'OR')"
        >
          <option value="AND">
            ALL
          </option>
          <option value="OR">
            ANY
          </option>
        </Select>
        <span class="text-xs text-text-muted">conditions</span>
      </div>

      <!-- Conditions List -->
      <div class="space-y-2">
        <div
          v-for="(condition, index) in conditions.conditions"
          :key="index"
          class="border border-border-subtle rounded-lg p-3 bg-background-raised"
        >
          <div class="flex items-start gap-2">
            <div class="grid min-w-0 flex-1 grid-cols-1 items-center gap-2 sm:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
              <!-- Field -->
              <Select
                :model-value="condition.field"
                aria-label="Condition field"
                class="h-8 text-xs"
                size="sm"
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
                  {{ condition.field }} (not available for this trigger)
                </option>
              </Select>

              <!-- Operator -->
              <Select
                :model-value="condition.operator"
                aria-label="Condition operator"
                class="h-8 w-full text-xs sm:w-32"
                size="sm"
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

              <!-- Value -->
              <Input
                :value="Array.isArray(condition.value) ? condition.value.join(', ') : condition.value"
                :placeholder="valuePlaceholder(condition)"
                :aria-label="`Value for ${fieldInfo(condition.field)?.label || condition.field}`"
                class="h-8 w-full text-xs"
                @input="updateConditionValue(index, ($event.target as HTMLInputElement).value)"
              />
            </div>
            <!-- Remove Button -->
            <Button
              variant="ghost"
              size="sm"
              class="h-8 w-8 p-0"
              aria-label="Remove condition"
              @click="removeCondition(index)"
            >
              <X class="h-3.5 w-3.5 text-status-error" />
            </Button>
          </div>
          <p
            v-if="fieldInfo(condition.field)?.note"
            class="mt-2 text-[11px] text-text-muted"
          >
            {{ fieldInfo(condition.field)?.note }}
          </p>
        </div>
      </div>

      <!-- Add Condition Button -->
      <Button
        size="sm"
        variant="outline"
        class="w-full"
        @click="addCondition"
      >
        <Plus class="h-3.5 w-3.5 mr-1.5" />
        Add Condition
      </Button>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Plus, X, Filter } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import Select from '~/components/common/Select.vue'
import type { ConditionGroup, Condition, ConditionFieldMetadata, ConditionOperator } from '~/types/workflow'
import { useWorkflowsStore } from '~/stores/workflows'

const props = defineProps<{
  conditions?: ConditionGroup | null
  /** The workflow's trigger; the builder offers only the fields its events provide. */
  triggerType?: string
}>()

const emit = defineEmits<{
  'update:conditions': [conditions: ConditionGroup | null]
}>()

const workflowStore = useWorkflowsStore()

// Only the fields the selected trigger's events provide (from GET /api/workflows/metadata).
const availableFields = computed(() => workflowStore.conditionFieldsFor(props.triggerType))

const OPERATOR_LABELS: Record<string, string> = {
  equals: 'equals',
  not_equals: 'not equals',
  contains: 'contains',
  matches: 'matches (regex)',
  starts_with: 'starts with',
  ends_with: 'ends with',
  gt: '>',
  gte: '>=',
  lt: '<',
  lte: '<=',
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
  if (condition.operator === 'matches') return 'Regular expression'
  return fieldInfo(condition.field)?.type === 'number' ? 'Number' : 'Value'
}

function addCondition() {
  const first = availableFields.value[0]
  if (!first) return
  const newCondition: Condition = {
    field: first.field,
    operator: 'equals',
    value: '',
  }

  if (!props.conditions) {
    emit('update:conditions', {
      operator: 'AND',
      conditions: [newCondition],
    })
  } else {
    emit('update:conditions', {
      ...props.conditions,
      conditions: [...props.conditions.conditions, newCondition],
    })
  }
}

function removeCondition(index: number) {
  if (!props.conditions) return

  const newConditions = props.conditions.conditions.filter((_, i) => i !== index)

  if (newConditions.length === 0) {
    emit('update:conditions', null)
  } else {
    emit('update:conditions', {
      ...props.conditions,
      conditions: newConditions,
    })
  }
}

function updateOperator(operator: 'AND' | 'OR') {
  if (!props.conditions) return

  emit('update:conditions', {
    ...props.conditions,
    operator,
  })
}

function updateConditionField(index: number, field: string) {
  if (!props.conditions) return

  const updated = [...props.conditions.conditions]
  const current = updated[index]!
  // Keep the operator only if it applies to the new field's type.
  const operator = operatorsFor(field).includes(current.operator) ? current.operator : 'equals'
  updated[index] = { ...current, field, operator }

  emit('update:conditions', {
    ...props.conditions,
    conditions: updated,
  })
}

function updateConditionOperator(index: number, operator: string) {
  if (!props.conditions) return

  const updated = [...props.conditions.conditions]
  updated[index] = { ...updated[index]!, operator: operator as any }

  emit('update:conditions', {
    ...props.conditions,
    conditions: updated,
  })
}

function updateConditionValue(index: number, value: string) {
  if (!props.conditions) return

  const updated = [...props.conditions.conditions]
  const condition = updated[index]!
  const isNumber = fieldInfo(condition.field)?.type === 'number' || NUMERIC_OPERATORS.includes(condition.operator)
  // Lists stay text ("a, b"); the server splits them on commas.
  const parsedValue = isNumber && !['in', 'not_in'].includes(condition.operator) && value.trim() !== '' && !isNaN(Number(value))
    ? Number(value)
    : value

  updated[index] = { ...updated[index]!, value: parsedValue }

  emit('update:conditions', {
    ...props.conditions,
    conditions: updated,
  })
}
</script>
