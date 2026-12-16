<template>
  <component
    :is="interactive ? 'button' : 'span'"
    v-bind="interactive ? { type: 'button', onClick: toggleTheme } : {}"
    class="inline-flex size-control-sm flex-none items-center justify-center rounded-lg bg-fill text-fg-muted transition-colors duration-fast hover:bg-fill-hover hover:text-fg"
    :aria-label="interactive ? `Switch to ${nextThemeLabel} theme` : undefined"
    :role="interactive ? undefined : 'presentation'"
  >
    <KIcon :name="resolvedTheme === 'dark' ? 'moon' : 'sun'" />
  </component>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { useTheme } from '~/composables/useTheme'
import KIcon from '~/components/icons/KIcon.vue'

withDefaults(defineProps<{
  interactive?: boolean
}>(), {
  interactive: true,
})

const { theme, resolvedTheme, toggleTheme } = useTheme()

const nextThemeLabel = computed(() => {
  switch (theme.value) {
    case 'dark':
      return 'light'
    case 'light':
      return 'dark'
    case 'system':
      return 'dark'
    default:
      return 'dark'
  }
})
</script>
