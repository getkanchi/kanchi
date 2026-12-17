<script setup lang="ts">
/**
 * One workflow: one sentence on how its latest run went (rule 20), what it does in words (when,
 * if, then, limits), and its runs. `?run=<id>` opens that run, which is where "Show the run" on
 * the list lands. On, off, Edit and Delete are here; the list only switches.
 */
import { computed, onMounted, ref, watch } from 'vue'
import { useDocumentVisibility, useIntervalFn } from '@vueuse/core'
import { ChevronLeft } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { Switch } from '~/components/ui/switch'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '~/components/ui/dialog'
import StatusIcon from '~/components/StatusIcon.vue'
import DataFreshnessBanner from '~/components/DataFreshnessBanner.vue'
import WorkflowRuns from '~/components/workflows/WorkflowRuns.vue'
import type { WorkflowExecutionRecord } from '~/types/workflow'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'
import { formatFullTime, formatShortTime } from '~/utils/taskFormat'
import {
  actionDetail,
  conditionFullWords,
  limitsWords,
  triggerWords,
  workflowState,
} from '~/utils/workflowRules'

/** Runs shown; older ones are in the database until retention removes them. */
const RUNS_SHOWN = 50
const REFRESH_MS = 30_000

const route = useRoute()
const router = useRouter()
const store = useWorkflowsStore()
const notifications = useNotificationsStore()
const visibility = useDocumentVisibility()

const id = computed(() => String(route.params.id))
const workflow = computed(() => (store.currentWorkflow?.id === id.value ? store.currentWorkflow : null))
const runs = ref<WorkflowExecutionRecord[]>([])
const loaded = ref(false)
const runsLoaded = ref(false)
const loadError = ref<RequestErrorInfo | null>(null)
const notFound = ref(false)
const loadedAt = ref<Date | null>(null)
const toggling = ref(false)
const askDelete = ref(false)
const deleting = ref(false)

async function load() {
  try {
    await store.fetchWorkflow(id.value)
    await store.fetchWorkflowExecutions(id.value, { limit: RUNS_SHOWN })
    runs.value = store.executions
    runsLoaded.value = true
    loadError.value = null
    notFound.value = false
    loadedAt.value = new Date()
  } catch (err) {
    const info = describeRequestError(err)
    notFound.value = info.status === 404
    loadError.value = notFound.value ? null : info
  } finally {
    loaded.value = true
  }
}

onMounted(() => {
  load()
  store.fetchWorkflowMetadata().catch(() => {})
  store.fetchActionConfigs().catch(() => {})
})
watch(id, () => {
  loaded.value = false
  runsLoaded.value = false
  runs.value = []
  load()
})
useIntervalFn(() => {
  if (visibility.value === 'visible' && loaded.value && !notFound.value) load()
}, REFRESH_MS)

const openRun = computed(() => Number(route.query.run) || null)

/** Long dotted or snake_case names wrap after a dot or an underscore, never inside a word. */
function breakable(text: string) {
  return text.split(/(?<=[._])/)
}

const state = computed(() => (workflow.value ? workflowState(workflow.value, runs.value) : null))
const latest = computed(() => runs.value[0] ?? null)

const line = computed(() => {
  const s = state.value
  const w = workflow.value
  if (!s || !w) return null
  if (s.kind === 'failed') {
    return {
      tone: 'red' as const,
      title: 'Its last run failed',
      why: s.run.error_message ?? null,
      more: s.of > 1 ? `It failed ${s.failed} of its last ${s.of} runs.` : null,
      to: { query: { ...route.query, run: String(s.run.id) } },
    }
  }
  if (s.kind === 'off') return { tone: 'quiet' as const, title: 'It is off', why: 'Nothing runs until it is switched on.' }
  if (s.kind === 'never') {
    return { tone: 'quiet' as const, title: 'It has not run yet', why: `It runs on the next “${triggerWords(w.trigger.type, store.triggerCatalog)}” event${w.conditions?.conditions?.length ? ' that matches' : ''}.` }
  }
  const skipped = latest.value && (latest.value.status === 'rate_limited' || latest.value.status === 'circuit_open')
  const times = s.count === 1 ? 'once' : `${s.count} times`
  if (skipped) {
    return { tone: 'quiet' as const, title: 'Its last run was skipped', why: `${latest.value!.status === 'rate_limited' ? 'It had reached its hourly limit' : 'Its circuit breaker was open'} at ${formatShortTime(s.at)}. It has run ${times}.` }
  }
  return { tone: 'calm' as const, title: 'Its last run went through', proof: `It ran at ${formatShortTime(s.at)}, and has run ${times}.` }
})

