<script setup lang="ts">
/**
 * The environments, in Settings: one row each with its patterns. Adding, changing and deleting
 * happen in the row (EnvironmentEditor), never in a dialog over a dialog. A row says so when its
 * patterns match no queue or worker Kanchi has seen; otherwise it says nothing more.
 */
import { computed, onMounted, ref } from 'vue'
import { Plus } from 'lucide-vue-next'
import { Button } from '~/components/ui/button'
import EnvironmentEditor from '~/components/settings/EnvironmentEditor.vue'
import { useApiService } from '~/services/apiClient'
import { useEnvironmentStore, type Environment } from '~/stores/environment'
import { emptyMatchWords, patternsLine } from '~/utils/environmentRules'

const environmentStore = useEnvironmentStore()
const workersStore = useWorkersStore()
const api = useApiService()

/** The row being edited: an environment id, 'new', or null. */
const editing = ref<string | null>(null)
const confirmingDelete = ref<string | null>(null)
const deleting = ref(false)
const problem = ref<string | null>(null)
const queueNames = ref<string[]>([])

const workerNames = computed(() => [...new Set(workersStore.workers.map(w => w.hostname))].sort())
const environments = computed(() => environmentStore.environments)

function rowNote(env: Environment) {
  return emptyMatchWords(env, queueNames.value, workerNames.value)
}

function startNew() {
  confirmingDelete.value = null
  editing.value = 'new'
}

function startEdit(env: Environment) {
  confirmingDelete.value = null
  editing.value = env.id
}

async function remove(env: Environment) {
  deleting.value = true
  problem.value = null
  try {
    await environmentStore.deleteEnvironment(env.id)
    confirmingDelete.value = null
  } catch {
    problem.value = environmentStore.error ?? `Kanchi could not delete ${env.name}.`
  } finally {
    deleting.value = false
  }
}

onMounted(async () => {
  // Settings can be the first page opened: the names patterns are matched against.
  await Promise.allSettled([
    api.getAllQueues().then((list) => { queueNames.value = list.queues.map(q => q.name).sort() }),
    workersStore.workers.length ? Promise.resolve() : workersStore.fetchWorkers(),
    environmentStore.environments.length ? Promise.resolve() : environmentStore.fetchEnvironments(),
  ])
})

defineExpose({ startNew })
</script>

<template>
  <div>
    <div class="overflow-hidden rounded-2xl bg-raised shadow-raised">
      <ul
        v-if="environments.length"
        class="divide-y divide-line-subtle"
      >
        <li
          v-for="env in environments"
          :key="env.id"
          data-testid="environment-row"
        >
          <EnvironmentEditor
            v-if="editing === env.id"
            :environment="env"
            :queues="queueNames"
            :workers="workerNames"
            @done="editing = null"
          />

          <!-- Deleting asks in the row: what happens, then the two choices. -->
          <div
            v-else-if="confirmingDelete === env.id"
            class="flex flex-wrap items-center gap-x-4 gap-y-2 px-[18px] py-3"
            role="group"
            :aria-label="`Delete ${env.name}`"
          >
            <p class="min-w-0 flex-[1_1_280px] text-sm text-fg">
              Delete {{ env.name }}?
              <span class="text-fg-muted">Tasks stay; browsers showing it go back to all environments.</span>
            </p>
            <div class="-my-0.5 flex shrink-0 items-center gap-1">
              <Button
                variant="destructive"
                size="sm"
                :disabled="deleting"
                @click="remove(env)"
              >
                {{ deleting ? 'Deleting…' : 'Delete environment' }}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                :disabled="deleting"
                @click="confirmingDelete = null"
              >
                Keep it
              </Button>
            </div>
          </div>

          <div
            v-else
            class="flex flex-wrap items-start gap-x-4 gap-y-2 px-[18px] py-3"
          >
            <div class="min-w-0 flex-[1_1_280px] text-sm">
              <p class="flex flex-wrap items-baseline gap-x-2">
                <span class="font-medium text-fg">{{ env.name }}</span>
                <span
                  v-if="env.is_default"
                  class="text-fg-subtle"
                >Default</span>
                <span
                  v-if="environmentStore.activeEnvironment?.id === env.id"
                  class="text-fg-subtle"
                >Shown now</span>
              </p>
              <p
                v-if="env.description"
                class="mt-0.5 text-fg-muted"
              >
                {{ env.description }}
              </p>
              <p
                class="mt-0.5 truncate text-fg-subtle"
                :title="patternsLine(env)"
              >
                {{ patternsLine(env) }}
              </p>
              <p
                v-if="rowNote(env)"
                class="mt-0.5 text-fg-muted"
                data-testid="environment-note"
              >
                {{ rowNote(env) }}
              </p>
            </div>
            <div class="-my-0.5 flex shrink-0 items-center gap-1">
              <Button
                variant="ghost"
                size="sm"
                @click="startEdit(env)"
              >
                Edit
              </Button>
              <Button
                variant="ghost"
                size="sm"
                @click="editing = null; confirmingDelete = env.id"
              >
                Delete
              </Button>
            </div>
          </div>
        </li>
      </ul>

      <p
        v-else-if="editing !== 'new'"
        class="px-[18px] py-3 text-sm text-fg-muted"
      >
        No environments yet. One shows only the queues and workers its patterns match, for example production apart from staging on one broker.
      </p>

      <div
        v-if="editing === 'new'"
        :class="environments.length ? 'border-t border-line-subtle' : ''"
      >
        <EnvironmentEditor
          :environment="null"
          :queues="queueNames"
          :workers="workerNames"
          @done="editing = null"
        />
      </div>
    </div>

    <p
      v-if="problem"
      class="mt-2 break-words text-sm text-danger"
      role="alert"
    >
      {{ problem }}
    </p>

    <Button
      v-if="editing !== 'new'"
      variant="ghost"
      size="sm"
      class="-ml-2.5 mt-2"
      @click="startNew"
    >
      <Plus />
      New environment
    </Button>
  </div>
</template>
