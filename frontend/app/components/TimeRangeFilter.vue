<script setup lang="ts">
import { ref, computed, watch, useId } from 'vue'
import type { Ref } from 'vue'
import { CalendarDays, ChevronLeft, ChevronRight, X } from 'lucide-vue-next'
import { Popover, PopoverContent, PopoverTrigger } from '~/components/ui/popover'
import { Button } from '~/components/ui/button'
import IconButton from '~/components/common/IconButton.vue'
import { TimeInput } from '~/components/common'
import {
  RangeCalendarRoot,
  RangeCalendarCell,
  RangeCalendarCellTrigger,
  RangeCalendarGrid,
  RangeCalendarGridBody,
  RangeCalendarGridHead,
  RangeCalendarGridRow,
  RangeCalendarHeadCell,
  RangeCalendarHeader,
  RangeCalendarHeading,
  RangeCalendarNext,
  RangeCalendarPrev,
} from 'reka-ui'
import { CalendarDate } from '@internationalized/date'
import { cn } from '@/lib/utils'

export interface TimeRange {
  start: Date | null
  end: Date | null
}

interface TimeRangeFilterProps {
  modelValue?: TimeRange
  disabled?: boolean
}

const props = withDefaults(defineProps<TimeRangeFilterProps>(), {
  modelValue: () => ({ start: null, end: null }),
  disabled: false,
})

const emit = defineEmits<{
  'update:modelValue': [value: TimeRange]
  'disableLiveMode': []
}>()

const open = ref(false)
const id = useId()
const MONTH_BUTTON = 'inline-flex size-7 items-center justify-center rounded-lg text-fg-muted transition-colors duration-fast hover:bg-hover hover:text-fg'

// ref() unwraps CalendarDate into a structural type without its private
// fields, which reka-ui's DateValue no longer accepts; keep the class type.
const dateRange = ref({
  start: undefined,
  end: undefined,
}) as Ref<{ start: CalendarDate | undefined, end: CalendarDate | undefined }>

// Max date is today (disable future dates)
const maxDate = computed(() => {
  const today = new Date()
  return new CalendarDate(today.getFullYear(), today.getMonth() + 1, today.getDate())
})

const startTime = ref('00:00')
const endTime = ref('23:59')

watch(() => props.modelValue, (range) => {
  const { start, end } = range
  dateRange.value = {
    start: start ? new CalendarDate(start.getFullYear(), start.getMonth() + 1, start.getDate()) : undefined,
    end: end ? new CalendarDate(end.getFullYear(), end.getMonth() + 1, end.getDate()) : undefined,
  }
  startTime.value = start
    ? `${String(start.getHours()).padStart(2, '0')}:${String(start.getMinutes()).padStart(2, '0')}`
    : '00:00'
  endTime.value = end
    ? `${String(end.getHours()).padStart(2, '0')}:${String(end.getMinutes()).padStart(2, '0')}`
    : '23:59'
}, { immediate: true, deep: true })

// Display label for the button
const displayLabel = computed(() => {
  if (!props.modelValue.start || !props.modelValue.end) {
    return ''
  }

  const isSameDay
    = props.modelValue.start.getFullYear() === props.modelValue.end.getFullYear()
      && props.modelValue.start.getMonth() === props.modelValue.end.getMonth()
      && props.modelValue.start.getDate() === props.modelValue.end.getDate()

  const isDefaultTime
    = props.modelValue.start.getHours() === 0
      && props.modelValue.start.getMinutes() === 0
      && props.modelValue.end.getHours() === 23
      && props.modelValue.end.getMinutes() === 59

  const formatDate = (date: Date, includeTime: boolean) => {
    if (includeTime) {
      return date.toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
      })
    } else {
      return date.toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
      })
    }
  }

  // Single day selection
  if (isSameDay && isDefaultTime) {
    return formatDate(props.modelValue.start, false)
  } else if (isSameDay) {
    // Same day with different times
    const startTimeStr = props.modelValue.start.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
    })
    const endTimeStr = props.modelValue.end.toLocaleTimeString('en-US', {
      hour: '2-digit',
      minute: '2-digit',
    })
    return `${formatDate(props.modelValue.start, false)} (${startTimeStr} - ${endTimeStr})`
  }

  // Date range
  return `${formatDate(props.modelValue.start, !isDefaultTime)} - ${formatDate(props.modelValue.end, !isDefaultTime)}`
})

function parseTime(timeStr: string): { hour: number, minute: number } {
  const [hourStr, minuteStr] = timeStr.split(':')
  return {
    hour: Math.max(0, Math.min(23, parseInt(hourStr ?? '', 10) || 0)),
    minute: Math.max(0, Math.min(59, parseInt(minuteStr ?? '', 10) || 0)),
  }
}

function handleDateRangeChange(value: any) {
  if (value) {
    dateRange.value = {
      start: value.start,
      end: value.end,
    }
  }
}

function applyRange() {
  if (!dateRange.value.start) {
    return
  }

  const startTimeParsed = parseTime(startTime.value)
  const endTimeParsed = parseTime(endTime.value)

  const start = new Date(
    dateRange.value.start.year,
    dateRange.value.start.month - 1,
    dateRange.value.start.day,
    startTimeParsed.hour,
    startTimeParsed.minute,
    0,
    0,
  )

  // If no end date selected, use the start date
  const endDate = dateRange.value.end || dateRange.value.start

  const end = new Date(
    endDate.year,
    endDate.month - 1,
    endDate.day,
    endTimeParsed.hour,
    endTimeParsed.minute,
    0,
    0,
  )

  emit('update:modelValue', { start, end })
  open.value = false
}

