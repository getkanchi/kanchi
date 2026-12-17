<template>
  <Sheet
    :open="open"
    @update:open="onOpenChange"
  >
    <SheetContent
      side="right"
      class="w-[560px] max-w-[95vw] bg-surface p-0"
    >
      <div class="flex h-full flex-col">
        <SheetHeader class="border-b border-line-subtle px-5 py-4">
          <div class="flex items-start justify-between gap-3">
            <div class="space-y-1">
              <SheetTitle>Slack webhooks</SheetTitle>
              <SheetDescription>
                {{ enableSelection ? 'Use picks one for this action. Changes here apply to every workflow that posts through it.' : 'Changes here apply to every workflow that posts through it.' }}
              </SheetDescription>
            </div>
            <SheetClose as-child>
              <Button
                variant="ghost"
                size="icon"
              >
                <X />
                <span class="sr-only">Close</span>
              </Button>
            </SheetClose>
          </div>
        </SheetHeader>

        <div class="flex-1 overflow-y-auto px-5 py-5">
          <WorkflowSlackConfigPanel
            :active="open"
            :enable-selection="enableSelection"
            @select="handleSelect"
            @request-close="emit('close')"
          />
        </div>
      </div>
    </SheetContent>
  </Sheet>
</template>

<script setup lang="ts">
import { Sheet, SheetClose, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '~/components/ui/sheet'
import { Button } from '~/components/ui/button'
import { X } from 'lucide-vue-next'
import WorkflowSlackConfigPanel from '~/components/workflows/WorkflowSlackConfigPanel.vue'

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

function onOpenChange(value: boolean) {
  if (!value) {
    emit('close')
  }
}

function handleSelect(configId: string) {
  emit('select', configId)
}
</script>
