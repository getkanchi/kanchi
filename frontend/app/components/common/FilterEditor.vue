<template>
  <Popover v-model:open="editorOpen">
    <PopoverTrigger as-child>
      <Button
        type="button"
        variant="ghost"
        class="h-control-sm shrink-0 gap-1.5 px-2"
        aria-label="Add filter"
        @click="startAdding"
      >
        <ListFilter
          class="h-4 w-4"
          aria-hidden="true"
        />
        <span class="hidden sm:inline">Add filter</span>
      </Button>
    </PopoverTrigger>
    <PopoverContent
      align="end"
      :collision-padding="16"
      class="w-80 max-w-[calc(100vw-2rem)] max-h-[var(--reka-popover-content-available-height)] overflow-y-auto"
    >
      <form
        class="space-y-4"
        @submit.prevent="applyFilter"
      >
        <!-- Reka names the popover by its trigger, Add filter. -->
        <p class="text-sm font-medium text-fg">
          {{ editingIndex === null ? 'Add filter' : 'Edit filter' }}
        </p>
        <div class="grid grid-cols-2 gap-3">
          <div>
            <label
              :for="id + '-field'"
              :class="LABEL"
            >Field</label>
            <Select
              :id="id + '-field'"
              :model-value="field"
              class="w-full"
              @update:model-value="changeField"
            >
              <option
                v-for="item in filterFields"
                :key="item.value"
                :value="item.value"
              >
                {{ item.label }}
              </option>
            </Select>
          </div>
          <div>
            <label
              :for="id + '-operator'"
              :class="LABEL"
            >Condition</label>
            <Select
              :id="id + '-operator'"
              v-model="operator"
              class="w-full"
            >
              <option
                v-for="item in operators"
                :key="item"
                :value="item"
              >
                {{ operatorLabels[item].label }}
              </option>
            </Select>
          </div>
        </div>

        <fieldset v-if="field === 'state' && isMultiple">
          <legend :class="LABEL">
            States
          </legend>
          <div class="-mx-2 grid grid-cols-2">
            <label
              v-for="state in states"
              :key="state"
              class="flex h-control-md cursor-pointer items-center gap-2.5 rounded-lg px-2 text-sm hover:bg-hover"
            >
              <Checkbox
                :checked="selectedStates.includes(state)"
                @update:checked="toggleState(state, $event === true)"
              />
              <TaskStatus :status="state" />
            </label>
          </div>
          <p class="mt-1.5 text-xs text-fg-subtle">
            Choose one or more states, then apply.
          </p>
        </fieldset>
        <div v-else-if="field === 'state'">
          <label
            :for="id + '-state'"
            :class="LABEL"
          >State</label>
          <Select
            :id="id + '-state'"
            :model-value="selectedStates[0] || ''"
            class="w-full"
            @update:model-value="selectedStates = [String($event)]"
          >
            <option
              value=""
              disabled
            >
              Select a state
            </option>
            <option
              v-for="state in states"
              :key="state"
              :value="state"
            >
              {{ formatStatus(state) }}
            </option>
          </Select>
        </div>
        <div v-else>
          <label
            :for="id + '-value'"
            :class="LABEL"
          >{{ isMultiple ? 'Values' : 'Value' }}</label>
          <Input
            :id="id + '-value'"
            v-model="textValue"
            :placeholder="valuePlaceholder"
            :aria-describedby="valueError ? id + '-hint ' + id + '-error' : id + '-hint'"
            :aria-invalid="Boolean(valueError)"
          />
          <p
            :id="id + '-hint'"
            class="mt-1 text-xs text-fg-subtle"
          >
            {{ isMultiple ? 'Separate values with commas.' : operatorLabels[operator].description }}
          </p>
          <p
            v-if="valueError"
            :id="id + '-error'"
            role="alert"
            class="mt-1 text-xs text-danger"
          >
            {{ valueError }}
          </p>
        </div>

        <div class="flex justify-end gap-2">
          <Button
            type="button"
            variant="ghost"
            @click="editorOpen = false"
          >
            Cancel
          </Button>
          <Button
            type="submit"
            :disabled="!canApply"
          >
            Apply filter
          </Button>
        </div>
      </form>
    </PopoverContent>
  </Popover>
