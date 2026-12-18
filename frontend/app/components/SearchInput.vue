<template>
  <div
    class="relative w-full min-w-0"
    :style="{ '--filter-need': `${needWidth}px` }"
  >
    <!--
      One row that never wraps: the search icon, the filters as tokens, the text, Add filter.
      Tokens that do not fit leave the text at least 120 px and become "+N", which lists them.
    -->
    <div
      ref="fieldEl"
      class="relative flex h-control-md items-center gap-1 overflow-hidden rounded-lg bg-fill pl-2.5 pr-0.5 transition-shadow duration-fast focus-within:shadow-[0_0_0_2px_var(--accent)]"
      data-testid="filter-field"
    >
      <Search
        class="h-4 w-4 shrink-0 text-fg-subtle"
        aria-hidden="true"
      />

      <FilterBadge
        v-for="(token, i) in shownTokens"
        :key="token.key"
        :filter="token.filter"
        :style="i === shownTokens.length - 1 && partialWidth ? { maxWidth: `${partialWidth}px` } : undefined"
        @edit="editFilter(token.index)"
        @remove="removeFilter(token.index)"
      />

      <Popover
        v-if="hiddenCount > 0"
        v-model:open="listOpen"
      >
        <PopoverTrigger as-child>
          <button
            type="button"
            class="inline-flex h-[22px] shrink-0 items-center rounded-sm bg-fill-hover px-1.5 text-sm text-fg-muted transition-colors duration-fast hover:text-fg focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
            :aria-label="`${hiddenCount} more ${hiddenCount === 1 ? 'filter' : 'filters'}`"
            data-testid="filter-more"
          >
            +{{ hiddenCount }}
          </button>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          :collision-padding="16"
          class="w-80 max-w-[calc(100vw-2rem)] p-1.5"
        >
          <p class="px-2.5 pb-1 pt-1.5 text-xs text-fg-subtle">
            Filters
          </p>
          <ul>
            <li
              v-for="token in tokens"
              :key="token.key"
              class="flex items-start gap-1 rounded-md transition-colors duration-fast hover:bg-hover"
            >
              <button
                type="button"
                class="min-w-0 flex-1 rounded-md px-2.5 py-1.5 text-left text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
                :aria-label="`Edit filter: ${token.words.full}`"
                @click="editFilter(token.index)"
              >
                <span class="text-fg-subtle">{{ token.words.key }}</span>
                <span
                  v-if="token.words.operator"
                  class="text-fg-subtle"
                >{{ ` ${token.words.operator}` }}</span>
                <span class="break-all text-fg">{{ ` ${token.words.fullValue}` }}</span>
              </button>
              <IconButton
                :icon="X"
                size="sm"
                variant="ghost"
                :aria-label="`Remove filter: ${token.words.full}`"
                @click="removeFilter(token.index)"
              />
            </li>
          </ul>
        </PopoverContent>
      </Popover>

      <!-- The filter being typed ("task:" then a value). -->
      <span
        v-if="currentFilter.field"
        ref="draftEl"
        class="inline-flex h-[22px] shrink-0 items-center gap-1 whitespace-nowrap rounded-sm bg-fill-hover px-1.5 text-sm"
      >
        <span class="text-fg-subtle">{{ draftWords.key }}</span>
        <span
          v-if="draftWords.operator"
          class="text-fg-subtle"
        >{{ draftWords.operator }}</span>
        <span
          v-if="currentFilter.values.length"
          class="text-fg"
        >{{ draftWords.value }}</span>
        <span
          v-else
          class="text-fg-subtle"
        >…</span>
      </span>

      <input
        ref="inputRef"
        type="text"
        aria-label="Filter tasks"
        :placeholder="tokens.length > 0 || currentFilter.field ? '' : 'Filter by name, worker or ID'"
        class="h-8 min-w-[120px] flex-1 border-0 bg-transparent py-1 text-sm text-fg outline-0 placeholder:text-fg-subtle"
        :value="currentFilter.field ? currentFilter.partial : currentInput"
        @input="handleInput"
        @keydown="handleKeydown"
        @focus="handleFocus"
        @blur="handleBlur"
      >
      <div
        ref="addEl"
        class="shrink-0"
      >
        <FilterEditor
          ref="editorRef"
          :filters="activeFilters"
          @update:filters="activeFilters = $event; emit('update:filters', $event)"
        />
      </div>
    </div>

    <!-- Every token at its natural width, measured to decide how many fit. -->
    <div
      ref="measureEl"
      class="pointer-events-none invisible absolute left-0 top-0 flex gap-1"
      aria-hidden="true"
    >
      <FilterBadge
        v-for="token in tokens"
        :key="token.key"
        :filter="token.filter"
      />
    </div>

    <!-- Autocomplete dropdown -->
    <div
      v-if="showSuggestions && (filteredFieldSuggestions.length > 0 || filteredOperatorSuggestions.length > 0 || filterStage === 'value')"
      class="absolute top-full z-overlay mt-1 max-h-60 w-full overflow-y-auto rounded-xl bg-overlay p-1.5 shadow-overlay"
    >
      <!-- Field suggestions -->
      <div v-if="filterStage === 'field' && filteredFieldSuggestions.length > 0">
        <div class="sticky top-0 bg-overlay px-2.5 pb-1 pt-1.5 text-xs text-fg-subtle">
          Filter by
        </div>
        <Button
          v-for="(field, index) in filteredFieldSuggestions"
          :key="field.value"
          variant="ghost"
          class="w-full justify-between"
          :class="{ 'bg-selected text-fg': index === selectedSuggestionIndex }"
          @mousedown.prevent="selectField(field.value)"
        >
          <span>
            <span class="text-fg-muted">{{ field.label }}</span>
          </span>
          <span class="text-xs text-fg-subtle">{{ field.description }}</span>
        </Button>
      </div>

      <!-- Operator suggestions -->
      <div v-else-if="filterStage === 'operator' && filteredOperatorSuggestions.length > 0">
        <div class="sticky top-0 bg-overlay px-2.5 pb-1 pt-1.5 text-xs text-fg-subtle">
          Choose operator for <span class="text-fg-muted">{{ currentFilter.field }}</span>
        </div>
        <Button
          v-for="(op, index) in filteredOperatorSuggestions"
          :key="op.value"
          variant="ghost"
          class="w-full justify-between"
          :class="{ 'bg-selected text-fg': index === selectedSuggestionIndex }"
          @mousedown.prevent="selectOperator(op.value)"
        >
          <span class="text-fg-muted">{{ op.label }}</span>
          <span class="text-xs text-fg-subtle">{{ op.description }}</span>
        </Button>
      </div>

      <!-- Value suggestions -->
      <div v-else-if="filterStage === 'value'">
        <!-- Show suggestions if we have them -->
        <div v-if="filteredValueSuggestions.length > 0">
          <div class="sticky top-0 bg-overlay px-2.5 pb-1 pt-1.5 text-xs text-fg-subtle">
            Select value{{ currentFilter.operator === 'in' || currentFilter.operator === 'not_in' ? 's' : '' }} for <span class="text-fg-muted">{{ currentFilter.field }}</span>
          </div>
          <Button
            v-for="(value, index) in filteredValueSuggestions"
            :key="value"
            variant="ghost"
            class="w-full justify-start"
            :class="{ 'bg-selected text-fg': index === selectedSuggestionIndex }"
            @mousedown.prevent="selectValue(value)"
          >
            <Badge
              v-if="currentFilter.field === 'state'"
              :variant="getStatusVariant(value)"
              class="text-xs normal-case"
            >
              {{ formatStatus(value) }}
            </Badge>
            <span
              v-else
              class="text-fg-muted"
            >{{ value }}</span>
          </Button>
        </div>
        <!-- Show hint if no suggestions available -->
        <div
          v-else
          class="px-3 py-2 text-xs text-fg-subtle"
        >
          <div class="mb-1">
            Type a value and press <kbd class="px-1.5 py-0.5 text-[10px] bg-fill-active rounded border border-line-control">Enter</kbd> to add filter
          </div>
          <div
            v-if="currentFilter.operator === 'in' || currentFilter.operator === 'not_in'"
            class="text-fg-subtle"
          >
            Use commas to separate multiple values
          </div>
        </div>
        <Button
          v-if="currentFilter.values.length > 0"
          variant="ghost"
          class="w-full justify-start"
          @pointerdown.prevent
          @click="addFilter"
        >
          Apply filter
        </Button>
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, watch, nextTick, onMounted } from 'vue'
import { useResizeObserver } from '@vueuse/core'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Search, X } from 'lucide-vue-next'
import FilterBadge from '~/components/FilterBadge.vue'
import FilterEditor from '~/components/common/FilterEditor.vue'
import { IconButton } from '~/components/common'
import { Popover, PopoverContent, PopoverTrigger } from '~/components/ui/popover'
import type { ParsedFilter, FilterField, FilterOperator } from '~/composables/useFilterParser'
import { describeFilter, filterKey } from '~/utils/filterWords'

