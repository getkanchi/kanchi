<script setup lang="ts">
/**
 * The chosen metric over the range. Bars for counts (Processed stacks the failed runs on the
 * succeeded ones), a line for runtime p95. Behind it the band: where the metric was at this time
 * of day on the earlier days Kanchi has (design rule 19). What is red is judged on the judged
 * range, whatever range this shows (overviewRules.JUDGED_RANGE): failures are red from when the
 * failure the headline names began, with a dotted line and its time there, and grey before it
 * (overviewRules.sinceBuckets); the runtime line where the judged runtime is red
 * (overviewRules.judgedBuckets), which the page passes in.
 */
import { computed, ref, useTemplateRef } from 'vue'
import { useElementSize } from '@vueuse/core'
import type { DashboardOverview, UsualRange } from '~/services/apiClient'
import { bucketIndex, formatCount, formatSeconds, niceMax, rangeWords, sinceBuckets, type MetricKey } from '~/utils/overviewRules'
import { formatDay } from '~/utils/taskFormat'

const props = defineProps<{
  overview: DashboardOverview
  metric: MetricKey
  /** When the failure the headline names began (the headline's "since"); failures are red from there. */
  since?: string | null
  /** The runtime buckets that are red, judged on the judged range. */
  runtimeRed: boolean[]
}>()

const box = useTemplateRef<HTMLElement>('box')
const { width } = useElementSize(box)
const hover = ref<number | null>(null)

const GX = 46
const HEIGHT = 206
const BASE = HEIGHT - 22

const pad = (n: number) => String(n).padStart(2, '0')
const WEEKDAYS = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat']

function bucketStart(i: number): Date {
  return new Date(new Date(props.overview.start).getTime() + i * props.overview.bucket_minutes * 60_000)
}
/**
 * Day buckets (30 days): the local date the backend counted, midnight to midnight. Not
 * start + i days, since a day with a clock change is 23 or 25 hours long.
 */
function bucketDay(i: number): Date | null {
  const day = props.overview.bucket_dates?.[i]
  if (!day) return null
  const [y, m, d] = day.split('-').map(Number)
  return new Date(y!, m! - 1, d!)
}
function clock(t: Date) {
  return `${pad(t.getHours())}:${pad(t.getMinutes())}`
}
function bucketLabel(i: number) {
  const date = bucketDay(i)
  if (date) return `${WEEKDAYS[date.getDay()]} ${formatDay(date)}`
  const start = bucketStart(i)
  const end = bucketStart(i + 1)
  const day = props.overview.range === '7d' || start.toDateString() !== new Date().toDateString()
    ? `${WEEKDAYS[start.getDay()]} `
    : ''
  return `${day}${clock(start)}–${clock(end)}`
}

const series = computed(() => {
  const o = props.overview
  if (props.metric === 'failed') return { values: o.failed.values, band: o.failed.band ?? null, days: o.failed.history_days }
  if (props.metric === 'processed') {
    return {
      values: o.succeeded.map((ok, i) => ok + (o.failed.values[i] ?? 0)),
      band: o.processed.band ?? null,
      days: o.processed.history_days,
    }
  }
  return { values: o.runtime_p95.values, band: o.runtime_p95.band ?? null, days: o.runtime_p95.history_days }
})

const isTime = computed(() => props.metric === 'runtime')
const fmt = (v: number | null | undefined) => (isTime.value ? formatSeconds(v) : formatCount(v))

const geometry = computed(() => {
  const W = Math.max(240, width.value)
  const values = series.value.values
  const band = series.value.band
  const n = values.length
  const highs = band ? band.map(b => b?.high ?? 0) : []
  const max = niceMax(Math.max(...values.map(v => v ?? 0), ...highs, isTime.value ? 0.1 : 4), !isTime.value)
  const y = (v: number) => BASE - (v / max) * (BASE - 4)
  const step = (W - GX) / n
  const barWidth = Math.max(2, step - Math.min(4, step * 0.3))
  const X = (i: number) => GX + i * step
  const mid = (i: number) => X(i) + step / 2
  return { W, n, max, y, step, barWidth, X, mid }
})

