<template>
  <div class="navbar sticky top-0 z-50 bg-background-surface border-b border-border-subtle backdrop-blur-sm bg-opacity-95 relative overflow-hidden">
    <div class="px-6">
      <div class="flex h-14 items-center">
        <div class="flex items-center gap-6">
          <!-- Logo -->
          <!--          <div class="flex items-center"> -->
          <!--            <img src="/logo.svg" alt="Kanchi" class="h-10 w-auto" style="filter: brightness(0) invert(1) opacity(0.95);" /> -->
          <!--          </div> -->

          <!-- Navigation Menu -->
          <NavigationMenu v-if="showNavigationMenu">
            <NavigationMenuList class="flex items-center gap-2">
              <NavigationMenuItem
                v-for="item in navItems"
                :key="item.path"
              >
                <NavigationMenuLink
                  as-child
                  :active="isActive(item.path)"
                >
                  <NuxtLink
                    :to="item.path"
                    class="nav-link"
                    :class="linkClass(item.path)"
                  >
                    {{ item.label }}
                  </NuxtLink>
                </NavigationMenuLink>
              </NavigationMenuItem>

              <div class="h-4 w-px bg-border mx-2" />

              <NavigationMenuItem>
                <!-- Agent Connection Status -->
                <Popover>
                  <PopoverTrigger as-child>
                    <button
                      type="button"
                      class="rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-primary"
                      :aria-label="`Connection: ${systemStatus.label}. ${systemStatus.detail}`"
                      data-testid="connection-status"
                      :data-status="systemStatus.key"
                    >
                      <Badge
                        :variant="statusBadgeVariant[systemStatus.level]"
                        class="cursor-pointer hover:bg-background-hover"
                      >
                        <LiveIndicator
                          v-if="systemStatus.level === 'ok'"
                          class="mr-2"
                        />
                        <StatusDot
                          v-else
                          :status="statusDot[systemStatus.level]"
                          class="mr-2"
                        />
                        {{ systemStatus.label }}
                      </Badge>
                    </button>
                  </PopoverTrigger>
                  <PopoverContent class="w-[420px] bg-background-surface border-border-subtle text-text-primary p-4">
                    <div class="mb-3 space-y-1">
                      <h3 class="font-semibold text-sm text-text-primary">
                        Connection
                      </h3>
                      <p class="text-xs text-text-secondary">
                        {{ systemStatus.detail }}
                      </p>
                    </div>
                    <AgentConnectionDetails ref="connectionDetailsRef" />
                  </PopoverContent>
                </Popover>
              </NavigationMenuItem>
            </NavigationMenuList>
          </NavigationMenu>
          <div
            v-else-if="showAuthPrompt"
            class="text-sm text-text-secondary"
          >
            Please sign in to access navigation.
          </div>
          <div
            v-else-if="isLoginRoute"
            class="text-sm font-medium text-text-secondary"
          >
            Kanchi
          </div>
        </div>
        <UserControls v-if="showUserControls" />
      </div>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed } from 'vue'
import { statusBadgeVariant, statusDot } from '~/composables/useSystemStatus'
import { useRoute } from '#imports'
import {
  NavigationMenu,
  NavigationMenuItem,
  NavigationMenuLink,
  NavigationMenuList,
} from '@/components/ui/navigation-menu'
import { Badge } from '~/components/ui/badge'
import StatusDot from '~/components/StatusDot.vue'
import LiveIndicator from '~/components/LiveIndicator.vue'
import AgentConnectionDetails from '~/components/AgentConnectionDetails.vue'
import { useAuthStore } from '~/stores/auth'
import { storeToRefs } from 'pinia'
import { Popover, PopoverContent, PopoverTrigger } from '~/components/ui/popover'
import UserControls from '~/components/UserControls.vue'

const { status: systemStatus } = useSystemStatus()
const connectionDetailsRef = ref<InstanceType<typeof AgentConnectionDetails> | null>(null)
const route = useRoute()

const authStore = useAuthStore()
const { authEnabled, isAuthenticated } = storeToRefs(authStore)

const isLoginRoute = computed(() => route.path === '/login')
const showNavigationMenu = computed(() => !isLoginRoute.value && (!authEnabled.value || isAuthenticated.value))
const showAuthPrompt = computed(() => !isLoginRoute.value && authEnabled.value && !isAuthenticated.value)
const showUserControls = computed(() => !isLoginRoute.value)
const navItems = [
  { label: 'Dashboard', path: '/' },
  { label: 'Tasks', path: '/tasks' },
  { label: 'Workflows', path: '/workflows' },
]

const isActive = (path: string) => {
  if (path === '/') return route.path === '/'
  return route.path.startsWith(path)
}

const linkClass = (path: string) => {
  const active = isActive(path)
  return active
    ? 'active'
    : 'inactive'
}
</script>

<style>
.nav-link {
  position: relative;
  padding: 0.5rem 1rem;
  font-size: 0.85rem;
  border-radius: 0.5rem;
  transition: color 180ms ease, background-color 180ms ease, border-color 180ms ease;
}

.nav-link::after {
  content: '';
  position: absolute;
  left: 12%;
  right: 12%;
  bottom: -6px;
  height: 2px;
  border-radius: 9999px;
  background: currentColor;
  transform-origin: center;
  transform: scaleX(0);
  transition: transform 200ms ease;
}

.nav-link.active {
  color: var(--text-primary);
  box-shadow: 0 6px 18px rgba(0, 0, 0, 0.08);
}

.nav-link.active::after {
  transform: scaleX(1);
}

.nav-link.inactive {
  color: var(--text-secondary);
}

.nav-link.inactive:hover {
  color: var(--text-primary);
}

.navbar::after {
  content: '';
  position: absolute;
  left: 0;
  right: 0;
  bottom: 0;
  height: 1px;
  background: linear-gradient(90deg, transparent, var(--border-subtle), transparent);
}
</style>
