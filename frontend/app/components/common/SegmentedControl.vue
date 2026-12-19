<script setup lang="ts" generic="T extends string | number">
/**
 * A segmented control: a few options side by side, one pressed. The pressed option is a raised
 * surface sitting on the grey fill. Buttons with aria-pressed, so each option is one Tab stop and
 * a screen reader says which one is on.
 */
defineProps<{
  options: ReadonlyArray<{ value: T, label: string }>
  /** The accessible name of the group, e.g. "Time range". */
  label: string
  size?: 'sm' | 'md'
}>()

const model = defineModel<T>({ required: true })

defineSlots<{
  /** The option's content; its label by default. */
  option?: (props: { option: { value: T, label: string } }) => unknown
}>()
</script>

<template>
  <div
    class="inline-flex rounded-xl bg-fill p-0.5"
    role="group"
    :aria-label="label"
  >
    <button
      v-for="option in options"
      :key="String(option.value)"
      type="button"
      class="inline-flex items-center gap-1.5 whitespace-nowrap rounded-lg px-2.5 font-medium text-fg-muted transition-colors duration-fast hover:text-fg aria-pressed:bg-[var(--segment-selected)] aria-pressed:text-fg aria-pressed:shadow-raised"
      :class="size === 'sm' ? 'h-control-xs text-xs' : 'h-control-sm text-sm'"
      :aria-pressed="model === option.value"
      @click="model = option.value"
    >
      <slot
        name="option"
        :option="option"
      >
        {{ option.label }}
      </slot>
    </button>
  </div>
</template>
