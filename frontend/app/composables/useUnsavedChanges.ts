import { onBeforeUnmount, onMounted, ref } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'

/**
 * Asks before a page with unsaved changes is left. `dirty` says whether the form differs from
 * what was last saved; nothing is asked when it does not.
 *
 * - Leaving within the app (a link, Back, Cancel): the navigation waits while `asking` is true,
 *   and `decide(true)` lets it go on, `decide(false)` keeps the page.
 * - Closing or reloading the tab: the browser's own `beforeunload` prompt, whose words a page
 *   cannot set.
 *
 * Call `allowLeave()` once a save has succeeded, before navigating away: the form then still
 * differs from the copy the page loaded, but nothing is lost.
 */
export function useUnsavedChanges(dirty: () => boolean) {
  const asking = ref(false)
  let answer: ((leave: boolean) => void) | null = null
  let allowed = false

  onBeforeRouteLeave(() => {
    if (allowed || !dirty()) return true
    answer?.(false)
    asking.value = true
    return new Promise<boolean>((resolve) => {
      answer = resolve
    })
  })

  function decide(leave: boolean) {
    asking.value = false
    const resolve = answer
    answer = null
    resolve?.(leave)
  }

  function allowLeave() {
    allowed = true
  }

  function onBeforeUnload(event: BeforeUnloadEvent) {
    if (allowed || !dirty()) return
    event.preventDefault()
    // Older browsers show the prompt only when returnValue is set.
    event.returnValue = ''
  }

  onMounted(() => window.addEventListener('beforeunload', onBeforeUnload))
  onBeforeUnmount(() => {
    window.removeEventListener('beforeunload', onBeforeUnload)
    answer?.(false)
    answer = null
  })

  return { asking, decide, allowLeave }
}
