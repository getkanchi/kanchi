<script setup lang="ts">
/**
 * A panel: a raised surface with 12 px corners and a hairline edge, holding a list, a chart or a
 * form. Rows inside it are separated by subtle lines, not by gaps.
 */
withDefaults(defineProps<{ as?: string }>(), { as: 'section' })
</script>

<template>
  <component
    :is="as"
    class="overflow-hidden rounded-2xl bg-raised shadow-raised"
  >
    <slot />
  </component>
</template>