const grid = computed(() => {
  const { max, y } = geometry.value
  return [0, 0.5, 1].map(f => ({ y: y(max * f), label: isTime.value ? formatSeconds(max * f) : (max * f >= 10_000 ? `${max * f / 1000}k` : formatCount(max * f)) }))
})

/**
 * The band as one shape per stretch of buckets that had earlier values. Under bars it steps
 * with the buckets, since each bar is compared with its own bucket; under the runtime line it
 * runs through the buckets' middles and out to the edges.
 */
const bandPath = computed(() => {
  const band = series.value.band
  if (!band) return ''
  const { y, mid, X, step, n, W } = geometry.value
  let d = ''
  let i = 0
  while (i < n) {
    if (!band[i]) {
      i++
      continue
    }
    const from = i
    while (i < n && band[i]) i++
    const to = i - 1
    const points: Array<[number, UsualRange]> = []
    if (!isTime.value || from === to) {
      for (let k = from; k <= to; k++) points.push([X(k), band[k]!], [X(k) + step, band[k]!])
    } else {
      if (from === 0) points.push([GX, band[0]!])
      for (let k = from; k <= to; k++) points.push([mid(k), band[k]!])
      if (to === n - 1) points.push([W, band[n - 1]!])
    }
    const top = points.map(([x, b]) => `${x.toFixed(1)} ${y(b.high).toFixed(1)}`)
    const bottom = points.map(([x, b]) => `${x.toFixed(1)} ${y(b.low).toFixed(1)}`).reverse()
    d += `M${top.join('L')}L${bottom.join('L')}Z`
  }
  return d
})

interface Bar { x: number, w: number, y: number, h: number, fill: string, i: number, cap?: boolean }

/** Red buckets: the bars and the line use them, and so does the tooltip. */
const failedRed = computed(() => sinceBuckets(props.overview, props.since))
const runtimeRed = computed(() => props.runtimeRed)

const bars = computed<Bar[]>(() => {
  if (isTime.value) return []
  const { y, X, step, barWidth, max } = geometry.value
  const o = props.overview
  const result: Bar[] = []
  for (let i = 0; i < o.succeeded.length; i++) {
    const x = X(i) + (step - barWidth) / 2
    const failed = o.failed.values[i] ?? 0
    const ok = props.metric === 'processed' ? o.succeeded[i] ?? 0 : 0
    const okHeight = ok ? (ok / max) * (BASE - 4) : 0
    const failedHeight = failed ? Math.max(props.metric === 'processed' ? 3 : 2, (failed / max) * (BASE - 4)) : 0
    const red = failedRed.value[i]
    if (okHeight) result.push({ x, w: barWidth, y: BASE - okHeight, h: okHeight, fill: hover.value === i ? 'var(--mark-hover)' : 'var(--mark)', i })
    if (failedHeight) {
      // On Processed a red failed part is solid; on Failed the bar is lighter with a solid top.
      const solid = props.metric === 'processed' || hover.value === i
      const fill = red ? (solid ? 'var(--danger)' : 'var(--danger-mark)') : (hover.value === i ? 'var(--mark-hover)' : 'var(--mark)')
      result.push({ x, w: barWidth, y: y(ok) - failedHeight - (okHeight ? 1.5 : 0), h: failedHeight, fill, i, cap: red && props.metric === 'failed' && failedHeight > 3 })
    }
  }
  return result
})

const line = computed(() => {
  if (!isTime.value) return { d: '', hot: '', points: [] as Array<[number, number] | null> }
  const { y, mid } = geometry.value
  const values = series.value.values
  const points = values.map((v, i) => (v === null || v === undefined ? null : [mid(i), y(v)] as [number, number]))
  // One line through the buckets that have a value (a bucket without runs has no p95); fewer
  // than two values draw no line.
  const valued = points.map((p, i) => (p ? { p, i } : null)).filter((x): x is { p: [number, number], i: number } => x !== null)
  let d = ''
  let hot = ''
  const above = (i: number) => Boolean(runtimeRed.value[i])
  if (valued.length >= 2) {
    valued.forEach(({ p, i }, k) => {
      d += `${k ? 'L' : 'M'}${p[0].toFixed(1)} ${p[1].toFixed(1)}`
      const prev = valued[k - 1]
      if (prev && (above(i) || above(prev.i))) hot += `M${prev.p[0].toFixed(1)} ${prev.p[1].toFixed(1)}L${p[0].toFixed(1)} ${p[1].toFixed(1)}`
    })
  }
  return { d, hot, points }
})

