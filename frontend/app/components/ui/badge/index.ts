import type { VariantProps } from 'class-variance-authority'
import { cva } from 'class-variance-authority'

export { default as Badge } from './Badge.vue'

/**
 * A small chip. Task states are not chips: Badge draws them as their icon and word (TaskStatus),
 * grey unless the state needs a person (failed, orphaned: red icon, stronger word).
 */
export const TASK_STATUS_VARIANTS = ['success', 'failed', 'pending', 'running', 'retry', 'revoked', 'received', 'orphaned'] as const

export const badgeVariants = cva(
  'inline-flex hover:cursor-default items-center gap-1.5 whitespace-nowrap rounded-md text-xs font-normal transition-colors duration-fast focus:outline-none focus-visible:outline-2 focus-visible:outline-accent',
  {
    variants: {
      variant: {
        default: 'h-[22px] px-2 bg-solid text-on-solid',
        secondary: 'h-[22px] px-2 bg-fill text-fg-muted',
        destructive: 'h-[22px] px-2 bg-danger-bg text-danger shadow-[inset_0_0_0_1px_var(--danger-border)]',
        outline: 'h-[22px] px-2 text-fg-muted shadow-ring',
        // Task states: icon and word, no chip.
        success: 'text-fg-muted',
        failed: 'text-fg',
        pending: 'text-fg-muted',
        running: 'text-fg-muted',
        retry: 'text-fg-muted',
        revoked: 'text-fg-muted',
        received: 'text-fg-muted',
        orphaned: 'text-fg',
        // Workers: online is the normal state and gets no colour; offline needs a person.
        online: 'h-[22px] px-2 bg-fill text-fg-muted',
        offline: 'h-[22px] px-2 bg-danger-bg text-danger shadow-[inset_0_0_0_1px_var(--danger-border)]',
        heartbeat: 'h-[22px] px-2 bg-fill text-fg-muted',
      },
    },
    defaultVariants: {
      variant: 'default',
    },
  },
)

export type BadgeVariants = VariantProps<typeof badgeVariants>
