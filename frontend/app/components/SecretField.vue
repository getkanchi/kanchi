<template>
  <div class="flex items-center gap-2">
    <code class="flex-1 truncate rounded-md bg-fill px-2 py-1 font-mono text-xs tracking-mono text-fg">
      {{ displayValue }}
    </code>
    <button
      class="flex-shrink-0 rounded-md p-1 text-fg-subtle transition-colors duration-fast hover:bg-hover hover:text-fg"
      :title="isVisible ? 'Hide' : 'Show'"
      @click="toggleVisibility"
    >
      <Eye
        v-if="!isVisible"
        class="h-3.5 w-3.5"
      />
      <EyeOff
        v-else
        class="h-3.5 w-3.5"
      />
    </button>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { Eye, EyeOff } from 'lucide-vue-next'

interface Props {
  value: string
  maskedValue?: string
}

const props = withDefaults(defineProps<Props>(), {
  maskedValue: '***',
})

const isVisible = ref(false)

const displayValue = computed(() => {
  return isVisible.value ? props.value : props.maskedValue
})

const toggleVisibility = () => {
  isVisible.value = !isVisible.value
}
</script>
