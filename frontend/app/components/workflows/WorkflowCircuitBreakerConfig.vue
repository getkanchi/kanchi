<template>
  <div>
    <div class="flex items-start gap-3">
      <Switch
        id="workflow-breaker"
        class="mt-0.5"
        :model-value="on"
        @update:model-value="toggleEnabled"
      />
      <div class="min-w-0">
        <label
          for="workflow-breaker"
          class="text-sm text-fg"
        >Limit runs for the same {{ subject }}</label>
        <p class="text-xs text-fg-subtle">
          A retry chain or a flapping worker then sets it off a few times, not on every event.
        </p>
      </div>
    </div>

    <!-- The limit as the sentence the workflow's page will say. -->
    <div
      v-if="config && on"
      class="mt-3 sm:pl-[46px]"
    >
      <div class="flex flex-wrap items-center gap-x-2 gap-y-2 text-sm text-fg-muted">
        <span>At most</span>
        <Input
          :value="config.max_executions"
          type="number"
          min="1"
          class="w-16"
          aria-label="Most runs"
          @input="updateMaxExecutions(($event.target as HTMLInputElement).value)"
        />
        <span>{{ config.max_executions === 1 ? 'run' : 'runs' }} per</span>
        <Input
          :value="config.window_seconds"
          type="number"
          min="1"
          class="w-20"
          aria-label="Seconds"
          @input="updateWindowSeconds(($event.target as HTMLInputElement).value)"
        />
        <span>seconds for each</span>
        <Select
          :model-value="config.context_field || ''"
          aria-label="Counted for each"
          @update:model-value="(value) => updateContextField(String(value))"
        >
          <option value="">
            {{ BREAKER_WORDS[breakerField(null, triggerType)] }}
          </option>
          <option
            v-for="option in options"
            :key="option"
            :value="option"
          >
            {{ FIELD_LABELS[option] }}
          </option>
        </Select>
      </div>
      <p class="mt-1.5 text-xs text-fg-subtle">
        {{ HELP[breakerField(config.context_field, triggerType)] }}
      </p>
    </div>
  </div>
</template>

<script setup lang="ts">
/**
 * The circuit breaker: at most N runs per window for each task chain, worker or other value of
 * the event. Unset, the backend counts per task chain for task events and per worker for worker
 * events, so the first option names that.
 */
import { computed } from 'vue'
import { Switch } from '~/components/ui/switch'
import { Input } from '~/components/ui/input'
import Select from '~/components/common/Select.vue'
import type { CircuitBreakerConfig } from '~/types/workflow'
import { BREAKER_WORDS, breakerField } from '~/utils/workflowRules'

const props = defineProps<{
  config?: CircuitBreakerConfig
  triggerType?: string
}>()

const emit = defineEmits<{
  'update:config': [config?: CircuitBreakerConfig]
}>()

const on = computed(() => props.config?.enabled === true)
const subject = computed(() => BREAKER_WORDS[breakerField(props.config?.context_field, props.triggerType)])

/** The fields that can be counted per: those the trigger's events carry, besides the default. */
const options = computed(() => {
  const worker = props.triggerType?.startsWith('worker.')
  const fields = worker ? ['hostname', 'worker_name'] : ['root_id', 'task_id', 'task_name', 'queue', 'routing_key', 'hostname']
  const auto = breakerField(null, props.triggerType)
  return fields.filter(field => field !== auto || props.config?.context_field === field)
})

const FIELD_LABELS: Record<string, string> = {
  root_id: 'task chain (root ID)',
  task_id: 'task (task ID)',
  task_name: 'task name',
  hostname: 'worker (hostname)',
  worker_name: 'worker name',
  queue: 'queue',
  routing_key: 'routing key',
}

const HELP: Record<string, string> = {
  root_id: 'A task and its retries count as one chain.',
  task_id: 'Each retry is a new task, so a retry chain can set it off once per retry.',
  task_name: 'Every run of a task counts together, whatever its arguments.',
  hostname: 'Each worker counts on its own.',
  worker_name: 'Each worker counts on its own.',
  queue: 'Each queue counts on its own. Only task-sent events carry it.',
  routing_key: 'Each routing key counts on its own. Only task-sent events carry it.',
}

function toggleEnabled(checked: boolean) {
  emit('update:config', checked
    ? { enabled: true, max_executions: 1, window_seconds: 300, context_field: undefined }
    : undefined)
}

function updateContextField(value: string) {
  if (!props.config) return
  emit('update:config', { ...props.config, context_field: value === '' ? undefined : value })
}

function updateMaxExecutions(value: string) {
  const num = parseInt(value, 10)
  if (props.config && !isNaN(num) && num >= 1) emit('update:config', { ...props.config, max_executions: num })
}

function updateWindowSeconds(value: string) {
  const num = parseInt(value, 10)
  if (props.config && !isNaN(num) && num >= 1) emit('update:config', { ...props.config, window_seconds: num })
}
</script>