const definition = computed(() => {
  const w = workflow.value
  if (!w) return null
  const conditions = w.conditions?.conditions ?? []
  return {
    when: triggerWords(w.trigger.type, store.triggerCatalog),
    joiner: w.conditions?.operator === 'OR' ? 'Any of these' : 'All of these',
    conditions: conditions.map(conditionFullWords),
    actions: w.actions.map(action => actionDetail(action, store.actionConfigs)),
    limits: limitsWords(w),
    created: w.created_at ? formatFullTime(w.created_at) : null,
    changed: w.updated_at && w.updated_at !== w.created_at ? formatFullTime(w.updated_at) : null,
  }
})

async function toggle() {
  const w = workflow.value
  if (!w?.id || toggling.value) return
  toggling.value = true
  try {
    await store.toggleWorkflow(w.id)
  } catch (err) {
    notifications.notify({ kind: 'error', title: `Kanchi could not turn it ${w.enabled ? 'off' : 'on'}`, message: describeRequestError(err).summary })
  } finally {
    toggling.value = false
  }
}

async function remove() {
  const w = workflow.value
  if (!w?.id) return
  deleting.value = true
  try {
    await store.deleteWorkflow(w.id)
    askDelete.value = false
    await router.push('/workflows')
  } catch (err) {
    notifications.notify({ kind: 'error', title: `Kanchi could not delete ${w.name}`, message: describeRequestError(err).summary })
  } finally {
    deleting.value = false
  }
}
</script>

