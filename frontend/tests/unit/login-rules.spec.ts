import { describe, expect, it } from 'vitest'
import { accountWords, orWords } from '~/utils/loginRules'

describe('accountWords', () => {
  it('says nothing when any verified account may sign in, or there is no provider to use', () => {
    expect(accountWords(['Google'], [])).toBeNull()
    expect(accountWords(['Google'], [' ', ''])).toBeNull()
    expect(accountWords([], ['*@example.com'])).toBeNull()
  })

  it('names the domains when every pattern is a whole domain, and every one of them', () => {
    expect(accountWords(['Google'], ['*@example.com'])).toBe('Use a Google account with an address at example.com.')
    expect(accountWords(['GitHub', 'Google'], ['*@payments.example.com', '*@ops.example.com', '*@contractors.example.org']))
      .toBe('Use a GitHub or Google account with an address at payments.example.com, ops.example.com and contractors.example.org.')
  })

  it('shows other patterns as they are written', () => {
    expect(accountWords(['Google'], ['oncall-*@example.com', '*@example.org']))
      .toBe('Use a Google account whose address matches oncall-*@example.com and *@example.org.')
    expect(accountWords(['Google'], ['*@*.example.com'])).toBe('Use a Google account whose address matches *@*.example.com.')
  })
})

describe('orWords', () => {
  it('joins with "or"', () => {
    expect(orWords(['Google'])).toBe('Google')
    expect(orWords(['GitHub', 'Google'])).toBe('GitHub or Google')
    expect(orWords(['A', 'B', 'C'])).toBe('A, B or C')
  })
})
