<template>
  <div>
    <div
      v-if="param.kind === 'boolean'"
      class="flex items-center justify-between gap-3"
    >
      <div>
        <label
          :for="inputId"
          class="text-sm text-fg"
        >{{ param.label }}</label>
        <p
          v-if="param.help"
          class="text-xs text-fg-subtle"
        >
          {{ param.help }}
        </p>
      </div>
      <Switch
        :id="inputId"
        :aria-label="param.label"
        :model-value="Boolean(modelValue)"
        @update:model-value="emit('update:modelValue', $event)"
      />
    </div>

    <template v-else>
      <label
        :for="inputId"
        class="mb-1.5 block text-sm text-fg"
      >
        {{ param.label }}<span
          v-if="!param.required"
          class="text-fg-subtle"
        > (optional)</span>
      </label>

      <!-- A saved webhook, or a new one added in place; changing and deleting them is in Settings. -->
      <div v-if="param.kind === 'config'">
        <Select
          :id="inputId"
          :model-value="creating ? NEW : text"
          class="w-full"
          @update:model-value="pickConfig(String($event))"
        >
          <option
            disabled
            value=""
          >
            {{ configs.length ? 'Choose one' : 'None saved yet' }}
          </option>
          <option
            v-for="config in configs"
            :key="config.id"
            :value="config.id"
          >
            {{ config.name }}
          </option>
          <option
            v-if="isSlack"
            :value="NEW"
          >
            New webhook…
          </option>
        </Select>
        <p
          v-if="param.help || isSlack"
          class="mt-1 text-xs text-fg-subtle"
        >
          {{ param.help }}
          <NuxtLink
            v-if="isSlack"
            to="/settings/workspace#slack"
            class="whitespace-nowrap text-fg-muted underline decoration-line underline-offset-[3px] hover:text-fg"
          >Manage webhooks in Settings</NuxtLink>
        </p>
        <SlackWebhookForm
          v-if="creating"
          compact
          class="mt-3 space-y-3 rounded-xl px-3.5 py-3 shadow-ring"
          @saved="created"
          @cancel="stopCreating"
        />
      </div>

      <Textarea
        v-else-if="param.kind === 'template'"
        :id="inputId"
        :model-value="text"
        :placeholder="param.placeholder"
        :rows="4"
        class="w-full font-mono text-xs tracking-mono"
        @update:model-value="emit('update:modelValue', $event)"
      />

      <Select
        v-else-if="param.kind === 'select'"
        :id="inputId"
        :model-value="text"
        class="w-full"
        @update:model-value="emit('update:modelValue', String($event))"
      >
        <option
          v-for="option in param.options || []"
          :key="option.value"
          :value="option.value"
        >
          {{ option.label }}
        </option>
      </Select>

      <Input
        v-else-if="param.kind === 'number'"
        :id="inputId"
        :value="text"
        type="number"
        :min="param.minimum"
        :max="param.maximum"
        :step="param.integer ? 1 : 'any'"
        :placeholder="param.placeholder"
        class="w-full"
        @input="onNumber(($event.target as HTMLInputElement).value)"
      />

      <Input
        v-else
        :id="inputId"
        :value="text"
        :placeholder="param.placeholder"
        class="w-full"
        @input="emit('update:modelValue', ($event.target as HTMLInputElement).value)"
      />

      <p
        v-if="param.help && param.kind !== 'config'"
        class="mt-1 text-xs text-fg-subtle"
      >
        {{ param.help }}
      </p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { Input } from '~/components/ui/input'
import { Switch } from '~/components/ui/switch'
import { Textarea } from '~/components/ui/textarea'
import Select from '~/components/common/Select.vue'
import SlackWebhookForm from '~/components/workflows/SlackWebhookForm.vue'
import type { ActionConfigDefinition, ActionParamMetadata } from '~/types/workflow'

const props = defineProps<{
  param: ActionParamMetadata
  modelValue?: string | number | boolean | null
  configs: ActionConfigDefinition[]
  triggerType?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: unknown]
}>()

/** The webhook select's own choice that opens the form for a new one. */
const NEW = '__new__'

const inputId = computed(() => `action-param-${props.param.name}`)
const text = computed(() => (typeof props.modelValue === 'boolean' ? '' : props.modelValue ?? ''))
const isSlack = computed(() => props.param.kind === 'config' && props.param.config_type === 'slack.notify')
const creating = ref(false)

function onNumber(raw: string) {
  // An empty box means "not set": the server then uses the declared default.
  emit('update:modelValue', raw.trim() === '' ? undefined : Number(raw))
}

function pickConfig(value: string) {
  if (value === NEW) {
    creating.value = true
    return
  }
  creating.value = false
  emit('update:modelValue', value)
}

async function stopCreating() {
  creating.value = false
  await nextTick()
  document.getElementById(inputId.value)?.focus()
}

/** A webhook saved here is the one this action posts through. */
function created(config: ActionConfigDefinition) {
  if (config.id) emit('update:modelValue', config.id)
  void stopCreating()
}
</script>
