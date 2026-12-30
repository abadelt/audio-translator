import { describe, expect, it } from 'vitest'
import { messages, pickLanguage } from './i18n'

describe('pickLanguage', () => {
  it('uses German or English from the browser', () => {
    expect(pickLanguage(['de-DE', 'en'])).toBe('de')
    expect(pickLanguage(['de'])).toBe('de')
    expect(pickLanguage(['en-GB'])).toBe('en')
  })

  it('takes the first supported language in the browser order', () => {
    expect(pickLanguage(['fr-FR', 'de-AT', 'en'])).toBe('de')
  })

  it('falls back to English for any other language', () => {
    expect(pickLanguage(['fr-FR'])).toBe('en')
    expect(pickLanguage(['nl', 'es'])).toBe('en')
    expect(pickLanguage([])).toBe('en')
    expect(pickLanguage(undefined)).toBe('en')
  })
})

describe('messages', () => {
  it('has every text in both languages', () => {
    expect(Object.keys(messages.de).sort()).toEqual(Object.keys(messages.en).sort())
  })

  it('uses the status texts of the spec', () => {
    expect([messages.de.live, messages.de.original, messages.de.connecting, messages.de.lost]).toEqual([
      'Live',
      'Originalton',
      'Verbinde …',
      'Verbindung verloren',
    ])
    expect([messages.en.original, messages.en.connecting, messages.en.lost]).toEqual([
      'Original audio',
      'Connecting…',
      'Connection lost',
    ])
  })
})
