// @ts-check
import withNuxt from './.nuxt/eslint.config.mjs'

export default withNuxt(
  {
    // .nuxt-local holds the build directories of make local and the mocked browser tests.
    ignores: ['app/src/types/**', '.nuxt-local/**', 'playwright-report/**', 'test-results/**'],
  },
  {
    // About 170 explicit anys, mostly API payloads the hand-written client does not
    // type. Replacing them is the typed-API migration, so they warn for now.
    rules: { '@typescript-eslint/no-explicit-any': 'warn' },
  },
  {
    // Components that export cva variants use a plain <script> block next to
    // <script setup>. ESLint sees both blocks as one module, so import/first
    // flags the second block's imports and its autofix moves code between blocks.
    files: ['**/*.vue'],
    rules: { 'import/first': 'off' },
  },
)