/**
 * Where the failure the headline names began, as the design marks it: a dotted line at that
 * bucket and its time above the chart (its date when it is not today), on the charts of counts.
 * Left out on the first bucket, where the line would sit on the axis.
 */
const sinceMark = computed(() => {
  if (isTime.value || !props.since || Number.isNaN(Date.parse(props.since))) return null
  const at = new Date(props.since)
  const i = bucketIndex(props.overview, props.since)
  const { X } = geometry.value
  if (i < 1) return null
  return { x: X(i) - 1, text: at.toDateString() === new Date().toDateString() ? clock(at) : formatDay(at) }
})

/**
 * Labels at round clock times: every 10 minutes over an hour, every hour over 6 hours, every
 * 4 hours over 24 hours, every midnight over 7 days. Buckets follow the local clock, so these
 * fall on bucket starts. Over 30 days, every Monday's date.
 */
const xLabels = computed(() => {
  const { n, X } = geometry.value
  const labels: Array<{ x: number, text: string }> = []
  if (props.overview.bucket_dates) {
    for (let i = 1; i < n; i++) {
      const day = bucketDay(i)
      if (day?.getDay() === 1 && X(i) > GX + 14) labels.push({ x: X(i), text: formatDay(day) })
    }
    return labels
  }
  const minutes = { '1h': 10, '6h': 60, '24h': 240, '7d': 1440, '30d': 1440 }[props.overview.range]
  const every = minutes * (width.value < 560 ? 2 : 1)
  for (let i = 1; i < n; i++) {
    const t = bucketStart(i)
    const ofDay = t.getHours() * 60 + t.getMinutes()
    if (ofDay % every !== 0 || X(i) <= GX + 14) continue
    labels.push({ x: X(i), text: props.overview.range === '7d' ? WEEKDAYS[t.getDay()]! : clock(t) })
  }
  return labels
})

function onMove(event: PointerEvent) {
  const svg = event.currentTarget as SVGSVGElement
  const rect = svg.getBoundingClientRect()
  const { step, n } = geometry.value
  const x = event.clientX - rect.left
  const i = Math.floor((x - GX) / step)
  hover.value = i >= 0 && i < n ? i : null
}

const tip = computed(() => {
  const i = hover.value
  if (i === null) return null
  const o = props.overview
  // A bucket without runs has nothing to say.
  if (isTime.value ? o.runtime_p95.values[i] === null || o.runtime_p95.values[i] === undefined : !(o.succeeded[i] ?? 0) && !(o.failed.values[i] ?? 0)) return null
  const band = series.value.band?.[i] ?? null
  const rows: Array<{ label: string, value: string, red?: boolean }> = []
  if (isTime.value) {
    rows.push({ label: 'p95', value: formatSeconds(o.runtime_p95.values[i]), red: runtimeRed.value[i] })
  } else {
    rows.push({ label: 'Succeeded', value: formatCount(o.succeeded[i]) })
    rows.push({ label: 'Failed', value: formatCount(o.failed.values[i]), red: failedRed.value[i] })
  }
  if (band) rows.push({ label: 'Usually', value: band.low === band.high ? fmt(band.low) : `${fmt(band.low)}–${fmt(band.high)}` })
  const { mid } = geometry.value
  const x = mid(i)
  return { title: bucketLabel(i), rows, left: x + 12, flip: x + 200 > geometry.value.W }
})

const metricWords = computed(() => ({ failed: 'Failed tasks', processed: 'Processed tasks', runtime: 'Runtime p95' })[props.metric])
const ariaLabel = computed(() => {
  const total = props.metric === 'failed'
    ? props.overview.failed.total
    : props.metric === 'processed' ? props.overview.processed.total : props.overview.runtime_p95.total
  return `${metricWords.value} over the last ${rangeWords(props.overview.range)}: ${fmt(total)}${isTime.value ? ' for the whole range' : ' in all'}.`
})
</script>

