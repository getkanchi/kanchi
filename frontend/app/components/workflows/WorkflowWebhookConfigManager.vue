<template>
  <Sheet
    :open="open"
    @update:open="(value) => { if (!value) emit('close') }"
  >
    <SheetContent
      side="right"
      class="w-[640px] max-w-[95vw] border-l border-border-subtle bg-background-base p-0"
    >
      <div class="flex h-full flex-col">
        <SheetHeader class="border-b border-border-subtle px-6 py-5 bg-background-surface">
          <SheetTitle>Webhook Endpoints</SheetTitle>
          <SheetDescription>
            Reusable URLs that workflows send events to.
          </SheetDescription>
        </SheetHeader>
        <div class="flex-1 overflow-y-auto px-6 py-6">
          <WorkflowWebhookConfigPanel
            :enable-selection="enableSelection"
            @select="emit('select', $event)"
          />
        </div>
      </div>
    </SheetContent>
  </Sheet>
</template>

<script setup lang="ts">
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '~/components/ui/sheet'
import WorkflowWebhookConfigPanel from '~/components/workflows/WorkflowWebhookConfigPanel.vue'

withDefaults(defineProps<{
  open: boolean
  enableSelection?: boolean
}>(), {
  enableSelection: true,
})

const emit = defineEmits<{
  close: []
  select: [configId: string]
}>()
</script>
