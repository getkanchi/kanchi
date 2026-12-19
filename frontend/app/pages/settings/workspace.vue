<script setup lang="ts">
/**
 * Settings, in sections: environments, how long Kanchi keeps history and when it cleans up (a
 * cleanup on demand is counted first, then removed: rule 13), the Slack webhooks workflows post
 * through, the connection, and the theme. Each section has its title and purpose on the left and
 * its controls on the right. Nothing on the page opens a dialog. The page is red only when the
 * last automatic cleanup failed.
 */
import { ArrowUpRight } from 'lucide-vue-next'
import { computed, onMounted, reactive, ref, watch } from 'vue'
import StatusIcon from '~/components/StatusIcon.vue'
import AgentConnectionDetails from '~/components/AgentConnectionDetails.vue'
import EnvironmentsPanel from '~/components/settings/EnvironmentsPanel.vue'
import SettingRow from '~/components/settings/SettingRow.vue'
import SettingsSection from '~/components/settings/SettingsSection.vue'
import SegmentedControl from '~/components/common/SegmentedControl.vue'
import Select from '~/components/common/Select.vue'
import WorkflowSlackConfigPanel from '~/components/workflows/WorkflowSlackConfigPanel.vue'
import { Button } from '~/components/ui/button'
import { Input } from '~/components/ui/input'
import { Switch } from '~/components/ui/switch'
import { useConfigStore } from '~/stores/config'
import { useTheme, type Theme } from '~/composables/useTheme'
import { useAppVersion } from '~/composables/useAppVersion'
import type { DataRetentionConfig, RetentionCleanupResponse, RetentionScheduleConfig } from '~/services/apiClient'
import { WEEKDAYS, cleanupLine, lastCleanupWords, rowsWords, utcTimeWords } from '~/utils/settingsRules'

const configStore = useConfigStore()
const { status } = useSystemStatus()
const { theme, setTheme } = useTheme()
const { displayVersion, changelogUrl } = useAppVersion()

/** The windows: what is kept, and for how many days. */
const retentionFields: Array<{ key: keyof DataRetentionConfig, label: string, help: string }> = [
  {
    key: 'task_successful_days',
    label: 'Successful runs',
    help: 'With their events, progress and steps.',
  },
  {
    key: 'task_unsuccessful_days',
    label: 'Failed runs',
    help: 'Failed, retried, revoked or orphaned. Usually kept longer, for looking back at what broke.',
  },
  {
    key: 'worker_events_days',
    label: 'Worker events and workflow runs',
    help: 'Workers coming and going, and every workflow run.',
  },
]

const retentionForm = reactive<DataRetentionConfig>({
  task_successful_days: 14,
  task_unsuccessful_days: 30,
  worker_events_days: 30,
  workflow_executions_days: 30,
  task_daily_stats_days: 365,
  inactive_sessions_days: 30,
})
const scheduleForm = reactive<RetentionScheduleConfig>({
  enabled: false,
  preset: 'daily',
  hour: 3,
  minute: 0,
  weekday: 0,
  month_day: 1,
  timezone: 'UTC',
})
const scheduleEnabled = ref(false)
const isSaving = ref(false)
const saveMessage = ref('')
const saveStatus = ref<'success' | 'error' | ''>('')
const cleanupRunning = ref(false)
const cleanupMode = ref<'dry' | 'live' | null>(null)
const cleanupResult = ref<RetentionCleanupResponse | null>(null)
const cleanupError = ref('')
const savedRetentionSnapshot = ref('')
const savedScheduleSnapshot = ref('')
const cleanupSection = ref<HTMLElement | null>(null)
const hourOptions = Array.from({ length: 24 }, (_, index) => index)
const minuteOptions = Array.from({ length: 60 }, (_, index) => index)
const monthDayOptions = Array.from({ length: 31 }, (_, index) => index + 1)
const PRESETS = [
  { value: 'hourly', label: 'hour' },
  { value: 'daily', label: 'day' },
  { value: 'weekly', label: 'week' },
  { value: 'monthly', label: 'month' },
]
const THEMES: Array<{ value: Theme, label: string }> = [
  { value: 'dark', label: 'Dark' },
  { value: 'light', label: 'Light' },
  { value: 'system', label: 'Like the system' },
]