const props = defineProps<{
  modelValue: string
  filters: ParsedFilter[]
  /** A state filter the status buttons beside the field show: it gets no token. */
  shownElsewhere?: ParsedFilter | null
}>()

const emit = defineEmits<{
  'update:modelValue': [value: string]
  'update:filters': [filters: ParsedFilter[]]
}>()

const inputRef = ref<HTMLInputElement>()
const fieldEl = ref<HTMLElement>()
const measureEl = ref<HTMLElement>()
const addEl = ref<HTMLElement>()
const draftEl = ref<HTMLElement>()
const editorRef = ref<{ edit: (index: number) => void } | null>(null)
const listOpen = ref(false)
const showSuggestions = ref(false)
const currentInput = ref('')
const activeFilters = ref<ParsedFilter[]>(props.filters || [])
const selectedSuggestionIndex = ref(0)

// Current filter being built
const currentFilter = ref<{
  field: FilterField | null
  operator: FilterOperator | null
  values: string[]
  partial: string
}>({
  field: null,
  operator: null,
  values: [],
  partial: '',
})

// Determine what stage of filter building we're in
type FilterStage = 'field' | 'operator' | 'value'
const filterStage = computed<FilterStage>(() => {
  if (!currentFilter.value.field) return 'field'
  if (!currentFilter.value.operator) return 'operator'
  return 'value'
})

