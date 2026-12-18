import { defineConfig } from 'vitest/config'
import { defineVitestProject } from '@nuxt/test-utils/config'

// Every unit test runs in the Nuxt environment, so composables and Pinia
// stores can use Nuxt auto-imports exactly as the app does.
export default defineConfig({
  test: {
    projects: [
      await defineVitestProject({
        test: {
          name: 'unit',
          include: ['tests/unit/**/*.spec.ts'],
          environment: 'nuxt',
          environmentOptions: {
            nuxt: { domEnvironment: 'happy-dom' },
          },
        },
      }),
    ],
  },
})
