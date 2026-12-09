import { describeRequestError, isReadRequestError } from '~/utils/requestError'

/**
 * Errors nothing else handled become a notification instead of a console line.
 * Failed reads (GET) are left out: the stores record them and the page shows
 * them where the data would have been.
 */
export default defineNuxtPlugin((nuxtApp) => {
  const report = (err: unknown) => {
    if (isReadRequestError(err)) return
    const info = describeRequestError(err)
    useNotificationsStore().notify({
      kind: 'error',
      title: info.summary,
      message: info.detail,
      key: `${info.kind}:${info.detail}`,
    })
  }

  nuxtApp.hook('vue:error', (err) => {
    console.error('[Kanchi] Unhandled error in a component:', err)
    report(err)
  })

  window.addEventListener('unhandledrejection', (event) => {
    console.error('[Kanchi] Unhandled promise rejection:', event.reason)
    report(event.reason)
  })
})
