import { describe, expect, it } from 'vitest'
import { typedValue } from '~/utils/payload'
import { describeRecordedQueue, describeRerunTarget, sendTaskSnippet } from '~/utils/rerunTarget'

const NOTE = 'Kanchi has not seen which queue this task was sent to.'

describe('rerun target', () => {
  it('names the queue and how Kanchi knows it', () => {
    expect(describeRerunTarget({ queue: 'prod-q', routing_key: 'prod-q', exchange: '', queue_source: 'task_sent_event', note: null }))
      .toMatchObject({ known: true, label: 'queue', value: 'prod-q', detail: 'from its task-sent event' })
    expect(describeRerunTarget({ queue: 'prod-q', queue_source: 'original_task', note: 'Queue taken from task t-0.' }))
      .toMatchObject({ known: true, detail: 'from the task it re-sent', note: 'Queue taken from task t-0.' })
  })

  it('says Celery\'s default routing decides when the queue is not known, never "default"', () => {
    const description = describeRerunTarget({ queue: null, routing_key: null, exchange: null, queue_source: 'unknown', note: NOTE })
    expect(description).toMatchObject({ known: false, value: null, note: NOTE })
    expect(description.detail).toMatch(/Celery's default routing decides/)
    expect(describeRecordedQueue(null).detail).toMatch(/Celery's default routing decided/)
    expect(describeRecordedQueue('prod-q')).toMatchObject({ known: true, value: 'prod-q' })
  })

  it('writes a snippet that routes the way the backend sends', () => {
    const args = [typedValue('date', '2024-01-02')]
    expect(sendTaskSnippet('jobs.add', args, {}, { queue: 'prod-q' }))
      .toBe('import datetime\napp.send_task("jobs.add", args=[datetime.date.fromisoformat("2024-01-02")], kwargs={}, queue="prod-q")')
    expect(sendTaskSnippet('jobs.add', [1], { a: 2 }, { queue: null, queue_source: 'unknown' }))
      .toBe('app.send_task("jobs.add", args=[1], kwargs={"a": 2})')
    expect(sendTaskSnippet('jobs.add', [], {}, { queue: null, routing_key: 'rk', exchange: 'ex' }))
      .toBe('app.send_task("jobs.add", args=[], kwargs={}, exchange="ex", routing_key="rk")')
  })
})