</template>

<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { ListFilter } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { Checkbox } from '~/components/ui/checkbox'
import { Input } from '~/components/ui/input'
import { Popover, PopoverContent, PopoverTrigger } from '~/components/ui/popover'
import { Select } from '~/components/common'
import type { ParsedFilter, FilterField, FilterOperator } from '~/composables/useFilterParser'

const props = defineProps<{ filters: ParsedFilter[] }>()
const emit = defineEmits<{ 'update:filters': [filters: ParsedFilter[]] }>()
const { filterFields, operatorLabels, getOperatorsForField, serializeFilter } = useFilterParser()
const { getAllStatuses, formatStatus } = useTaskStatus()
const LABEL = 'mb-1.5 block text-sm text-fg'
const id = useId()
const editorOpen = ref(false)
/** The filter being edited (its place in `filters`); null while adding one. */
const editingIndex = ref<number | null>(null)
const field = ref<FilterField>('state')
const operator = ref<FilterOperator>('is')
const selectedStates = ref<string[]>([])
const textValue = ref('')
const states = getAllStatuses()
const operators = computed(() => getOperatorsForField(field.value))
const isMultiple = computed(() => operator.value === 'in' || operator.value === 'not_in')
const values = computed(() => {
  if (field.value === 'state') return isMultiple.value ? selectedStates.value : selectedStates.value.slice(0, 1)
  return isMultiple.value ? textValue.value.split(',').map(value => value.trim()) : [textValue.value.trim()]
})
const draftFilter = computed<ParsedFilter>(() => ({ field: field.value, operator: operator.value, values: values.value, raw: '' }))
const valueError = computed(() => {
  if (field.value === 'state') return ''
  if (textValue.value.includes(';')) return 'Semicolons cannot be used in a filter value.'
  if (isMultiple.value && textValue.value.trim() && values.value.some(value => !value)) return 'Enter a value between each comma.'
  return ''
})
const canApply = computed(() => !valueError.value && values.value.length > 0 && values.value.every(value => value.trim()))
const valuePlaceholder = computed(() => ({ worker: 'e.g. worker-prod', task: 'e.g. process_payment', queue: 'e.g. celery', id: 'Task ID', state: '' })[field.value])

function toggleState(state: string, on: boolean) {
  selectedStates.value = on
    ? states.filter(item => item === state || selectedStates.value.includes(item))
    : selectedStates.value.filter(item => item !== state)
}

function changeField(value: string | number) {
  field.value = value as FilterField
  operator.value = field.value === 'state' ? 'is' : 'contains'
  selectedStates.value = []
  textValue.value = ''
}

function startAdding() {
  editingIndex.value = null
  changeField('state')
}

/** Opens the editor on an existing filter (a token in the field was clicked). */
function edit(index: number) {
  const filter = props.filters[index]
  if (!filter) return
  editingIndex.value = index
  field.value = filter.field as FilterField
  operator.value = filter.operator as FilterOperator
  selectedStates.value = filter.field === 'state' ? filter.values.map(value => value.toUpperCase()) : []
  textValue.value = filter.field === 'state' ? '' : filter.values.join(', ')
  editorOpen.value = true
}

defineExpose({ edit })

function applyFilter() {
  if (!canApply.value) return
  const filter = { ...draftFilter.value, values: [...new Set(values.value)] }
  filter.raw = serializeFilter(filter)
  const others = props.filters.filter((_, i) => i !== editingIndex.value)
  const exists = others.some(existing =>
    existing.field === filter.field && existing.operator === filter.operator
    && new Set(existing.values).size === filter.values.length && existing.values.every(value => filter.values.includes(value)),
  )
  if (editingIndex.value !== null) {
    const next = [...props.filters]
    if (exists) next.splice(editingIndex.value, 1)
    else next[editingIndex.value] = filter
    emit('update:filters', next)
  } else if (!exists) {
    emit('update:filters', [...props.filters, filter])
  }
  editorOpen.value = false
}
</script>
