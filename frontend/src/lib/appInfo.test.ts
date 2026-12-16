import { describe, expect, it } from 'vitest'
import { APP_NAME } from './appInfo'

describe('appInfo', () => {
  it('names the application', () => {
    expect(APP_NAME).toBe('Audio Translator')
  })
})
