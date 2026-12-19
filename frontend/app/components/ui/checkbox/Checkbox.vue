<script setup lang="ts">
import { computed } from 'vue'
import type { CheckboxRootProps } from 'reka-ui'
import type { HTMLAttributes } from 'vue'
import { reactiveOmit } from '@vueuse/core'
import { Check, Minus } from 'lucide-vue-next'
import { CheckboxIndicator, CheckboxRoot, useForwardProps } from 'reka-ui'
import { cn } from '@/lib/utils'

type CheckedState = boolean | 'indeterminate'

const props = defineProps<CheckboxRootProps & {
  class?: HTMLAttributes['class']
  checked?: CheckedState | null
}>()

const emits = defineEmits<{
  'update:modelValue': [value: CheckedState]
  'update:checked': [value: CheckedState]
}>()

const delegatedProps = reactiveOmit(props, 'class', 'checked', 'modelValue')
const forwarded = useForwardProps(delegatedProps)
const checkedState = computed(() => props.checked ?? props.modelValue ?? false)

function handleUpdate(value: CheckedState) {
  emits('update:modelValue', value)
  emits('update:checked', value)
}
</script>

<template>
  <CheckboxRoot
    v-bind="forwarded"
    :model-value="checkedState"
    :class="cn(
      'peer grid h-4 w-4 shrink-0 place-items-center rounded-sm text-on-solid shadow-[inset_0_0_0_1.5px_var(--fg-subtle)] transition-colors duration-fast disabled:cursor-not-allowed disabled:opacity-35 data-[state=checked]:bg-solid data-[state=checked]:shadow-none data-[state=indeterminate]:bg-solid data-[state=indeterminate]:shadow-none',
      props.class,
    )"
    @update:model-value="handleUpdate"
  >
    <CheckboxIndicator class="flex h-full w-full items-center justify-center text-current">
      <Minus
        v-if="checkedState === 'indeterminate'"
        class="h-3 w-3 stroke-[2.5]"
      />
      <Check
        v-else
        class="h-3 w-3 stroke-[2.5]"
      />
    </CheckboxIndicator>
  </CheckboxRoot>
</template>
