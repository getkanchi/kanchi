<template>
  <Alert
    v-if="isVisible"
    variant="warning"
    :size="dense ? 'sm' : 'default'"
    class="mt-2"
  >
    <template #title>
      {{ titleText }}
    </template>
    <div class="space-y-1">
      <p
        v-for="message in messages"
        :key="message"
      >
        {{ message }}
      </p>
      <p
        v-if="hasTruncated"
        class="text-[11px] text-orange-200/80"
      >
        Celery cut part of the payload before emitting this event, so Kanchi never received the omitted values.
      </p>
      <p
        v-if="hasUnreadable"
        class="text-[11px] text-orange-200/80"
      >
        Celery reported some values as text Kanchi cannot turn back into values (an object, a set, a custom repr). That text is shown where the value would be.
      </p>
    </div>
  </Alert>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Alert } from '~/components/alert'
import { collectTruncationMessages, containsPlaceholderReason, containsTruncatedValue } from '~/utils/payload'

interface Props {
  value: unknown
  /** What the value is ("Arguments"); the title says what happened to it. */
  subject?: string
  title?: string
  dense?: boolean
}

const props = withDefaults(defineProps<Props>(), {
  dense: false,
  subject: 'Payload',
  title: undefined,
})

const isVisible = computed(() => containsTruncatedValue(props.value))
const messages = computed(() => collectTruncationMessages(props.value))
const hasTruncated = computed(() => containsPlaceholderReason(props.value, 'truncated'))
const hasUnreadable = computed(() => containsPlaceholderReason(props.value, 'unreadable'))
const titleText = computed(() => {
  if (props.title) return props.title
  if (hasTruncated.value) return `${props.subject} truncated before reaching Kanchi`
  return `${props.subject}: some values could not be read`
})
</script>
