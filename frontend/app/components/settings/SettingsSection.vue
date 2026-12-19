<script setup lang="ts">
/**
 * One section of Settings: its title and one line on what it is for on the left, its controls on
 * the right. Sections are divided by a hairline; below 1024 px the two columns stack.
 */
defineProps<{ id: string, title: string }>()
</script>

<template>
  <section
    :id="id"
    :aria-labelledby="`${id}-title`"
    class="grid scroll-mt-4 gap-x-10 gap-y-3 border-t border-line-subtle py-7 first:border-t-0 first:pt-3 lg:grid-cols-[200px_minmax(0,1fr)]"
  >
    <div>
      <h2
        :id="`${id}-title`"
        class="text-sm font-medium text-fg"
      >
        {{ title }}
      </h2>
      <p class="mt-1 text-sm text-fg-muted">
        <slot name="description" />
      </p>
    </div>
    <div class="min-w-0">
      <slot />
    </div>
  </section>
</template>