const {
  filterFields,
  operatorLabels,
  parseFilter,
  filtersToQueryString,
  getOperatorsForField,
  getSuggestionsForField,
} = useFilterParser()

const { getStatusVariant, formatStatus } = useTaskStatus()

const filteredFieldSuggestions = computed(() => {
  const input = currentFilter.value.partial.toLowerCase()
  if (!input) return filterFields
  return filterFields.filter(f =>
    f.value.toLowerCase().includes(input)
    || f.label.toLowerCase().includes(input),
  )
})

const filteredOperatorSuggestions = computed(() => {
  if (!currentFilter.value.field) return []
  const operators = getOperatorsForField(currentFilter.value.field)
  const input = currentFilter.value.partial.toLowerCase()

  const opsList = operators.map(op => ({
    value: op,
    label: operatorLabels[op].label,
    description: operatorLabels[op].description,
  }))

  if (!input) return opsList
  return opsList.filter(op =>
    op.value.toLowerCase().includes(input)
    || op.label.toLowerCase().includes(input),
  )
})

const filteredValueSuggestions = computed(() => {
  if (!currentFilter.value.field) return []
  const suggestions = getSuggestionsForField(currentFilter.value.field)
  const input = currentFilter.value.partial.toLowerCase()

  if (!input) return suggestions
  return suggestions.filter(s => s.toLowerCase().includes(input))
})

