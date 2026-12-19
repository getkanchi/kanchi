<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue'
import StatusIcon from '~/components/StatusIcon.vue'
import type { TaskStatusKey } from '~/composables/useTaskStatus'

/**
 * Shown on the dashboard while Kanchi has no task data, instead of a green
 * "0 failures": the three things that must be true before anything appears,
 * read from GET /api/health. A step the backend does not report is shown as not
 * known, never as done.
 */
type StepState = 'done' | 'pending' | 'unknown'

/** Done is the quiet check of a finished task; not yet the dashed circle of one waiting. */
const ICON: Record<StepState, TaskStatusKey> = { done: 'success', pending: 'pending', unknown: 'unknown' }
const WORDS: Record<StepState, string> = { done: 'done', pending: 'not yet', unknown: 'not known' }
/** Commands, settings and the broker URL: identifiers, so mono. */
const CODE = 'break-words font-mono text-xs tracking-mono text-fg'

const health = useHealthStore()
const workers = useWorkersStore()

let releaseFastPolling: (() => void) | null = null
onMounted(() => {
  releaseFastPolling = health.requestFastPolling()
  health.refresh()
})
onUnmounted(() => releaseFastPolling?.())

const tri = (value: boolean | null): StepState => value === null ? 'unknown' : value ? 'done' : 'pending'

const brokerState = computed(() => tri(health.brokerConnected))
const eventsState = computed(() => tri(health.eventsSeen))
const workersState = computed<StepState>(() => {
  if (workers.activeWorkersCount > 0) return 'done'
  if (health.workersOnline === null) return workers.loadedAt ? 'pending' : 'unknown'
  return health.workersOnline > 0 ? 'done' : 'pending'
})

const allDone = computed(() => [brokerState, eventsState, workersState].every(step => step.value === 'done'))
const brokerUrl = computed(() => health.health?.broker_url)
</script>

<template>
  <section
    class="rounded-2xl bg-raised p-[18px] shadow-raised"
    aria-labelledby="first-run-title"
    data-testid="first-run-checklist"
  >
    <h2
      id="first-run-title"
      class="text-sm font-medium text-fg"
    >
      Waiting for the first Celery task
    </h2>
    <p class="mt-0.5 text-sm text-fg-muted">
      Kanchi has not recorded any task yet. It shows tasks once these three are true.
    </p>

    <ol class="mt-4 space-y-3">
      <li
        class="flex gap-3"
        data-testid="step-broker"
        :data-state="brokerState"
      >
        <span class="mt-0.5"><StatusIcon :status="ICON[brokerState]" /></span>
        <div class="min-w-0 text-sm">
          <p class="text-fg">
            Kanchi reaches the broker<span class="sr-only">: {{ WORDS[brokerState] }}</span>
          </p>
          <p class="text-fg-muted">
            <template v-if="brokerState === 'unknown'">
              This backend does not report it.
            </template>
            <template v-else-if="brokerState === 'pending'">
              Kanchi cannot connect to <code
                v-if="brokerUrl"
                :class="CODE"
              >{{ brokerUrl }}</code><span v-else>the broker</span>. Check <code :class="CODE">CELERY_BROKER_URL</code>.
            </template>
            <template v-else>
              Connected to <code
                v-if="brokerUrl"
                :class="CODE"
              >{{ brokerUrl }}</code><span v-else>the broker</span>.
            </template>
          </p>
        </div>
      </li>

      <li
        class="flex gap-3"
        data-testid="step-events"
        :data-state="eventsState"
      >
        <span class="mt-0.5"><StatusIcon :status="ICON[eventsState]" /></span>
        <div class="min-w-0 text-sm">
          <p class="text-fg">
            Events are arriving<span class="sr-only">: {{ WORDS[eventsState] }}</span>
          </p>
          <p class="text-fg-muted">
            Celery workers send no events unless told to. Start them with
            <code :class="CODE">celery -A your_app worker -E</code>,
            or set <code :class="CODE">worker_send_task_events = True</code>
            in the Celery config (add <code :class="CODE">task_send_sent_event = True</code>
            to see tasks while they wait in the queue).
          </p>
        </div>
      </li>

      <li
        class="flex gap-3"
        data-testid="step-workers"
        :data-state="workersState"
      >
        <span class="mt-0.5"><StatusIcon :status="ICON[workersState]" /></span>
        <div class="min-w-0 text-sm">
          <p class="text-fg">
            Workers are seen<span class="sr-only">: {{ WORDS[workersState] }}</span>
          </p>
          <p class="text-fg-muted">
            A worker appears once it sends its first heartbeat to the same broker.
          </p>
        </div>
      </li>
    </ol>

    <p
      v-if="allDone"
      class="mt-4 text-sm text-fg-muted"
    >
      Everything is connected. Tasks show up here as soon as one is sent.
    </p>
  </section>
</template>
