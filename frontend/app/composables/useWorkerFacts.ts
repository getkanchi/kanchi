import { computed, onUnmounted, watch } from 'vue'
import { unresolved, workerInEnvironment, type WorkerFacts } from '~/utils/workerRules'

/**
 * What the Workers page and the dashboard judge workers by (utils/workerRules.ts): the workers
 * of the active environment, the orphaned runs nobody resolved, and the queues with their
 * depth (null until known, or when the last fetch failed).
 *
 * When a worker goes offline, Kanchi marks the runs it left orphaned as it learns the worker
 * is gone, and the queue monitor counts its queues' consumers again at its next poll; so two
 * seconds after the set of offline workers changes, this asks for all three again.
 */
export function useWorkerFacts() {
  const workersStore = useWorkersStore()
  const orphanStore = useOrphanTasksStore()
  const queuesStore = useQueuesStore()
  const environmentStore = useEnvironmentStore()

  const facts = computed<WorkerFacts>(() => ({
    workers: workersStore.workers.filter(worker => workerInEnvironment(worker, environmentStore.activeEnvironment)),
    orphans: unresolved(orphanStore.orphanedTasks),
    queues: queuesStore.loadedAt && !queuesStore.fetchError ? queuesStore.queues : null,
  }))

  /** Workers, queues and (unless left out) orphaned runs; each failure stays in its store. */
  function fetchFacts(options: { orphans?: boolean } = {}) {
    return Promise.allSettled([
      workersStore.fetchWorkers(),
      queuesStore.fetchQueues(),
      options.orphans === false ? Promise.resolve() : orphanStore.fetchOrphanedTasks(),
    ])
  }

  const offlineNames = computed(() => facts.value.workers
    .filter(worker => worker.status === 'offline')
    .map(worker => worker.hostname)
    .sort()
    .join(','))
  let timer: ReturnType<typeof setTimeout> | null = null
  watch(offlineNames, (next, previous) => {
    if (!workersStore.loadedAt || next === previous) return
    if (timer) clearTimeout(timer)
    timer = setTimeout(() => {
      timer = null
      fetchFacts()
    }, 2000)
  })
  onUnmounted(() => {
    if (timer) clearTimeout(timer)
  })

  return { facts, fetchFacts }
}
