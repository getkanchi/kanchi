import { defineStore } from 'pinia'
import { computed, ref } from 'vue'
import { useApiService } from '../services/apiClient'
import type { QueueBrokerStatus, QueueSummary } from '../services/apiClient'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'

/**
 * The queues with their depth (GET /api/queues). The backend reads the broker every
 * broker.poll_interval_seconds on the ingesting process only and filters by the session's
 * environment; pages fetch again at that interval (there is no live depth message).
 */
export const useQueuesStore = defineStore('queues', () => {
  const apiService = useApiService()

  const queues = ref<QueueSummary[]>([])
  const broker = ref<QueueBrokerStatus | null>(null)
  const untracked = ref(0)
  const fetchError = ref<RequestErrorInfo | null>(null)
  const loadedAt = ref<Date | null>(null)

  /** Depth is known: the last fetch worked and this process reads the broker. */
  const depthKnown = computed(() => Boolean(loadedAt.value && !fetchError.value && broker.value?.available))
  /** Queues with messages waiting and no online consumer (the verdict "bad"): the sidebar's count. */
  const stranded = computed(() => queues.value.filter(queue => queue.attention?.level === 'bad'))

  async function fetchQueues() {
    try {
      const response = await apiService.getQueues()
      queues.value = response.queues ?? []
      broker.value = response.broker
      untracked.value = response.untracked_queues ?? 0
      loadedAt.value = new Date()
      fetchError.value = null
    } catch (err) {
      fetchError.value = describeRequestError(err)
      throw err
    }
  }

  return { queues, broker, untracked, fetchError, loadedAt, depthKnown, stranded, fetchQueues }
})
