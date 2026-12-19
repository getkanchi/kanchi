import type { VariantProps } from 'class-variance-authority'
import { cva } from 'class-variance-authority'

export { default as Button } from './Button.vue'

/**
 * Buttons from the design: a grey fill at rest (default), the one solid button per view
 * (primary), text only (ghost), red only for what destroys something (destructive). 32 px high,
 * 28 px small; pressing shrinks them a little.
 */
export const buttonVariants = cva(
  'inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg text-sm font-medium transition-[background-color,color,opacity,transform] duration-fast enabled:active:scale-[.97] disabled:pointer-events-none disabled:opacity-45 cursor-pointer [&_svg]:pointer-events-none [&_svg]:size-4 [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        default: 'bg-fill text-fg hover:bg-fill-hover active:bg-fill-active',
        primary: 'bg-solid text-on-solid hover:opacity-[.88]',
        destructive: 'bg-danger-bg text-danger shadow-[inset_0_0_0_1px_var(--danger-border)] hover:bg-danger/15',
        outline: 'bg-transparent text-fg shadow-ring hover:bg-hover active:bg-fill',
        secondary: 'bg-fill text-fg-muted hover:bg-fill-hover hover:text-fg active:bg-fill-active',
        ghost: 'bg-transparent text-fg-muted hover:bg-hover hover:text-fg active:bg-fill',
        link: 'h-auto px-0 bg-transparent text-fg underline decoration-line underline-offset-[3px] hover:decoration-fg-subtle',
      },
      size: {
        default: 'h-control-md px-3',
        xs: 'h-control-xs px-2 text-xs',
        sm: 'h-control-sm px-2.5 text-xs',
        md: 'h-control-sm px-2.5',
        lg: 'h-control-lg px-4',
        icon: 'h-control-md w-control-md px-0',
      },
    },
    defaultVariants: {
      variant: 'default',
      size: 'default',
    },
  },
)

export type ButtonVariants = VariantProps<typeof buttonVariants>
