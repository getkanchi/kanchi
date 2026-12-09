<template>
  <div>
    <div
      v-if="param.kind === 'boolean'"
      class="flex items-center justify-between gap-3"
    >
      <div>
        <label
          :for="inputId"
          class="text-xs font-medium text-text-primary"
        >{{ param.label }}</label>
        <p
          v-if="param.help"
          class="text-xs text-text-muted"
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
        class="text-xs font-medium text-text-secondary mb-1.5 block"
      >
        {{ param.label }}{{ param.required ? ' *' : '' }}
      </label>

      <div
        v-if="param.kind === 'config'"
        class="flex items-start gap-2"
      >
        <Select
          :id="inputId"
          :model-value="text"
          class="w-full h-9 text-sm"
          @update:model-value="emit('update:modelValue', String($event))"
        >
          <option
            disabled
            value=""
          >
            Select configuration
          </option>
          <option
            v-for="config in configs"
            :key="config.id"
            :value="config.id"
          >
            {{ config.name }}
          </option>
        </Select>
        <Button
          variant="outline"
          size="xs"
          class="h-9"
          @click="emit('manage')"
        >
          Manage
        </Button>
      </div>

      <Textarea
        v-else-if="param.kind === 'template'"
        :id="inputId"
        :model-value="text"
        :placeholder="param.placeholder"
        :rows="4"
        class="w-full font-mono text-xs"
        @update:model-value="emit('update:modelValue', $event)"
      />

      <Select
        v-else-if="param.kind === 'select'"
        :id="inputId"
        :model-value="text"
        class="w-full h-8 text-xs"
        size="sm"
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
        v-if="param.help"
        class="text-xs text-text-muted mt-1"
      >
        {{ param.help }}
      </p>
    </template>
  </div>
</template>

<script setup lang="ts">
import { computed } from 'vue'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { Switch } from '~/components/ui/switch'
import { Textarea } from '~/components/ui/textarea'
import Select from '~/components/common/Select.vue'
import type { ActionConfigDefinition, ActionParamMetadata } from '~/types/workflow'

const props = defineProps<{
  param: ActionParamMetadata
  modelValue?: string | number | boolean | null
  configs: ActionConfigDefinition[]
  triggerType?: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: unknown]
  'manage': []
}>()

const inputId = computed(() => `action-param-${props.param.name}`)
const text = computed(() => (typeof props.modelValue === 'boolean' ? '' : props.modelValue ?? ''))

function onNumber(raw: string) {
  // An empty box means "not set": the server then uses the declared default.
  emit('update:modelValue', raw.trim() === '' ? undefined : Number(raw))
}
</script>
