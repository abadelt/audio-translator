import { describe, expect, it } from 'vitest'
import { costFraction, costLabel, euro, euroStep } from './format'

describe('Cost display (PROJ-6)', () => {
  it('shows small amounts with four decimals and larger ones with two', () => {
    expect(euro(0)).toBe('€0.00')
    expect(euro(0.01234)).toBe('€0.0123')
    expect(euro(4.2)).toBe('€4.20')
    expect(euro(null)).toBe('–')
  })

  it('names the amount of the extension like the config', () => {
    expect(euroStep(10)).toBe('€10')
    expect(euroStep(2.5)).toBe('€2.50')
    expect(euroStep(0.002)).toBe('€0.0020')
  })

  it('names warning and cap in words (AK-28, AK-29)', () => {
    expect(costLabel('normal')).toBe('Within budget')
    expect(costLabel('warning')).toMatch(/80 %/)
    expect(costLabel('reached')).toBe('Budget cap reached')
  })

  it('keeps the bar inside its box', () => {
    expect(costFraction(5, 10)).toBe(0.5)
    expect(costFraction(12, 10)).toBe(1)
    expect(costFraction(1, 0)).toBe(0)
  })
})
