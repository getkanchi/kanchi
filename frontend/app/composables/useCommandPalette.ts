/**
 * Whether the command palette is open. ⌘K / Ctrl+K toggles it (CommandPalette listens on the
 * document); the Search button in the sidebar and the compact bar opens it through here.
 */
export function useCommandPalette() {
  const open = useState('command-palette-open', () => false)
  return {
    open,
    show: () => {
      open.value = true
    },
    hide: () => {
      open.value = false
    },
  }
}
