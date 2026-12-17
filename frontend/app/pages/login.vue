<template>
  <div class="flex min-h-[calc(100dvh-3rem)] items-center justify-center">
    <!-- The page alone, without the sidebar: a column in the middle of the screen. -->
    <div class="w-full max-w-[360px]">
      <KanchiMark
        :size="28"
        class="text-fg"
      />

      <template v-if="authEnabled">
        <h1 class="mt-5 text-xl font-semibold tracking-heading text-fg sm:text-2xl">
          Sign in to Kanchi
        </h1>

        <div class="mt-5 rounded-2xl bg-raised p-5 shadow-raised">
          <form
            v-if="config?.basic_enabled"
            class="space-y-3"
            @submit.prevent="submitBasic"
          >
            <div class="space-y-1.5">
              <Label
                for="username"
                class="text-sm font-normal text-fg"
              >Username</Label>
              <Input
                id="username"
                v-model="username"
                type="text"
                autocomplete="username"
                class="h-control-lg"
                required
              />
            </div>
            <div class="space-y-1.5">
              <Label
                for="password"
                class="text-sm font-normal text-fg"
              >Password</Label>
              <Input
                id="password"
                v-model="password"
                type="password"
                autocomplete="current-password"
                class="h-control-lg"
                required
              />
            </div>
            <Button
              type="submit"
              variant="primary"
              size="lg"
              class="!mt-4 w-full"
              :disabled="submitting || Boolean(oauthInProgress)"
            >
              {{ submitting ? 'Signing in…' : 'Sign in' }}
            </Button>
          </form>

          <div
            v-if="hasOAuthAndBasic"
            class="my-4 flex items-center gap-3 text-xs text-fg-subtle"
          >
            <span class="h-px flex-1 bg-line-subtle" />
            or
            <span class="h-px flex-1 bg-line-subtle" />
          </div>

          <div
            v-if="providerOptions.length"
            class="space-y-2"
          >
            <Button
              v-for="provider in providerOptions"
              :key="provider.id"
              type="button"
              :variant="onlyWayIn ? 'primary' : 'outline'"
              size="lg"
              class="w-full"
              :disabled="Boolean(oauthInProgress) || submitting"
              @click="startOAuth(provider.id)"
            >
              <component :is="provider.icon" />
              Continue with {{ provider.label }}
            </Button>
            <p
              v-if="accounts"
              class="pt-1 text-xs text-fg-muted"
            >
              {{ accounts }}
            </p>
          </div>

          <!-- Signing in happens in the provider's window; nothing spins here, the words say it. -->
          <div
            v-if="oauthInProgress"
            class="mt-4 flex items-center justify-between gap-3 border-t border-line-subtle pt-4"
            role="status"
          >
            <p class="text-sm text-fg-muted">
              Finish signing in with {{ providerMeta[oauthInProgress].label }} in the window that opened.
            </p>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              @click="cancelOAuth"
            >
              Cancel sign-in
            </Button>
          </div>

          <p
            v-if="error"
            role="alert"
            class="mt-4 flex items-start gap-2 border-t border-line-subtle pt-4 text-sm text-fg"
          >
            <span class="mt-0.5"><StatusIcon status="failed" /></span>
            <span class="min-w-0 break-words">{{ error }}</span>
          </p>
        </div>
      </template>

      <template v-else>
        <h1 class="mt-5 text-xl font-semibold tracking-heading text-fg sm:text-2xl">
          Sign-in is off
        </h1>
        <p class="mt-1.5 text-sm text-fg-muted">
          Anyone who can open this Kanchi can use it.
        </p>
        <Button
          as-child
          variant="primary"
          size="lg"
          class="mt-5"
        >
          <NuxtLink to="/">Open the dashboard</NuxtLink>
        </Button>
      </template>
    </div>
  </div>
</template>

<script setup lang="ts">
import type { Component } from 'vue'
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { storeToRefs } from 'pinia'
import { useAuthStore } from '~/stores/auth'
import { useSessionStore } from '~/stores/session'
import { useApiService } from '~/services/apiClient'
import type { AuthProvider, LoginResponse } from '~/services/apiClient'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { Label } from '~/components/ui/label'
import KanchiMark from '~/components/KanchiMark.vue'
import StatusIcon from '~/components/StatusIcon.vue'
import IconBrandGoogle from '~/components/icons/IconBrandGoogle.vue'
import { Github } from 'lucide-vue-next'
import { useBackendUrls } from '~/composables/useBackendUrls'
import { accountWords } from '~/utils/loginRules'

const router = useRouter()
const authStore = useAuthStore()
const sessionStore = useSessionStore()
const apiService = useApiService()
const { apiUrl, frontendUrl } = useBackendUrls()

const { authEnabled, oauthProviders, isAuthenticated, config } = storeToRefs(authStore)

const username = ref('')
const password = ref('')
const submitting = ref(false)
const error = ref<string | null>(null)
const oauthInProgress = ref<AuthProvider | null>(null)
let oauthPopup: Window | null = null
let oauthChannel: BroadcastChannel | null = null
let oauthTimeout: ReturnType<typeof setTimeout> | null = null

function cleanupOAuth() {
  oauthChannel?.close()
  oauthChannel = null
  if (oauthTimeout) clearTimeout(oauthTimeout)
  oauthTimeout = null
  oauthPopup = null
  oauthInProgress.value = null
}

function cancelOAuth() {
  oauthPopup?.close()
  cleanupOAuth()
}

