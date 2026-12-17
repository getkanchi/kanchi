/**
 * What the Workers page and the dashboard say about workers, as rules over what the API
 * reports (GET /api/workers, /api/tasks/orphaned, /api/queues). No Vue.
 *
 * Going offline is a fact, not a fault: pods are replaced on every deploy. Only its
 * consequences need a person, and only they are red:
 * - runs the worker left orphaned that nobody resolved;
 * - a queue it took from that messages wait in while no online worker takes from it
 *   (the server's verdict "bad" for that queue, services/queue_health.py);
 * - no worker online at all, while Kanchi has heard from some.
 */
import type { QueueSummary, TaskEvent, WorkerInfo } from '~/services/apiClient'
import { matchesEnvironment, type EnvironmentPatterns } from '~/composables/useEnvironmentMatcher'
import { formatShortTime } from '~/utils/taskFormat'

export interface WorkerFacts {
  workers: WorkerInfo[]
  /** Orphaned runs nobody resolved or ran again (resolved ones are left out here). */
  orphans: TaskEvent[]
  /** The queues with their depth; null when Kanchi does not know them. */
  queues: QueueSummary[] | null
}

/** An offline worker with what its going left behind. */
export interface OfflineWorker {
  worker: WorkerInfo
  orphans: TaskEvent[]
  /** Its queues that messages wait in with no online worker taking from them. */
  stranded: QueueSummary[]
  needsPerson: boolean
}

/**
 * A worker belongs to an environment when its name matches one of the worker patterns, or
 * the environment has none. Queue patterns hide no worker: a worker says which queues it
 * takes from only once asked, and the Queues page shows the queues.
 */
export function workerInEnvironment(worker: WorkerInfo, environment: EnvironmentPatterns | null): boolean {
  if (!environment?.worker_patterns?.length) return true
  return matchesEnvironment({ hostname: worker.hostname }, { queue_patterns: [], worker_patterns: environment.worker_patterns })
}

export function unresolved(orphans: TaskEvent[]): TaskEvent[] {
  return orphans.filter(task => !(task as TaskEvent & { resolved?: boolean }).resolved)
}

export const isOnline = (worker: WorkerInfo) => worker.status === 'online'
export const isOffline = (worker: WorkerInfo) => worker.status === 'offline'

/** Online workers by name; offline ones, the latest to go first. */
export function onlineWorkers(workers: WorkerInfo[]): WorkerInfo[] {
  return workers.filter(isOnline).sort((a, b) => a.hostname.localeCompare(b.hostname))
}

export function offlineWorkers(facts: WorkerFacts): OfflineWorker[] {
  const byName = new Map((facts.queues ?? []).map(queue => [queue.name, queue]))
  return facts.workers
    .filter(isOffline)
    .map((worker) => {
      const orphans = facts.orphans.filter(task => task.hostname === worker.hostname)
      const stranded = (worker.queues ?? [])
        .map(name => byName.get(name))
        .filter((queue): queue is QueueSummary => queue?.attention?.level === 'bad')
      return { worker, orphans, stranded, needsPerson: orphans.length > 0 || stranded.length > 0 }
    })
    .sort((a, b) => wentAt(b.worker) - wentAt(a.worker) || a.worker.hostname.localeCompare(b.worker.hostname))
}

function wentAt(worker: WorkerInfo): number {
  const at = Date.parse(worker.offline_since ?? worker.timestamp)
  return Number.isFinite(at) ? at : 0
}

/** The online workers that say they take from a queue. */
export function consumersOf(queue: string, workers: WorkerInfo[]): WorkerInfo[] {
  return onlineWorkers(workers).filter(worker => worker.queues?.includes(queue))
}

/** The Celery version most online workers run; null when none says. */
export function usualVersion(workers: WorkerInfo[]): string | null {
  const counts = new Map<string, number>()
  for (const worker of onlineWorkers(workers)) {
    if (worker.sw_ver) counts.set(worker.sw_ver, (counts.get(worker.sw_ver) ?? 0) + 1)
  }
  if (!counts.size) return null
  return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))[0]![0]
}

/* ---------- words ---------- */

export function plural(count: number, one: string, many = `${one}s`): string {
  return `${count.toLocaleString('en-US')} ${count === 1 ? one : many}`
}

/** "a and b", "3 workers": two names at most, then a count. */
export function twoNames(names: string[], noun: string): string {
  if (names.length > 2) return `${names.length} ${noun}s`
  return names.join(' and ')
}

/** "22 s", "4 min", "2 h 5 min". */
export function seconds(value: number): string {
  const s = Math.max(0, Math.round(value))
  if (s < 60) return `${s} s`
  if (s < 3600) return `${Math.floor(s / 60)} min`
  const m = Math.floor((s % 3600) / 60)
  return m ? `${Math.floor(s / 3600)} h ${m} min` : `${Math.floor(s / 3600)} h`
}

