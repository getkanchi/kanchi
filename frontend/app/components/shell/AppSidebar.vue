<script setup lang="ts">
/**
 * The sidebar from 1024 px: the mark with the environment, search (the command palette),
 * the pages, and at the bottom the theme and the account, with a connection line beside them
 * only when the connection needs a look. 228 px wide, on the sunken background beside the
 * page's panel.
 */
import EnvironmentSwitcher from '~/components/EnvironmentSwitcher.vue'
import UserControls from '~/components/UserControls.vue'
import KIcon from '~/components/icons/KIcon.vue'
import ConnectionStatus from '~/components/shell/ConnectionStatus.vue'
import { isActivePath, navItems, paletteShortcut } from '~/components/shell/navigation'
import { computed } from 'vue'
import { useTheme } from '~/composables/useTheme'

const route = useRoute()
const palette = useCommandPalette()
const { resolvedTheme, toggleTheme } = useTheme()
const shortcut = paletteShortcut()
const queuesStore = useQueuesStore()
/** Queues with messages waiting and no online consumer: the only count the sidebar shows. */
const stranded = computed(() => queuesStore.stranded.length)
</script>

<template>
  <nav
    aria-label="Main"
    class="flex min-h-0 min-w-0 flex-col pb-2.5 pl-2.5 pr-2 pt-3"
  >
    <EnvironmentSwitcher variant="sidebar" />

    <button
      type="button"
      class="mb-3.5 mt-2 flex h-control-md items-center gap-2 rounded-lg bg-fill px-2 text-fg-subtle transition-colors duration-fast hover:text-fg-muted"
      aria-label="Search"
      aria-keyshortcuts="Meta+K Control+K"
      @click="palette.show()"
    >
      <KIcon name="search" />
      <span>Search</span>
      <kbd class="ml-auto font-sans text-2xs font-medium text-fg-subtle">{{ shortcut }}</kbd>
    </button>

    <NuxtLink
      v-for="item in navItems"
      :key="item.path"
      :to="item.path"
      class="mb-px flex h-control-md w-full items-center gap-2 rounded-lg px-2 font-medium transition-colors duration-fast"
      :class="isActivePath(route.path, item) ? 'bg-selected text-fg' : 'text-fg-muted hover:bg-hover'"
      :aria-current="isActivePath(route.path, item) ? 'page' : undefined"
    >
      <KIcon :name="item.icon" />
      {{ item.label }}
      <span
        v-if="item.path === '/queues' && stranded"
        class="ml-auto text-sm tabular-nums text-danger"
        :title="`${stranded} ${stranded === 1 ? 'queue has' : 'queues have'} messages waiting and no consumer`"
        data-testid="queues-count"
      >{{ stranded }}<span class="sr-only"> without a consumer</span></span>
    </NuxtLink>

    <div class="mt-auto flex items-center gap-0.5 pt-2">
      <ConnectionStatus class="min-w-0" />
      <button
        type="button"
        class="ml-auto inline-flex size-control-md flex-none items-center justify-center rounded-lg text-fg-muted transition-colors duration-fast hover:bg-hover hover:text-fg"
        :aria-label="`Switch to ${resolvedTheme === 'dark' ? 'light' : 'dark'} theme`"
        @click="toggleTheme"
      >
        <KIcon :name="resolvedTheme === 'dark' ? 'sun' : 'moon'" />
      </button>
      <UserControls />
    </div>
  </nav>
</template>
