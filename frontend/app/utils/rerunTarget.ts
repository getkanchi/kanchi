/**
 * Where a rerun goes, said truthfully. The backend (services/task_dispatcher.py)
 * knows a task's queue only from a task-sent event, from Kanchi's own record of
 * an earlier rerun, or from the task this one re-sent; otherwise it sends the
 * rerun without a queue and Celery's default routing decides.
 */
import type { RerunQueueSource, RerunSubmissionTarget } from '~/services/apiClient'
import { isTypedValue, pythonLiteral } from './payload'

export interface RerunQueueDescription {
  /** Kanchi knows where the rerun goes. */
  known: boolean
  /** What to call `value`: "queue" or "routing key". */
  label: string
  /** The queue or routing key; null when not known. */
  value: string | null
  /** How Kanchi knows, or what happens instead; one short phrase. */
  detail: string
  /** The backend's longer explanation, when it gave one. */
  note: string | null
}

const SOURCE_DETAIL: Record<RerunQueueSource, string> = {
  task_sent_event: 'from its task-sent event',
  kanchi_rerun_record: 'where Kanchi sent it last time',
  original_task: 'from the task it re-sent',
  unknown: 'not known',
}

export const DEFAULT_ROUTING_TEXT = 'not known: sent without a queue, so Celery\'s default routing decides'

type TargetRouting = Partial<Pick<RerunSubmissionTarget, 'queue' | 'routing_key' | 'exchange' | 'queue_source' | 'note'>>

/** The rerun review's target, in words. */
export function describeRerunTarget(target: TargetRouting): RerunQueueDescription {
  const note = target.note ?? null
  const detail = target.queue_source ? SOURCE_DETAIL[target.queue_source] : 'source not reported'
  if (target.queue) {
    return { known: true, label: 'queue', value: target.queue, detail, note }
  }
  if (target.routing_key) {
    const exchange = target.exchange ? ` on exchange ${target.exchange}` : ' on the default exchange'
    return { known: true, label: 'routing key', value: target.routing_key, detail: `${detail}${exchange}`, note }
  }
  return { known: false, label: 'queue', value: null, detail: DEFAULT_ROUTING_TEXT, note }
}

/**
 * The queue a recorded rerun was sent to. Action items keep only the queue
 * name (`target_queue`), so a rerun sent by routing key alone also reads as
 * "no queue named".
 */
export function describeRecordedQueue(targetQueue: string | null | undefined): RerunQueueDescription {
  if (targetQueue) {
    return { known: true, label: 'queue', value: targetQueue, detail: 'as sent', note: null }
  }
  return {
    known: false,
    label: 'queue',
    value: null,
    detail: 'no queue named: Celery\'s default routing decided',
    note: null,
  }
}

/** The Python a user could run to send the same task by hand. */
export function sendTaskSnippet(
  taskName: string,
  args: unknown[],
  kwargs: Record<string, unknown>,
  target: TargetRouting,
): string {
  const options: string[] = [`args=${pythonLiteral(args)}`, `kwargs=${pythonLiteral(kwargs)}`]
  if (target.queue) {
    options.push(`queue=${pythonLiteral(target.queue)}`)
  } else if (target.routing_key) {
    options.push(`exchange=${pythonLiteral(target.exchange ?? '')}`, `routing_key=${pythonLiteral(target.routing_key)}`)
  }
  const imports = snippetImports([args, kwargs])
  const call = `app.send_task(${pythonLiteral(taskName)}, ${options.join(', ')})`
  return imports.length ? `${imports.map(name => `import ${name}`).join('\n')}\n${call}` : call
}

function snippetImports(values: unknown[]): string[] {
  const modules = new Set<string>()
  const walk = (value: unknown) => {
    if (isTypedValue(value)) {
      if (value.__type__ === 'uuid') modules.add('uuid')
      else if (value.__type__ === 'decimal') modules.add('decimal')
      else if (value.__type__ !== 'bytes') modules.add('datetime')
      return
    }
    if (Array.isArray(value)) value.forEach(walk)
    else if (value && typeof value === 'object') Object.values(value).forEach(walk)
  }
  values.forEach(walk)
  return [...modules].sort()
}