<template>
  <div class="mx-auto max-w-screen-xl">
    <DataFreshnessBanner
      :errors="[loadError]"
      :loaded-at="loadedAt"
      @retry="load"
    />

    <NuxtLink
      to="/workflows"
      class="-ml-1 mb-4 inline-flex items-center gap-1 rounded-md px-1 text-sm text-fg-muted hover:text-fg"
    >
      <ChevronLeft class="size-4" />
      Workflows
    </NuxtLink>

    <p
      v-if="!loaded"
      class="py-6 text-sm text-fg-muted"
    >
      Loading the workflow…
    </p>

    <section
      v-else-if="notFound"
      class="py-10"
    >
      <h1 class="text-xl font-semibold tracking-heading text-fg">
        No workflow with this ID
      </h1>
      <p class="mt-1.5 text-sm text-fg-muted">
        It may have been deleted. The list shows every workflow there is.
      </p>
    </section>

    <template v-else-if="workflow">
      <header class="flex flex-wrap items-start gap-x-6 gap-y-3">
        <div class="min-w-0 flex-[1_1_320px]">
          <h1 class="break-words text-xl font-semibold tracking-heading text-fg sm:text-2xl">
            {{ workflow.name }}
          </h1>
          <p
            v-if="workflow.description"
            class="mt-1 max-w-[72ch] text-sm text-fg-muted"
          >
            {{ workflow.description }}
          </p>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <label class="mr-1 flex items-center gap-2 text-sm text-fg-muted">
            <Switch
              :model-value="workflow.enabled"
              :disabled="toggling"
              @update:model-value="toggle"
            />
            {{ workflow.enabled ? 'On' : 'Off' }}
          </label>
          <Button
            as-child
            variant="default"
          >
            <NuxtLink :to="`/workflows/${workflow.id}/edit`">Edit</NuxtLink>
          </Button>
          <Button
            variant="ghost"
            @click="askDelete = true"
          >
            Delete
          </Button>
        </div>
      </header>

      <!-- How its latest run went: the one thing to know first. -->
      <section
        v-if="line && runsLoaded"
        aria-label="Current state"
        data-testid="workflow-state"
        class="grid grid-cols-[22px_minmax(0,1fr)] items-start gap-x-3 pb-6 pt-5 sm:grid-cols-[22px_minmax(0,1fr)_auto]"
      >
        <span
          v-if="line.tone === 'red'"
          class="mt-[3px] [&_svg]:size-[22px]"
        ><StatusIcon status="failed" /></span>
        <svg
          v-else-if="line.tone === 'calm'"
          viewBox="0 0 16 16"
          class="mt-[3px] size-[22px]"
          fill="none"
          stroke-width="1.8"
          stroke-linecap="round"
          stroke-linejoin="round"
          aria-hidden="true"
        >
          <circle
            cx="8"
            cy="8"
            r="6.7"
            fill="var(--success)"
          />
          <path
            d="m5.3 8.2 1.9 1.9 3.5-4"
            stroke="var(--bg-surface)"
          />
        </svg>
        <svg
          v-else
          viewBox="0 0 16 16"
          class="mt-[3px] size-[22px]"
          fill="none"
          stroke="var(--fg-subtle)"
          stroke-width="1.5"
          aria-hidden="true"
        >
          <circle
            cx="8"
            cy="8"
            r="6.2"
          />
        </svg>
        <div class="min-w-0">
          <h2 class="text-2xl font-semibold tracking-heading text-fg">
            {{ line.title }}
          </h2>
          <p
            v-if="'why' in line && line.why"
            class="mt-1 line-clamp-2 max-w-[84ch] text-base [overflow-wrap:anywhere]"
            :class="line.tone === 'red' ? 'text-fg-muted' : 'text-fg-subtle'"
            :title="line.why"
          >
            {{ line.why }}
          </p>
          <p
            v-if="'more' in line && line.more"
            class="mt-1 text-base text-fg-subtle"
          >
            {{ line.more }}
          </p>
          <p
            v-if="'proof' in line"
            class="mt-1 text-base text-fg-subtle"
          >
            {{ line.proof }}
          </p>
        </div>
        <Button
          v-if="'to' in line"
          as-child
          variant="primary"
          class="col-start-2 mt-3 justify-self-start sm:col-start-3 sm:mt-0"
        >
          <NuxtLink :to="line.to">Show the run</NuxtLink>
        </Button>
      </section>

      <div class="mt-2 grid gap-x-10 gap-y-8 lg:grid-cols-[minmax(0,1fr)_320px]">
        <!-- What it does, in words: the definition a developer checks against what happened. -->
        <section
          v-if="definition"
          aria-labelledby="workflow-definition"
          class="lg:order-2"
        >
          <h2
            id="workflow-definition"
            class="mb-2.5 text-sm font-medium text-fg"
          >
            What it does
          </h2>
          <dl class="grid grid-cols-[64px_minmax(0,1fr)] gap-x-3 gap-y-3 text-sm">
            <dt class="text-fg-subtle">
              When
            </dt>
            <dd class="text-fg">
              {{ definition.when }}
            </dd>
            <template v-if="definition.conditions.length">
              <dt class="text-fg-subtle">
                If
              </dt>
              <dd class="min-w-0">
                <span
                  v-if="definition.conditions.length > 1"
                  class="mb-1 block text-fg-subtle"
                >{{ definition.joiner }}:</span>
                <ul class="space-y-1">
                  <li
                    v-for="(condition, i) in definition.conditions"
                    :key="i"
                    class="break-words text-fg-muted"
                  >
                    <template
                      v-for="(part, j) in breakable(condition)"
                      :key="j"
                    >
                      {{ part }}<wbr>
                    </template>
                  </li>
                </ul>
              </dd>
            </template>
            <dt class="text-fg-subtle">
              Then
            </dt>
            <dd class="min-w-0">
              <ol class="space-y-2">
                <li
                  v-for="(action, i) in definition.actions"
                  :key="i"
                >
                  <span class="text-fg">{{ action.title }}</span>
                  <span
                    v-if="action.detail"
                    class="mt-0.5 block break-words text-fg-muted"
                    :class="action.mono && 'font-mono text-xs tracking-mono'"
                  >{{ action.detail }}</span>
                </li>
              </ol>
            </dd>
            <dt class="text-fg-subtle">
              Limits
            </dt>
            <dd class="min-w-0 text-fg-muted">
              <ul
                v-if="definition.limits.length"
                class="space-y-1"
              >
                <li
                  v-for="(limit, i) in definition.limits"
                  :key="i"
                >
                  {{ limit }}
                </li>
              </ul>
              <span v-else>None: it runs on every matching event.</span>
            </dd>
            <template v-if="definition.created">
              <dt class="text-fg-subtle">
                Made
              </dt>
              <dd class="tabular-nums text-fg-muted">
                {{ definition.created }}
              </dd>
            </template>
            <template v-if="definition.changed">
              <dt class="text-fg-subtle">
                Changed
              </dt>
              <dd class="tabular-nums text-fg-muted">
                {{ definition.changed }}
              </dd>
            </template>
          </dl>
        </section>

        <section
          aria-labelledby="workflow-runs"
          class="min-w-0 lg:order-1"
        >
          <h2
            id="workflow-runs"
            class="mb-2.5 text-sm font-medium text-fg"
          >
            Runs <span
              v-if="runs.length >= RUNS_SHOWN"
              class="font-normal text-fg-subtle"
            >the latest {{ RUNS_SHOWN }}</span>
          </h2>
          <p
            v-if="!runsLoaded"
            class="text-sm text-fg-muted"
          >
            Loading its runs…
          </p>
          <p
            v-else-if="!runs.length"
            class="rounded-2xl bg-raised px-[18px] py-3 text-sm text-fg-muted shadow-raised"
          >
            No runs yet.
          </p>
          <WorkflowRuns
            v-else
            :workflow="workflow"
            :runs="runs"
            :open="openRun"
          />
        </section>
      </div>

      <Dialog v-model:open="askDelete">
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Delete {{ workflow.name }}?</DialogTitle>
            <DialogDescription>
              It stops running now and cannot be brought back. To stop it for a while, switch it off instead.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button
              variant="ghost"
              @click="askDelete = false"
            >
              Keep it
            </Button>
            <Button
              variant="destructive"
              :disabled="deleting"
              @click="remove"
            >
              Delete workflow
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </template>
  </div>
</template>
