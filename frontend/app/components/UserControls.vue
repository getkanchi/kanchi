<script setup lang="ts">
/**
 * The account button: who is signed in, the version, reporting an issue and signing out.
 * In the compact bar it also holds the theme switch, which the sidebar shows on its own.
 */
import { computed } from 'vue'
import { ArrowUpRight, LogIn, LogOut } from 'lucide-vue-next'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '~/components/ui/dropdown-menu'
import { Avatar, AvatarFallback, AvatarImage } from '~/components/ui/avatar'
import KIcon from '~/components/icons/KIcon.vue'
import { useTheme } from '~/composables/useTheme'
import { useAuthStore } from '~/stores/auth'
import { storeToRefs } from 'pinia'
import { useAppVersion } from '~/composables/useAppVersion'

withDefaults(defineProps<{ withTheme?: boolean, side?: 'top' | 'bottom' }>(), { withTheme: false, side: 'top' })

const authStore = useAuthStore()
const { authEnabled, isAuthenticated, user } = storeToRefs(authStore)
const { displayVersion, changelogUrl } = useAppVersion()
const { resolvedTheme, toggleTheme } = useTheme()

const currentUserName = computed(() => user.value?.name || user.value?.email || 'Kanchi user')
const currentUserEmail = computed(() => user.value?.email || (authEnabled.value ? 'Signed out' : 'Sign-in is off'))
const avatarSrc = computed(() => user.value?.avatar_url || null)
const avatarFallback = computed(() => {
  const source = user.value?.name || user.value?.email || 'Kanchi'
  const trimmed = source.trim()
  return trimmed ? trimmed.charAt(0).toUpperCase() : 'K'
})

async function handleLogout() {
  await authStore.logout()
  await navigateTo('/login')
}
</script>

<template>
  <DropdownMenu>
    <DropdownMenuTrigger as-child>
      <button
        type="button"
        class="inline-flex size-control-md flex-none items-center justify-center rounded-lg transition-colors duration-fast hover:bg-hover"
        :aria-label="`Account: ${currentUserName}`"
      >
        <Avatar class="size-6 text-xs">
          <AvatarImage
            v-if="avatarSrc"
            :src="avatarSrc"
            :alt="currentUserName"
          />
          <AvatarFallback class="bg-fill text-xs font-medium text-fg-muted">
            {{ avatarFallback }}
          </AvatarFallback>
        </Avatar>
      </button>
    </DropdownMenuTrigger>
    <DropdownMenuContent
      :side="side"
      align="end"
      class="w-64"
    >
      <div class="flex items-center gap-3 px-2.5 py-2">
        <Avatar class="size-8">
          <AvatarImage
            v-if="avatarSrc"
            :src="avatarSrc"
            :alt="currentUserName"
          />
          <AvatarFallback class="bg-fill text-sm font-medium text-fg-muted">
            {{ avatarFallback }}
          </AvatarFallback>
        </Avatar>
        <div class="min-w-0">
          <p class="truncate text-sm font-medium text-fg">
            {{ currentUserName }}
          </p>
          <p class="truncate text-xs text-fg-subtle">
            {{ currentUserEmail }}
          </p>
        </div>
      </div>

      <DropdownMenuSeparator />

      <DropdownMenuItem
        v-if="withTheme"
        @select.prevent="toggleTheme"
      >
        <KIcon :name="resolvedTheme === 'dark' ? 'sun' : 'moon'" />
        Switch to {{ resolvedTheme === 'dark' ? 'light' : 'dark' }} theme
      </DropdownMenuItem>

      <DropdownMenuItem as-child>
        <a
          href="https://github.com/getkanchi/kanchi/issues"
          target="_blank"
          rel="noreferrer"
        >
          <span class="flex-1">Report an issue</span>
          <ArrowUpRight class="text-fg-subtle" />
        </a>
      </DropdownMenuItem>

      <DropdownMenuItem as-child>
        <a
          :href="changelogUrl"
          target="_blank"
          rel="noreferrer"
        >
          <span class="flex-1">What's new in {{ displayVersion }}</span>
          <ArrowUpRight class="text-fg-subtle" />
        </a>
      </DropdownMenuItem>

      <template v-if="authEnabled">
        <DropdownMenuSeparator />
        <DropdownMenuItem
          v-if="isAuthenticated"
          @select="handleLogout"
        >
          <LogOut />
          Sign out
        </DropdownMenuItem>
        <DropdownMenuItem
          v-else
          as-child
        >
          <NuxtLink to="/login">
            <LogIn />
            Sign in
          </NuxtLink>
        </DropdownMenuItem>
      </template>
    </DropdownMenuContent>
  </DropdownMenu>
</template>