/** "went silent", "shut down", "went offline" (how is not known). */
export function wentWords(worker: WorkerInfo): string {
  if (worker.offline_reason === 'silent') return 'went silent'
  if (worker.offline_reason === 'shut_down') return 'shut down'
  return 'went offline'
}

/** "Went silent at 13:45", "Shut down at 13:45", "Offline since 13:45". */
export function wentAtWords(worker: WorkerInfo, now = new Date()): string {
  const at = formatShortTime(worker.offline_since, now)
  if (worker.offline_reason === 'silent') return at ? `Went silent at ${at}` : 'Went silent'
  if (worker.offline_reason === 'shut_down') return at ? `Shut down at ${at}` : 'Shut down'
  return at ? `Offline since ${at}` : 'Offline'
}

/** "2.4", "14", "0.2": tasks per minute as the list shows them. */
export function perMinute(value: number | null | undefined): string {
  if (value === null || value === undefined) return ''
  if (value === 0) return '0'
  if (value < 10) return String(Math.round(value * 10) / 10)
  return String(Math.round(value))
}

/** Seconds since the worker was last heard from, by the server's clock as far as Kanchi can. */
export function silentFor(worker: WorkerInfo, now = new Date()): number {
  const at = Date.parse(worker.timestamp)
  return Number.isFinite(at) ? Math.max(0, (now.getTime() - at) / 1000) : 0
}

/* ---------- the opening sentence ---------- */

export type WorkersHeadline
  = | { kind: 'orphaned', offline: OfflineWorker[], runs: TaskEvent[] }
    | { kind: 'none-online', total: number, last: WorkerInfo | null }
    | { kind: 'stranded', offline: OfflineWorker[], queues: QueueSummary[] }
    | { kind: 'blind', online: number }
    | { kind: 'late', late: WorkerInfo[], online: number }
    | { kind: 'calm', online: number, offline: OfflineWorker[] }
    | { kind: 'empty' }

/**
 * The first of:
 * 1. offline workers that left runs orphaned (red);
 * 2. no worker online while Kanchi has heard from some (red);
 * 3. queues an offline worker took from that messages wait in with no online consumer (red);
 * 4. Kanchi receives no events, so whether the workers are still there is not known;
 * 5. online workers whose heartbeat is late (not red: they may still answer);
 * 6. calm: every worker it lists is online, each heard within its late limit. Workers that
 *    went offline without a consequence are said, not coloured.
 * 7. nothing heard yet.
 */
export function workersHeadline(facts: WorkerFacts): WorkersHeadline {
  const online = onlineWorkers(facts.workers)
  const offline = offlineWorkers(facts)
  if (!facts.workers.length) return { kind: 'empty' }

  const orphaning = offline.filter(o => o.orphans.length)
  if (orphaning.length) return { kind: 'orphaned', offline: orphaning, runs: orphaning.flatMap(o => o.orphans) }

  if (!online.length) return { kind: 'none-online', total: facts.workers.length, last: offline[0]?.worker ?? null }

  const stranding = offline.filter(o => o.stranded.length)
  if (stranding.length) {
    const queues = new Map<string, QueueSummary>()
    stranding.forEach(o => o.stranded.forEach(queue => queues.set(queue.name, queue)))
    return { kind: 'stranded', offline: stranding, queues: [...queues.values()] }
  }

  if (online.every(worker => worker.heartbeat_late === null || worker.heartbeat_late === undefined)) {
    return { kind: 'blind', online: online.length }
  }

  const late = online.filter(worker => worker.heartbeat_late === true)
  if (late.length) return { kind: 'late', late, online: online.length }

  return { kind: 'calm', online: online.length, offline }
}

export type RedHeadline = Extract<WorkersHeadline, { kind: 'orphaned' | 'none-online' | 'stranded' }>

/** True for the lines that need a person: the only red ones. */
export function needsPerson(line: WorkersHeadline): line is RedHeadline {
  return line.kind === 'orphaned' || line.kind === 'none-online' || line.kind === 'stranded'
}

