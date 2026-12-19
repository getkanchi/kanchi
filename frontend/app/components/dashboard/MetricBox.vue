<script setup lang="ts">
/**
 * One metric on the dashboard: its name, its value for the range, and the metric's own chart in
 * miniature (its band, its line, red where the chart below is red). Pressing it shows that metric in the
 * chart below.
 */
import { computed } from 'vue'
import type { UsualRange } from '~/services/apiClient'

const props = defineProps<{
  label: string
  value: string
  /** Red: above the record (overviewRules.boxState). */
  red?: boolean
  /** "↑ from 131". */
  context?: { direction: 'up' | 'down', text: string } | null
  /** A sentence for the tooltip, e.g. what the record was. */
  hint?: string
  pressed: boolean
  /** Per-bucket values and their band, for the small chart. */
  values: Array<number | null>
  band?: Array<UsualRange | null> | null
  /** Buckets drawn red (overviewRules.redBuckets on the counted values); none for Processed. */
  hot?: boolean[]
}>()

defineEmits<{ select: [] }>()

const W = 200
const H = 28

const mini = computed(() => {
  const values = props.values
  const n = values.length
  if (n < 2) return { band: '', line: '', hot: '' }
  const band = props.band ?? null
  const highs = band ? band.map(b => (b ? b.high : 0)) : []
  const max = Math.max(1e-9, ...values.map(v => v ?? 0), ...highs) * 1.08
  const x = (i: number) => ((i / (n - 1)) * W).toFixed(1)
  const y = (v: number) => (H - (v / max) * H).toFixed(1)

  let bandPath = ''
  if (band) {
    // The band where earlier days had a value; a gap where none had.
    let top = ''
    let bottom = ''
    const flush = () => {
      if (top) bandPath += `${top}${bottom}Z`
      top = ''
      bottom = ''
    }
    band.forEach((b, i) => {
      if (!b) return flush()
      top += `${top ? 'L' : 'M'}${x(i)} ${y(b.high)}`
      bottom = `L${x(i)} ${y(b.low)}${bottom}`
    })
    flush()
  }

  // One line through the buckets that have a value: a bucket without runs has no runtime, and
  // leaving a gap there made the line look broken. Fewer than two values draw no line.
  const points = values
    .map((v, i) => (v === null || v === undefined ? null : { i, v }))
    .filter((p): p is { i: number, v: number } => p !== null)
  let line = ''
  let hot = ''
  const above = (i: number) => Boolean(props.hot?.[i])
  if (points.length >= 2) {
    points.forEach((p, k) => {
      line += `${k ? 'L' : 'M'}${x(p.i)} ${y(p.v)}`
      const prev = points[k - 1]
      if (prev && (above(p.i) || above(prev.i))) hot += `M${x(prev.i)} ${y(prev.v)}L${x(p.i)} ${y(p.v)}`
    })
  }
  return { band: bandPath, line, hot }
})
</script>

<template>
  <button
    type="button"
    class="group relative flex min-w-0 flex-col px-3.5 py-3.5 text-left transition-colors duration-fast hover:bg-hover sm:px-[18px]"
    :aria-pressed="pressed"
    :title="hint || undefined"
    @click="$emit('select')"
  >
    <span
      aria-hidden="true"
      class="absolute inset-x-3.5 top-0 h-0.5 origin-center scale-x-0 rounded-b-xs bg-fg transition-transform duration-slow ease-out group-aria-pressed:scale-x-100 sm:inset-x-[18px]"
    />
    <span class="block text-sm text-fg-muted group-aria-pressed:text-fg">{{ label }}</span>
    <strong class="flex flex-wrap items-baseline gap-x-2 font-semibold tabular-nums">
      <span
        class="text-3xl tracking-metric"
        :class="red ? 'text-danger' : 'text-fg'"
      >{{ value }}</span>
      <small
        v-if="context"
        class="text-xs font-normal tracking-normal"
        :class="red ? 'text-danger' : 'text-fg-muted'"
      >
        <span aria-hidden="true">{{ context.direction === 'up' ? '↑' : '↓' }}</span>
        <span class="sr-only">{{ context.direction === 'up' ? 'up' : 'down' }}</span>
        from {{ context.text }}
      </small>
    </strong>
    <svg
      class="mt-2.5 block h-7 w-full overflow-visible"
      :viewBox="`0 0 ${W} ${H}`"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      <path
        v-if="mini.band"
        :d="mini.band"
        fill="var(--bg-band)"
      />
      <path
        :d="mini.line"
        fill="none"
        stroke="var(--fg-subtle)"
        stroke-width="1.25"
        vector-effect="non-scaling-stroke"
        stroke-linejoin="round"
      />
      <path
        v-if="mini.hot"
        :d="mini.hot"
        fill="none"
        stroke="var(--danger)"
        stroke-width="1.5"
        vector-effect="non-scaling-stroke"
        stroke-linejoin="round"
      />
    </svg>
  </button>
</template>
