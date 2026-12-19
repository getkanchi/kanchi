import { describe, expect, it } from 'vitest'
import { nextTick, ref, shallowRef } from 'vue'
import { useStillList } from '~/composables/useStillList'

interface Row { id: string, state: string }
const r = (id: string, state = 'received'): Row => ({ id, state })
const ids = (rows: Row[]) => rows.map(row => row.id)

function setup(initial: Row[]) {
  const source = shallowRef<Row[]>(initial)
  const held = ref(false)
  const list = useStillList(() => source.value, row => row.id, held)
  return { source, held, ...list }
}

describe('useStillList', () => {
  it('follows the source while nobody holds it, and marks rows added at the top as fresh', async () => {
    const { source, rows, fresh } = setup([r('b'), r('a')])
    source.value = [r('c'), r('b'), r('a')]
    await nextTick()
    expect(ids(rows.value)).toEqual(['c', 'b', 'a'])
    expect([...fresh.value]).toEqual(['c'])
  })

  it('while held, keeps the order, updates rows in place and counts the new ones', async () => {
    const { source, held, rows, waiting } = setup([r('b'), r('a')])
    held.value = true
    source.value = [r('d'), r('c'), r('b', 'succeeded'), r('a')]
    await nextTick()
    expect(ids(rows.value)).toEqual(['b', 'a'])
    expect(rows.value[0]!.state).toBe('succeeded')
    expect(waiting.value).toBe(2)

    // The same task arriving again is still one new task.
    source.value = [r('d', 'started'), r('c'), r('b', 'succeeded')]
    await nextTick()
    expect(waiting.value).toBe(2)
    // A row pushed off the source page keeps its place and its last data.
    expect(ids(rows.value)).toEqual(['b', 'a'])
  })

  it('takes the source when released, and the new rows fade in', async () => {
    const { source, held, rows, waiting, fresh } = setup([r('a')])
    held.value = true
    source.value = [r('b'), r('a')]
    await nextTick()
    held.value = false
    await nextTick()
    expect(ids(rows.value)).toEqual(['b', 'a'])
    expect(waiting.value).toBe(0)
    expect([...fresh.value]).toEqual(['b'])
  })

  it('takes a change the user asked for even while held, without fading it in', async () => {
    const { source, held, rows, fresh, reset } = setup([r('a'), r('b')])
    held.value = true
    reset()
    source.value = [r('x'), r('y')]
    await nextTick()
    expect(ids(rows.value)).toEqual(['x', 'y'])
    expect(fresh.value.size).toBe(0)
  })
})