/** The words of a red line, the same on the Workers page and the dashboard. */
export function redWords(line: RedHeadline, now = new Date()): { title: string, detail: string } {
  const at = (iso: string | null | undefined) => formatShortTime(iso, now)
  if (line.kind === 'orphaned') {
    if (line.offline.length === 1) {
      const { worker } = line.offline[0]!
      const runs = line.runs.length
      const when = at(worker.offline_since)
      return {
        title: `${worker.hostname} ${wentWords(worker)}${when ? ` at ${when}` : ''} with ${runs === 1 ? 'a run' : `${runs} runs`} unfinished`,
        detail: `Kanchi marked ${runs === 1 ? 'that run' : 'those runs'} orphaned.`,
      }
    }
    return {
      title: `${plural(line.runs.length, 'run')} were orphaned when ${line.offline.length} workers went offline`,
      detail: `${twoNames(line.offline.map(o => o.worker.hostname), 'worker')} had not finished them.`,
    }
  }
  if (line.kind === 'none-online') {
    const when = line.last ? at(line.last.offline_since) : ''
    return {
      title: 'No worker is online',
      detail: `Nothing takes tasks from the queues.${line.last && when ? ` The last one, ${line.last.hostname}, ${wentWords(line.last)} at ${when}.` : ''}`,
    }
  }
  const names = line.queues.map(queue => queue.name)
  const waiting = line.queues.reduce((sum, queue) => sum + (queue.depth ?? 0), 0)
  const gone = line.offline.map(o => o.worker)
  const one = gone.length === 1 ? gone[0]! : null
  const when = one ? at(one.offline_since) : ''
  const it = names.length === 1 ? 'it' : 'them'
  return {
    title: `No online worker takes from ${names.length === 1 ? names[0] : twoNames(names, 'queue')}`,
    detail: `${plural(waiting, 'message')} wait${waiting === 1 ? 's' : ''} in ${it}. `
      + (one
        ? `${one.hostname} took from ${it} until it ${wentWords(one)}${when ? ` at ${when}` : ''}.`
        : `${twoNames(gone.map(w => w.hostname), 'worker')} took from ${it} until they went offline.`),
  }
}

/** "All 4 workers are online", "Both workers are online", "The only worker is online". */
export function allOnlineWords(count: number): string {
  if (count === 1) return 'The only worker is online'
  if (count === 2) return 'Both workers are online'
  return `All ${count} workers are online`
}

/**
 * The calm line, the same on the Workers page and the dashboard: who is online, and the
 * workers that went offline in the last hour (Kanchi forgets one after an hour) without a
 * consequence. A run they left that someone resolved is not one any more.
 */
export function calmWorkersWords(line: Extract<WorkersHeadline, { kind: 'calm' }>): string {
  const n = line.offline.length
  const off = n ? ` ${n === 1 ? 'One' : n} went offline in the last hour without leaving a run behind.` : ''
  return `${allOnlineWords(line.online)}.${off}`
}

/** A sentence in parts: names in bold, the rest plain. */
export type SayPart = string | { b: string }

/** Two names in bold ("a and b"), or a count ("3 workers"). */
export function twoBold(names: string[], noun: string): SayPart[] {
  if (names.length > 2) return [`${names.length} ${noun}s`]
  return names.flatMap((name, i): SayPart[] => (i ? [' and ', { b: name }] : [{ b: name }]))
}

/** The Workers page's one sentence for each line. */
export function workersSay(line: WorkersHeadline, now = new Date()): SayPart[] {
  const at = (iso: string | null | undefined) => formatShortTime(iso, now)
  switch (line.kind) {
    case 'orphaned': {
      const runs = line.runs.length
      if (line.offline.length === 1) {
        const { worker } = line.offline[0]!
        const when = at(worker.offline_since)
        return [
          { b: worker.hostname },
          ` ${wentWords(worker)}${when ? ` at ${when}` : ''} while running ${runs === 1 ? 'a task' : `${runs.toLocaleString('en-US')} tasks`}, so Kanchi marked ${runs === 1 ? 'that run' : 'those runs'} orphaned.`,
        ]
      }
      return [`${plural(runs, 'run')} were orphaned when ${line.offline.length} workers went offline in the last hour.`]
    }
    case 'none-online':
      return ['No worker is online, so nothing is taking tasks. Kanchi sees a worker once it sends a heartbeat.']
    case 'stranded': {
      const waiting = line.queues.reduce((sum, queue) => sum + (queue.depth ?? 0), 0)
      const gone = line.offline.map(o => o.worker)
      const one = gone.length === 1 ? gone[0]! : null
      const when = one ? at(one.offline_since) : ''
      const it = line.queues.length === 1 ? 'it' : 'them'
      return [
        `${waiting.toLocaleString('en-US')} waiting and no online worker takes from `,
        ...twoBold(line.queues.map(queue => queue.name), 'queue'),
        '.',
        ...(one ? [' ', { b: one.hostname }, ` took from ${it} until ${when ? when : `it ${wentWords(one)}`}.`] : []),
      ]
    }
    case 'blind':
      return [`Kanchi is not receiving events, so it cannot tell whether the ${line.online === 1 ? 'worker' : `${line.online} workers`} it last heard from ${line.online === 1 ? 'is' : 'are'} still online.`]
    case 'late':
      return [
        `${allOnlineWords(line.online)}; `,
        ...twoBold(line.late.map(worker => worker.hostname), 'worker'),
        line.late.length > 1 ? ' are late with their heartbeats.' : ' is late with its heartbeat.',
      ]
    case 'calm':
      return [calmWorkersWords(line)]
    case 'empty':
      return ['Kanchi has not heard from a worker yet. It sees a worker once it sends a heartbeat.']
  }
  return []
}
