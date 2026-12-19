import { describe, expect, it } from 'vitest'
import { mountSuspended } from '@nuxt/test-utils/runtime'
import ArgTree from '~/components/tasks/ArgTree.vue'
import {
  countMarkers, diffArgs, parseInput, preview, removeAt, setAt, startsOpen, type ArgPair,
} from '~/utils/argTree'
import { pyLine } from '~/utils/pyRepr'

const cut = { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'truncated', original: '{\'id\': \'inv_61\', \'amo...' }
const invoices = Array.from({ length: 70 }, (_, i) => ({ id: `inv_${i}`, amount: 100 + i }))

describe('argument tree rules', () => {
  it('opens everything when the arguments have at most 12 values', () => {
    const args: ArgPair = [[1, { a: 1, b: [2, 3] }], { flag: true }]
    expect(startsOpen([0, 1, 'b'], [2, 3], args)).toBe(true)
  })

  it('opens only the arguments themselves, cut-off parts and changes when there are more', () => {
    const args: ArgPair = [['acct_1', invoices], { dry_run: false }]
    expect(startsOpen([0, 1], invoices, args)).toBe(true)
    expect(startsOpen([0, 1, 3], invoices[3], args)).toBe(false)
    const withCut: ArgPair = [['acct_1', [...invoices.slice(0, 3), cut]], {}]
    expect(startsOpen([0, 1], withCut[0][1], [withCut[0], { pad: invoices }])).toBe(true)
    const edited = setAt(args, [0, 1, 3, 'amount'], 1)
    expect(startsOpen([0, 1, 3], (edited[0][1] as unknown[])[3], edited, args)).toBe(true)
  })

  it('previews a folded list in one line, at most 12 items', () => {
    expect(preview([1, 2, 3])).toBe('[1, 2, 3]')
    expect(preview(Array.from({ length: 20 }, (_, i) => i))).toBe('[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, …]')
    expect(preview({ id: 'inv_1', amount: 49.5 })).toBe('{\'id\': \'inv_1\', \'amount\': 49.5}')
    expect(preview(cut)).toBe('{\'id\': \'inv_61\', \'amo…')
  })

  it('names each change by its path, positional and keyword', () => {
    const base: ArgPair = [['acct_1', [{ amount: 10 }, { amount: 20 }]], { dry_run: false }]
    let cur = setAt(base, [0, 1, 1, 'amount'], 25)
    cur = setAt(cur, [1, 'dry_run'], true)
    cur = setAt(cur, [1, 'note'], 'retry')
    expect(diffArgs(base, cur)).toEqual([
      { path: '[1][1].amount', before: '20', after: '25' },
      { path: 'dry_run', before: 'False', after: 'True' },
      { path: 'note', before: 'nothing', after: '\'retry\'' },
    ])
    expect(diffArgs(base, removeAt(base, [0, 1, 0]))).toHaveLength(2)
    expect(base[0][1]).toHaveLength(2)
  })

  it('reads typed input by what the value was', () => {
    expect(parseInput('number', '49.50', 49.5)).toEqual({ value: 49.5 })
    expect(parseInput('number', '1e3', 1)).toEqual({ value: 1000 })
    expect(parseInput('number', '12abc', 1)).toEqual({ value: '12abc', invalid: true })
    expect(parseInput('bool', 'False', true)).toEqual({ value: false })
    expect(parseInput('none', '', null)).toEqual({ value: null })
    expect(parseInput('marker', '', cut)).toEqual({ value: cut })
    expect(parseInput('marker', 'inv_61', cut)).toEqual({ value: 'inv_61' })
    expect(parseInput('typed', '2025-01-01', { __type__: 'date', __value__: '2024-01-01' }))
      .toEqual({ value: { __type__: 'date', __value__: '2025-01-01' } })
  })

  it('counts the values someone has to type', () => {
    expect(countMarkers([['a', [1, cut]], { k: cut }])).toBe(2)
  })

  it('reads a dict Celery cut as Python wrote it, and lets its `...` entry be removed', () => {
    const rest = { __kanchi_placeholder__: 'celery_payload_truncated', reason: 'truncated', original: '...' }
    const args: ArgPair = [[], { 'account': 'acc_8f2k', 'meta': { 'order': 'o_1', '...': rest }, '...': rest }]
    expect(preview(args[1])).toBe('{\'account\': \'acc_8f2k\', \'meta\': {\'order\': \'o_1\', ...}, ...}')
    expect(pyLine(args[1])).toBe('{\'account\': \'acc_8f2k\', \'meta\': {\'order\': \'o_1\', ...}, ...}')
    expect(countMarkers(args)).toBe(2)

    const sent = removeAt(removeAt(args, [1, '...']), [1, 'meta', '...'])
    expect(sent).toEqual([[], { account: 'acc_8f2k', meta: { order: 'o_1' } }])
    expect(countMarkers(sent)).toBe(0)
    // A key that only looks like the cut is an argument like any other.
    expect(preview({ '...': 1 })).toBe('{\'...\': 1}')
  })
})

describe('ArgTree', () => {
  it('shows a long list\'s first ten items, then the rest on request', async () => {
    const wrapper = await mountSuspended(ArgTree, { props: { value: [['acct_1', invoices], {}] as ArgPair } })
    const rows = () => wrapper.findAll('[data-path^="[0,1,"]').filter(r => JSON.parse(r.attributes('data-path')!).length === 3)
    expect(rows()).toHaveLength(10)
    const more = wrapper.findAll('button').find(b => b.text() === 'Show the other 60')!
    await more.trigger('click')
    expect(rows()).toHaveLength(70)
  })

  it('folds the invoices of 70 to one line each, with their values in the preview', async () => {
    const wrapper = await mountSuspended(ArgTree, { props: { value: [['acct_1', invoices], {}] as ArgPair } })
    expect(wrapper.text()).toContain('{\'id\': \'inv_0\', \'amount\': 100}')
    const paths = wrapper.findAll('[data-path]').map(r => r.attributes('data-path'))
    expect(paths).toContain('[0,1,0]')
    expect(paths).not.toContain('[0,1,0,"amount"]')
  })

  it('says there are no arguments', async () => {
    const wrapper = await mountSuspended(ArgTree, { props: { value: [[], {}] as ArgPair } })
    expect(wrapper.text()).toContain('No arguments')
  })

  it('edits a number in place and refuses text that is not one', async () => {
    const value: ArgPair = [[], { amount: 49.5 }]
    const wrapper = await mountSuspended(ArgTree, { props: { value, base: value, editing: true } })
    const input = wrapper.find('input[aria-label="amount="]')
    await input.setValue('5x')
    expect(wrapper.text()).toContain('Not a number')
    expect(wrapper.emitted('invalid')!.at(-1)).toEqual([1])
    await input.setValue('52')
    expect(wrapper.emitted('update:value')!.at(-1)).toEqual([[[], { amount: 52 }]])
  })
})
