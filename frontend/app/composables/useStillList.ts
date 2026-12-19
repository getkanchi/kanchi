import { ref, shallowRef, watch, type Ref } from 'vue'

/**
 * A live list that keeps still while someone reads it (design rule 21).
 *
 * While `held` is true the rows keep their order: a row still in `source` shows its latest data
 * in place, a row that left `source` keeps its last data, and rows new to `source` wait;
 * `waiting` counts them. When `held` turns false, or on `release()`, the list takes `source` as
 * it is. `fresh` holds the keys a live update added at the top, so they can fade in; a list
 * replaced as a whole (first load, another page or filter) has none.
 *
 * `reset()` marks the next change of `source` as the user's own (a page, sort or filter
 * change): it is taken even while held.
 */
export function useStillList<T>(source: () => T[], key: (row: T) => string, held: Ref<boolean>) {
  const rows = shallowRef<T[]>(source())
  const waiting = ref(0)
  const fresh = shallowRef<Set<string>>(new Set())
  const waitingKeys = new Set<string>()
  let resetPending = false

  function take() {
    const next = source()
    const before = new Set(rows.value.map(key))
    const nextKeys = next.map(key)
    const kept = nextKeys.some(k => before.has(k))
    fresh.value = kept ? new Set(nextKeys.filter(k => !before.has(k))) : new Set()
    rows.value = next
    waitingKeys.clear()
    waiting.value = 0
  }

  function update() {
    if (!held.value || resetPending) {
      resetPending = false
      take()
      return
    }
    const latest = new Map(source().map(row => [key(row), row]))
    rows.value = rows.value.map(row => latest.get(key(row)) ?? row)
    const shown = new Set(rows.value.map(key))
    for (const k of latest.keys()) {
      if (!shown.has(k)) waitingKeys.add(k)
    }
    waiting.value = waitingKeys.size
    fresh.value = new Set()
  }

  watch(source, update)
  watch(held, (isHeld) => {
    if (!isHeld && (waiting.value > 0 || rows.value !== source())) take()
  })

  return {
    rows,
    waiting,
    fresh,
    release: take,
    reset: () => {
      resetPending = true
    },
  }
}
