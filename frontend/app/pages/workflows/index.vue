<script setup lang="ts">
/**
 * Workflows: what each one does, read as a flow (trigger → conditions → actions), and how its
 * latest runs went. The switch turns one on or off; the row opens it, where it is edited or
 * deleted. Opens with one sentence on whether the workflows ran as they should (rule 20).
 */
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { Plus } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import { Switch } from '~/components/ui/switch'
import SearchField from '~/components/common/SearchField.vue'
import DataFreshnessBanner from '~/components/DataFreshnessBanner.vue'
import WorkflowsHeadline from '~/components/workflows/WorkflowsHeadline.vue'
import type { WorkflowDefinition } from '~/types/workflow'
import { describeRequestError, type RequestErrorInfo } from '~/utils/requestError'
import { formatShortTime } from '~/utils/taskFormat'
import { failedLastRun, flowChips, lastRunAt, runLink, runMarks } from '~/utils/workflowRules'

/** From this many workflows on, a list no longer fits a screen and a filter earns its place. */
const SEARCH_FROM = 10

const store = useWorkflowsStore()
const notifications = useNotificationsStore()
const wsStore = useWebSocketStore()

const loaded = ref(false)
const loadError = ref<RequestErrorInfo | null>(null)
const loadedAt = ref<Date | null>(null)
const search = ref('')
const toggling = ref(new Set<string>())

async function load() {
  try {
    await store.fetchWorkflows()
    loadError.value = null
    loadedAt.value = new Date()
  } catch (err) {
    loadError.value = describeRequestError(err)
  } finally {
    loaded.value = true
  }
}

onMounted(() => {
  load()
  // Labels for the chips; without them the chips spell out the trigger type and say "Slack".
  store.fetchWorkflowMetadata().catch(() => {})
  store.fetchActionConfigs().catch(() => {})
})
// Runs arrive on the WebSocket as they are recorded (the store merges them into each workflow's
// marks). After a reconnect or a resync some may have been missed, so the list is fetched again.
const stopLoad = wsStore.onLoad(() => {
  if (loaded.value) return load()
})
onUnmounted(stopLoad)

const workflows = computed(() => store.workflows)

const shown = computed(() => {
  const query = search.value.trim().toLowerCase()
  if (!query) return workflows.value
  return workflows.value.filter(w =>
    w.name.toLowerCase().includes(query)
    || w.description?.toLowerCase().includes(query)
    || w.trigger.type.toLowerCase().includes(query))
})

const rows = computed(() => shown.value.map(workflow => ({
  workflow,
  id: workflow.id!,
  chips: flowChips(workflow, store.triggerCatalog, store.actionConfigs),
  conditions: workflow.conditions?.conditions?.length ?? 0,
  marks: runMarks(workflow, formatShortTime),
  last: lastRunAt(workflow),
  red: failedLastRun(workflow),
})))

const hasAction = computed(() => rows.value.some(row => row.red))

async function toggle(workflow: WorkflowDefinition) {
  const id = workflow.id
  if (!id || toggling.value.has(id)) return
  toggling.value.add(id)
  try {
    await store.toggleWorkflow(id)
  } catch (err) {
    notifications.notify({
      kind: 'error',
      title: `Kanchi could not turn ${workflow.enabled ? 'off' : 'on'} ${workflow.name}`,
      message: describeRequestError(err).summary,
    })
  } finally {
    toggling.value.delete(id)
  }
}
</script>