const isLoading = computed(() => configStore.isLoading)
const loadError = computed(() => configStore.error)
const line = computed(() => (configStore.config
  ? cleanupLine(configStore.retentionSchedule, configStore.retentionLastRun)
  : null))
const localTime = computed(() => {
  const words = utcTimeWords(Number(scheduleForm.hour ?? 0), Number(scheduleForm.minute ?? 0))
  const here = words.match(/\((.+) here\)/)
  return here ? `${here[1]} here` : null
})
/** The automatic cleanup row's help: what on and off mean, and what the last cleanup did. */
const automaticHelp = computed(() => {
  const what = scheduleEnabled.value
    ? 'Removes history older than these windows.'
    : 'Off: history stays until someone cleans it up.'
  const last = configStore.config ? lastCleanupWords(configStore.retentionLastRun, new Date(), 'cleanup') : null
  return last ? `${what} ${last}` : what
})
const hasUnsavedChanges = computed(() => {
  return retentionSnapshot() !== savedRetentionSnapshot.value
    || scheduleSnapshot() !== savedScheduleSnapshot.value
})

function syncFormFromStore() {
  Object.assign(retentionForm, configStore.dataRetention)
  retentionForm.workflow_executions_days = retentionForm.worker_events_days
  Object.assign(scheduleForm, configStore.retentionSchedule)
  scheduleEnabled.value = configStore.retentionSchedule.enabled ?? false
  markFormSaved()
}

function resetRetentionForm() {
  syncFormFromStore()
  saveMessage.value = ''
  saveStatus.value = ''
}

function formatTwoDigit(value: number) {
  return String(value).padStart(2, '0')
}

function normalizeRetentionConfig(config: DataRetentionConfig): Required<DataRetentionConfig> {
  const workerEventsDays = Number(config.worker_events_days ?? 30)
  return {
    task_successful_days: Number(config.task_successful_days ?? 14),
    task_unsuccessful_days: Number(config.task_unsuccessful_days ?? 30),
    worker_events_days: workerEventsDays,
    workflow_executions_days: workerEventsDays,
    task_daily_stats_days: Number(config.task_daily_stats_days ?? 365),
    inactive_sessions_days: Number(config.inactive_sessions_days ?? 30),
  }
}

function normalizeScheduleConfig(config: RetentionScheduleConfig): Record<string, boolean | number | string> {
  const enabled = Boolean(config.enabled)
  const preset = config.preset ?? 'daily'
  const normalized: Record<string, boolean | number | string> = {
    enabled,
  }

  if (!enabled) {
    return normalized
  }

  normalized.preset = preset
  normalized.minute = Number(config.minute ?? 0)
  normalized.timezone = config.timezone ?? 'UTC'

  if (preset !== 'hourly') {
    normalized.hour = Number(config.hour ?? 3)
  }
  if (preset === 'weekly') {
    normalized.weekday = Number(config.weekday ?? 0)
  }
  if (preset === 'monthly') {
    normalized.month_day = Number(config.month_day ?? 1)
  }

  return normalized
}

function retentionSnapshot() {
  return JSON.stringify(normalizeRetentionConfig(retentionForm))
}

function scheduleSnapshot() {
  return JSON.stringify(normalizeScheduleConfig({ ...scheduleForm, enabled: scheduleEnabled.value }))
}

function markFormSaved() {
  savedRetentionSnapshot.value = retentionSnapshot()
  savedScheduleSnapshot.value = scheduleSnapshot()
}

async function saveRetention() {
  try {
    isSaving.value = true
    saveMessage.value = ''
    saveStatus.value = ''
    await configStore.updateDataRetention({
      ...retentionForm,
      workflow_executions_days: retentionForm.worker_events_days,
    })
    await configStore.updateRetentionSchedule({ ...scheduleForm, enabled: scheduleEnabled.value })
    markFormSaved()
    // A count made under the old windows no longer says what a cleanup would remove.
    cleanupResult.value = null
    saveMessage.value = 'Saved.'
    saveStatus.value = 'success'
  } catch (err) {
    saveMessage.value = err instanceof Error ? err.message : 'Kanchi could not save the settings.'
    saveStatus.value = 'error'
  } finally {
    isSaving.value = false
  }
}

