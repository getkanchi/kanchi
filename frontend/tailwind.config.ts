/**
 * Tailwind reads every value from the design tokens in app/assets/css/tokens.css, so the CSS
 * variables stay the one place a value is set. The older colour names (background-*, text-*,
 * status-*, primary) point at the same tokens through app/assets/css/variables.css.
 */

/**
 * A colour from a CSS variable that still takes Tailwind's opacity modifier (`bg-danger/10`):
 * with a modifier the colour is mixed with transparent, without one it is the variable itself.
 */
const token = (name: string) => ({ opacityValue }: { opacityValue?: string }) =>
  opacityValue === undefined || String(opacityValue).startsWith('var(')
    ? `var(--${name})`
    : `color-mix(in oklab, var(--${name}) calc(${opacityValue} * 100%), transparent)`

/** @type {import('tailwindcss').Config} */
export default {
  content: [
    './app/**/*.{js,vue,ts}',
    './components/**/*.{js,vue,ts}',
    './layouts/**/*.vue',
    './pages/**/*.vue',
    './plugins/**/*.{js,ts}',
    './app.vue',
    './error.vue',
  ],
  theme: {
    // The type scale: 13 is body (sm), 12 for facts beside it (xs), 11 only on chart axes and
    // key hints (2xs). Three weights: 400, 500 and 550 (semibold and bold are both 550).
    fontSize: {
      '2xs': ['11px', '16px'],
      'xs': ['12px', '16px'],
      'sm': ['13px', '20px'],
      'base': ['14px', '20px'],
      'lg': ['17px', '24px'],
      'xl': ['17px', '24px'],
      '2xl': ['21px', '28px'],
      '3xl': ['24px', '32px'],
      '4xl': ['24px', '32px'],
    },
    fontWeight: {
      normal: 'var(--weight-regular)',
      medium: 'var(--weight-medium)',
      semibold: 'var(--weight-strong)',
      bold: 'var(--weight-strong)',
    },
    // Corners grow with the thing, but slower (tokens.css).
    borderRadius: {
      'none': '0',
      'xs': 'var(--radius-xs)',
      'sm': 'var(--radius-sm)',
      'DEFAULT': 'var(--radius-sm)',
      'md': 'var(--radius-md)',
      'lg': 'var(--radius-lg)',
      'xl': 'var(--radius-xl)',
      '2xl': 'var(--radius-2xl)',
      '3xl': 'var(--radius-2xl)',
      'full': 'var(--radius-full)',
    },
    extend: {
      fontFamily: {
        sans: ['var(--font-sans)'],
        mono: ['var(--font-mono)'],
        display: ['var(--font-sans)'],
      },
      letterSpacing: {
        mono: 'var(--tracking-mono)',
        title: 'var(--tracking-title)',
        heading: 'var(--tracking-heading)',
        metric: 'var(--tracking-metric)',
      },
      // Control and row sizes, for heights, widths and size-* alike.
      spacing: {
        'control-xs': 'var(--control-xs)',
        'control-sm': 'var(--control-sm)',
        'control-md': 'var(--control-md)',
        'control-lg': 'var(--control-lg)',
        'row-header': 'var(--row-header)',
        'row': 'var(--row)',
        'row-lg': 'var(--row-lg)',
      },
      colors: {
        // The tokens, by role.
        'sunken': token('bg-sunken'),
        'surface': token('bg-surface'),
        'raised': token('bg-raised'),
        'overlay': token('bg-overlay'),
        'fill': {
          DEFAULT: token('bg-fill'),
          hover: token('bg-fill-hover'),
          active: token('bg-fill-active'),
        },
        'hover': token('bg-hover'),
        'selected': token('bg-selected'),
        'track': token('bg-track'),
        'band': token('bg-band'),
        'solid': token('bg-solid'),
        'on-solid': token('fg-on-solid'),
        'fg': {
          DEFAULT: token('fg-default'),
          muted: token('fg-muted'),
          subtle: token('fg-subtle'),
        },
        'line': {
          DEFAULT: token('border-default'),
          subtle: token('border-subtle'),
          control: token('border-control'),
        },
        'mark': {
          DEFAULT: token('mark'),
          hover: token('mark-hover'),
        },
        'danger': {
          DEFAULT: token('danger'),
          bg: token('danger-bg'),
          border: token('danger-border'),
          mark: token('danger-mark'),
        },
        'success': token('success'),
        'accent': token('accent'),
        'highlight': token('bg-highlight'),
        'backdrop': token('bg-backdrop'),

        // The names older components use (variables.css maps them to the tokens).
        'background': {
          'base': token('bg-base'),
          'surface': token('bg-surface'),
          'raised': token('bg-raised'),
          'overlay': token('bg-overlay'),
          'hover': token('bg-hover'),
          'hover-subtle': token('bg-hover-subtle'),
          'active': token('bg-active'),
          'selected': token('bg-selected'),
        },
        'text': {
          primary: token('text-primary'),
          secondary: token('text-secondary'),
          muted: token('text-muted'),
          disabled: token('text-disabled'),
        },
        'card': {
          base: token('bg-surface'),
          border: token('border'),
        },
        'border': {
          DEFAULT: token('border'),
          highlight: token('highlight'),
          subtle: token('border-subtle'),
        },
        'primary': {
          DEFAULT: token('primary'),
          hover: token('primary-hover'),
          bg: token('primary-bg'),
          border: token('primary-border'),
        },
        'status': Object.fromEntries(
          ['success', 'error', 'warning', 'info', 'retry', 'neutral', 'special'].map(name => [name, {
            DEFAULT: token(`status-${name}`),
            bg: token(`status-${name}-bg`),
            border: token(`status-${name}-border`),
            hover: token(`status-${name}-hover`),
          }]),
        ),
      },
      // Focus is blue (the accent), whatever colour name a ring class uses.
      ringColor: {
        primary: token('accent'),
      },
      boxShadow: {
        'ring': 'var(--shadow-ring)',
        'raised': 'var(--shadow-raised)',
        'overlay': 'var(--shadow-overlay)',
        'glow-sm': 'var(--shadow-ring)',
        'glow-md': 'var(--shadow-ring)',
        'glow-lg': 'var(--shadow-ring)',
      },
      transitionDuration: {
        fast: 'var(--duration-fast)',
        base: 'var(--duration-base)',
        slow: 'var(--duration-slow)',
        enter: 'var(--duration-enter)',
      },
      transitionTimingFunction: {
        out: 'var(--ease-out)',
      },
      zIndex: {
        float: 'var(--layer-float)',
        sheet: 'var(--layer-sheet)',
        overlay: 'var(--layer-overlay)',
        toast: 'var(--layer-toast)',
      },
      animation: {
        // Nothing moves on its own (design rule 21): loading boxes stay still, nothing pulses or
        // spins. A busy control says so in words.
        'spin': 'none',
        'ping': 'none',
        'pulse': 'none',
        // Sheet slide animations
        'slide-in-from-right': 'slide-in-from-right var(--duration-slow) var(--ease-out)',
        'slide-out-to-right': 'slide-out-to-right var(--duration-slow) var(--ease-out)',
        'slide-in-from-left': 'slide-in-from-left var(--duration-slow) var(--ease-out)',
        'slide-out-to-left': 'slide-out-to-left var(--duration-slow) var(--ease-out)',
        'slide-in-from-top': 'slide-in-from-top var(--duration-slow) var(--ease-out)',
        'slide-out-to-top': 'slide-out-to-top var(--duration-slow) var(--ease-out)',
        'slide-in-from-bottom': 'slide-in-from-bottom var(--duration-slow) var(--ease-out)',
        'slide-out-to-bottom': 'slide-out-to-bottom var(--duration-slow) var(--ease-out)',
      },
      keyframes: {
        'slide-in-from-right': {
          '0%': { transform: 'translateX(100%)' },
          '100%': { transform: 'translateX(0)' },
        },
        'slide-out-to-right': {
          '0%': { transform: 'translateX(0)' },
          '100%': { transform: 'translateX(100%)' },
        },
        'slide-in-from-left': {
          '0%': { transform: 'translateX(-100%)' },
          '100%': { transform: 'translateX(0)' },
        },
        'slide-out-to-left': {
          '0%': { transform: 'translateX(0)' },
          '100%': { transform: 'translateX(-100%)' },
        },
        'slide-in-from-top': {
          '0%': { transform: 'translateY(-100%)' },
          '100%': { transform: 'translateY(0)' },
        },
        'slide-out-to-top': {
          '0%': { transform: 'translateY(0)' },
          '100%': { transform: 'translateY(-100%)' },
        },
        'slide-in-from-bottom': {
          '0%': { transform: 'translateY(100%)' },
          '100%': { transform: 'translateY(0)' },
        },
        'slide-out-to-bottom': {
          '0%': { transform: 'translateY(0)' },
          '100%': { transform: 'translateY(100%)' },
        },
      },
    },
  },
  plugins: [],
}
