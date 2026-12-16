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
    extend: {
      fontFamily: {
        sans: ['Geist Sans', 'Inter', '-apple-system', 'BlinkMacSystemFont', 'Segoe UI', 'Roboto', 'Helvetica Neue', 'Arial', 'sans-serif'],
        mono: ['Geist Mono', 'JetBrains Mono', 'SF Mono', 'Monaco', 'Cascadia Code', 'Roboto Mono', 'monospace'],
        display: ['Geist Sans', 'Archivo', 'Inter Tight', 'var(--font-sans)'],
      },
      colors: {
        // Backgrounds using CSS variables
        background: {
          'base': 'var(--bg-base)',
          'surface': 'var(--bg-surface)',
          'raised': 'var(--bg-raised)',
          'overlay': 'hsl(0, 0%, 18%, 0.8)',
          // Interactive states
          'hover': 'var(--bg-hover)',
          'hover-subtle': 'var(--bg-hover-subtle)',
          'active': 'var(--bg-active)',
          'selected': 'var(--bg-selected)',
        },
        // Text colors using CSS variables
        text: {
          primary: 'var(--text-primary)',
          secondary: 'var(--text-secondary)',
          muted: 'var(--text-muted)',
          disabled: 'var(--text-disabled)',
        },
        // Card and borders
        card: {
          base: 'var(--bg-surface)',
          border: 'var(--border)',
        },
        // Border colors
        border: {
          DEFAULT: 'var(--border)',
          highlight: 'var(--highlight)',
          subtle: 'var(--border-subtle)',
        },
        // Primary/Brand colors
        primary: {
          DEFAULT: 'var(--primary)',
          hover: 'var(--primary-hover)',
          bg: 'var(--primary-bg)',
          border: 'var(--primary-border)',
        },
        // Semantic status colors using CSS variables
        status: {
          // Success states
          success: {
            DEFAULT: 'var(--status-success)',
            bg: 'var(--status-success-bg)',
            border: 'var(--status-success-border)',
            hover: 'var(--status-success-hover)',
          },
          // Error states
          error: {
            DEFAULT: 'var(--status-error)',
            bg: 'var(--status-error-bg)',
            border: 'var(--status-error-border)',
            hover: 'var(--status-error-hover)',
          },
          // Warning states
          warning: {
            DEFAULT: 'var(--status-warning)',
            bg: 'var(--status-warning-bg)',
            border: 'var(--status-warning-border)',
            hover: 'var(--status-warning-hover)',
          },
          // Info states
          info: {
            DEFAULT: 'var(--status-info)',
            bg: 'var(--status-info-bg)',
            border: 'var(--status-info-border)',
            hover: 'var(--status-info-hover)',
          },
          // Retry states
          retry: {
            DEFAULT: 'var(--status-retry)',
            bg: 'var(--status-retry-bg)',
            border: 'var(--status-retry-border)',
            hover: 'var(--status-retry-hover)',
          },
          // Neutral states
          neutral: {
            DEFAULT: 'var(--status-neutral)',
            bg: 'var(--status-neutral-bg)',
            border: 'var(--status-neutral-border)',
            hover: 'var(--status-neutral-hover)',
          },
          // Special states
          special: {
            DEFAULT: 'var(--status-special)',
            bg: 'var(--status-special-bg)',
            border: 'var(--status-special-border)',
            hover: 'var(--status-special-hover)',
          },
        },
      },
      borderRadius: {
        'base': '0.25rem',
        'lg': '0.5rem',
        'xl': '0.75rem',
        '2xl': '1rem',
        '3xl': '1.5rem',
      },
      boxShadow: {
        'glow-sm': '0 0 10px hsla(220, 80%, 55%, 0.1)',
        'glow-md': '0 0 20px hsla(220, 80%, 55%, 0.15)',
        'glow-lg': '0 0 30px hsla(220, 80%, 55%, 0.2)',
      },
      transitionDuration: {
        75: '75ms',
        100: '100ms',
        150: '150ms',
        200: '200ms',
        300: '300ms',
        500: '500ms',
        700: '700ms',
        1000: '1000ms',
      },
      transitionTimingFunction: {
        bounce: 'cubic-bezier(0.68, -0.55, 0.265, 1.55)',
      },
      animation: {
        'pulse-subtle': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'pulse-relaxed': 'pulse-relaxed 3s ease-in-out infinite',
        // Sheet slide animations
        'slide-in-from-right': 'slide-in-from-right 0.3s ease-out',
        'slide-out-to-right': 'slide-out-to-right 0.3s ease-out',
        'slide-in-from-left': 'slide-in-from-left 0.3s ease-out',
        'slide-out-to-left': 'slide-out-to-left 0.3s ease-out',
        'slide-in-from-top': 'slide-in-from-top 0.3s ease-out',
        'slide-out-to-top': 'slide-out-to-top 0.3s ease-out',
        'slide-in-from-bottom': 'slide-in-from-bottom 0.3s ease-out',
        'slide-out-to-bottom': 'slide-out-to-bottom 0.3s ease-out',
      },
      keyframes: {
        'pulse-relaxed': {
          '0%, 100%': {
            opacity: '0.1',
            transform: 'scale(1)',
          },
          '50%': {
            opacity: '0.8',
            transform: 'scale(1.6)',
          },
        },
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
