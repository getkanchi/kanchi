import type { InjectionKey, Ref } from 'vue'
import type { ArgPair, Path } from '~/utils/argTree'

/** What every row of one argument tree shares (components/tasks/ArgTree.vue). */
export interface ArgTreeContext {
  current: Ref<ArgPair>
  /** The arguments before any change, when editing; rows that differ are marked. */
  base: Ref<ArgPair | null>
  editing: Ref<boolean>
  /** Branches someone opened or folded, against where they start. */
  toggled: Ref<Set<string>>
  /** Lists someone asked to see whole. */
  allShown: Ref<Set<string>>
  /** Inputs that hold something that is not a number yet. */
  invalid: Ref<Set<string>>
  toggle: (key: string) => void
  showAll: (key: string) => void
  set: (path: Path, value: unknown) => void
  remove: (path: Path) => void
  add: (path: Path) => void
  setInvalid: (key: string, invalid: boolean) => void
  copy: (text: string) => Promise<unknown>
}

export const argTreeKey: InjectionKey<ArgTreeContext> = Symbol('argTree')