<template>
  <div>
    <DataFreshnessBanner
      :errors="[loadError]"
      :loaded-at="loadedAt"
      @retry="load"
    />

    <header class="flex min-h-[52px] first:-mt-6 flex-wrap items-center justify-between gap-3">
      <h1 class="text-base font-semibold tracking-title text-fg">
        Workflows
      </h1>
      <div class="flex items-center gap-2">
        <SearchField
          v-if="workflows.length >= SEARCH_FROM"
          v-model="search"
          placeholder="Filter workflows"
          class="w-56"
        />
        <Button
          v-if="workflows.length"
          as-child
          variant="primary"
        >
          <NuxtLink to="/workflows/new">
            <Plus
              class="size-4"
              aria-hidden="true"
            />
            New workflow
          </NuxtLink>
        </Button>
      </div>
    </header>

    <p
      v-if="!loaded"
      class="py-6 text-sm text-fg-muted"
    >
      Loading workflows…
    </p>

    <!-- None yet: what a workflow does, and the one way to make one. -->
    <section
      v-else-if="!workflows.length && !loadError"
      class="mt-6 rounded-2xl bg-raised px-6 py-10 text-center shadow-raised"
      data-testid="workflows-empty"
    >
      <h2 class="text-lg font-semibold tracking-title text-fg">
        No workflows yet
      </h2>
      <p class="mx-auto mt-1.5 max-w-[52ch] text-sm text-fg-muted">
        A workflow acts when a task or a worker event matches it: it posts to Slack, or it retries
        the task.
      </p>
      <Button
        as-child
        variant="primary"
        class="mt-5"
      >
        <NuxtLink to="/workflows/new">
          <Plus
            class="size-4"
            aria-hidden="true"
          />
          New workflow
        </NuxtLink>
      </Button>
    </section>

    <template v-else-if="workflows.length">
      <WorkflowsHeadline :workflows="workflows" />

      <section
        class="overflow-hidden rounded-2xl bg-raised shadow-raised"
        aria-label="Workflows"
      >
        <p
          v-if="!rows.length"
          class="px-[18px] py-3 text-sm text-fg-muted"
        >
          No workflow matches “{{ search }}”.
        </p>
        <div
          v-for="row in rows"
          :key="row.id"
          class="relative grid items-center gap-x-3.5 border-b border-line-subtle px-3.5 py-3.5 transition-colors duration-fast last:border-b-0 hover:bg-hover sm:px-[18px]"
          :class="hasAction
            ? 'grid-cols-[30px_minmax(0,1fr)_auto] md:grid-cols-[30px_minmax(0,1fr)_auto_84px_104px]'
            : 'grid-cols-[30px_minmax(0,1fr)_auto] md:grid-cols-[30px_minmax(0,1fr)_auto_84px]'"
          data-testid="workflow-row"
          :data-state="row.red ? 'failed' : row.workflow.enabled ? 'on' : 'off'"
        >
          <Switch
            class="relative z-[1]"
            :model-value="row.workflow.enabled"
            :disabled="toggling.has(row.id)"
            :aria-label="row.workflow.name"
            @update:model-value="toggle(row.workflow)"
          />
          <div class="min-w-0">
            <NuxtLink
              :to="`/workflows/${row.id}`"
              class="block break-words font-medium after:absolute after:inset-0 focus-visible:outline-none md:truncate"
              :class="row.workflow.enabled ? 'text-fg' : 'text-fg-muted'"
              :title="row.workflow.description || row.workflow.name"
            >
              {{ row.workflow.name }}
            </NuxtLink>
            <ol
              class="mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-fg-subtle"
              aria-label="What it does"
            >
              <li
                v-if="row.conditions"
                class="flex min-w-0 items-center gap-1.5 sm:hidden"
                style="order: 1"
              >
                <svg
                  viewBox="0 0 16 16"
                  class="size-3 shrink-0"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.5"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                ><path d="M3 8h10m-3.5-3.5L13 8l-3.5 3.5" /></svg>
                <span class="rounded-md bg-fill px-2 text-sm leading-[22px] text-fg-muted">{{ row.conditions === 1 ? '1 condition' : `${row.conditions} conditions` }}</span>
              </li>
              <li
                v-for="(chip, i) in row.chips"
                :key="i"
                class="min-w-0 items-center gap-1.5"
                :class="chip.condition ? 'hidden sm:flex' : 'flex'"
                :style="{ order: i === 0 ? 0 : chip.condition ? 1 : 2 }"
              >
                <svg
                  v-if="i > 0"
                  viewBox="0 0 16 16"
                  class="size-3 shrink-0"
                  fill="none"
                  stroke="currentColor"
                  stroke-width="1.5"
                  stroke-linecap="round"
                  stroke-linejoin="round"
                  aria-hidden="true"
                ><path d="M3 8h10m-3.5-3.5L13 8l-3.5 3.5" /></svg>
                <span
                  class="truncate rounded-md bg-fill px-2 text-sm leading-[22px] text-fg-muted"
                  :title="chip.title"
                >{{ chip.text }}</span>
              </li>
            </ol>
            <Button
              v-if="row.red"
              as-child
              size="sm"
              class="relative z-[1] mt-2 md:hidden"
            >
              <NuxtLink :to="runLink(row.workflow)">Show the run</NuxtLink>
            </Button>
          </div>
          <div
            class="hidden h-4 items-end gap-0.5 md:flex"
            role="img"
            :aria-label="row.marks.length ? `Latest runs, oldest first: ${row.marks.map(m => m.title).join(', ')}` : 'No runs yet'"
          >
            <i
              v-for="mark in row.marks"
              :key="mark.id"
              class="w-1 rounded-xs"
              :class="[
                mark.state === 'limited' || mark.state === 'open' ? 'h-2' : 'h-4',
                mark.red ? 'bg-danger' : mark.state === 'open' ? 'bg-track' : 'bg-mark',
              ]"
              :title="mark.title"
            />
          </div>
          <span class="text-right text-sm tabular-nums text-fg-subtle">{{ row.last ? formatShortTime(row.last) : 'Never ran' }}</span>
          <Button
            v-if="row.red"
            as-child
            size="sm"
            class="relative z-[1] hidden justify-self-end md:inline-flex"
          >
            <NuxtLink :to="runLink(row.workflow)">Show the run</NuxtLink>
          </Button>
          <span
            v-else-if="hasAction"
            class="hidden md:block"
          />
        </div>
      </section>
    </template>
  </div>
</template>
