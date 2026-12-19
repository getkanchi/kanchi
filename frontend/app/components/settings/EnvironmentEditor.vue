<script setup lang="ts">
/**
 * Adds or changes one environment, in place in the Settings list (no dialog). Under each pattern
 * field Kanchi says what the patterns match among the queues and workers it has seen, while you
 * type, so a pattern that matches nothing is seen before it is saved.
 */
import { computed, nextTick, onMounted, reactive, ref } from 'vue'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { Checkbox } from '~/components/ui/checkbox'
import PatternField from '~/components/settings/PatternField.vue'
import { useEnvironmentStore, type Environment } from '~/stores/environment'
import { combineWords, matchWords } from '~/utils/environmentRules'

const props = defineProps<{
  /** The environment to change, or null to add one. */
  environment: Environment | null
  queues: string[]
  workers: string[]
}>()

const emit = defineEmits<{ done: [] }>()

const environmentStore = useEnvironmentStore()

const form = reactive({
  name: props.environment?.name ?? '',
  description: props.environment?.description ?? '',
  queue_patterns: [...(props.environment?.queue_patterns ?? [])],
  worker_patterns: [...(props.environment?.worker_patterns ?? [])],
  is_default: props.environment?.is_default ?? false,
})
const saving = ref(false)
const problem = ref<string | null>(null)
const nameInput = ref<InstanceType<typeof Input> | null>(null)

const key = props.environment?.id ?? 'new'
const ids = {
  name: `env-${key}-name`,
  description: `env-${key}-description`,
  queues: `env-${key}-queues`,
  queuesHelp: `env-${key}-queues-help`,
  workers: `env-${key}-workers`,
  workersHelp: `env-${key}-workers-help`,
  isDefault: `env-${key}-default`,
}

const HOW = '* matches any run of characters, ? one character.'
const queueWords = computed(() => matchWords('queue', form.queue_patterns, props.queues) ?? `Queue names or patterns. ${HOW}`)
const workerWords = computed(() => matchWords('worker', form.worker_patterns, props.workers) ?? `Worker names or patterns. ${HOW}`)
const together = computed(() => combineWords(form.queue_patterns, form.worker_patterns))
/** The environment that stops being the default when this one becomes it. */
const replacedDefault = computed(() => {
  const current = environmentStore.defaultEnvironment
  return form.is_default && current && current.id !== props.environment?.id ? current.name : null
})
const canSave = computed(() => form.name.trim().length > 0 && !saving.value)

async function save() {
  if (!canSave.value) return
  saving.value = true
  problem.value = null
  const body = {
    name: form.name.trim(),
    description: form.description.trim() || undefined,
    queue_patterns: form.queue_patterns,
    worker_patterns: form.worker_patterns,
    is_default: form.is_default,
  }
  try {
    if (props.environment) {
      await environmentStore.updateEnvironment(props.environment.id, body)
    } else {
      await environmentStore.createEnvironment(body)
    }
    // Making one the default unsets the others on the server.
    if (form.is_default) await environmentStore.fetchEnvironments()
    emit('done')
  } catch {
    problem.value = environmentStore.error ?? 'Kanchi could not save the environment.'
  } finally {
    saving.value = false
  }
}

onMounted(async () => {
  await nextTick()
  ;(nameInput.value?.$el as HTMLInputElement | undefined)?.focus()
})
</script>

<template>
  <form
    class="space-y-4 px-[18px] py-4"
    :aria-label="environment ? `Edit ${environment.name}` : 'New environment'"
    data-testid="environment-editor"
    @submit.prevent="save"
    @keydown.esc.stop="emit('done')"
  >
    <p class="text-sm font-medium text-fg">
      {{ environment ? `Edit ${environment.name}` : 'New environment' }}
    </p>

    <div class="grid gap-4 sm:grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)]">
      <div>
        <label
          :for="ids.name"
          class="mb-1.5 block text-sm text-fg"
        >Name</label>
        <Input
          :id="ids.name"
          ref="nameInput"
          v-model="form.name"
          placeholder="Production"
          :disabled="saving"
        />
      </div>
      <div>
        <label
          :for="ids.description"
          class="mb-1.5 block text-sm text-fg"
        >Description <span class="text-fg-subtle">(optional)</span></label>
        <Input
          :id="ids.description"
          v-model="form.description"
          placeholder="Shown under the name in the environment menu"
          :disabled="saving"
        />
      </div>
    </div>

    <div>
      <label
        :for="ids.queues"
        class="mb-1.5 block text-sm text-fg"
      >Queues</label>
      <PatternField
        :id="ids.queues"
        v-model="form.queue_patterns"
        placeholder="prod-*, billing"
        :describedby="ids.queuesHelp"
        :disabled="saving"
      />
      <p
        :id="ids.queuesHelp"
        class="mt-1 text-xs text-fg-subtle"
        aria-live="polite"
        data-testid="queue-match"
      >
        {{ queueWords }}
      </p>
    </div>

    <div>
      <label
        :for="ids.workers"
        class="mb-1.5 block text-sm text-fg"
      >Workers</label>
      <PatternField
        :id="ids.workers"
        v-model="form.worker_patterns"
        placeholder="celery@prod-*"
        :describedby="ids.workersHelp"
        :disabled="saving"
      />
      <p
        :id="ids.workersHelp"
        class="mt-1 text-xs text-fg-subtle"
        aria-live="polite"
        data-testid="worker-match"
      >
        {{ workerWords }}
      </p>
    </div>

    <p class="text-sm text-fg-muted">
      {{ together }}
    </p>

    <div class="flex items-start gap-2.5">
      <Checkbox
        :id="ids.isDefault"
        :checked="form.is_default"
        class="mt-0.5"
        :disabled="saving"
        @update:checked="form.is_default = $event === true"
      />
      <div class="min-w-0">
        <label
          :for="ids.isDefault"
          class="text-sm text-fg"
        >Default environment</label>
        <p class="text-xs text-fg-subtle">
          A browser opening Kanchi for the first time shows this environment.<template v-if="replacedDefault">
            {{ replacedDefault }} stops being the default.
          </template>
        </p>
      </div>
    </div>

    <p
      v-if="problem"
      class="break-words text-sm text-danger"
      role="alert"
    >
      {{ problem }}
    </p>

    <div class="flex flex-wrap items-center gap-2">
      <Button
        type="submit"
        variant="primary"
        :disabled="!canSave"
      >
        {{ saving ? 'Saving…' : environment ? 'Save environment' : 'Add environment' }}
      </Button>
      <Button
        type="button"
        variant="ghost"
        :disabled="saving"
        @click="emit('done')"
      >
        Cancel
      </Button>
    </div>
  </form>
</template>