// Reset suggestion index when suggestions change
watch([filteredFieldSuggestions, filteredOperatorSuggestions, filteredValueSuggestions], () => {
  selectedSuggestionIndex.value = 0
})

const handleInput = (event: Event) => {
  let value = (event.target as HTMLInputElement).value

  if (currentFilter.value.field && currentFilter.value.operator) {
    currentFilter.value.partial = value
    currentInput.value = value
    showSuggestions.value = true
    return
  }

  if (currentFilter.value.field) value = `${currentFilter.value.field}:${value}`

  // Otherwise, parse from scratch (user is typing a new filter or search)
  currentInput.value = value

  // Parse the current input to determine filter stage
  const parts = value.split(':')

  if (parts.length === 1) {
    // Still typing field
    currentFilter.value = {
      field: null,
      operator: null,
      values: [],
      partial: parts[0]!.trim(),
    }
  } else if (parts.length === 2) {
    // Field entered, typing operator or value (if operator is default 'is')
    const field = parts[0]!.trim().toLowerCase() as FilterField
    const fieldExists = filterFields.find(f => f.value === field)

    if (fieldExists) {
      currentFilter.value = {
        field,
        operator: null,
        values: [],
        partial: parts[1]!.trim(),
      }
    }
  } else if (parts.length >= 3) {
    // Field and operator entered, typing value
    const field = parts[0]!.trim().toLowerCase() as FilterField
    const operator = parts[1]!.trim().toLowerCase() as FilterOperator
    const valueStr = parts.slice(2).join(':').trim()

    const fieldExists = filterFields.find(f => f.value === field)
    if (fieldExists) {
      currentFilter.value = {
        field,
        operator,
        values: [],
        partial: valueStr,
      }
    }
  }

  showSuggestions.value = true

  // Emit regular search if no filter pattern detected
  emit('update:modelValue', currentFilter.value.field ? '' : value)
}

const handleKeydown = (event: KeyboardEvent) => {
  if (event.key === 'Enter' && showSuggestions.value && currentFilter.value.values.length > 0 && !currentFilter.value.partial.trim()) {
    event.preventDefault()
    addFilter()
    return
  }

  if (showSuggestions.value) {
    const suggestions
      = filterStage.value === 'field'
        ? filteredFieldSuggestions.value
        : filterStage.value === 'operator'
          ? filteredOperatorSuggestions.value
          : filteredValueSuggestions.value

    if (event.key === 'ArrowDown') {
      event.preventDefault()
      selectedSuggestionIndex.value = Math.min(selectedSuggestionIndex.value + 1, suggestions.length - 1)
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      selectedSuggestionIndex.value = Math.max(selectedSuggestionIndex.value - 1, 0)
    } else if (event.key === 'Enter') {
      event.preventDefault()

      if (filterStage.value === 'operator' && currentFilter.value.partial && suggestions.length === 0) {
        currentFilter.value.operator = 'is'
        addFilter()
      } else if (suggestions.length > 0) {
        // Select highlighted suggestion
        if (filterStage.value === 'field') {
          selectField(filteredFieldSuggestions.value[selectedSuggestionIndex.value]!.value)
        } else if (filterStage.value === 'operator') {
          selectOperator(filteredOperatorSuggestions.value[selectedSuggestionIndex.value]!.value)
        } else if (filterStage.value === 'value') {
          selectValue(filteredValueSuggestions.value[selectedSuggestionIndex.value]!)
        }
      } else if (currentFilter.value.field && currentFilter.value.operator && currentFilter.value.partial) {
        // No suggestions but we have a complete filter, add it
        addFilter()
      }
    } else if (event.key === 'Escape') {
      showSuggestions.value = false
    }
  }

  if (event.key === 'Backspace') {
    // If building a filter and partial is empty, go back a stage
    if (currentFilter.value.field && currentFilter.value.partial === '') {
      event.preventDefault()
      if (currentFilter.value.operator) {
        // At value stage, go back to operator stage
        if (currentFilter.value.values.length > 0) {
          // If there are values (multi-value operator), remove last value
          currentFilter.value.values.pop()
        } else {
          // Otherwise go back to operator selection
          currentFilter.value.operator = null
        }
      } else {
        // At operator stage, go back to field stage (clear filter)
        currentFilter.value = {
          field: null,
          operator: null,
          values: [],
          partial: '',
        }
        currentInput.value = ''
      }
    } else if (!currentFilter.value.field && !currentInput.value && tokens.value.length > 0) {
      // Not building a filter and the text is empty: remove the last token (never the state
      // filter the status buttons show).
      removeFilter(tokens.value[tokens.value.length - 1]!.index)
    }
  }
}

