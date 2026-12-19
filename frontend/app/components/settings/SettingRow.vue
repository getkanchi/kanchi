<script setup lang="ts">
/**
 * One setting inside a settings panel: what it is (and a line of help) on the left, its control
 * on the right, so every control in a panel lines up. Rows are divided by hairlines; on a narrow
 * screen the control goes under its label.
 */
defineProps<{
  label: string
  /** The control's id, so the label focuses it. */
  for?: string
  help?: string | null
  /** A one-word label ("When") beside a wide control: the label takes only its own width. */
  shortLabel?: boolean
}>()
</script>

<template>
  <div class="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-[18px] py-3">
    <div
      class="min-w-0"
      :class="shortLabel ? 'flex-none' : 'flex-[1_1_220px]'"
    >
      <label
        v-if="$props.for"
        :for="$props.for"
        class="text-sm text-fg"
      >{{ label }}</label>
      <span
        v-else
        class="text-sm text-fg"
      >{{ label }}</span>
      <p
        v-if="help || $slots.help"
        class="mt-0.5 text-xs text-fg-subtle"
      >
        <slot name="help">
          {{ help }}
        </slot>
      </p>
    </div>
    <div class="flex max-w-full flex-wrap items-center gap-2 text-sm text-fg-muted">
      <slot />
    </div>
  </div>
</template>
