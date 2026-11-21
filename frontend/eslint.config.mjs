// @ts-check
import withNuxt from './.nuxt/eslint.config.mjs'

export default withNuxt(
  {
    ignores: ['app/src/types/**', 'playwright-report/**', 'test-results/**'],
  },
  {
    // Components that export cva variants use a plain <script> block next to
    // <script setup>. ESLint sees both blocks as one module, so import/first
    // flags the second block's imports and its autofix moves code between blocks.
    files: ['**/*.vue'],
    rules: { 'import/first': 'off' },
  },
)
