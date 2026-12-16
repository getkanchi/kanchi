import { onScopeDispose, readonly, ref, getCurrentScope } from 'vue'

/**
 * One clock for the whole page. Every relative time ("3m ago") reads the same
 * `now`, which one interval updates while at least one component uses it. The
 * interval stops while the tab is hidden and the clock jumps forward when the
 * tab becomes visible again.
 */
const TICK_MS = 10_000

const now = ref(new Date())
let subscribers = 0
let intervalId: ReturnType<typeof setInterval> | null = null

function tick() {
  now.value = new Date()
}

function start() {
  if (intervalId === null) intervalId = setInterval(tick, TICK_MS)
}

function stop() {
  if (intervalId !== null) {
    clearInterval(intervalId)
    intervalId = null
  }
}

function onVisibilityChange() {
  if (document.hidden) {
    stop()
  } else {
    tick()
    start()
  }
}

function subscribe() {
  subscribers++
  if (subscribers === 1) {
    tick()
    if (typeof document === 'undefined' || !document.hidden) start()
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', onVisibilityChange)
  }
}

function unsubscribe() {
  subscribers = Math.max(0, subscribers - 1)
  if (subscribers === 0) {
    stop()
    if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', onVisibilityChange)
  }
}

/** The shared clock; it ticks every ten seconds while the caller's scope is alive. */
export function useTimeRefresh() {
  if (getCurrentScope()) {
    subscribe()
    onScopeDispose(unsubscribe)
  }
  return { currentTime: readonly(now) }
}

/** For tests: how many scopes use the clock and whether its interval runs. */
export function sharedClockState() {
  return { subscribers, running: intervalId !== null }
}
