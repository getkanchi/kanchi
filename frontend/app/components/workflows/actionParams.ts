import type { ActionConfig, ActionParamMetadata, ActionTypeMetadata } from '~/types/workflow'

/** True when a parameter has no usable value (the API treats these as missing). */
export function isParamMissing(value: unknown): boolean {
  return value === undefined || value === null || (typeof value === 'string' && value.trim() === '')
}

/** The params with each declared default filled in where no value is set yet. */
export function withDefaults(
  specs: ActionParamMetadata[],
  params: ActionConfig['params'] | undefined,
): ActionConfig['params'] {
  const filled: ActionConfig['params'] = { ...(params ?? {}) }
  for (const spec of specs) {
    if (filled[spec.name] === undefined && spec.default !== undefined && spec.default !== null) {
      filled[spec.name] = spec.default
    }
  }
  return filled
}

/**
 * The required parameters an action still lacks, in words for "it needs its …": a new action
 * nobody finished, or a Slack webhook that was deleted. "Message" reads as "message"; a name such
 * as Slack keeps its capital.
 */
export function missingParamWords(action: ActionConfig, catalog: ActionTypeMetadata[]): string[] {
  const spec = catalog.find(entry => entry.type === action.type)
  return (spec?.params ?? [])
    .filter(param => param.required && isParamMissing(action.params?.[param.name]))
    .map(param => (/^Slack\b/.test(param.label) ? param.label : param.label.charAt(0).toLowerCase() + param.label.slice(1)))
}
