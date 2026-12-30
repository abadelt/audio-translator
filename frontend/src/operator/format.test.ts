import { describe, expect, it } from 'vitest'
import { dbfs, duration, isStale, lagLabel, meterFraction, seconds, sparkPoints } from './format'

describe('Operator view formatting (PROJ-5)', () => {
  it('shows durations as clock time', () => {
    expect(duration(42)).toBe('0:42')
    expect(duration(725)).toBe('12:05')
    expect(duration(3723)).toBe('1:02:03')
    expect(duration(null)).toBe('–')
  })

  it('shows "–" instead of 0 before the first Segment (EC-12)', () => {
    expect(seconds(null)).toBe('–')
    expect(seconds(2.345)).toBe('2.3 s')
    expect(lagLabel(null)).toBe('No Segment spoken yet')
  })

  it('names the Lag level in words (AK-40)', () => {
    expect(lagLabel('normal')).toMatch(/up to 3 s/)
    expect(lagLabel('warning')).toMatch(/Warning/)
    expect(lagLabel('critical')).toMatch(/Critical/)
  })

  it('maps the level to the meter', () => {
    expect(meterFraction(-60)).toBe(0)
    expect(meterFraction(0)).toBe(1)
    expect(meterFraction(-30)).toBe(0.5)
    expect(meterFraction(null)).toBe(0)
    expect(dbfs(-12.3)).toBe('-12 dBFS')
  })

  it('counts the state as stale after 5 s (AK-43)', () => {
    expect(isStale(0, 4999)).toBe(false)
    expect(isStale(0, 5000)).toBe(true)
  })

  it('draws the sparkline inside its box', () => {
    const { points, max } = sparkPoints([[10, 2], [20, 8]], 20, 300, 300, 40)
    expect(max).toBe(8)
    expect(points.split(' ')).toHaveLength(2)
    expect(sparkPoints([], 0, 300, 300, 40).points).toBe('')
  })
})