async function executeCleanup(dryRun: boolean) {
  if (hasUnsavedChanges.value) {
    cleanupError.value = 'Save your changes first: a cleanup uses the saved windows.'
    return
  }

  try {
    cleanupRunning.value = true
    cleanupMode.value = dryRun ? 'dry' : 'live'
    cleanupError.value = ''
    cleanupResult.value = await configStore.runRetentionCleanup(dryRun)
  } catch (err) {
    cleanupError.value = err instanceof Error ? err.message : 'The cleanup request failed.'
  } finally {
    cleanupRunning.value = false
  }
}

async function previewCleanup() {
  cleanupSection.value?.scrollIntoView({ block: 'start', behavior: 'smooth' })
  await executeCleanup(true)
}

async function runCleanup() {
  await executeCleanup(false)
}

// The environment menu's "Manage environments" opens #environments, from any page or this one.
const route = useRoute()
function showSection() {
  if (route.hash) document.getElementById(route.hash.slice(1))?.scrollIntoView({ block: 'start' })
}
watch(() => route.hash, showSection)

onMounted(async () => {
  showSection()
  if (!configStore.config) {
    await configStore.fetchConfig()
  }
  syncFormFromStore()
})
</script>

<template>
  <div class="max-w-[880px] pb-10">
    <header class="flex min-h-[52px] items-center first:-mt-6">
      <h1 class="text-base font-semibold tracking-title text-fg">
        Settings
      </h1>
    </header>

    <!-- Red only when the last automatic cleanup failed: history then grows until someone looks. -->
    <section
      v-if="line?.tone === 'red'"
      aria-label="Cleanup"
      data-testid="settings-state"
      class="mb-4 mt-3 grid grid-cols-[22px_minmax(0,1fr)] items-start gap-x-3 sm:grid-cols-[22px_minmax(0,1fr)_auto]"
    >
      <span class="mt-[3px] [&_svg]:size-[22px]"><StatusIcon status="failed" /></span>
      <div class="min-w-0">
        <p class="text-lg font-medium text-fg">
          {{ line.title }}<span
            v-if="line.at"
            class="font-normal text-fg-muted"
          > at {{ line.at }}</span>
        </p>
        <p
          v-if="line.why"
          class="mt-0.5 break-words text-sm text-fg-muted"
        >
          {{ line.why }}
        </p>
      </div>
      <Button
        class="col-start-2 mt-3 justify-self-start sm:col-start-3 sm:mt-0"
        variant="primary"
        :disabled="cleanupRunning || hasUnsavedChanges"
        @click="previewCleanup"
      >
        Preview a cleanup
      </Button>
    </section>

    <p
      v-if="loadError"
      class="mt-3 text-sm text-danger"
      role="alert"
    >
      Kanchi could not load the settings: {{ loadError }}
    </p>

    <div>
      <SettingsSection
        id="environments"
        title="Environments"
      >
        <template #description>
          Each shows only the queues and workers its patterns match. Pick one at the top of the sidebar.
        </template>
        <EnvironmentsPanel />
      </SettingsSection>

      <SettingsSection
        id="history"
        title="History"
      >
        <template #description>
          How long Kanchi keeps what it records, and when it removes what is older.
        </template>

        <form
          class="overflow-hidden rounded-2xl bg-raised shadow-raised"
          @submit.prevent="saveRetention"
        >
          <div class="divide-y divide-line-subtle">
            <SettingRow
              v-for="field in retentionFields"
              :key="field.key"
              :label="field.label"
              :for="field.key"
              :help="field.help"
            >
              <Input
                :id="field.key"
                v-model.number="retentionForm[field.key]"
                type="number"
                min="1"
                max="3650"
                class="w-[72px] text-right tabular-nums"
                :disabled="isSaving || isLoading"
              />
              <span class="w-8">days</span>
            </SettingRow>

            <SettingRow
              label="Clean up automatically"
              for="automatic-cleanup"
              :help="automaticHelp"
            >
              <Switch
                id="automatic-cleanup"
                :model-value="scheduleEnabled"
                :disabled="isSaving || isLoading"
                @update:model-value="scheduleEnabled = $event"
              />
            </SettingRow>

            <!-- The schedule as one sentence, in UTC as it is stored. -->
            <SettingRow
              v-if="scheduleEnabled"
              label="When"
              short-label
              for="cleanup-schedule"
              :help="scheduleForm.preset === 'monthly' ? 'Days past the end of a month run on that month\'s last day.' : null"
            >
              <span>Every</span>
              <Select
                id="cleanup-schedule"
                v-model="scheduleForm.preset"
                aria-label="How often"
                :disabled="isSaving || isLoading"
              >
                <option
                  v-for="preset in PRESETS"
                  :key="preset.value"
                  :value="preset.value"
                >
                  {{ preset.label }}
                </option>
              </Select>
              <template v-if="scheduleForm.preset === 'weekly'">
                <span>on</span>
                <Select
                  id="cleanup-run-weekday"
                  :model-value="scheduleForm.weekday"
                  aria-label="Weekday"
                  :disabled="isSaving || isLoading"
                  @update:model-value="scheduleForm.weekday = Number($event)"
                >
                  <option
                    v-for="(day, index) in WEEKDAYS"
                    :key="day"
                    :value="index"
                  >
                    {{ day }}
                  </option>
                </Select>
              </template>
              <template v-if="scheduleForm.preset === 'monthly'">
                <span>on day</span>
                <Select
                  id="cleanup-run-month-day"
                  :model-value="scheduleForm.month_day"
                  aria-label="Day of month"
                  :disabled="isSaving || isLoading"
                  @update:model-value="scheduleForm.month_day = Number($event)"
                >
                  <option
                    v-for="day in monthDayOptions"
                    :key="day"
                    :value="day"
                  >
                    {{ day }}
                  </option>
                </Select>
              </template>
              <template v-if="scheduleForm.preset !== 'hourly'">
                <span>at</span>
                <Select
                  id="cleanup-run-hour"
                  :model-value="scheduleForm.hour"
                  aria-label="Hour"
                  :disabled="isSaving || isLoading"
                  @update:model-value="scheduleForm.hour = Number($event)"
                >
                  <option
                    v-for="hour in hourOptions"
                    :key="hour"
                    :value="hour"
                  >
                    {{ formatTwoDigit(hour) }}
                  </option>
                </Select>
                <span>:</span>
              </template>
              <span v-else>at minute</span>
              <Select
                id="cleanup-run-minute"
                :model-value="scheduleForm.minute"
                aria-label="Minute"
                :disabled="isSaving || isLoading"
                @update:model-value="scheduleForm.minute = Number($event)"
              >
                <option
                  v-for="minute in minuteOptions"
                  :key="minute"
                  :value="minute"
                >
                  {{ formatTwoDigit(minute) }}
                </option>
              </Select>
              <span v-if="scheduleForm.preset !== 'hourly'">UTC<template v-if="localTime">, {{ localTime }}</template></span>
            </SettingRow>
          </div>

          <!-- Save shows only with something to save, at the panel's foot. -->
          <div
            v-if="hasUnsavedChanges || saveMessage"
            class="flex flex-wrap items-center justify-end gap-2 border-t border-line-subtle px-[18px] py-2.5"
          >
            <span
              v-if="saveMessage"
              role="status"
              :class="['mr-auto text-sm', saveStatus === 'error' ? 'text-danger' : 'text-fg-muted']"
            >{{ saveMessage }}</span>
            <span
              v-else
              class="mr-auto text-sm text-fg-muted"
            >Not saved yet.</span>
            <Button
              v-if="hasUnsavedChanges"
              type="button"
              variant="ghost"
              :disabled="isSaving || isLoading"
              @click="resetRetentionForm"
            >
              Undo changes
            </Button>
            <Button
              v-if="hasUnsavedChanges"
              type="submit"
              variant="primary"
              :disabled="isSaving || isLoading"
            >
              {{ isSaving ? 'Saving…' : 'Save' }}
            </Button>
          </div>
        </form>

        <!-- A cleanup now: counted first, then removed. Nothing asks whether you are sure. -->
        <div
          ref="cleanupSection"
          class="mt-3 scroll-mt-6 overflow-hidden rounded-2xl bg-raised shadow-raised"
        >
          <SettingRow
            label="Clean up now"
            :help="hasUnsavedChanges ? 'Save your changes first: a cleanup uses the saved windows.' : 'Counts what is older than the saved windows. Nothing is removed until you remove it.'"
          >
            <Button
              variant="outline"
              :disabled="cleanupRunning || hasUnsavedChanges"
              @click="previewCleanup"
            >
              {{ cleanupRunning && cleanupMode === 'dry' ? 'Counting…' : cleanupResult?.dry_run ? 'Count again' : 'Preview cleanup' }}
            </Button>
          </SettingRow>

          <p
            v-if="cleanupError"
            class="border-t border-line-subtle px-[18px] py-3 text-sm text-danger"
            role="alert"
          >
            {{ cleanupError }}
          </p>

          <div
            v-if="cleanupResult"
            class="border-t border-line-subtle px-[18px] py-3"
            data-testid="cleanup-result"
          >
            <p class="text-sm text-fg">
              <template v-if="cleanupResult.dry_run">
                {{ cleanupResult.total_deleted ? `A cleanup now would remove ${rowsWords(cleanupResult.total_deleted)}.` : 'Nothing is old enough to remove.' }}
              </template>
              <template v-else>
                Removed {{ rowsWords(cleanupResult.total_deleted) }}.
              </template>
            </p>
            <table
              v-if="cleanupResult.total_deleted"
              class="mt-3 w-full text-sm"
            >
              <thead>
                <tr class="text-left text-xs text-fg-subtle">
                  <th class="pb-1.5 pr-4 font-normal">
                    What
                  </th>
                  <th class="pb-1.5 pr-4 font-normal">
                    Older than
                  </th>
                  <th class="pb-1.5 text-right font-normal">
                    Rows
                  </th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="result in cleanupResult.results"
                  :key="result.key"
                  class="border-t border-line-subtle"
                >
                  <td class="py-1.5 pr-4 text-fg">
                    {{ result.label }}
                  </td>
                  <td class="py-1.5 pr-4 tabular-nums text-fg-muted">
                    {{ result.retention_days }} days
                  </td>
                  <td class="py-1.5 text-right tabular-nums text-fg-muted">
                    {{ rowsWords(result.deleted).replace(/ rows?$/, '') }}
                  </td>
                </tr>
              </tbody>
            </table>
            <div
              v-if="cleanupResult.dry_run && cleanupResult.total_deleted"
              class="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1"
            >
              <Button
                variant="destructive"
                :disabled="cleanupRunning"
                @click="runCleanup"
              >
                {{ cleanupRunning && cleanupMode === 'live' ? 'Removing…' : `Remove ${rowsWords(cleanupResult.total_deleted)}` }}
              </Button>
              <span class="text-xs text-fg-subtle">Removed rows cannot be brought back. A few more may have aged out since the count.</span>
            </div>
          </div>
        </div>
      </SettingsSection>

      <SettingsSection
        id="slack"
        title="Slack"
      >
        <template #description>
          Workflows post to Slack through these webhooks.
        </template>
        <WorkflowSlackConfigPanel
          :active="true"
          :enable-selection="false"
        />
      </SettingsSection>

      <SettingsSection
        id="connection"
        title="Connection"
      >
        <template #description>
          {{ status.detail }}
        </template>
        <div class="rounded-2xl bg-raised p-[18px] shadow-raised">
          <AgentConnectionDetails wide />
        </div>
      </SettingsSection>

      <SettingsSection
        id="appearance"
        title="Appearance"
      >
        <template #description>
          For this browser only.
        </template>
        <div class="overflow-hidden rounded-2xl bg-raised shadow-raised">
          <SettingRow label="Theme">
            <SegmentedControl
              label="Theme"
              :options="THEMES"
              :model-value="theme"
              @update:model-value="setTheme"
            />
          </SettingRow>
        </div>
      </SettingsSection>
    </div>

    <footer class="mt-4 flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line-subtle pt-5 text-sm text-fg-subtle">
      <span>Kanchi {{ displayVersion }}</span>
      <a
        href="https://github.com/getkanchi/kanchi"
        target="_blank"
        rel="noreferrer"
        class="inline-flex items-center gap-0.5 hover:text-fg"
      >Source on GitHub<ArrowUpRight
        class="size-3.5"
        aria-hidden="true"
      /></a>
      <a
        :href="changelogUrl"
        target="_blank"
        rel="noreferrer"
        class="inline-flex items-center gap-0.5 hover:text-fg"
      >Changelog<ArrowUpRight
        class="size-3.5"
        aria-hidden="true"
      /></a>
    </footer>
  </div>
</template>
