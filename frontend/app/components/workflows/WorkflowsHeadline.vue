<script setup lang="ts">
/**
 * The workflow list's one sentence under the title (design rule 20), as the other pages say
 * theirs. Which sentence is chosen is workflowRules.workflowHeadline(); this says it and ends a
 * red one with its action, as a link.
 */
import { computed } from 'vue'
import StatusIcon from '~/components/StatusIcon.vue'
import type { WorkflowDefinition } from '~/types/workflow'
import { formatShortTime } from '~/utils/taskFormat'
import {
  failedCountWords,
  finishedRuns,
  lastRunAt,
  namesWords,
  onWords,
  runLink,
  workflowHeadline,
} from '~/utils/workflowRules'

const props = defineProps<{ workflows: WorkflowDefinition[] }>()

const line = computed(() => workflowHeadline(props.workflows))

/** A sentence in parts: workflow names in bold, the rest plain. */
type Part = string | { b: string }

const said = computed<{ icon: 'failed' | 'calm' | 'quiet', parts: Part[], why?: string | null, to?: ReturnType<typeof runLink> | null } | null>(() => {
  const l = line.value
  if (!l) return null
  if (l.kind === 'failing') {
    // Names are sentences of their own ("Retry the sync after a timeout"): quoted, they read as names.
    const names = l.failing.map(w => `“${w.name}”`)
    const one = l.failing.length === 1 ? l.failing[0]! : null
    if (one) {
      const why = finishedRuns(one.recent_runs)[0]?.error_message ?? null
      return { icon: 'failed', parts: [{ b: names[0]! }, ' failed on its last run.', ` ${failedCountWords(one)}`], why, to: runLink(one) }
    }
    if (names.length === 2) return { icon: 'failed', parts: [{ b: names[0]! }, ' and ', { b: names[1]! }, ' failed on their last runs.'] }
    return { icon: 'failed', parts: [`${names.length} workflows failed on their last runs: ${namesWords(names)}.`] }
  }
  if (l.kind === 'calm') {
    return { icon: 'calm', parts: [`No workflow failed on its last run. ${onWords(l.on, l.total)} The last one ran at ${formatShortTime(lastRunAt(l.last))}: `, { b: l.last.name }, '.'] }
  }
  if (l.kind === 'idle') return { icon: 'quiet', parts: [`No workflow has run yet. ${onWords(l.on, l.total)} Each runs when its trigger arrives.`] }
  if (l.kind === 'off') return { icon: 'quiet', parts: [`${l.total === 1 ? 'The only workflow is off' : `All ${l.total} workflows are off`}. Nothing runs until one is switched on.`] }
  return null
})
</script>

<template>
  <section
    v-if="said"
    aria-label="Current state"
    data-testid="workflows-headline"
    :data-kind="line?.kind"
    class="flex items-start gap-2 pb-3.5 text-base leading-5 text-fg"
  >
    <span class="mt-[2px] flex shrink-0 [&_svg]:size-4">
      <StatusIcon
        v-if="said.icon === 'failed'"
        status="failed"
      />
      <svg
        v-else-if="said.icon === 'calm'"
        viewBox="0 0 16 16"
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
    </span>
    <div class="min-w-0">
      <p class="[overflow-wrap:anywhere]">
        <template
          v-for="(part, i) in said.parts"
          :key="i"
        >
          <b
            v-if="typeof part !== 'string'"
            class="font-medium"
          >{{ part.b }}</b><span v-else>{{ part }}</span>
        </template>
        <template v-if="said.to">
          {{ ' ' }}
          <NuxtLink
            :to="said.to"
            class="ml-0.5 whitespace-nowrap underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle"
          >
            Show the run
          </NuxtLink>
        </template>
      </p>
      <p
        v-if="said.why"
        class="mt-0.5 line-clamp-2 max-w-[84ch] text-fg-muted [overflow-wrap:anywhere]"
        :title="said.why"
      >
        {{ said.why }}
      </p>
    </div>
  </section>
</template>
