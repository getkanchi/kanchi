<script setup lang="ts">
/**
 * Kanchi's mark: a measurement running through the band where it usually is (brand/mark.svg in
 * the design repository, unchanged). One colour, currentColor; the band and the line are cut out
 * of the tile, so it works on any surface.
 */
withDefaults(defineProps<{ size?: number }>(), { size: 20 })

// The mask needs an id that is unique on the page, because the mark appears more than once.
const maskId = `kanchi-mark-${useId()}`
</script>

<template>
  <svg
    :width="size"
    :height="size"
    viewBox="0 0 24 24"
    fill="none"
    aria-hidden="true"
    class="block flex-none"
  >
    <mask
      :id="maskId"
      maskUnits="userSpaceOnUse"
      x="0"
      y="0"
      width="24"
      height="24"
    >
      <rect
        x="1"
        y="1"
        width="22"
        height="22"
        rx="6"
        fill="#fff"
      />
      <path
        d="M1 8h22v8H1z"
        fill="#000"
        fill-opacity=".2"
      />
      <path
        d="M1 12.6c3 0 3.3-1.7 6.3-1.7s3.3 1.9 6.3 1.9 3.3-1.9 6.3-1.9c1.3 0 2.1.3 3.1.8"
        stroke="#000"
        stroke-width="2.2"
      />
    </mask>
    <rect
      width="24"
      height="24"
      fill="currentColor"
      :mask="`url(#${maskId})`"
    />
  </svg>
</template>
