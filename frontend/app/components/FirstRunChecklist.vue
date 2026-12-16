<script setup lang="ts">
import { computed, onMounted, onUnmounted } from 'vue'
import { Check, CircleDashed, Minus } from 'lucide-vue-next'

/**
 * Shown on the dashboard while Kanchi has no task data, instead of a green
 * "0 failures": the three things that must be true before anything appears,
 * read from GET /api/health. A step the backend does not report is shown as not
 * known, never as done.
 */
type StepState = 'done' | 'pending' | 'unknown'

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
    class="rounded-md border border-border-subtle bg-background-surface p-5"
    aria-labelledby="first-run-title"
    data-testid="first-run-checklist"
  >
    <h2
      id="first-run-title"
      class="text-sm font-semibold text-text-primary"
    >
      Waiting for the first Celery task
    </h2>
    <p class="mt-1 text-xs text-text-secondary">
      Kanchi has not recorded any task yet. It shows tasks once these three are true.
    </p>

    <ol class="mt-4 space-y-3">
      <li
        class="flex gap-3"
        data-testid="step-broker"
        :data-state="brokerState"
      >
        <Check
          v-if="brokerState === 'done'"
          class="mt-0.5 h-4 w-4 shrink-0 text-status-success"
          aria-label="Done"
        />
        <Minus
          v-else-if="brokerState === 'unknown'"
          class="mt-0.5 h-4 w-4 shrink-0 text-text-muted"
          aria-label="Not known"
        />
        <CircleDashed
          v-else
          class="mt-0.5 h-4 w-4 shrink-0 text-status-warning"
          aria-label="Not yet"
        />
        <div class="text-sm">
          <p class="text-text-primary">
            Kanchi reaches the broker
          </p>
          <p class="text-xs text-text-muted">
            <template v-if="brokerState === 'unknown'">
              This backend does not report it.
            </template>
            <template v-else-if="brokerState === 'pending'">
              Kanchi cannot connect to <code class="font-mono">{{ brokerUrl || 'the broker' }}</code>. Check CELERY_BROKER_URL.
            </template>
            <template v-else>
              Connected to <code class="font-mono">{{ brokerUrl || 'the broker' }}</code>.
            </template>
          </p>
        </div>
      </li>

      <li
        class="flex gap-3"
        data-testid="step-events"
        :data-state="eventsState"
      >
        <Check
          v-if="eventsState === 'done'"
          class="mt-0.5 h-4 w-4 shrink-0 text-status-success"
          aria-label="Done"
        />
        <Minus
          v-else-if="eventsState === 'unknown'"
          class="mt-0.5 h-4 w-4 shrink-0 text-text-muted"
          aria-label="Not known"
        />
        <CircleDashed
          v-else
          class="mt-0.5 h-4 w-4 shrink-0 text-status-warning"
          aria-label="Not yet"
        />
        <div class="text-sm">
          <p class="text-text-primary">
            Events are arriving
          </p>
          <p class="text-xs text-text-muted">
            Celery workers send no events unless told to. Start them with
            <code class="font-mono text-text-secondary">celery -A your_app worker -E</code>,
            or set <code class="font-mono text-text-secondary">worker_send_task_events = True</code>
            in the Celery config (add <code class="font-mono text-text-secondary">task_send_sent_event = True</code>
            to see tasks while they wait in the queue).
          </p>
        </div>
      </li>

      <li
        class="flex gap-3"
        data-testid="step-workers"
        :data-state="workersState"
      >
        <Check
          v-if="workersState === 'done'"
          class="mt-0.5 h-4 w-4 shrink-0 text-status-success"
          aria-label="Done"
        />
        <Minus
          v-else-if="workersState === 'unknown'"
          class="mt-0.5 h-4 w-4 shrink-0 text-text-muted"
          aria-label="Not known"
        />
        <CircleDashed
          v-else
          class="mt-0.5 h-4 w-4 shrink-0 text-status-warning"
          aria-label="Not yet"
        />
        <div class="text-sm">
          <p class="text-text-primary">
            Workers are seen
          </p>
          <p class="text-xs text-text-muted">
            A worker appears once it sends its first heartbeat to the same broker.
          </p>
        </div>
      </li>
    </ol>

    <p
      v-if="allDone"
      class="mt-4 text-xs text-text-secondary"
    >
      Everything is connected. Tasks show up here as soon as one is sent.
    </p>
  </section>
</template>
