<script setup lang="ts">
import { ref, computed } from 'vue'
import { AlertTriangle, ChevronRight } from 'lucide-vue-next'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { TooltipProvider, TooltipRoot, TooltipTrigger, TooltipContent } from '@/components/ui/tooltip'
import {
  COLLAPSE_COLLECTIONS_OVER,
  PLACEHOLDER_REASON_LABELS,
  RENDER_CHILDREN_LIMIT,
  getPlaceholderMessage,
  getPlaceholderOriginal,
  getPlaceholderReason,
  isPayloadPlaceholder,
  isTypedValue,
} from '~/utils/payload'

interface Props {
  value: any
  keyName?: string | number
  depth?: number
  isArrayItem?: boolean
  index?: number | string
}

const props = withDefaults(defineProps<Props>(), {
  depth: 0,
  isArrayItem: false,
  index: 0,
})

// Determine the type of the value
const valueType = computed(() => {
  if (props.value === null) return 'none'
  if (props.value === undefined) return 'undefined'
  if (Array.isArray(props.value)) return 'list'
  if (isTypedValue(props.value)) return 'typed'
  if (typeof props.value === 'object') return 'dict'
  if (typeof props.value === 'string') return 'str'
  if (typeof props.value === 'number') {
    return Number.isInteger(props.value) ? 'int' : 'float'
  }
  if (typeof props.value === 'boolean') return 'bool'
  return 'unknown'
})

const isPlaceholder = computed(() => isPayloadPlaceholder(props.value))

const placeholderMessage = computed(() => getPlaceholderMessage(props.value))
const placeholderLabel = computed(() => PLACEHOLDER_REASON_LABELS[getPlaceholderReason(props.value)])
/** Celery's text for the value, shortened; the full text is in the title. */
const placeholderOriginal = computed(() => getPlaceholderOriginal(props.value))
const ORIGINAL_PREVIEW = 80
const placeholderOriginalPreview = computed(() => {
  const text = placeholderOriginal.value
  if (!text) return null
  return text.length > ORIGINAL_PREVIEW ? `${text.slice(0, ORIGINAL_PREVIEW)}…` : text
})

/** A datetime, UUID, decimal, ... sent as {"__type__", "__value__"}: shown as the value and its type. */
const typedType = computed(() => (isTypedValue(props.value) ? props.value.__type__ : null))

const isComplex = computed(() => {
  return valueType.value === 'dict' || valueType.value === 'list'
})

const formattedValue = computed(() => {
  if (isTypedValue(props.value)) {
    const text = String(props.value.__value__)
    return props.value.__type__ === 'bytes' ? `b"${text}"` : text
  }
  if (valueType.value === 'str') return `"${props.value}"`
  if (valueType.value === 'none') return 'None'
  if (valueType.value === 'undefined') return 'undefined'
  if (valueType.value === 'bool') return props.value ? 'True' : 'False'
  return String(props.value)
})

const children = computed(() => {
  if (valueType.value === 'dict') {
    return Object.entries(props.value).map(([key, val]) => ({
      key,
      value: val,
    }))
  }
  if (valueType.value === 'list') {
    return props.value.map((val: any, idx: number) => ({
      key: idx,
      value: val,
    }))
  }
  return []
})

const itemCount = computed(() => {
  if (valueType.value === 'dict') return Object.keys(props.value).length
  if (valueType.value === 'list') return props.value.length
  return 0
})

// Small collections start open; large ones start closed and show their length,
// so one big argument cannot make the page thousands of pixels tall.
const isOpen = ref(itemCount.value <= COLLAPSE_COLLECTIONS_OVER)
const showAllChildren = ref(false)
const visibleChildren = computed(() =>
  showAllChildren.value ? children.value : children.value.slice(0, RENDER_CHILDREN_LIMIT),
)
const hiddenChildCount = computed(() => children.value.length - visibleChildren.value.length)
const itemLabel = computed(() => `${itemCount.value} ${itemCount.value === 1 ? 'item' : 'items'}`)

// Value color based on type - minimal colors
const valueColor = computed(() => {
  const colors = {
    str: 'text-text-primary',
    int: 'text-text-primary',
    float: 'text-text-primary',
    bool: 'text-text-primary',
    none: 'text-text-muted',
    list: 'text-text-primary',
    dict: 'text-text-primary',
    typed: 'text-text-primary',
    undefined: 'text-text-muted',
    unknown: 'text-text-muted',
  }
  return colors[valueType.value as keyof typeof colors] || colors.unknown
})
</script>

