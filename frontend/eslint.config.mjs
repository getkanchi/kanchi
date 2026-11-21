// @ts-check
import withNuxt from './.nuxt/eslint.config.mjs'

export default withNuxt({
  ignores: ['app/src/types/**', 'playwright-report/**', 'test-results/**'],
})
