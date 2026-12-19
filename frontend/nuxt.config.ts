// https://nuxt.com/docs/api/configuration/nuxt-config
function normalizeBaseURL(value: string | undefined): string {
  const base = value?.trim() || '/'
  const withLeadingSlash = base.startsWith('/') ? base : `/${base}`
  return withLeadingSlash.endsWith('/') ? withLeadingSlash : `${withLeadingSlash}/`
}

const baseURL = normalizeBaseURL(process.env.NUXT_APP_BASE_URL)

export default defineNuxtConfig({
  modules: [
    '@nuxt/eslint',
    '@nuxtjs/tailwindcss',
    '@pinia/nuxt',
  ],
  ssr: false,
  // Only .vue files are components. The index.ts barrels next to the shadcn
  // components would otherwise register a second component under the same name.
  components: [{ path: '~/components', extensions: ['.vue'] }],
  // Off: the floating button sat over the sidebar's foot in every dev and sandbox run.
  devtools: { enabled: false },
  app: {
    baseURL,
    head: {
      title: 'Kanchi',
      // The mark, drawn in the text colour of the system theme (public/favicon.svg).
      link: [{ rel: 'icon', type: 'image/svg+xml', href: `${baseURL}favicon.svg` }],
      script: process.env.KANCHI_LOCAL_BACKEND_URL
        ? [{
            innerHTML: `window.__KANCHI_BACKEND_URLS__=${JSON.stringify({
              wsUrl: `${process.env.KANCHI_LOCAL_BACKEND_URL}/ws`,
            })};`,
          }]
        : [],
    },
  },
  runtimeConfig: {
    public: {
      kanchiVersion: process.env.NUXT_PUBLIC_KANCHI_VERSION || 'dev',
    },
  },
  buildDir: process.env.KANCHI_LOCAL_BUILD_DIR || '.nuxt',
  compatibilityDate: '2025-07-15',
  // The local sandbox keeps UI, API and OAuth callbacks on one origin.
  // Its WebSocket connects directly to FastAPI because Nitro devProxy handles HTTP.
  nitro: {
    devProxy: process.env.KANCHI_LOCAL_BACKEND_URL
      ? {
          '/api': { target: `${process.env.KANCHI_LOCAL_BACKEND_URL}/api`, changeOrigin: true },
        }
      : {},
  },
  vite: {
    server: {
      fs: {
        strict: false,
      },
    },
    optimizeDeps: {
      include: ['@vue/devtools-core', '@vue/devtools-kit'],
    },
  },
  eslint: {
    config: {
      // Matches the existing code: single quotes, no semicolons.
      stylistic: { quotes: 'single', semi: false, braceStyle: '1tbs', arrowParens: false, commaDangle: 'always-multiline' },
    },
  },
})
