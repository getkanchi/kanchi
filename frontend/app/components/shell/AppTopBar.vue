<script setup lang="ts">
/**
 * The compact bar below 1024 px: the mark with the environment, the pages (icons, with their
 * names from 640 px), and on the right search and the account, after a connection line when the
 * connection needs a look.
 */
import EnvironmentSwitcher from '~/components/EnvironmentSwitcher.vue'
import UserControls from '~/components/UserControls.vue'
import KIcon from '~/components/icons/KIcon.vue'
import ConnectionStatus from '~/components/shell/ConnectionStatus.vue'
import { isActivePath, navItems } from '~/components/shell/navigation'
import { computed } from 'vue'

const route = useRoute()
const palette = useCommandPalette()
const queuesStore = useQueuesStore()
const stranded = computed(() => queuesStore.stranded.length)
</script>

<template>
  <header class="flex h-12 flex-none items-center gap-1 px-2">
    <EnvironmentSwitcher variant="compact" />
    <nav
      aria-label="Main"
      class="flex items-center gap-0.5"
    >
      <NuxtLink
        v-for="item in navItems"
        :key="item.path"
        :to="item.path"
        class="relative flex h-control-md min-w-control-md items-center justify-center gap-2 rounded-lg px-2 font-medium transition-colors duration-fast md:justify-start"
        :class="isActivePath(route.path, item) ? 'bg-selected text-fg' : 'text-fg-muted hover:bg-hover'"
        :aria-current="isActivePath(route.path, item) ? 'page' : undefined"
        :aria-label="item.path === '/queues' && stranded ? `${item.label}, ${stranded} without a consumer` : item.label"
      >
        <KIcon :name="item.icon" />
        <span class="hidden md:inline">{{ item.label }}</span>
        <span
          v-if="item.path === '/queues' && stranded"
          class="absolute right-0.5 top-0.5 text-2xs font-medium tabular-nums text-danger md:static md:text-sm md:font-normal"
          aria-hidden="true"
          data-testid="queues-count"
        >{{ stranded }}</span>
      </NuxtLink>
    </nav>
    <div class="ml-auto flex min-w-0 items-center gap-0.5">
      <ConnectionStatus
        compact
        class="min-w-0"
      />
      <button
        type="button"
        class="inline-flex size-control-md flex-none items-center justify-center rounded-lg text-fg-muted transition-colors duration-fast hover:bg-hover hover:text-fg"
        aria-label="Search"
        @click="palette.show()"
      >
        <KIcon name="search" />
      </button>
      <UserControls
        with-theme
        side="bottom"
      />
    </div>
  </header>
</template>
