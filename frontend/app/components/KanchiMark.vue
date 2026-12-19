<script setup lang="ts">
/**
 * Kanchi's mark: the cube with an eye for its top face (brand/mark.svg in the design repository,
 * the path copied unchanged). One colour, currentColor; the faces are cut out of the shape, so it
 * works on any surface. The drawing is a little taller than wide (0.92 : 1) in its 100 x 100 box.
 */
withDefaults(defineProps<{ size?: number }>(), { size: 20 })
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 100 100"
    aria-hidden="true"
    class="block flex-none"
  >
    <path
      fill="currentColor"
      fill-rule="evenodd"
      d="M30.08 11.5C49.4 0.35 50.6 0.35 69.92 11.5L78.32 16.35C92.85 24.74 93.3 25.52 93.3 42.3L93.3 57.7C93.3 74.48 92.85 75.26 78.32 83.65L69.92 88.5C50.6 99.66 49.4 99.66 30.08 88.5L21.68 83.65C7.15 75.26 6.7 74.48 6.7 57.7L6.7 42.3C6.7 25.52 7.15 24.74 21.68 16.35ZM16.7 30.77L25.02 25.39C47.5 10.85 52.5 10.85 74.98 25.39L83.3 30.77L74.98 36.16C52.5 50.69 47.5 50.69 25.02 36.16ZM40.5 30.77a9.5 9.5 0 1 0 19 0a9.5 9.5 0 1 0 -19 0Z"
    />
  </svg>
</template>
