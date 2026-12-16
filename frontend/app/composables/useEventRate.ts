import { onScopeDispose, ref } from 'vue'

const WINDOW_SECONDS = 10

/**
 * Task events this browser received over the live connection in the last 10 seconds, per
 * second. It counts what arrived, nothing estimated: a quiet installation reads 0. Shown in the
 * shell's live line ("Live, 12 events/s").
 */
export function useEventRate() {
  const ws = useWebSocketStore()
  // One bucket per second, newest last.
  const buckets: number[] = Array.from({ length: WINDOW_SECONDS }, () => 0)
  const perSecond = ref(0)

  const stop = ws.onTaskEvents((events) => {
    buckets[buckets.length - 1]! += events.length
  })
  const timer = setInterval(() => {
    perSecond.value = buckets.reduce((a, b) => a + b, 0) / WINDOW_SECONDS
    buckets.shift()
    buckets.push(0)
  }, 1000)

  onScopeDispose(() => {
    stop()
    clearInterval(timer)
  })

  return { perSecond }
}

/**
 * "12 events/s", "<1 event/s", "1.5k events/s", or "quiet" when nothing arrived in the window.
 * Short, because the sidebar's live line has about 100 px beside the theme and account buttons.
 */
export function formatEventRate(perSecond: number): string {
  if (perSecond <= 0) return 'quiet'
  if (perSecond < 1) return '<1 event/s'
  const n = Math.round(perSecond)
  if (n >= 1000) return `${n < 9950 ? (n / 1000).toFixed(1).replace(/\.0$/, '') : Math.round(n / 1000)}k events/s`
  return `${n} ${n === 1 ? 'event' : 'events'}/s`
}