const handleFocus = () => {
  // Only show suggestions if there's input or a filter being built
  if (currentInput.value || currentFilter.value.field) {
    showSuggestions.value = true
  }
}

const handleBlur = () => {
  // Delay to allow click on suggestions
  setTimeout(() => {
    showSuggestions.value = false
  }, 200)
}

const selectField = (field: FilterField) => {
  currentInput.value = ''
  emit('update:modelValue', '')
  currentFilter.value = {
    field,
    operator: null,
    values: [],
    partial: '',
  }
  selectedSuggestionIndex.value = 0
  showSuggestions.value = true
  nextTick(() => {
    inputRef.value?.focus()
  })
}

const selectOperator = (operator: FilterOperator) => {
  if (!currentFilter.value.field) return

  currentInput.value = ''
  currentFilter.value = {
    ...currentFilter.value,
    operator,
    partial: '',
  }
  selectedSuggestionIndex.value = 0
  showSuggestions.value = true
  nextTick(() => {
    inputRef.value?.focus()
  })
}

const selectValue = (value: string) => {
  if (!currentFilter.value.field || !currentFilter.value.operator) return

  // For multi-value operators, allow adding multiple values
  if (currentFilter.value.operator === 'in' || currentFilter.value.operator === 'not_in') {
    currentFilter.value.values.push(value)
    currentInput.value = ''
    currentFilter.value.partial = ''
    showSuggestions.value = true
  } else {
    // For single-value operators, complete the filter
    currentFilter.value.values = [value]
    addFilter()
  }

  nextTick(() => {
    inputRef.value?.focus()
  })
}

const addFilter = () => {
  if (!currentFilter.value.field || !currentFilter.value.operator) return

  let values = [...currentFilter.value.values]
  if (currentFilter.value.partial) {
    // Parse values from partial input (might be comma-separated)
    if (currentFilter.value.operator === 'in' || currentFilter.value.operator === 'not_in') {
      values.push(...currentFilter.value.partial.split(',').map(v => v.trim()).filter(v => v))
    } else if (values.length === 0) {
      values = [currentFilter.value.partial]
    }
  }

  if (values.length === 0) return

  const newFilter: ParsedFilter = {
    field: currentFilter.value.field,
    operator: currentFilter.value.operator,
    values,
    raw: filtersToQueryString([{
      field: currentFilter.value.field,
      operator: currentFilter.value.operator,
      values,
      raw: '',
    }]),
  }

  if (!parseFilter(newFilter.raw)) return

  const exists = activeFilters.value.some(f =>
    f.field === newFilter.field
    && f.operator === newFilter.operator
    && JSON.stringify(f.values.sort()) === JSON.stringify(newFilter.values.sort()),
  )

  if (!exists) {
    activeFilters.value.push(newFilter)
    emit('update:filters', activeFilters.value)
  }

  // Reset
  currentInput.value = ''
  currentFilter.value = {
    field: null,
    operator: null,
    values: [],
    partial: '',
  }
  selectedSuggestionIndex.value = 0
  showSuggestions.value = false
  nextTick(() => {
    inputRef.value?.focus()
  })
}

