<script setup lang="ts">
/**
 * "Leave without saving?" when a form with unsaved changes is left within the app. Keep editing
 * is the safe answer, so it has the focus (reka's alert dialog focuses its Cancel) and the solid
 * button; Escape keeps editing too. `lost` says what would be lost.
 */
import { AlertDialogCancel } from 'reka-ui'
import {
  AlertDialog,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '~/components/ui/alert-dialog'
import { Button } from '~/components/ui/button'

defineProps<{ open: boolean, lost: string }>()
const emit = defineEmits<{ decide: [leave: boolean] }>()
</script>

<template>
  <AlertDialog
    :open="open"
    @update:open="value => !value && emit('decide', false)"
  >
    <AlertDialogContent class="max-w-md">
      <AlertDialogHeader>
        <AlertDialogTitle>Leave without saving?</AlertDialogTitle>
        <AlertDialogDescription>{{ lost }}</AlertDialogDescription>
      </AlertDialogHeader>
      <AlertDialogFooter class="gap-2">
        <!-- Leave is a plain button: the page closes the dialog by answering. Keep editing and
             Escape close it from inside, which answers "keep". -->
        <Button
          variant="ghost"
          @click="emit('decide', true)"
        >
          Leave
        </Button>
        <AlertDialogCancel as-child>
          <Button variant="primary">
            Keep editing
          </Button>
        </AlertDialogCancel>
      </AlertDialogFooter>
    </AlertDialogContent>
  </AlertDialog>
</template>
