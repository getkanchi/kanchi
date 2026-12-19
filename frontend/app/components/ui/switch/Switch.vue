<script setup lang="ts">
import type { SwitchRootEmits, SwitchRootProps } from 'reka-ui'
import type { HTMLAttributes } from 'vue'
import { reactiveOmit } from '@vueuse/core'
import {
  SwitchRoot,

  SwitchThumb,
  useForwardPropsEmits,
} from 'reka-ui'
import { cn } from '@/lib/utils'

const props = defineProps<SwitchRootProps & { class?: HTMLAttributes['class'] }>()

const emits = defineEmits<SwitchRootEmits>()

const delegatedProps = reactiveOmit(props, 'class')

const forwarded = useForwardPropsEmits(delegatedProps, emits)
</script>

<template>
  <SwitchRoot
    v-bind="forwarded"
    :class="cn(
      // 30 by 18, grey when off and a stronger grey when on: a switch is not a status, so no hue.
      'peer relative inline-flex h-[18px] w-[30px] shrink-0 cursor-pointer items-center rounded-full transition-colors duration-base disabled:cursor-not-allowed disabled:opacity-45 data-[state=checked]:bg-[var(--switch-on)] data-[state=unchecked]:bg-[var(--switch-off)]',
      props.class,
    )"
  >
    <SwitchThumb
      :class="cn('pointer-events-none absolute left-0.5 top-0.5 block h-3.5 w-3.5 rounded-full bg-[var(--switch-knob)] shadow-[var(--switch-knob-shadow)] transition-transform duration-base ease-out data-[state=checked]:translate-x-3 data-[state=unchecked]:translate-x-0')"
    >
      <slot name="thumb" />
    </SwitchThumb>
  </SwitchRoot>
</template>
