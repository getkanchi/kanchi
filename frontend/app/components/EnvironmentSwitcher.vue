<script setup lang="ts">
/**
 * Kanchi's mark with the environment being shown, at the top of the sidebar (or the start of
 * the compact bar). Choosing an environment filters every page to its queues and workers.
 */
import { ref, computed } from 'vue'
import { Check } from 'lucide-vue-next'
import { useEnvironmentStore } from '~/stores/environment'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '~/components/ui/dropdown-menu'
import EnvironmentManagementDialog from '~/components/EnvironmentManagementDialog.vue'
import KanchiMark from '~/components/KanchiMark.vue'

withDefaults(defineProps<{
  /** sidebar: the full-width row; compact: the mark, and the name from 640 px. */
  variant?: 'sidebar' | 'compact'
}>(), { variant: 'sidebar' })

const environmentStore = useEnvironmentStore()
const isManageDialogOpen = ref(false)

const displayName = computed(() => environmentStore.activeEnvironment?.name ?? 'All environments')

async function activateEnvironment(id: string) {
  try {
    await environmentStore.activateEnvironment(id)
  } catch (err) {
    console.error('Failed to activate environment:', err)
  }
}

async function deactivateAll() {
  try {
    await environmentStore.deactivateAll()
  } catch (err) {
    console.error('Failed to deactivate environments:', err)
  }
}
</script>

<template>
  <DropdownMenu>
    <DropdownMenuTrigger as-child>
      <button
        v-if="variant === 'sidebar'"
        type="button"
        class="flex h-control-lg w-full min-w-0 items-center gap-2 rounded-lg px-2 text-fg transition-colors duration-fast hover:bg-hover"
        :aria-label="`Environment: ${displayName}`"
      >
        <KanchiMark />
        <span class="font-semibold">Kanchi</span>
        <span class="ml-auto truncate text-fg-subtle">{{ displayName }}</span>
      </button>
      <button
        v-else
        type="button"
        class="flex h-control-lg min-w-0 items-center gap-2 rounded-lg px-2 text-fg transition-colors duration-fast hover:bg-hover"
        :aria-label="`Environment: ${displayName}`"
      >
        <KanchiMark />
        <span class="hidden max-w-[140px] truncate text-fg-muted sm:block">{{ displayName }}</span>
      </button>
    </DropdownMenuTrigger>

    <DropdownMenuContent
      class="w-72"
      align="start"
    >
      <DropdownMenuLabel>Environment</DropdownMenuLabel>
      <DropdownMenuItem @select="deactivateAll">
        <span class="flex-1">All environments</span>
        <Check
          v-if="!environmentStore.hasActiveEnvironment"
          class="text-fg"
        />
      </DropdownMenuItem>

      <DropdownMenuItem
        v-for="env in environmentStore.environments"
        :key="env.id"
        class="h-auto min-h-control-lg items-start py-2"
        @select="activateEnvironment(env.id)"
      >
        <div class="flex min-w-0 flex-1 flex-col gap-0.5">
          <span class="flex items-center gap-2">
            <span class="truncate font-medium text-fg">{{ env.name }}</span>
            <span
              v-if="env.is_default"
              class="text-xs text-fg-subtle"
            >Default</span>
          </span>
          <span
            v-if="env.description"
            class="text-xs text-fg-muted"
          >{{ env.description }}</span>
          <span
            v-if="env.queue_patterns.length > 0"
            class="truncate text-xs text-fg-subtle"
          >Queues {{ env.queue_patterns.join(', ') }}</span>
          <span
            v-if="env.worker_patterns.length > 0"
            class="truncate text-xs text-fg-subtle"
          >Workers {{ env.worker_patterns.join(', ') }}</span>
        </div>
        <Check
          v-if="environmentStore.activeEnvironment?.id === env.id"
          class="mt-0.5 text-fg"
        />
      </DropdownMenuItem>

      <DropdownMenuSeparator />
      <DropdownMenuItem @select="isManageDialogOpen = true">
        Manage environments…
      </DropdownMenuItem>
    </DropdownMenuContent>
  </DropdownMenu>

  <EnvironmentManagementDialog v-model:open="isManageDialogOpen" />
</template>
