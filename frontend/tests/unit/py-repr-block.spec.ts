import { describe, expect, it } from 'vitest'
import { pyReprBlock } from '~/utils/pyRepr'

describe('pyReprBlock', () => {
  it('keeps a short value on one line', () => {
    expect(pyReprBlock('{\'charged\': 49.0}')).toBe('{\'charged\': 49.0}')
    expect(pyReprBlock('48877')).toBe('48877')
  })

  it('puts an entry per line under its bracket once the line is long, and keeps short parts whole', () => {
    expect(pyReprBlock('{\'path\': \'uploads/6350f5bb.jpg\', \'sizes\': [160, 320, 640], \'bytes\': {\'160\': 10240, \'320\': 30117, \'640\': 98410}}')).toBe([
      '{\'path\': \'uploads/6350f5bb.jpg\',',
      ' \'sizes\': [160, 320, 640],',
      ' \'bytes\': {\'160\': 10240,',
      '           \'320\': 30117,',
      '           \'640\': 98410}}',
    ].join('\n'))
  })

  it('wraps nested values under their own bracket', () => {
    expect(pyReprBlock('[{\'order\': 1, \'lines\': [\'a-very-long-sku-0001\', \'a-very-long-sku-0002\', \'a-very-long-sku-0003\']}]')).toBe([
      '[{\'order\': 1,',
      '  \'lines\': [\'a-very-long-sku-0001\',',
      '            \'a-very-long-sku-0002\',',
      '            \'a-very-long-sku-0003\']}]',
    ].join('\n'))
  })

  it('reads commas and brackets inside strings as text', () => {
    const text = '(\'a, b [c]\', "it\'s {x}", \'escaped \\\' quote, here\', 1,)'
    expect(pyReprBlock(text)).toBe([
      '(\'a, b [c]\',',
      ' "it\'s {x}",',
      ' \'escaped \\\' quote, here\',',
      ' 1,)',
    ].join('\n'))
    expect(pyReprBlock('(1,)')).toBe('(1,)')
  })

  it('leaves text it cannot read as it came: a cut repr, an unclosed quote', () => {
    const cut = `{'rows': [${Array(40).fill('12345').join(', ')}...`
    expect(pyReprBlock(cut)).toBe(cut)
    expect(pyReprBlock('[\'open')).toBe('[\'open')
    expect(pyReprBlock('<Report object at 0x10f2>')).toBe('<Report object at 0x10f2>')
  })
})
