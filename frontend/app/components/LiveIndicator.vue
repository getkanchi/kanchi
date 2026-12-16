<script setup lang="ts">
/**
 * The live indicator: the mark's line in its band, without the tile (brand/live.svg in the
 * design repository, unchanged). Being live is the normal state, so it gets no colour and no
 * pulse; it takes the text colour around it.
 */
</script>

<template>
  <svg
    width="16"
    height="10"
    viewBox="0 0 16 10"
    fill="none"
    aria-hidden="true"
    class="block flex-none"
  >
    <rect
      y="1"
      width="16"
      height="8"
      rx="2"
      fill="currentColor"
      fill-opacity=".14"
    />
    <path
      d="M0 5.6c2 0 2.2-1.4 4.2-1.4s2.2 1.5 4.2 1.5 2.2-1.5 4.2-1.5c1.4 0 2.3.4 3.4.9"
      stroke="currentColor"
      stroke-width="1.5"
    />
  </svg>
</template>