<template>
  <div
    ref="box"
    class="relative"
  >
    <svg
      v-if="width > 0"
      :viewBox="`0 0 ${geometry.W} ${HEIGHT}`"
      :width="geometry.W"
      :height="HEIGHT"
      class="block overflow-visible text-xs"
      role="img"
      :aria-label="ariaLabel"
      @pointermove="onMove"
      @pointerleave="hover = null"
    >
      <g
        v-for="tick in grid"
        :key="tick.y"
      >
        <line
          :x1="GX"
          :x2="geometry.W"
          :y1="tick.y"
          :y2="tick.y"
          stroke="var(--border-subtle)"
        />
        <text
          x="0"
          :y="tick.y + 4"
          fill="var(--fg-subtle)"
          class="tabular-nums"
        >{{ tick.label }}</text>
      </g>
      <path
        v-if="bandPath"
        :d="bandPath"
        fill="var(--bg-band)"
        data-testid="overview-band"
      />
      <template
        v-for="(bar, k) in bars"
        :key="k"
      >
        <rect
          :x="bar.x"
          :y="bar.y"
          :width="bar.w"
          :height="bar.h"
          rx="1.5"
          :fill="bar.fill"
          :data-red="bar.fill.startsWith('var(--danger') ? '' : undefined"
        />
        <rect
          v-if="bar.cap"
          :x="bar.x"
          :y="bar.y"
          :width="bar.w"
          height="2"
          rx="1"
          fill="var(--danger)"
        />
      </template>
      <g
        v-if="sinceMark"
        data-testid="overview-since"
      >
        <line
          :x1="sinceMark.x"
          :x2="sinceMark.x"
          y1="-14"
          :y2="BASE"
          stroke="var(--fg-subtle)"
          stroke-dasharray="2 3"
        />
        <text
          :x="sinceMark.x - 6"
          y="-6"
          text-anchor="end"
          fill="var(--fg-muted)"
        >{{ sinceMark.text }}</text>
      </g>
      <template v-if="isTime">
        <path
          :d="line.d"
          fill="none"
          stroke="var(--fg-muted)"
          stroke-width="1.6"
          stroke-linejoin="round"
        />
        <path
          v-if="line.hot"
          :d="line.hot"
          fill="none"
          stroke="var(--danger)"
          stroke-width="2"
          stroke-linejoin="round"
        />
        <template v-if="hover !== null && line.points[hover]">
          <line
            :x1="line.points[hover]![0]"
            :x2="line.points[hover]![0]"
            y1="0"
            :y2="BASE"
            stroke="var(--border-default)"
          />
          <circle
            :cx="line.points[hover]![0]"
            :cy="line.points[hover]![1]"
            r="4"
            fill="var(--fg-default)"
            stroke="var(--bg-raised)"
            stroke-width="2"
          />
        </template>
      </template>
      <text
        v-for="label in xLabels"
        :key="label.x"
        :x="label.x"
        :y="HEIGHT"
        text-anchor="middle"
        fill="var(--fg-subtle)"
      >{{ label.text }}</text>
    </svg>
    <div
      v-if="tip"
      class="pointer-events-none absolute top-0 z-float whitespace-nowrap rounded-xl bg-overlay px-3 py-2 text-sm shadow-overlay"
      :style="tip.flip ? { right: `${geometry.W - tip.left + 24}px` } : { left: `${tip.left}px` }"
    >
      <div class="text-fg-subtle">
        {{ tip.title }}
      </div>
      <div
        v-for="row in tip.rows"
        :key="row.label"
        class="flex justify-between gap-[18px]"
      >
        <span class="text-fg-muted">{{ row.label }}</span>
        <b
          class="font-medium tabular-nums"
          :class="row.red ? 'text-danger' : 'text-fg'"
        >{{ row.value }}</b>
      </div>
    </div>
  </div>
</template>
