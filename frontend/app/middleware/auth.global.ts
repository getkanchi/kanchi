import { useAuthStore } from '~/stores/auth'

export default defineNuxtRouteMiddleware((to) => {
  const authStore = useAuthStore()

  if (!import.meta.client) {
    return
  }

  if (!authStore.config && authStore.configLoading) {
    return
  }

  if (authStore.authEnabled && !authStore.isAuthenticated && to.path !== '/login') {
    return navigateTo('/login')
  }

  if (authStore.authEnabled && authStore.isAuthenticated && to.path === '/login') {
    return navigateTo('/')
  }
})