function clearRange() {
  dateRange.value = {
    start: undefined,
    end: undefined,
  }
  startTime.value = '00:00'
  endTime.value = '23:59'

  emit('update:modelValue', { start: null, end: null })
  open.value = false
}

function handleButtonClick() {
  if (props.disabled) {
    emit('disableLiveMode')
  }
  open.value = true
}

function handleClearClick() {
  clearRange()
}
</script>

<template>
  <div class="flex items-center ">
    <Popover v-model:open="open">
      <PopoverTrigger as-child>
        <!-- Quiet until a range is set; then filled, like a pressed status button. -->
        <Button
          :variant="displayLabel ? 'default' : 'ghost'"
          class="justify-start text-left"
          @click="handleButtonClick"
        >
          <CalendarDays class="h-4 w-4" />
          {{ displayLabel || 'Select time range' }}
        </Button>
      </PopoverTrigger>
      <PopoverContent
        class="w-auto p-4"
        align="start"
      >
        <div
          class="space-y-4"
          @keydown.enter="applyRange"
        >
          <!-- Calendar -->
          <RangeCalendarRoot
            v-slot="{ grid, weekDays }"
            v-model="dateRange"
            locale="en-US"
            :number-of-months="1"
            :fixed-weeks="true"
            weekday-format="short"
            :week-starts-on="0"
            :max-value="maxDate"
            :class="cn('rounded-lg p-1')"
            @update:model-value="handleDateRangeChange"
          >
            <RangeCalendarHeader class="mb-3 flex items-center justify-between">
              <RangeCalendarPrev :class="MONTH_BUTTON">
                <ChevronLeft
                  class="size-4"
                  aria-hidden="true"
                />
              </RangeCalendarPrev>
              <RangeCalendarHeading class="text-sm font-medium text-fg" />
              <RangeCalendarNext :class="MONTH_BUTTON">
                <ChevronRight
                  class="size-4"
                  aria-hidden="true"
                />
              </RangeCalendarNext>
            </RangeCalendarHeader>
            <div>
              <RangeCalendarGrid
                v-for="month in grid"
                :key="month.value.toString()"
              >
                <RangeCalendarGridHead>
                  <RangeCalendarGridRow class="flex">
                    <RangeCalendarHeadCell
                      v-for="day in weekDays"
                      :key="day"
                      class="w-9 text-xs font-normal text-fg-subtle"
                    >
                      {{ day }}
                    </RangeCalendarHeadCell>
                  </RangeCalendarGridRow>
                </RangeCalendarGridHead>
                <RangeCalendarGridBody>
                  <RangeCalendarGridRow
                    v-for="(weekDates, index) in month.rows"
                    :key="`weekDate-${index}`"
                    class="mt-1 flex w-full"
                  >
                    <RangeCalendarCell
                      v-for="weekDate in weekDates"
                      :key="weekDate.toString()"
                      :date="weekDate"
                      class="relative p-0 text-center text-sm focus-within:relative focus-within:z-20 [&:has([data-selected])]:bg-selected [&:has([data-selection-start])]:rounded-l-lg [&:has([data-selection-end])]:rounded-r-lg first:[&:has([data-selected])]:rounded-l-lg last:[&:has([data-selected])]:rounded-r-lg"
                    >
                      <RangeCalendarCellTrigger
                        :day="weekDate"
                        :month="month.value"
                        :class="cn(
                          'inline-flex size-9 cursor-pointer items-center justify-center rounded-lg text-sm tabular-nums text-fg transition-colors duration-fast',
                          'hover:bg-hover focus-visible:outline focus-visible:outline-2 focus-visible:-outline-offset-1 focus-visible:outline-accent',
                          'data-[today]:font-semibold',
                          'data-[selection-start]:bg-solid data-[selection-start]:text-on-solid data-[selection-end]:bg-solid data-[selection-end]:text-on-solid',
                          'data-[outside-month]:text-fg-subtle',
                          'data-[disabled]:pointer-events-none data-[disabled]:text-fg-subtle data-[disabled]:opacity-40',
                        )"
                      >
                        {{ weekDate.day }}
                      </RangeCalendarCellTrigger>
                    </RangeCalendarCell>
                  </RangeCalendarGridRow>
                </RangeCalendarGridBody>
              </RangeCalendarGrid>
            </div>
          </RangeCalendarRoot>

          <!-- Time inputs -->
          <div class="flex items-center gap-3">
            <div class="flex-1">
              <label
                :for="id + '-start'"
                class="mb-1.5 block text-sm text-fg"
              >Start</label>
              <TimeInput
                :id="id + '-start'"
                v-model="startTime"
                class="w-full"
              />
            </div>
            <div class="flex-1">
              <label
                :for="id + '-end'"
                class="mb-1.5 block text-sm text-fg"
              >End</label>
              <TimeInput
                :id="id + '-end'"
                v-model="endTime"
                class="w-full"
              />
            </div>
          </div>

          <!-- Action buttons -->
          <div class="flex items-center justify-end gap-2">
            <Button
              variant="primary"
              @click="applyRange"
            >
              Apply
            </Button>
          </div>
        </div>
      </PopoverContent>
    </Popover>

    <IconButton
      v-if="modelValue.start && modelValue.end"
      :icon="X"
      size="sm"
      variant="ghost"
      aria-label="Clear time range"
      class="text-fg-muted hover:text-fg"
      @click="handleClearClick"
    />
  </div>
</template>

<style scoped>
/* Hide time input controls (clock icons) */
input[type="time"]::-webkit-calendar-picker-indicator {
  display: none;
}

input[type="time"]::-webkit-inner-spin-button,
input[type="time"]::-webkit-outer-spin-button {
  -webkit-appearance: none;
  margin: 0;
}

input[type="time"] {
  -moz-appearance: textfield;
}
</style>