interface ProviderMeta {
  label: string
  icon: Component
}

const providerMeta: Record<AuthProvider, ProviderMeta> = {
  github: {
    label: 'GitHub',
    icon: Github,
  },
  google: {
    label: 'Google',
    icon: IconBrandGoogle,
  },
}

const providerOptions = computed(() => {
  return oauthProviders.value
    .map(provider => provider as AuthProvider)
    .filter(provider => providerMeta[provider])
    .map(provider => ({
      id: provider,
      ...providerMeta[provider],
    }))
    .sort((a, b) => a.label.localeCompare(b.label))
})

const hasOAuthAndBasic = computed(() =>
  Boolean(config.value?.basic_enabled && providerOptions.value.length),
)

// One solid button per view: a provider button is solid only when it is the only way in.
const onlyWayIn = computed(() => !config.value?.basic_enabled && providerOptions.value.length === 1)

const accounts = computed(() => accountWords(
  providerOptions.value.map(provider => provider.label),
  config.value?.allowed_email_patterns ?? [],
))

/** The API's own reason ("Invalid username or password"), not the HTTP client's status line. */
function reason(err: unknown, fallback: string): string {
  const failure = err as { message?: string, response?: { data?: { detail?: unknown } } } | null
  const detail = failure?.response?.data?.detail
  return typeof detail === 'string' ? detail : failure?.message || fallback
}

function isAbsoluteUrl(url: string): boolean {
  return /^[a-z][a-z\d+\-.]*:\/\//i.test(url)
}

function addOrigin(origins: Set<string>, url: string) {
  if (isAbsoluteUrl(url)) {
    origins.add(new URL(url).origin)
  }
}

function resolveAllowedOrigins(): Set<string> {
  const origins = new Set<string>([window.location.origin])
  if (apiUrl) {
    addOrigin(origins, apiUrl)
  }
  addOrigin(origins, frontendUrl('/'))
  return origins
}

async function handleOAuthMessage(event: MessageEvent) {
  if (!event?.data || typeof event.data !== 'object') {
    return
  }

  const allowedOrigins = resolveAllowedOrigins()
  if (!allowedOrigins.has(event.origin)) {
    return
  }

  if (!oauthPopup || event.source !== oauthPopup) {
    return
  }

  await completeOAuth(event.data)
}

async function completeOAuth(data: { type: string, payload?: unknown }) {
  if (!oauthInProgress.value || data?.type !== 'oauth-complete') return

  const { payload } = data

  if (data.type === 'oauth-complete') {
    // Acknowledge before closing the channel so an opener-less callback can close.
    oauthChannel?.postMessage({ type: 'oauth-received' })
    cleanupOAuth()
    if ((payload as any)?.error) {
      error.value = (payload as any).error as string
      return
    }

    try {
      await authStore.handleOAuthLogin(payload as LoginResponse)
      await router.push('/')
    } catch (err) {
      console.error('[Auth] Failed to process OAuth payload:', err)
      error.value = reason(err, 'Sign-in failed.')
    }
  }
}

onMounted(async () => {
  window.addEventListener('message', handleOAuthMessage)

  if (authEnabled.value) {
    await sessionStore.ensureInitialized({ persist: false })
  }
})

onBeforeUnmount(() => {
  window.removeEventListener('message', handleOAuthMessage)
  cancelOAuth()
})

watch(isAuthenticated, (newValue) => {
  if (newValue && authEnabled.value) {
    router.push('/')
  }
})

async function submitBasic() {
  submitting.value = true
  error.value = null

  try {
    await authStore.loginWithBasic(username.value, password.value)
    router.push('/')
  } catch (err) {
    error.value = reason(err, 'Sign-in failed.')
  } finally {
    submitting.value = false
  }
}

async function startOAuth(provider: AuthProvider) {
  oauthPopup?.close()
  cleanupOAuth()
  error.value = null
  oauthInProgress.value = provider
  let popup: Window | null = null

  try {
    // Open during the click's user activation, before any asynchronous requests.
    popup = window.open('about:blank', 'kanchi-oauth', 'noopener=no,width=480,height=640')
    if (!popup) {
      throw new Error('The login popup was blocked. Allow popups and try again.')
    }
    oauthPopup = popup
    oauthTimeout = setTimeout(() => {
      error.value = 'Sign-in did not finish within 5 minutes. Try again.'
      cancelOAuth()
    }, 5 * 60 * 1000)

    await sessionStore.ensureInitialized({ persist: false })
    if (oauthPopup !== popup) return
    const authUrl = await apiService.getOAuthAuthorizationUrl(provider, {
      sessionId: sessionStore.sessionId as string | undefined,
      redirectTo: frontendUrl('/login'),
    })
    if (oauthPopup !== popup) return

    // The signed, unpredictable OAuth state scopes the fallback to this login.
    // BroadcastChannel survives a severed opener when the callback and SPA share an origin.
    if (typeof BroadcastChannel !== 'undefined') {
      oauthChannel = new BroadcastChannel(`kanchi-oauth:${authUrl.state}`)
      oauthChannel.onmessage = event => completeOAuth(event.data)
    }
    popup.location.href = authUrl.authorization_url
  } catch (err) {
    if (popup && oauthPopup !== popup) return
    oauthPopup?.close()
    cleanupOAuth()
    error.value = reason(err, 'Kanchi could not start the sign-in.')
  }
}

watch(authEnabled, (enabled) => {
  if (!enabled) {
    router.push('/')
  }
})
</script>