<template>
  <div class="leading-relaxed min-w-0">
    <!-- Placeholder marker -->
    <div
      v-if="isPlaceholder"
      class="flex items-center gap-2 py-1.5 border-b border-border-subtle text-xs"
    >
      <span
        v-if="keyName !== undefined"
        class="text-text-secondary font-mono flex-shrink-0"
      >
        <span v-if="typeof keyName === 'string'">{{ keyName }}</span>
        <span
          v-else
          class="text-text-muted"
        >[{{ keyName }}]</span>
        <span class="text-text-muted mx-1">:</span>
      </span>

      <TooltipProvider :delay-duration="200">
        <TooltipRoot>
          <TooltipTrigger as-child>
            <span class="inline-flex items-center justify-center w-6 h-6 rounded-full bg-status-warning/10 text-status-warning cursor-default">
              <AlertTriangle
                class="h-3.5 w-3.5"
                aria-hidden="true"
              />
              <span class="sr-only">Value not available</span>
            </span>
          </TooltipTrigger>
          <TooltipContent class="max-w-xs text-[11px]">
            {{ placeholderMessage }}
          </TooltipContent>
        </TooltipRoot>
      </TooltipProvider>
      <span
        class="text-status-warning"
        data-testid="payload-placeholder"
      >{{ placeholderLabel }}</span>
      <code
        v-if="placeholderOriginalPreview"
        class="min-w-0 truncate font-mono text-text-muted"
        :title="placeholderOriginal ?? undefined"
      >{{ placeholderOriginalPreview }}</code>
    </div>

    <!-- Simple values -->
    <div
      v-else-if="!isComplex"
      class="flex items-baseline gap-2 py-1.5 border-b border-border-subtle"
    >
      <!-- Key name -->
      <span
        v-if="keyName !== undefined"
        class="text-text-secondary text-xs font-mono flex-shrink-0"
      >
        <span v-if="typeof keyName === 'string'">{{ keyName }}</span>
        <span
          v-else
          class="text-text-muted"
        >[{{ keyName }}]</span>
        <span class="text-text-muted mx-1">:</span>
      </span>

      <!-- Value -->
      <span
        :class="valueColor"
        class="font-mono text-xs break-all"
      >
        {{ formattedValue }}
      </span>
      <span
        v-if="typedType"
        class="text-[10px] text-text-muted"
        data-testid="typed-value-type"
      >{{ typedType }}</span>
    </div>

    <!-- Simple values -->
    <!-- Complex values (dict/list) -->
    <Collapsible
      v-else
      v-model:open="isOpen"
      class="group"
    >
      <CollapsibleTrigger
        class="flex items-baseline gap-2 w-full py-1.5 border-b border-border-subtle hover:bg-background-hover-subtle transition-colors"
      >
        <!-- Chevron -->
        <ChevronRight
          class="h-3 w-3 text-text-muted transition-transform flex-shrink-0 mt-0.5"
          :class="{ 'rotate-90': isOpen }"
        />

        <!-- Key name -->
        <span
          v-if="keyName !== undefined"
          class="text-text-secondary text-xs font-mono flex-shrink-0"
        >
          <span v-if="typeof keyName === 'string'">{{ keyName }}</span>
          <span
            v-else
            class="text-text-muted"
          >[{{ keyName }}]</span>
          <span class="text-text-muted mx-1">:</span>
        </span>

        <!-- Type indicator -->
        <span class="text-text-muted text-xs font-mono">
          {{ valueType === 'dict' ? '{' : '[' }}<span
            v-if="!isOpen"
            class="text-text-muted"
          >…</span>{{ valueType === 'dict' ? '}' : ']' }}
        </span>
        <span class="text-text-muted text-xs">{{ itemLabel }}</span>
      </CollapsibleTrigger>

      <CollapsibleContent>
        <div class="ml-4 border-l border-border-subtle pl-3">
          <PythonValueNode
            v-for="(child, idx) in visibleChildren"
            :key="idx"
            :value="child.value"
            :key-name="child.key"
            :depth="depth + 1"
            :is-array-item="valueType === 'list'"
            :index="idx"
          />
          <button
            v-if="hiddenChildCount > 0"
            type="button"
            class="py-1.5 text-xs text-text-secondary hover:text-text-primary underline-offset-2 hover:underline"
            @click="showAllChildren = true"
          >
            Show {{ hiddenChildCount }} more
          </button>
        </div>
      </CollapsibleContent>
    </Collapsible>
  </div>
</template>
