import type { ActionConfig, ActionParamMetadata } from '~/types/workflow'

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
