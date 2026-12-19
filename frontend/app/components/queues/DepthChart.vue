<script setup lang="ts">
/**
 * Messages waiting in one queue over the depth history Kanchi keeps in memory (one reading
 * per poll, KANCHI_QUEUE_HISTORY_MINUTES). A step line, as the depth holds between readings;
 * a reading Kanchi could not take breaks the line. No usual band: Kanchi keeps no depth for
 * earlier days.
 */
import { computed } from 'vue'
import type { QueueSample } from '~/services/apiClient'
import { niceMax } from '~/utils/overviewRules'
import { formatShortTime } from '~/utils/taskFormat'

const props = defineProps<{ name: string, history: QueueSample[], now: Date }>()

const W = 412
const H = 116
const BOTTOM = 94
const LEFT = 34

const readings = computed(() => props.history
  .map(sample => ({ at: Date.parse(sample.at), depth: sample.depth }))
  .filter(sample => Number.isFinite(sample.at))
  .sort((a, b) => a.at - b.at))

const chart = computed(() => {
  const list = readings.value
  if (list.length < 2) return null
  const start = list[0]!.at
  const end = Math.max(list.at(-1)!.at, start + 1)
  const max = niceMax(Math.max(4, ...list.map(r => r.depth ?? 0)), true)
  const x = (t: number) => LEFT + ((t - start) / (end - start)) * (W - LEFT)
  const y = (v: number) => BOTTOM - (v / max) * (BOTTOM - 6)
  let d = ''
  let open = false
  let last = 0
  for (const r of list) {
    if (r.depth === null || r.depth === undefined) {
      open = false
      continue
    }
    d += open ? `H${x(r.at).toFixed(1)}V${y(r.depth).toFixed(1)}` : `M${x(r.at).toFixed(1)} ${y(r.depth).toFixed(1)}`
    open = true
    last = r.depth
  }
  return {
    d,
    max,
    last,
    y,
    from: formatShortTime(new Date(start).toISOString(), props.now),
    minutes: Math.round((end - start) / 60_000),
  }
})
</script>

<template>
  <div>
    <svg
      v-if="chart"
      :viewBox="`0 0 ${W} ${H}`"
      class="w-full text-2xs"
      role="img"
      :aria-label="`Messages waiting in ${name}, last ${chart.minutes} minutes; now ${chart.last}`"
    >
      <template
        v-for="v in [0, chart.max]"
        :key="v"
      >
        <line
          :x1="LEFT"
          :x2="W"
          :y1="chart.y(v)"
          :y2="chart.y(v)"
          stroke="var(--border-subtle)"
        />
        <text
          x="0"
          :y="chart.y(v) + 4"
          fill="var(--fg-subtle)"
        >{{ v.toLocaleString('en-US') }}</text>
      </template>
      <path
        :d="chart.d"
        fill="none"
        stroke="var(--fg-muted)"
        stroke-width="1.6"
        stroke-linejoin="round"
      />
      <text
        :x="LEFT"
        :y="H"
        fill="var(--fg-subtle)"
      >{{ chart.from }}</text>
      <text
        :x="W"
        :y="H"
        text-anchor="end"
        fill="var(--fg-subtle)"
      >now</text>
    </svg>
    <p
      v-else
      class="text-sm text-fg-subtle"
    >
      Kanchi has read this queue {{ readings.length === 1 ? 'once' : 'not yet' }} since it started; the line shows from the second reading.
    </p>
  </div>
</template>
