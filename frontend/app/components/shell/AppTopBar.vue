<script setup lang="ts">
/**
 * The compact bar below 1024 px: the mark with the environment, the pages (icons, with their
 * names from 640 px), and on the right the live line, search and the account.
 */
import EnvironmentSwitcher from '~/components/EnvironmentSwitcher.vue'
import UserControls from '~/components/UserControls.vue'
import KIcon from '~/components/icons/KIcon.vue'
import ConnectionStatus from '~/components/shell/ConnectionStatus.vue'
import { isActivePath, navItems } from '~/components/shell/navigation'

const route = useRoute()
const palette = useCommandPalette()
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
        class="flex h-control-md min-w-control-md items-center justify-center gap-2 rounded-lg px-2 font-medium transition-colors duration-fast md:justify-start"
        :class="isActivePath(route.path, item.path) ? 'bg-selected text-fg' : 'text-fg-muted hover:bg-hover'"
        :aria-current="isActivePath(route.path, item.path) ? 'page' : undefined"
        :aria-label="item.label"
      >
        <KIcon :name="item.icon" />
        <span class="hidden md:inline">{{ item.label }}</span>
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
