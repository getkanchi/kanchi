import { taskListPath } from '~/components/shell/navigation'

/**
 * The task list used to be the dashboard, and main wrote its state into the dashboard's URL.
 * A link to `/` that carries any of the list's parameters is a link to the list: it forwards
 * there with the same query, so bookmarks and shared links keep landing on the list.
 */
export const TASK_LIST_PARAMS = [
  'search',
  'filters',
  'sortBy',
  'sortOrder',
  'page',
  'pageSize',
  'startTime',
  'endTime',
  'task',
] as const

export default defineNuxtRouteMiddleware((to) => {
  if (TASK_LIST_PARAMS.some(key => key in to.query)) {
    return navigateTo({ path: taskListPath, query: to.query, hash: to.hash }, { replace: true })
  }
})