const removeFilter = (index: number) => {
  activeFilters.value.splice(index, 1)
  emit('update:filters', activeFilters.value)
  if (!tokens.value.length) listOpen.value = false
  nextTick(() => {
    inputRef.value?.focus()
  })
}

/* ---------- tokens ---------- */

/** Every filter but the one the status buttons show, with its place in the filter list. */
const tokens = computed(() => {
  const elsewhere = props.shownElsewhere ? filterKey(props.shownElsewhere) : null
  return activeFilters.value
    .map((filter, index) => ({ filter, index, key: `${index}:${filterKey(filter)}`, words: describeFilter(filter) }))
    .filter(token => filterKey(token.filter) !== elsewhere)
})

/** How many tokens fit beside the text's 120 px; the rest are "+N". */
const fitting = ref(Number.POSITIVE_INFINITY)
/** The last token shown, cut to this width when it fits only cut. */
const partialWidth = ref<number | null>(null)
/** The width the field needs for every token: it grows to that, within what its parent allows. */
const needWidth = ref(0)
const shownTokens = computed(() => tokens.value.slice(0, fitting.value))
const hiddenCount = computed(() => Math.max(0, tokens.value.length - shownTokens.value.length))

const GAP = 4
const INPUT_MIN = 120
/** "+9" and its gap. */
const MORE_WIDTH = 30 + GAP
/** A token cut narrower than this says too little ("Task cha…"); it goes to "+N" instead. */
const MIN_TOKEN = 96

function layout() {
  const field = fieldEl.value
  const measure = measureEl.value
  if (!field || !measure) return
  const widths = Array.from(measure.children, el => (el as HTMLElement).offsetWidth + GAP)
  const style = getComputedStyle(field)
  const padding = Number.parseFloat(style.paddingLeft) + Number.parseFloat(style.paddingRight)
  // Search icon and its gap, the text's minimum, Add filter, and the filter being typed.
  const fixed = padding + (16 + GAP) + INPUT_MIN + GAP + (addEl.value?.offsetWidth ?? 0) + (draftEl.value ? draftEl.value.offsetWidth + GAP : 0)
  const total = widths.reduce((a, b) => a + b, 0)
  needWidth.value = Math.ceil(fixed + total + 1)
  const room = field.clientWidth - fixed
  partialWidth.value = null
  if (total <= room) {
    fitting.value = widths.length
    return
  }
  // Whole tokens beside "+N", then the next one cut if it still says something.
  let used = 0
  let count = 0
  while (count < widths.length && used + widths[count]! <= room - MORE_WIDTH) used += widths[count++]!
  const left = (count === widths.length - 1 ? room : room - MORE_WIDTH) - used - GAP
  if (count < widths.length && left >= MIN_TOKEN) {
    partialWidth.value = Math.floor(left)
    count++
  }
  fitting.value = count
}

useResizeObserver(fieldEl, layout)
useResizeObserver(measureEl, layout)
watch([() => tokens.value.map(t => t.key).join(';'), () => currentFilter.value.field, () => currentFilter.value.values.length], () => nextTick(layout))
onMounted(() => nextTick(layout))

const draftWords = computed(() => {
  const draft = currentFilter.value
  if (!draft.field) return { key: '', operator: '', value: '' }
  const words = describeFilter({ field: draft.field, operator: draft.operator ?? 'is', values: draft.values, raw: '' })
  return { key: words.key, operator: draft.operator ? (words.operator || (draft.operator === 'in' ? 'one of' : 'is')) : '', value: words.value }
})

function editFilter(index: number) {
  listOpen.value = false
  nextTick(() => editorRef.value?.edit(index))
}

// Watch for external filter changes
watch(() => props.filters, (newFilters) => {
  if (newFilters) {
    activeFilters.value = [...newFilters]
  }
}, { deep: true })

// Watch for external search changes
watch(() => props.modelValue, (newValue) => {
  if (newValue !== currentInput.value && activeFilters.value.length === 0) {
    currentInput.value = newValue || ''
  }
})
</script>
