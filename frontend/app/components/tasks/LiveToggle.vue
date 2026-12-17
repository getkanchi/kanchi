<script setup lang="ts">
/**
 * Pause and Resume for the task list, in its title bar as the design has it. The list follows
 * events only while the socket is really open; while it reconnects the button says so.
 */
import { computed } from 'vue'
import { Pause, Play } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'

const props = defineProps<{ isLiveMode: boolean }>()
const emit = defineEmits<{ toggle: [] }>()
const wsStore = useWebSocketStore()

/** live: following events; interrupted: wants to follow but the socket is down; off: paused by the user. */
const state = computed(() => {
  if (!props.isLiveMode) return 'off'
  return wsStore.isConnected ? 'live' : 'interrupted'
})
const title = computed(() => ({
  live: 'The list follows new events. Pause it to read without new rows coming in.',
  interrupted: 'The live connection is down; reconnecting. Rows may be out of date. Click to pause the list.',
  off: 'The list is paused. Resume to follow new events from the newest page.',
})[state.value])
</script>

<template>
  <Button
    variant="ghost"
    data-testid="live-toggle"
    :data-state="state"
    :title="title"
    :class="state === 'interrupted' ? 'text-fg' : ''"
    @click="emit('toggle')"
  >
    <template v-if="state === 'live'">
      <Pause />
      Pause
    </template>
    <template v-else-if="state === 'interrupted'">
      Live paused: reconnecting
    </template>
    <template v-else>
      <Play />
      Resume
    </template>
  </Button>
</template>
